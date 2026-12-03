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
  digest 固定；但 ADR-0040 的全局默认模型是一个独立配置，agent 未显式声明模型时由
  它决定实际模型，发布记录没有钉住这个选择。
- 工具授权（`manifest.tool_grants`）随 manifest 固定，但工具目录条目只有展示用
  `version`，连接器定义没有版本，也没有把“这次发布用的工具集合”钉住的记录。
- `AccessPolicy` 只有 `version` 字符串，控制台 `PUT /api/policy` 热替换并审计；
  没有不可变历史，也没有把某份策略与某个 agent 版本关联起来的记录。

结果是：一次“发布”无法回答“这个 agent 版本当时配的是哪个默认模型、哪份策略、
哪些工具版本”，也无法在加载时拒绝这些配置已经漂移的环境。

## 决定

1. **新增一条签名的 `ConfigRelease` 记录。** 字段：`tenant`、`release_id`、
   `version`（安全名模式）、`agent_ref`（`AgentRef`，`artifact_digest` 必填）、
   `model`（见第 3 条）、`model_policy_digest`（只作展示）、`tools`（工具钉）、
   `connectors`（连接器钉）、`policy`（`AccessPolicy` 或 `null`）、`policy_digest`、
   `digest`、`signature`、`key_id`、`created_at`、`created_by`。
   `digest` 与所有子摘要调用同一个 `canonical_digest(payload)`：规范 JSON
   （`sort_keys=True`、`separators=(",", ":")`、`ensure_ascii=False`）的 sha256，
   **返回裸小写十六进制**（不带 `sha256:` 前缀），与 `manifest_digest` 一致；需要
   前缀的字段由写入方显式加。不做任何默认值剔除。`signature` 是 Ed25519 对
   `digest` 的签名，复用 compose/工件的 `--key`/`--key-id` 与可信公钥存储
   （`--artifact-keys`/`ADK_ARTIFACT_KEYS`）。独立 release 密钥与轮换留给后续 ADR。

2. **工具钉只覆盖该 agent 被授予的工具，连接器钉覆盖这些工具引用的连接器。**
   - 分辨率顺序与 `console.md` 一致：静态工具目录精确匹配优先，其次 HTTP/OpenAPI
     连接器条目。仍未命中且 `tool_id` 含 `.` 时，取第一个 `.` 之前的部分作为连接器
     id，若该连接器存在且 `kind="mcp"`，按 MCP 工具处理。**任何一条
     `manifest.tool_grants` 无法解析，发布退出 1 `release_tools_unavailable`**，
     不允许跳过。
   - 工具钉字段：`tool_id`、`version`、`risk_level`、`data_classes`、`source`、
     `entry_digest`、`config_digest`。静态/函数工具的 `entry_digest` 是完整
     `ToolEntry` 的 `canonical_digest`，`config_digest` 为 `null`；连接器与 MCP
     工具的 `config_digest` 是脱敏连接器投影的摘要，`entry_digest` 为 `null`
     （连接器条目的 `description` 含地址，不能进摘要）。最多 200 项，`tool_id` 唯一。
   - 连接器钉字段：`connector_id`、`transport`、`config_digest`。脱敏投影包含
     `connector_id`、`kind`、`mcp_transport`、`mcp_command`、`mcp_args`、`methods`、
     `path_prefixes`、`data_classes`、`risk_level`、`delegation`、`timeout_seconds`、
     `max_response_bytes` 与 `operations` 的治理字段；**排除** `base_url`、
     `auth_ref`、`oauth`（含 `token_url` 与所有 client 引用）。地址迁移或凭据轮换
     不触发工具漂移；命令、操作、风险或分级变化会触发。
   - MCP 工具在网关启动时才 `list_tools`，发布命令不启动子进程；MCP 工具钉只记录
     被授予的 `tool_id` 与连接器钉，不枚举服务器工具。
   - **v1 限制：函数/静态工具的实现代码字节不在钉里。** `ToolEntry` 只有元数据，
     函数实现来自网关的 `--tools` 文件；改实现而不改目录元数据不会被 release 检测。
     这是明确的 v1 范围限制，代码级工具工件摘要留到后续 ADR。

3. **模型钉记录实际默认模型，并在运行 agent 的路径上生效与比对。**
   - `model` 形如 `{"default_model": "<provider>:<name>"}` 或 `null`。发布命令在
     给了 `--model-config-dir`/`--model-config-db` 时读取该 store，否则用
     `effective_default_model()`（环境或内置默认）；记录解析出的模型名。agent 在代码
     里显式声明模型时无法从 manifest 判断，允许 `--no-model-pin` 写 `null`，并在
     `releases show` 标注“未钉模型”。
   - `serve`/`serve-many`/`serve-a2a` 新增 `--model-config-dir`/`--model-config-db`；
     给了就读取 store 并调用 `set_default_model(stored)`，使运行时实际使用该默认
     模型；没给就用 `effective_default_model()`。加载时比较
     `effective_default_model()` 与钉，不同即 `release_model_mismatch`。
   - 控制台配置了 model config store 时，**启动时也必须读取并调用
     `set_default_model(stored)`**，不能只在 `GET /api/model-config` 里显示 store
     值而让运行时继续用环境默认；`PUT /api/model-config` 仍写 store 并更新
     override。这样发布、控制台与 `serve*` 的模型比对都落在同一个运行时值上。
   - `model_policy_digest` 是 manifest 内 `model_policy` 的摘要，只作展示与审计；
     manifest digest 与工件签名才是策略权威。

4. **策略快照内联，缺失或不一致都拒绝。**
   - 发布默认必须显式给出 `--policy FILE` 或 `--no-policy`；前者写完整
     `AccessPolicy` 快照与 `policy_digest`，后者写 `policy: null`/
     `policy_digest: null`。策略快照不含密钥。
   - 加载时：release 的策略非空，消费端必须配置 `--policy` 且 digest 相等，否则
     `release_policy_mismatch`；release 的策略为空，消费端不得配置 `--policy`，
     否则同样 `release_policy_mismatch`。控制台也不例外：没有 `--policy` 时
     RBAC 与 `PUT /api/policy` 都不存在，不能加载带策略的 release。
   - `console` 按 release 启动时，`PUT /api/policy` 只在新策略 digest 等于**所有**
     已钉 release 的 `policy_digest`（或全部为 null）时允许，否则 409
     `release_policy_locked`。锁定语义写进 `console.md`。
   - 同一进程加载多个 release 时，它们的 `policy_digest` 必须相同（或全部 null），
     否则启动失败 `release_policy_conflict`；`model.default_model` 也必须相同
     （或全部 null），否则 `release_model_conflict`。

5. **Prompt 在 v1 不单独建模。** prompt 是 agent 工件的一部分，release 通过
   `agent_ref.artifact_digest` 固定它；改 prompt 必须产生新的工件与 agent 版本。
   因此 release 只接受 `artifact_digest` 非空的 agent 版本；缺工件的纯元数据记录
   不能发布 release。独立 prompt 资源、热编辑和按用户变量留到后续 ADR。

6. **存储是不可变 release store，写入用 create-if-absent。** 新增 `ReleaseStore`
   端口，文件后端 `--releases-dir DIR`（布局
   `<root>/<tenant>/<release_id>/<version>.json`，路径段走 `safe_join`）与 Postgres
   后端 `--release-db URL`（env `RELEASE_DATABASE_URL`，表
   `adk_releases(tenant, release_id, version, definition jsonb, digest, signature,
   created_at, PRIMARY KEY (tenant, release_id, version))`）。文件写作用
   `os.link`/`O_EXCL` 的 create-if-absent，不覆盖已有文件；已存在时读取并比较 digest，
   相同幂等返回，不同以退出码 1 和 `release_conflict` 失败（CLI 不返回 HTTP 状态码）。
   Postgres 用 `INSERT ... ON CONFLICT DO NOTHING` 后重读比较，语义相同。

7. **发布与校验入口是 `releases` 命令。**
   `adk-agent releases publish --tenant T --id ID --version V
   --agent-ref T/AGENT@VERSION --policy FILE | --no-policy
   [--tool-catalog FILE] [--connectors-dir DIR | --connector-url URL]
   [--model-config-dir DIR | --model-config-db URL] [--no-model-pin]
   [--releases-dir DIR | --release-db URL]
   [--registry DIR | --registry-url URL]
   [--artifact-keys FILE | $ADK_ARTIFACT_KEYS]
   [--builder-keys FILE | $ADK_BUILDER_KEYS]
   [--created-by NAME] --key FILE --key-id ID`。
   - `--agent-ref` 的租户段必须等于 `--tenant`，否则退出 1 `release_invalid`。
   - 必须解析到已发布 agent 记录；带工件时按 ADR-0044 验证工件签名与（`in_process`
     的）构建签名，缺信任键或验证失败都退出 1，不写记录。
   - 至少提供一个工具来源；任何一条授予工具无法解析退出 1
     `release_tools_unavailable`。静态目录与连接器存储可以同时给出。
   - `--created-by` 缺省取 `$ADK_CREATED_BY`，再缺省为 `cli`。
   - `releases list --tenant T`、`show --tenant T --id ID --version V` 需要 store；
     `verify --tenant T --id ID --version V` 还必须给出与 publish 相同的 agent、
     策略、工具与模型来源，重新计算并逐项列出不匹配，任一不符合退出 1。

8. **按 release 加载。** `--release-ref TENANT/RELEASE_ID@VERSION`（与 agent ref 同形，
   租户在 ref 里），与 `--agents`/`--agent-ref` 以及命令既有的 agent 来源参数互斥；
   `console` 与 `serve-many` 可重复，`serve` 与 `serve-a2a` 单个。所有按 release
   加载的路径都先显式取得 agent 记录，并比较 `record.digest == agent_ref.digest` 与
   `record.artifact.digest == agent_ref.artifact_digest`；缺失 `release_not_found`，
   不同 `release_mismatch`。不依赖字符串 ref 加载器对 digest 的隐式处理。

   | 消费端 | Agent/工件 | 模型 | 工具/连接器 | 策略 |
   | --- | --- | --- | --- | --- |
   | `console` | 验签并比对 digest | 比对 `model` | 有钉就必须给出来源并比对，缺失 `release_tools_unavailable` | 非空即必须 `--policy` 且 digest 相等，否则 `release_policy_mismatch` |
   | `serve` / `serve-many` / `serve-a2a` | 验签并比对 digest | 比对 `model` | 不加载工具，跳过（契约写明） | 非空即必须 `--policy`；为空则不得给 `--policy` |
   | `releases verify` | 验签并比对 digest | 比对 `model` | 比对全部工具钉与连接器钉 | 比对 digest |

   **`serve-tool-gateway` 在 v1 不加载 release。** 网关按每次请求的
   `invocation.agent_ref` 解析 manifest 授权，并加载全局加租户的全部连接器，单条
   release ref 无法约束实际服务的 agent；把 release 钉在网关上会造成“钉的是 A、
   服务的是 B”的假安全。工具执行仍按 manifest 的 `tool_grants` 与网关策略判定；
   工具钉漂移由控制台与 `releases verify` 拒绝。若以后要让网关按 release 过滤
   连接器，需要单独 ADR。

   `serve`/`serve-many`/`serve-a2a` 新增 `--policy FILE` 与模型配置参数；前者只用于
   release 校验，不新增运行时授权来源（这些命令本来没有 RBAC）；后者按第 3 条生效。

9. **固定错误码。** `release_not_found`、`release_invalid`、
   `release_untrusted`、`release_mismatch`（agent/工件）、`release_model_mismatch`、
   `release_model_conflict`、`release_policy_mismatch`、
   `release_policy_conflict`、`release_policy_locked`、
   `release_tools_mismatch`、`release_tools_unavailable`、
   `release_conflict`、`release_store_unavailable`。启动路径退出 1；控制台接口按
   `console.md` 映射状态码；`PUT /api/policy` 的锁定返回 409。失败一律不启动、
   不提供聊天。

10. **审计与不回显。** 发布写 `release.publish`（`target` 为
    `<tenant>/<release_id>@<version>`，`args_hash` 覆盖整份记录）；`releases verify`
    与按 release 启动分别写 `release.verify`、`release.load`，状态 `ok`/`error`。
    审计只记 digest、组件计数与结果，不记策略 bindings、工具参数或任何密钥。
    release 的 CLI 输出只含记录本身与校验结果。

11. **向后兼容与 v1 范围缩减。** 现有 `--agent-ref`、无 release 的启动、既有策略
    文件与工具目录行为不变；没有既有数据迁移或回填。release 只增加一个可选的、
    显式的治理层，不授予新权限。**未使用 `--release-ref` 的部署仍不会被 FR-014 的
    “未签名或发布不匹配拒绝”覆盖。** 这是 v1 的明确范围缩减，需要用户在确认本 ADR
    时一并接受；后续切片提供 `--require-release` 或按部署开关的强制模式与迁移手册，
    最终再讨论默认打开。

12. **v1 不做。** 不提供独立 prompt store 或编辑器；不做 release 渠道/灰度/
    canary；不新增 `serve-registry` 的 `/v1/releases` HTTP 接口（多副本用共享
    Postgres）；不做控制台 release 面板；不做发布时自动生成 release；不做触发器
    release ref；不支持跨租户 release；不把 release 钉到 `serve-tool-gateway`。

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
- **把模型排除在 v1**：否决。ADR-0040 的全局默认模型可变，不钉就会在加载时静默
  换模型，正是 FR-014 要拒绝的漂移。
- **把 release 钉到工具网关**：否决 v1。网关按请求的 agent_ref 解析授权、加载全部
  连接器，单条 release 无法约束实际服务的 agent；假安全比不钉更糟。

## 安全风险（需要用户确认）

- release 的签名密钥与工件发布密钥同级。密钥泄露意味着攻击者可以发布钉住弱策略
  或旧工具版本的 release。v1 复用现有可信公钥存储与发布审计；独立 release 密钥与
  轮换留给后续 ADR。这是本 ADR 接受的新风险面。
- 策略快照包含租户的角色 allow/deny 规则，不含密钥；release store 按租户隔离，
  CLI 读接口需要对应租户权限。若部署把 release store 放在共享目录，需按文件权限
  保护。
- 按 release 加载会在策略热替换后拒绝启动，并锁住 `PUT /api/policy`。这是有意的：
  运维必须先发布新 release 再切换。手册需要写明这条操作顺序。
- 工具钉固定工具的治理元数据与连接器命令/操作形状，但不固定连接器地址或凭据值，
  也不固定函数工具的实现代码；这三项由连接器审计、网关部署与后续工具工件摘要负责。
- Postgres 后端会新增 `adk_releases` 表，只新增、不改也不删既有表。按硬规则，实现
  SLICE-365 真正建表前会单独向你确认迁移语句与回滚方式。

## 后果

- 新增一个 release store、一条 CLI 命令、若干启动参数与契约；agent 版本、工件
  签名与现有加载链不变。
- 控制台与 `serve*` 启动时会用 model config store 的值设置运行时默认模型；此前
  控制台只有 `PUT /api/model-config` 之后才生效，重启会回到环境默认。这是模型钉
  能真正生效所必需的行为修正。
- 管理员多了一步“发布 release”，换取可审计的配置关联与漂移拒绝。
- 策略、默认模型与工具目录的日常变更需要跟随新的 release；旧 release 仍可读，但
  加载会按设计失败关闭。
- 未使用 release 的部署不受影响，但也不受 FR-014 保护；强制模式是后续切片。
- 函数工具实现代码与工具网关的执行面不在 v1 钉内，这是明确的已知边界。

## 切片

1. SLICE-365：`ConfigRelease` 模型、`canonical_digest`、`ReleaseStore` 文件/Postgres
   后端（create-if-absent）、`docs/contracts/release.md` 与 schema。
2. SLICE-366：`releases publish/list/show/verify` CLI、工具/连接器/策略/模型快照
   收集、签名、审计、冲突与幂等。
3. SLICE-367：`--release-ref` 接入 `console`/`serve`/`serve-many`/`serve-a2a`，
   `serve*` 的模型配置与 `--policy` 接线、控制台策略锁、校验矩阵与固定错误码。
4. SLICE-368：`--require-release` 强制模式、迁移手册与默认打开的评估。
5. 后续（不在本 ADR 的 v1 交付）：控制台 release 列表/详情/发布面板，需单独确认。

本 ADR 需要用户确认后才能进入实现；确认前不新增 release store 或启动参数。
