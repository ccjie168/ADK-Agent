# ADR-0057 配置版本与关联发布（FR-014）

状态: Proposed   日期: 2026-12-03

## 背景

FR-014 要求 Agent、Prompt、Model、Tool、Policy 版本化并关联发布，未签名或发布不匹配
的加载被拒。现状只覆盖了一部分：

- Agent 版本不可变，`PublishedAgent` 带 digest 与 `sha256:` 完整性标记；带工件的版本
  有 Ed25519 发布签名与构建签名，加载侧按 ADR-0044 验签。
- Prompt 写在 agent 代码或 compose 模板的 `instruction` 里，随工件哈希；没有独立的
  prompt 资源。
- 模型策略（provider allowlist、allowlist、预算、alias）在 manifest 内，随 manifest
  digest 固定；全局默认模型另有一个可变的默认模型 store。
- 工具授权（`manifest.tool_grants`）随 manifest 固定，但工具目录条目只有展示用
  `version`，连接器定义没有版本，也没有把“这次发布用的工具集合”钉住的记录。
- `AccessPolicy` 只有 `version` 字符串，控制台 `PUT /api/policy` 热替换并审计；
  没有不可变历史，也没有把某份策略与某个 agent 版本关联起来的记录。

结果是：一次“发布”无法回答“这个 agent 版本当时配的是哪份策略、哪些工具版本”，
也无法在加载时拒绝策略或工具集合已经漂移的环境。

## 决定

1. **新增一条签名的 `ConfigRelease` 记录，把现有不可变对象钉在一起。** 字段：
   `tenant`、`release_id`、`version`（两者都按安全名模式）、`agent_ref`
   （`AgentRef`，含 id、version、digest、`artifact_digest`）、
   `model_policy_digest`、`tools`（工具钉列表，见第 2 条）、`policy`
   （`AccessPolicy` 或 `null`）、`policy_digest`、`digest`、`signature`、`key_id`、
   `created_at`、`created_by`。模型策略已经在 manifest 内，`model_policy_digest`
   只是显式冗余，便于展示与比对，不构成第二个权威。
   `digest` 是去掉 `digest`/`signature` 后规范 JSON 的 sha256；`signature` 是
   Ed25519 对 `digest` 的签名，与 compose/工件使用同一套 `--key`/`--key-id` 与
   可信公钥存储（`--artifact-keys`/`ADK_ARTIFACT_KEYS`）。

2. **工具钉是工具集合的快照，不含任何密钥。** 每项：
   `tool_id`、`version`、`risk_level`、`data_classes`、`source`
   （`function`/`openapi`/`mcp`/`connector`）、`config_digest`（连接器工具的
   `ConnectorSpec` 规范哈希；函数工具为 `null`）。最多 200 项，`tool_id` 唯一。
   钉里不得出现 `auth_ref`、URL 凭据、内联密钥或连接器密文。工具钉从发布时的
   工具目录与连接器存储读取，发布后不随目录变化。

3. **策略快照内联在 release 里。** v1 在发布时必须显式给出 `--policy FILE`；快照
   是完整的 `AccessPolicy`，`policy_digest` 是规范 JSON 的 sha256。允许显式
   `--no-policy` 生成 `policy: null` 的 release，但这样的 release 只能在同样没有
   配置策略的消费端加载。策略快照不含密钥；它是治理数据，读取按租户隔离。

4. **Prompt 在 v1 不单独建模。** prompt 是 agent 工件的一部分，release 通过
   `agent_ref.artifact_digest` 固定它；改 prompt 必须产生新的工件与 agent 版本。
   独立 prompt 资源、热编辑和按用户变量留到后续 ADR。compose 的 `instruction`
   已经嵌入 `agent.py`，本条与现有行为一致。因此 release 只接受
   `agent_ref.artifact_digest` 非空的 agent 版本；缺工件的纯元数据记录不能发布
   release。

5. **存储是不可变 release store。** 新增 `ReleaseStore` 端口，文件后端
   `--releases-dir DIR`（布局 `<root>/<tenant>/<release_id>/<version>.json`）与
   Postgres 后端 `--release-db URL`（env `RELEASE_DATABASE_URL`，表
   `adk_releases(tenant, release_id, version, definition jsonb, digest, signature,
   created_at, PRIMARY KEY (tenant, release_id, version))`）。同 id 同 version 同
   digest 幂等返回已有记录；不同 digest 返回 409 `release_conflict`。文件写入使用
   临时文件加原子替换，路径段走 `safe_join`。

6. **发布入口是新命令 `adk-agent releases publish`。**
   `releases publish --tenant T --id ID --version V --agent-ref TENANT/AGENT@VERSION
   --policy FILE [--tool-catalog FILE | --connectors-dir DIR] [--releases-dir DIR |
   --release-db URL] --key FILE --key-id ID [--registry DIR | --registry-url URL]`。
   命令先解析并验签 agent 记录（带工件时要求信任通过），再收集工具钉与策略快照，
   计算 digest，签名后写入。agent 不存在、工件不可信、工具目录不可读、策略非法都
   退出 1，不写任何记录。成功输出 release 的 tenant/id@version 与 digest。
   `releases list/show` 只读；`releases verify --id --version` 重新解析当前 agent、
   策略与工具目录，漂移时退出 1 并列出不匹配项。

7. **按 release 加载。** `console`、`serve`、`serve-many`、`serve-a2a` 接受
   `--release-ref TENANT/ID@VERSION`（`console` 可重复，其余单个）与
   `--releases-dir`/`--release-db`。给了 release ref 时：
   - 取 release 并验证签名，`key_id` 必须在可信公钥存储中，否则拒绝；
   - 用 `agent_ref` 走现有注册表加载与工件信任链（ADR-0044），不另开路径；
   - 策略：消费端配置了 `--policy` 时其规范 digest 必须等于 `policy_digest`；
     release 有策略而消费端没有，或反之，都按不匹配拒绝；
   - 工具：`console` 与 `serve-tool-gateway` 在同时提供工具目录或连接器存储时
     比对工具钉，漂移拒绝；`serve`/`serve-many`/`serve-a2a` 不加载工具，跳过工具
     比对并在启动日志与契约中写明。
   错误码固定：`release_not_found`、`release_invalid`、`release_untrusted`、
   `release_mismatch`（agent/工件）、`release_policy_mismatch`、
   `release_tools_mismatch`、`release_store_unavailable`。启动路径退出 1；控制台
   接口按 `console.md` 映射状态码。失败一律不启动、不提供聊天。

8. **审计与不回显。** 发布写 `release.publish`（`target` 为
   `<tenant>/<id>@<version>`，`args_hash` 覆盖整份记录）；`releases verify` 与按
   release 启动分别写 `release.verify`、`release.load`，状态 `ok`/`error`。审计只
   记 digest、组件计数与结果，不记策略 bindings、工具参数或任何密钥。release 的
   API/CLI 输出只含记录本身与校验结果。

9. **向后兼容与不变式。** 现有 `--agent-ref`、无 release 的启动、既有策略文件与
   工具目录行为不变；没有迁移。release 只增加一个可选的、显式的治理层。release
   不授予新权限，工具调用仍按 manifest 的 `tool_grants` 与网关策略判定。

10. **v1 不做。** 不提供独立 prompt store 或编辑器；不做 release 渠道/灰度/
    canary；不新增 `serve-registry` 的 `/v1/releases` HTTP 接口（多副本用共享
    Postgres）；不做控制台 release 面板（后续切片）；不做发布时自动生成 release；
    不做触发器 release ref；不支持跨租户 release。

## 备选与否决

- **把 release 塞进 `PublishedAgent`**：否决。release 可以在发布后创建，且一份
  release 可能钉同一 agent 版本的不同策略/工具组合；塞进不可变 agent 记录会让
  “同一版本多条 release”无处安放。
- **新建独立 prompt store**：否决 v1。prompt 目前就是代码，独立存储会引入新的
  版本漂移、ACL 与密钥面；先用工件哈希固定，等有非代码 prompt 的真实需求再开 ADR。
- **不签名，只存 digest**：否决。FR-014 明确要求未签名拒绝；digest 只能防意外
  改动，不能防发布者伪造。
- **只做文件 release，不做 Postgres**：否决。多副本控制台与网关需要共享同一份
  release；只做文件会把 FR-014 限制在单机。
- **在每条工具调用时逐次比对工具钉**：否决。每次调用比对目录会把治理快照变成
  热路径依赖；v1 在发布、验证与启动时比对。

## 安全风险（需要用户确认）

- release 的签名密钥与工件发布密钥同级。密钥泄露意味着攻击者可以发布钉住弱策略
  或旧工具版本的 release。缓解与工件签名相同：私钥不入库、可信公钥存储、发布
  写审计、只有管理员能发布。release 本身不扩大工具权限，manifest 仍是执行权威。
- 策略快照包含租户的角色 allow/deny 规则，不含密钥；release store 按租户隔离，
  API/CLI 读接口需要对应租户权限。若部署把 release store 放在共享目录，需按文件
  权限保护。
- 按 release 加载会在策略热替换后失败关闭。这是有意的：运维必须先发布新 release
  再切换。手册需要写明这条操作顺序，避免把“策略更新了但服务起不来”当成故障。
- 工具钉只固定工具标识与治理元数据，不固定连接器的网络地址或凭据值；连接器地址
  变化由连接器自身的审计与健康检查负责。
- Postgres 后端会新增 `adk_releases` 表，只新增、不改也不删既有表。按硬规则，实现
  SLICE-365 真正建表前会单独向你确认迁移语句与回滚方式。

## 后果

- 新增一个 release store、一条 CLI 命令、若干启动参数与契约；agent 版本、工件
  签名与现有加载链不变。
- 管理员多了一步“发布 release”，换取可审计的配置关联与漂移拒绝。
- 策略与工具目录的日常变更需要跟随新的 release；旧 release 仍可读，但加载会
  按设计失败关闭。
- 独立的 prompt 资源与 release UI 留待后续切片；FR-014 的 Go 判定以本 ADR 的
  v1 范围为准。

## 切片

1. SLICE-365：`ConfigRelease` 模型、`ReleaseStore` 文件/Postgres 后端、规范 digest
   与签名辅助、`docs/contracts/release.md` 与 schema。
2. SLICE-366：`releases publish/list/show/verify` CLI、工具钉与策略快照收集、审计、
   冲突与幂等。
3. SLICE-367：`--release-ref` 接入 `console`/`serve`/`serve-many`/`serve-a2a`，
   策略与工具钉校验、固定错误码。
4. SLICE-368：控制台 release 列表/详情/发布接口与面板、authz 矩阵与浏览器冒烟。

本 ADR 需要用户确认后才能进入实现；确认前不新增 release store 或启动参数。
