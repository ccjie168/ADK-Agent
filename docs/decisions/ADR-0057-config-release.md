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
  digest 固定；但 ADR-0040 的全局默认模型是可变的独立 store，agent 未显式声明模型时
  由它决定实际模型，发布记录没有钉住这个选择。
- 工具授权（`manifest.tool_grants`）随 manifest 固定，但工具目录条目只有展示用
  `version`，连接器定义没有版本，也没有把“这次发布用的工具集合”钉住的记录。
- `AccessPolicy` 只有 `version` 字符串，控制台 `PUT /api/policy` 热替换并审计；
  没有不可变历史，也没有把某份策略与某个 agent 版本关联起来的记录。

结果是：一次“发布”无法回答“这个 agent 版本当时配的是哪份策略、哪个默认模型、
哪些工具版本”，也无法在加载时拒绝策略、模型或工具集合已经漂移的环境。

## 决定

1. **新增一条签名的 `ConfigRelease` 记录，把现有不可变对象钉在一起。** 字段：
   `tenant`、`release_id`、`version`（两者都按安全名模式）、`agent_ref`
   （`AgentRef`，且 `artifact_digest` 必填）、`model`（见第 3 条）、
   `model_policy_digest`、`tools`（工具钉，见第 2 条）、`connectors`（连接器钉，
   见第 2 条）、`policy`（`AccessPolicy` 或 `null`）、`policy_digest`、`digest`、
   `signature`、`key_id`、`created_at`、`created_by`。`digest` 与所有子摘要都调用
   同一个 `canonical_digest(payload)`：`json.dumps(payload, sort_keys=True,
   separators=(",", ":"), ensure_ascii=False)` 的 sha256，不做任何默认值剔除。
   `signature` 是 Ed25519 对 `digest` 的签名，复用 compose/工件同一套
   `--key`/`--key-id` 与可信公钥存储（`--artifact-keys`/`ADK_ARTIFACT_KEYS`）。
   单独 release 密钥与轮换路径留到后续 ADR；v1 与工件同钥，风险在安全一节写明。

2. **工具钉只覆盖该 agent 被授予的工具，连接器钉覆盖它们引用的连接器。**
   - 工具钉从 `manifest.tool_grants` 出发，按控制台的解析顺序（静态工具目录优先，
     其次连接器条目）解析；只写被授予的工具，不写整个目录，避免无关工具新增导致
     所有旧 release 漂移。每项：`tool_id`、`version`、`risk_level`、`data_classes`、
     `source`、`entry_digest`（完整 `ToolEntry` 的 `canonical_digest`）、
     `config_digest`（连接器工具的脱敏投影摘要，函数/静态工具为 `null`）。最多 200
     项，`tool_id` 唯一。
   - 连接器钉来自被引用工具所属的连接器：`connector_id`、`transport`
     （`http`/`stdio`/`null`）、`config_digest`。脱敏投影包含
     `connector_id`、`kind`、`mcp_transport`、`mcp_command`、`mcp_args`、`methods`、
     `path_prefixes`、`data_classes`、`risk_level`、`delegation`、`timeout_seconds`、
     `max_response_bytes` 与 `operations` 的治理字段；**排除** `base_url`、
     `auth_ref`、`oauth`（含 `token_url` 与所有 client 引用）。地址迁移或凭据轮换
     不触发工具漂移；命令、操作、风险或分级变化会触发。
   - MCP 工具在网关启动时才 `list_tools`，发布命令不启动子进程。MCP 工具不在工具
     钉里逐项枚举，由连接器钉覆盖；`releases verify` 只比对连接器记录。

3. **模型钉分成“策略”与“实际默认模型”两层。**
   - `model_policy_digest` 是 manifest 内 `model_policy` 的 `canonical_digest`，只作
     展示与审计；manifest digest 与工件签名才是策略权威。
   - `model` 是发布时解析出的实际默认模型：`{"default_model": "<provider/model>",
     "model_config_digest": "<摘要>"}`。发布命令用与控制台相同的
     `effective_default_model` 解析（来源为 `--model-config-dir`/`--model-config-db`
     或环境），记录模型名与该记录的摘要；agent 在代码里显式声明模型时无法从 manifest
     判断，允许 `--no-model-pin` 写 `model: null`，并在 `releases show` 中标明
     “未钉模型”。加载时 `model` 非空就重算并与记录比对，不同即
     `release_model_mismatch`；`model` 为空的 release 不比对模型，由工件负责。

4. **策略快照内联在 release 里，并且可以锁定。** 发布默认必须显式给出
   `--policy FILE` 或 `--no-policy`；前者写完整 `AccessPolicy` 快照与
   `policy_digest`，后者写 `policy: null`/`policy_digest: null`。策略快照不含密钥。
   - `console` 配置 `--release-ref` 时，`PUT /api/policy` 只在**新策略 digest 等于
     所有已钉 release 的 `policy_digest`**（或全部为 null）时允许；否则 409
     `release_policy_locked`。同一控制台的多个 release 必须共享同一
     `policy_digest`（或全部 null），启动时不一致即 `release_policy_conflict`。
   - `PUT /api/policy` 的锁定语义写进 `console.md`，不影响未按 release 启动的部署。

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
   相同幂等返回，不同返回 409 `release_conflict`。Postgres 用 `INSERT ... ON
   CONFLICT DO NOTHING` 后重读比较，语义相同。

7. **发布与校验入口是 `releases` 命令。**
   `adk-agent releases publish --tenant T --id ID --version V
   --agent-ref T/AGENT@VERSION --policy FILE | --no-policy
   [--tool-catalog FILE] [--connectors-dir DIR | --connector-url URL]
   [--model-config-dir DIR | --model-config-db URL] [--no-model-pin]
   [--releases-dir DIR | --release-db URL]
   [--registry DIR | --registry-url URL]
   [--artifact-keys FILE | $ADK_ARTIFACT_KEYS]
   [--builder-keys FILE | $ADK_BUILDER_KEYS]
   --key FILE --key-id ID`。
   - `--agent-ref` 的租户段必须等于 `--tenant`，否则退出 1 `release_invalid`。
   - 必须解析到已发布 agent 记录；带工件时按 ADR-0044 验证工件签名与（`in_process`
     的）构建签名，缺信任键或验证失败都退出 1，不写记录。
   - 至少提供一个工具来源；没有 `--tool-catalog` 且没有连接器存储时，若
     `manifest.tool_grants` 非空退出 1 `release_tools_unavailable`。静态目录与连接器
     存储可以同时给出，解析顺序与 `console.md` 一致。
   - `releases list --tenant T`、`show --tenant T --id ID --version V` 需要 store；
     `verify --tenant T --id ID --version V` 还必须给出与 publish 相同的 agent、
     策略、工具与模型来源，重新计算并逐项列出不匹配，任一不符合退出 1。

8. **按 release 加载，校验矩阵按消费端职责划分。** `--release-ref` 与
   `--agent-ref` 互斥；`console` 与 `serve-many` 可重复，`serve` 与 `serve-a2a`
   单个。`serve-tool-gateway` 也接受 `--release-ref`（单个）与 release store 参数。
   所有按 release 加载的路径都先显式取得 agent 记录，并比较
   `record.digest == agent_ref.digest` 与
   `record.artifact.digest == agent_ref.artifact_digest`；缺失 `release_not_found`，
   不同 `release_mismatch`。不依赖字符串 ref 加载器对 digest 的隐式处理。

   | 消费端 | Agent/工件 | 模型 | 工具/连接器 | 策略 |
   | --- | --- | --- | --- | --- |
   | `console` | 验签并比对 digest | 比对 `model` | 有钉就必须给出来源并比对，缺失 `release_tools_unavailable` | 必须比对并由 `PUT /api/policy` 锁定 |
   | `serve` / `serve-many` / `serve-a2a` | 验签并比对 digest | 比对 `model` | 不加载工具，跳过（契约写明） | 需要 `--policy`；release 有策略而消费端没有、或反之，`release_policy_mismatch` |
   | `serve-tool-gateway` | 不适用 | 不适用 | 比对 `connectors` 钉与已加载连接器；静态工具钉不比对 | 不适用 |
   | `releases verify` | 验签并比对 digest | 比对 `model` | 比对全部工具钉与连接器钉 | 比对 digest |

   `serve`/`serve-many`/`serve-a2a` 新增 `--policy FILE`，只用于 release 校验，不改变
   运行时的授权来源；未按 release 启动时该参数不生效。控制台多个 release 的策略共享
   规则见第 4 条；工具钉按并集比对，缺任一项即 `release_tools_mismatch`。

9. **固定错误码。** `release_not_found`、`release_invalid`、
   `release_untrusted`、`release_mismatch`（agent/工件）、`release_model_mismatch`、
   `release_policy_mismatch`、`release_policy_conflict`、
   `release_policy_locked`、`release_tools_mismatch`、
   `release_tools_unavailable`、`release_conflict`、`release_store_unavailable`。
   启动路径退出 1；控制台接口按 `console.md` 映射状态码；`PUT /api/policy` 的锁定
   返回 409。失败一律不启动、不提供聊天。

10. **审计与不回显。** 发布写 `release.publish`（`target` 为
    `<tenant>/<id>@<version>`，`args_hash` 覆盖整份记录）；`releases verify` 与按
    release 启动分别写 `release.verify`、`release.load`，状态 `ok`/`error`。审计只
    记 digest、组件计数与结果，不记策略 bindings、工具参数或任何密钥。release 的
    CLI 输出只含记录本身与校验结果。

11. **向后兼容与 v1 范围缩减。** 现有 `--agent-ref`、无 release 的启动、既有策略
    文件与工具目录行为不变；没有既有数据迁移或回填。release 只增加一个可选的、显式
    的治理层，release 不授予新权限。**这意味着未使用 `--release-ref` 的部署仍不会
    被 FR-014 的“未签名或发布不匹配拒绝”覆盖。** 这是 v1 的明确范围缩减，需要用户
    在确认本 ADR 时一并接受；后续切片提供 `--require-release` 或按部署开关的强制
    模式与迁移手册，最终再讨论默认打开。

12. **v1 不做。** 不提供独立 prompt store 或编辑器；不做 release 渠道/灰度/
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
- **把模型排除在 v1**：否决。ADR-0040 的全局默认模型可变，不钉就会在加载时静默
  换模型，正是 FR-014 要拒绝的漂移。

## 安全风险（需要用户确认）

- release 的签名密钥与工件发布密钥同级。密钥泄露意味着攻击者可以发布钉住弱策略
  或旧工具版本的 release。v1 复用现有可信公钥存储与发布审计；独立 release 密钥与
  轮换留给后续 ADR。这是本 ADR 接受的新风险面。
- 策略快照包含租户的角色 allow/deny 规则，不含密钥；release store 按租户隔离，
  CLI 读接口需要对应租户权限。若部署把 release store 放在共享目录，需按文件权限
  保护。
- 按 release 加载会在策略热替换后拒绝启动，并锁住 `PUT /api/policy`。这是有意的：
  运维必须先发布新 release 再切换。手册需要写明这条操作顺序，避免把“策略更新了但
  服务起不来”当成故障。
- 工具钉固定工具的治理元数据与连接器命令/操作形状，但不固定连接器地址或凭据值；
  地址迁移与凭据轮换不触发漂移，由连接器自身的审计与健康检查负责。
- Postgres 后端会新增 `adk_releases` 表，只新增、不改也不删既有表。按硬规则，实现
  SLICE-365 真正建表前会单独向你确认迁移语句与回滚方式。

## 后果

- 新增一个 release store、一条 CLI 命令、若干启动参数与契约；agent 版本、工件
  签名与现有加载链不变。
- 管理员多了一步“发布 release”，换取可审计的配置关联与漂移拒绝。
- 策略、默认模型与工具目录的日常变更需要跟随新的 release；旧 release 仍可读，但
  加载会按设计失败关闭。
- 未使用 release 的部署不受影响，但也不受 FR-014 保护；强制模式是后续切片。
- 独立的 prompt 资源与 release UI 留待后续切片；FR-014 的 Go 判定以本 ADR 的
  v1 范围为准。

## 切片

1. SLICE-365：`ConfigRelease` 模型、`canonical_digest`、`ReleaseStore` 文件/Postgres
   后端（create-if-absent）、`docs/contracts/release.md` 与 schema。
2. SLICE-366：`releases publish/list/show/verify` CLI、工具/连接器/策略/模型快照
   收集、签名、审计、冲突与幂等。
3. SLICE-367：`--release-ref` 接入 `console`/`serve`/`serve-many`/`serve-a2a`/
   `serve-tool-gateway`，校验矩阵、`PUT /api/policy` 锁定与固定错误码。
4. SLICE-368：控制台 release 列表/详情/发布接口与面板、authz 矩阵与浏览器冒烟。
5. SLICE-369：`--require-release` 强制模式、迁移手册与默认打开的评估。

本 ADR 需要用户确认后才能进入实现；确认前不新增 release store 或启动参数。
