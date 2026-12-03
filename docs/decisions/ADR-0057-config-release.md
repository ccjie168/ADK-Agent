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
   - `digest` = `canonical_digest(payload)`，其中 `payload` 是记录去掉
     `digest`、`signature`、`created_at`、`created_by` 后的字段。`canonical_digest`
     是规范 JSON（`sort_keys=True`、`separators=(",", ":")`、`ensure_ascii=False`）
     的 sha256，**返回裸小写十六进制**（不带 `sha256:` 前缀），与 `manifest_digest`
     一致。`created_at`/`created_by` 是可变的审计元数据，不参与内容摘要，因此同内容
     重发保持幂等。
   - `signature` 是 Ed25519 对**裸十六进制 `digest` 字符串**的签名，复用
     `registry/signing.py` 的 `sign_digest`/`verify_digest` 与 compose/工件的
     `--key`/`--key-id`、可信公钥存储（`--artifact-keys`/`ADK_ARTIFACT_KEYS`）。
     `key_id` 随记录存储。
   - **任何按 release 加载或校验的路径，第一步都是重算内容摘要再验证签名**：
     1) 用记录当前字段重算 `canonical_digest(payload)`，必须等于 `record.digest`；
     2) 用可信公钥验证 `signature` 对 `record.digest` 的签名。
     重算不等、缺 `signature`/`key_id`、`key_id` 不在可信存储或 `verify_digest`
     失败，一律 `release_untrusted`，不得继续比对或加载。只校验签名而不重算摘要会
     让“改内容、保留旧 digest/签名”的记录通过，必须两步都做。独立 release 密钥与
     轮换留给后续 ADR。

2. **工具钉只覆盖该 agent 被授予的工具，按 `ToolEntry.source` 分类。**
   - 分辨率顺序：静态工具目录精确匹配优先，其次连接器。静态目录命中后仍按条目的
     `source` 分类，而不是按来源目录。连接器查找只看
     `store.list(release_tenant)`（全局 + 该租户），不跨租户；先精确匹配
     `tool_id == connector_id`（无 operations 的普通连接器工具），再找**最长**的
     `connector_id + "."` 前缀（连接器 id 允许点，MCP 工具名为
     `<connector_id>.<tool>`）。只接受 `enabled=True` 的连接器；命中的连接器按
     `kind` 决定 source（`mcp` 或 `connector`/`openapi`）。**任何一条
     `manifest.tool_grants` 无法解析，发布退出 1 `release_tools_unavailable`**，
     不跳过。
   - 分类与摘要：
     - `source="function"`：`entry_digest` 是完整 `ToolEntry` 的 `canonical_digest`，
       `config_digest` 为 `null`。
     - `source in {"openapi","connector","mcp"}`：必须解析到对应连接器，写
       `config_digest`（脱敏连接器投影摘要），`entry_digest` 为 `null`。静态目录里的
       `source="openapi"` 条目同样需要连接器来源；只有目录、没有连接器存储时，这类
       授予工具按 `release_tools_unavailable` 失败。连接器条目的 `description` 含
       `base_url`，因此不能进 `entry_digest`。
   - MCP 工具钉的字段：`source="mcp"`、`version="1"`、`risk_level`/`data_classes`
     取连接器声明（`risk_level` 用生效值，未声明时按 L2）、`entry_digest=null`、
     `config_digest` 取连接器投影。MCP 服务器工具不逐个枚举（发布不启动子进程），
     连接器钉覆盖其配置。
   - 连接器钉：`connector_id`、`transport`、`config_digest`。脱敏投影包含
     `connector_id`、`kind`、`enabled`、`mcp_transport`、`mcp_command`、`mcp_args`、
     `methods`、`path_prefixes`、`data_classes`、`risk_level`、`delegation`、
     `timeout_seconds`、`max_response_bytes`，以及每个 operation 的 `tool_id`、
     `path`、`method`、`risk_level`、`data_classes`、`write`；**排除** `base_url`、
     `auth_ref`、`oauth`（含 `token_url` 与所有 client 引用）。地址迁移
     或凭据轮换不触发工具漂移；启用/停用、命令、操作、风险或分级变化会触发。发布时
     只解析启用连接器，停用连接器按未解析处理。
   - 子摘要统一调用第 1 条的 `canonical_digest`，输入固定为：
     `entry_digest = canonical_digest(tool_entry.model_dump(mode="json"))`；
     `config_digest = canonical_digest(projection_dict)`（只含上面列出的投影字段）；
     `model_policy_digest = canonical_digest(manifest.model_policy.model_dump(mode="json"))`；
     `policy_digest = canonical_digest(policy.model_dump(mode="json"))`。
     发布与校验使用同一份函数，不各自序列化。
   - **v1 限制：函数/静态工具的实现代码字节不在钉里。** `ToolEntry` 只有元数据，
     函数实现来自网关的 `--tools` 文件；改实现而不改目录元数据不会被 release 检测。
     这是明确的 v1 范围限制，代码级工具工件摘要留到后续 ADR。

3. **模型钉记录实际默认模型，并在工件加载之前生效。**
   - `model` 形如 `{"default_model": "<provider>:<name>"}` 或 `null`。发布时如果给了
     `--model-config-dir`/`--model-config-db`，读取 store，对值执行
     `set_default_model(stored)` 后记录 `effective_default_model()`（因此裸 LiteLLM
     id 会被规范成 `litellm:<id>`）；没给 store 就记录
     `effective_default_model()`。agent 在代码里显式声明模型时允许
     `--no-model-pin` 写 `null`，并在 `releases show` 标注“未钉模型”。
   - **顺序不变式：必须在任何 agent 工件导入、`--agents` 文件加载、
     `_install_agent_sandbox`/沙箱后端构建或 `run_console` 调用之前完成 store 读取与
     `set_default_model`。** 发布的
     `build_model()` 在工件导入/沙箱构建时执行，之后再设置 override 不会改变已经
     构造的模型对象。`console` 与 `serve`/`serve-many`/`serve-a2a` 在 `cli.main()`
     里把模型配置的读取与 override 提前到 agent 来源解析之前；控制台不再只在
     `GET /api/model-config` 显示 store 值。
   - `serve*` 新增 `--model-config-dir`/`--model-config-db`；控制台已有同名参数。
     加载时比较 `effective_default_model()` 与钉，不同即 `release_model_mismatch`。
   - `console` 按 release 启动时，`PUT /api/model-config` 只接受等于所有已钉
     `model.default_model` 的值（全部 release 都未钉模型时允许任意合法值），否则
     409 `release_model_locked`。锁定只覆盖控制台 API，不防绕过 API 直接写 store；
     多副本必须使用相同的 release 与模型配置，写进手册。
   - `model_policy_digest` 是 manifest 内 `model_policy` 的摘要，只作展示与审计；
     manifest digest 与工件签名才是策略权威。

4. **策略快照内联，缺失或不一致都拒绝。**
   - 发布默认必须显式给出 `--policy FILE` 或 `--no-policy`；前者写完整
     `AccessPolicy` 快照与 `policy_digest`，后者写 `policy: null`/
     `policy_digest: null`。策略快照不含密钥。
   - 加载时：release 的策略非空，消费端必须配置 `--policy` 且 digest 相等，否则
     `release_policy_mismatch`；release 的策略为空，消费端不得配置 `--policy`，
     否则同样 `release_policy_mismatch`。控制台没有 `--policy` 时 RBAC 与
     `PUT /api/policy` 都不存在，不能加载带策略的 release。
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
   created_at, PRIMARY KEY (tenant, release_id, version))`，其中 `definition` 存整份
   记录（含 `key_id`/`created_by`/`created_at`），其余列只作查询与幂等辅助。文件写作用
   `os.link`/`O_EXCL` 的 create-if-absent，不覆盖已有文件；已存在时读取并比较
   **内容 `digest`**，相同幂等返回已有记录（保留第一次的 `created_at`），不同以退出
   码 1 和 `release_conflict` 失败（CLI 不返回 HTTP 状态码）。Postgres 用
   `INSERT ... ON CONFLICT DO NOTHING` 后重读比较，语义相同。

7. **发布与校验入口是 `releases` 命令。**
   `adk-agent releases publish --tenant T --id ID --version V
   --agent-ref T/AGENT@VERSION --policy FILE | --no-policy
   [--tool-catalog FILE] [--connectors-dir DIR]
   [--model-config-dir DIR | --model-config-db URL] [--no-model-pin]
   [--releases-dir DIR | --release-db URL]
   [--registry DIR | --registry-url URL]
   [--artifact-keys FILE | $ADK_ARTIFACT_KEYS]
   [--builder-keys FILE | $ADK_BUILDER_KEYS]
   [--created-by NAME] --key FILE --key-id ID`。
   - `--agent-ref` 的租户段必须等于 `--tenant`，否则退出 1 `release_invalid`。
   - 必须解析到已发布 agent 记录；release 只接受带工件的版本，因此发布时总是按
     ADR-0044 验证工件签名与（`in_process` 的）构建签名，缺信任键或验证失败都退出 1，
     不写记录。
   - 连接器来源与 `console` 相同：`--connectors-dir` 或 `--registry-url`
     （HTTP 连接器控制面）；两者都没有时视为没有连接器来源，不读 `CONNECTOR_URL`。
   - `manifest.tool_grants` 非空时至少提供一个工具来源；为空时可以都不给。任何一条
     授予工具无法解析退出 1 `release_tools_unavailable`。静态目录与连接器来源可以
     同时给出。
   - `--created-by` 缺省取 `$ADK_CREATED_BY`，再缺省为 `cli`。
   - `releases list --tenant T`、`show --tenant T --id ID --version V` 需要 store；
     `verify --tenant T --id ID --version V` 还必须给出与 publish 相同的
     `--registry`/`--registry-url`、`--artifact-keys`/`--builder-keys`、策略、
     工具与模型来源，重新计算并逐项列出不匹配，任一不符合退出 1。

8. **按 release 加载，先验签再比对。** `--release-ref
   TENANT/RELEASE_ID@VERSION`（与 agent ref 同形，租户在 ref 里），与 `--agents`/
   `--agent-ref` 以及命令既有的 agent 来源参数互斥，冲突时退出 1 `release_invalid`；
   `console` 与 `serve-many` 可重复，`serve` 与 `serve-a2a` 单个。所有按 release
   加载的命令也接受 `--releases-dir DIR | --release-db URL`（env
   `RELEASE_DATABASE_URL`），二选一，语义与 publish 相同。校验顺序固定：

   1. 从 store 取 release；读取失败 `release_store_unavailable`，缺失
      `release_not_found`。
   2. 用当前字段重算 `canonical_digest(payload)` 并要求等于 `record.digest`，再验证
      `signature`；任一失败 `release_untrusted`。
   3. 取 agent 记录并按 ADR-0044 验证工件信任；比较
      `record.digest == agent_ref.digest` 与
      `record.artifact.digest == agent_ref.artifact_digest`。缺失
      `release_not_found`，不同 `release_mismatch`。
   4. 按第 3 条比对模型；不同 `release_model_mismatch`。
   5. 按第 4 条比对策略；不同 `release_policy_mismatch`。
   6. 在适用表面上比对工具/连接器钉；不同 `release_tools_mismatch`，来源缺失
      `release_tools_unavailable`。
   7. 全部通过后才启动。

   | 消费端 | Release 签名 | Agent/工件 | 模型 | 工具/连接器 | 策略 |
   | --- | --- | --- | --- | --- | --- |
   | `console` | 必须 | 验签并比对 digest | 比对 `model` | 有钉就必须给出来源并比对，来源缺失 `release_tools_unavailable`，不同 `release_tools_mismatch` | 非空即必须 `--policy` 且 digest 相等；为空则不得给 `--policy`；否则 `release_policy_mismatch` |
   | `serve` / `serve-many` / `serve-a2a` | 必须 | 验签并比对 digest | 比对 `model` | 不加载工具，跳过（见下） | 非空即必须 `--policy`；为空则不得给 `--policy` |
   | `releases verify` | 必须 | 验签并比对 digest | 比对 `model` | 比对全部工具钉与连接器钉，不同 `release_tools_mismatch`，缺来源 `release_tools_unavailable` | 比对 digest |

   **`serve*` 不校验工具钉，是 v1 的已知边界。** 这些命令不加载工具目录/连接器
   存储，单独部署 `serve*` 时工具漂移只能靠 `releases verify` 或控制台发现；控制台
   与 `releases verify` 会拒绝漂移。**`serve-tool-gateway` 在 v1 不加载 release**：
   网关按请求的 `invocation.agent_ref` 解析 manifest 授权并加载全局加租户的全部
   连接器，单条 release ref 无法约束实际服务的 agent，假安全比不钉更糟。工具执行仍
   按 manifest 的 `tool_grants` 与网关策略判定。

   `serve`/`serve-many`/`serve-a2a` 新增 `--policy FILE` 与模型配置参数；前者只用于
   release 校验，不新增运行时授权来源（这些命令本来没有 RBAC）。

9. **固定错误码。** `release_not_found`、`release_invalid`、
   `release_untrusted`、`release_mismatch`（agent/工件）、`release_model_mismatch`、
   `release_model_conflict`、`release_model_locked`、`release_policy_mismatch`、
   `release_policy_conflict`、`release_policy_locked`、
   `release_tools_mismatch`、`release_tools_unavailable`、
   `release_conflict`、`release_store_unavailable`。启动路径退出 1；控制台接口按
   `console.md` 映射状态码；`PUT /api/policy` 与 `PUT /api/model-config` 的锁定
   返回 409。失败一律不启动、不提供聊天。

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
    release ref；不支持跨租户 release；不把 release 钉到 `serve-tool-gateway`；
    不钉函数工具实现代码。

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
- **给 `serve*` 也加载工具目录**：否决 v1。这些命令本来不拥有工具目录，为了比对
  而引入第二份工具来源会把部署复杂度转移到运行时；工具钉由控制台与
  `releases verify` 负责。

## 安全风险（需要用户确认）

- release 的签名密钥与工件发布密钥同级。密钥泄露意味着攻击者可以发布钉住弱策略
  或旧工具版本的 release。v1 复用现有可信公钥存储与发布审计；独立 release 密钥与
  轮换留给后续 ADR。这是本 ADR 接受的新风险面。
- 策略快照包含租户的角色 allow/deny 规则，不含密钥；release store 按租户隔离，
  CLI 读接口需要对应租户权限。若部署把 release store 放在共享目录，需按文件权限
  保护。
- 按 release 加载会在策略或模型配置漂移后拒绝启动，并锁住 `PUT /api/policy` 与
  `PUT /api/model-config`。这是有意的：运维必须先发布新 release 再切换。锁定只覆盖
  控制台 API，不防直接写 store；多副本控制台必须使用相同的 release 与配置，手册需要
  写明。
- 工具钉固定工具的治理元数据与连接器命令/操作形状，但不固定连接器地址或凭据值，
  也不固定函数工具的实现代码；这些由连接器审计、网关部署与后续工具工件摘要负责。
- `serve*` 不校验工具钉，工具网关也不加载 release；只部署这两类服务时，工具漂移
  不会被它们拒绝，必须依赖 `releases verify` 或控制台。这是 v1 的明确边界，需要
  在运维手册与确认本 ADR 时接受。
- Postgres 后端会新增 `adk_releases` 表，只新增、不改也不删既有表。按硬规则，实现
  SLICE-365 真正建表前会单独向你确认迁移语句与回滚方式。

## 后果

- 新增一个 release store、一条 CLI 命令、若干启动参数与契约；agent 版本、工件
  签名与现有加载链不变。
- 控制台与 `serve*` 启动时会用 model config store 的值设置运行时默认模型，且必须
  在工件加载之前完成；此前控制台只有 `PUT /api/model-config` 之后才生效，重启会
  回到环境默认。这是模型钉能真正生效所必需的行为修正。
- 策略与默认模型的变更会让 `console` 与 `serve*` 失败关闭；工具/连接器漂移由
  `console` 与 `releases verify` 拒绝，`serve*` 不校验工具钉。
- 管理员多了一步“发布 release”，换取可审计的配置关联与漂移拒绝。
- 未使用 release 的部署不受影响，但也不受 FR-014 保护；强制模式是后续切片。

## 切片

1. SLICE-365：`ConfigRelease` 模型、`canonical_digest`、`ReleaseStore` 文件/Postgres
   后端（create-if-absent）、`docs/contracts/release.md` 与 schema。
2. SLICE-366：`releases publish/list/show/verify` CLI、工具/连接器/策略/模型快照
   收集、签名、审计、冲突与幂等。
3. SLICE-367：`--release-ref` 接入 `console`/`serve`/`serve-many`/`serve-a2a`，
   release store 参数、摘要重算与签名校验、模型配置提前接线、`serve*` 的 `--policy`、
   控制台模型/策略锁、校验矩阵与固定错误码；同步更新 `cli.md`（新参数、退出码）与
   `console.md`（两个 PUT 的 409）。
4. SLICE-368：`--require-release` 强制模式、迁移手册与默认打开的评估。
5. 后续（不在本 ADR 的 v1 交付）：控制台 release 列表/详情/发布面板，需单独确认。

本 ADR 需要用户确认后才能进入实现；确认前不新增 release store 或启动参数。
