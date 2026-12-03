# ADR-0057 配置版本与关联发布（FR-014）

状态: Accepted   日期: 2026-12-03（用户确认）

## 背景

FR-014 要求 Agent、Prompt、Model、Tool、Policy 版本化并关联发布，未签名或发布不匹配
的加载被拒。现状只覆盖了一部分：

- Agent 版本不可变，`PublishedAgent` 带 digest 与 `sha256:` 完整性标记；带工件的版本
  有 Ed25519 发布签名与构建签名，加载侧按 ADR-0044 验签。
- Prompt 写在 agent 代码或 compose 模板的 `instruction` 里，随工件哈希；没有独立的
  prompt 资源。
- 模型策略在 manifest 内，随 manifest digest 固定；但 ADR-0040 的全局默认模型是一个
  独立配置，agent 未显式声明模型时由它决定实际模型，发布记录没有钉住这个选择。
- 工具授权（`manifest.tool_grants`）随 manifest 固定，但工具目录条目只有展示用
  `version`，连接器定义没有版本，也没有把“这次发布用的工具集合”钉住的记录。
- `AccessPolicy` 只有 `version` 字符串，控制台 `PUT /api/policy` 热替换并审计；
  没有不可变历史，也没有把某份策略与某个 agent 版本关联起来的记录。

结果是：一次“发布”无法回答“这个 agent 版本当时配的是哪个默认模型、哪份策略、
哪些工具版本”，控制台也无法拒绝配置已经漂移的加载。

## 范围

v1 只覆盖**控制台**这一治理面：控制台是同时持有 agent 注册表、工具目录、连接器存储、
策略文件与模型配置的地方，也是 RBAC 与聊天入口所在。`serve`/`serve-many`/`serve-a2a`
与 `serve-tool-gateway` 的运行时 release 钉留到后续 ADR，因为：

- `serve*` 不加载工具目录/连接器存储，只运行 agent；要求它们校验工具钉会引入第二份
  工具来源。
- `serve-tool-gateway` 按每次请求的 `invocation.agent_ref` 解析授权并加载全局加租户
  的全部连接器，单条 release 无法约束实际服务的 agent，假安全比不钉更糟。

v1 的 FR-014 Go 判定以“控制台按 release 启动时拒绝未签名或漂移的配置”为准；运行时
服务的钉是后续切片。这一点需要用户在确认本 ADR 时一并接受。

v1 只支持**单租户控制台**：静态 token 或 `--allow-unauthenticated` 模式，租户固定
`local`。OIDC 控制台的租户来自每个请求的 token，而模型 store 是进程级配置，无法为
一个进程钉一个默认模型；OIDC 控制台给 `--release-ref` 时退出 1 `release_invalid`。
多租户 release 留到后续 ADR。

## 决定

1. **新增一条签名的 `ConfigRelease` 记录。** 字段：`tenant`、`release_id`、
   `version`（安全名模式）、`agent_ref`（`AgentRef`，`artifact_digest` 必填）、
   `model`（见第 3 条）、`model_policy_digest`（只作展示）、`tools`（工具钉）、
   `connectors`（连接器钉）、`policy`（`AccessPolicy` 或 `null`）、`policy_digest`、
   `digest`、`signature`、`key_id`、`created_at`、`created_by`。
   - `digest = canonical_digest(payload)`，`payload` 是记录去掉 `digest`、
     `signature`、`created_at`、`created_by` 后的字段。`canonical_digest` 是规范 JSON
     （`sort_keys=True`、`separators=(",", ":")`、`ensure_ascii=False`）的 sha256，
     返回裸小写十六进制（不带 `sha256:` 前缀），与 `manifest_digest` 一致。
     `created_at`/`created_by` 不参与内容摘要，因此同内容重发幂等。
   - `signature` 是 Ed25519 对**裸十六进制 `digest` 字符串**的签名，复用
     `registry/signing.py` 的 `sign_digest`/`verify_digest`、compose/工件的
     `--key`/`--key-id` 与可信公钥存储（`--artifact-keys`/`ADK_ARTIFACT_KEYS`）。
   - **拿到记录后的第一步是重算内容摘要再验签**：1) 用当前字段重算
     `canonical_digest(payload)` 并等于 `record.digest`；2) 用可信公钥验证
     `signature` 对 `record.digest` 的签名。重算不等、缺 `signature`/`key_id`、
     `key_id` 不在可信存储或 `verify_digest` 失败，一律 `release_untrusted`，不得
     继续比对或加载。独立 release 密钥与轮换留给后续 ADR。

2. **工具钉只覆盖该 agent 被授予的工具，按实际暴露面解析。**
   - 分辨率顺序与暴露面：
     - 静态工具目录精确匹配 `tool_id`，且只匹配 `tenant is None or
       tenant == release_tenant` 的条目（与控制台 `/api/tools` 一致）；
       `source="function"` 直接成钉。
     - 连接器查找只看 `store.list(release_tenant)`（全局 + 该租户），不看其他租户；
       只接受 `enabled=True` 且配置可解析的连接器。
     - 普通 HTTP/OpenAPI 连接器（没有 `operations`）只暴露 `connector_id` 本身；
       有 `operations` 的连接器只暴露各操作的 `tool_id`；MCP 连接器只暴露
       `<connector_id>.<tool>`（需要非空 `mcp_transport`）。
     - 静态目录命中 `source in {"openapi","connector","mcp"}` 时，必须解析到对应
       连接器，并验证该连接器确实暴露这个 `tool_id`；静态条目的 `source` 必须与连接器
       `kind` 兼容（`openapi` 对 `openapi`/`http`，`connector` 对非 MCP，`mcp` 对
       MCP）。不兼容直接按 `release_tools_unavailable` 失败，不回落到连接器前缀
       匹配。
     - 未命中静态目录时：先对普通/有操作连接器做精确 `tool_id` 匹配；再对 MCP 连接器
       做**最长** `connector_id + "."` 前缀匹配（连接器 id 允许点）。精确匹配只用于
       连接器实际暴露的 `tool_id`，不能把 `sap` 连接器匹配成 `sap.query`。
     - **任何一条 `manifest.tool_grants` 无法解析，发布退出 1
       `release_tools_unavailable`**，不跳过。
   - 分类与摘要：
     - `source="function"`：`entry_digest = canonical_digest(tool_entry.model_dump(
       mode="json"))`，`config_digest=null`。
     - `source in {"openapi","connector","mcp"}`：`config_digest =
       canonical_digest(projection)`，`entry_digest=null`。连接器条目的 `description`
       含 `base_url`，不能进摘要。
   - MCP 工具钉：`source="mcp"`、`version="1"`、`risk_level`/`data_classes` 取连接器
     声明（`risk_level` 用生效值，未声明按 L2）、`entry_digest=null`、
     `config_digest` 取连接器投影。MCP 服务器工具不逐个枚举。
   - 连接器钉：`connector_id`、`mcp_transport`（非 MCP 为 `null`）、`config_digest`。
     脱敏投影包含 `connector_id`、`kind`、`enabled`、`mcp_transport`、`mcp_command`、
     `mcp_args`、`methods`、`path_prefixes`、`data_classes`、`risk_level`、
     `delegation`、`timeout_seconds`、`max_response_bytes`，以及每个 operation 的
     `tool_id`、`path`、`method`、`risk_level`、`data_classes`、`write`；**排除**
     `base_url`、`auth_ref`、`oauth`（含 `token_url` 与所有 client 引用）。地址迁移
     或凭据轮换不触发漂移；启用/停用、命令、操作、风险或分级变化会触发。
   - 子摘要统一用 `canonical_digest`：`model_policy_digest =
     canonical_digest(manifest.model_policy.model_dump(mode="json"))`；
     `policy_digest = canonical_digest(policy.model_dump(mode="json"))`。
   - **v1 限制：函数/静态工具的实现代码字节不在钉里。** `ToolEntry` 只有元数据，
     改实现而不改目录元数据不会被检测；代码级工具工件摘要留到后续 ADR。静态目录对
     连接器工具的覆盖字段（`requires_approval`/`input_schema` 等）也不在钉里，
     连接器投影只反映连接器声明。MCP 服务器在连接器声明不变时增删工具同样不会触发
     漂移；MCP 工具的可用性由网关发现与连接器审计覆盖。

3. **模型钉记录实际默认模型，并在 release 启动时先于工件加载生效。**
   - `model` 形如 `{"default_model": "<provider>:<name>"}` 或 `null`。发布时给了
     `--model-config-dir`/`--model-config-db` 就读取 store，对值执行
     `set_default_model(stored)` 后记录 `effective_default_model()`（裸 LiteLLM id 会
     规范成 `litellm:<id>`）；没给 store 就记录 `effective_default_model()`。
     agent 在代码里显式声明模型时允许 `--no-model-pin` 写 `null`。
   - **顺序不变式：控制台按 release 启动时，必须在任何 agent 工件导入、`--agents`
     文件加载、`_install_agent_sandbox`/沙箱后端构建之前完成 store 读取与
     `set_default_model`。** 未按 release 启动的控制台保持现状（store 只在
     `GET /api/model-config` 显示，`PUT` 之后才设置 override），不改变既有部署行为。
   - 加载时：`model` 非空就比较 `effective_default_model()`，不同
     `release_model_mismatch`；`model` 为空则跳过模型比对。
   - `console` 按 release 启动时，`PUT /api/model-config` 先把请求值用不产生副作用的
     纯函数规范成 `effective_default_model()` 形式再与钉比较；只接受等于所有已钉
     模型的值（全部 release 都未钉模型时允许任意合法值），否则 409
     `release_model_locked`。**比较必须在 `model_config_store.put` 与
     `set_default_model` 之前完成；失败请求不得写 store、不得改 override。**
     不能先 `set_default_model` 再读，否则被拒绝的值已经生效。锁定只覆盖控制台 API，
     不防直接写 store；多副本必须使用相同配置。
   - release 启动读取模型 store 失败时退出 1 `release_model_unavailable`，不回落到
     环境值；未给 store 时才用环境/内置默认。
   - `model_policy_digest` 只作展示与审计；manifest digest 与工件签名是策略权威。
   - 模型提供方记录（`PUT /api/model-providers/{id}`）的地址与密钥引用不在 v1 钉内，
     与连接器 `base_url`/`auth_ref` 的边界一致。

4. **策略快照内联，缺失或不一致都拒绝。**
   - 发布必须显式给出 `--policy FILE` 或 `--no-policy`；前者写完整 `AccessPolicy`
     快照与 `policy_digest`，后者写 `policy: null`/`policy_digest: null`。
   - 控制台加载时：release 策略非空，控制台必须配置 `--policy` 且 digest 相等；
     策略为空，控制台不得配置 `--policy`；否则 `release_policy_mismatch`。
   - `PUT /api/policy` 只在新策略 digest 等于所有已钉 release 的 `policy_digest`
     时允许，否则 409 `release_policy_locked`。**比较必须在 `policy_store.save` 与
     `policy_engine.update` 之前完成；失败请求不得落盘或热替换。** 策略为空的
     release 不配置 `--policy`，控制台也就没有 `PUT /api/policy` 端点，因此锁只
     覆盖非空策略。锁定语义写进 `console.md`，不影响未按 release 启动的控制台。
   - 同一控制台加载多个 release 时：`policy_digest` 必须相同（或全部 null），否则
     启动失败 `release_policy_conflict`；`model.default_model` 也必须相同（或全部
     null），否则 `release_model_conflict`。混合 null 与非 null 按冲突处理。

5. **Prompt 在 v1 不单独建模。** prompt 是 agent 工件的一部分，release 通过
   `agent_ref.artifact_digest` 固定它；改 prompt 必须产生新的工件与 agent 版本。
   因此 release 只接受 `artifact_digest` 非空的 agent 版本；缺工件的纯元数据记录
   不能发布 release。独立 prompt 资源、热编辑和按用户变量留到后续 ADR。

6. **存储是不可变 release store，写入用 create-if-absent。** 新增 `ReleaseStore`
   端口，文件后端 `--releases-dir DIR`（布局
   `<root>/<tenant>/<release_id>/<version>.json`，路径段走 `safe_join`）与 Postgres
   后端 `--release-db URL`（env `RELEASE_DATABASE_URL`，表
   `adk_releases(tenant, release_id, version, definition jsonb, digest, signature,
   created_at, PRIMARY KEY (tenant, release_id, version))`，`definition` 存整份记录，
   含 `key_id`/`created_by`/`created_at`）。文件写作用 `os.link`/`O_EXCL` 的
   create-if-absent；已存在时读取并比较内容 `digest`，相同幂等返回已有记录（保留
   第一次的 `created_at`），不同以退出码 1 和 `release_conflict` 失败（CLI 不返回
   HTTP 状态码）。Postgres 用 `INSERT ... ON CONFLICT DO NOTHING` 后重读比较。
   - `--releases-dir` 与 `--release-db` 互斥；两者都不给时读
     `RELEASE_DATABASE_URL`；显式 flag 不被环境变量覆盖，也不与环境变量冲突。

7. **发布与校验入口是 `releases` 命令。**
   `adk-agent releases publish --tenant T --id ID --version V
   --agent-ref T/AGENT@VERSION --policy FILE | --no-policy
   [--tool-catalog FILE] [--connectors-dir DIR]
   [--model-config-dir DIR | --model-config-db URL] [--no-model-pin]
   [--releases-dir DIR | --release-db URL]
   [--registry DIR | --registry-url URL]
   [--artifact-dir DIR | $ARTIFACT_URL]
   [--artifact-keys FILE | $ADK_ARTIFACT_KEYS]
   [--builder-keys FILE | $ADK_BUILDER_KEYS]
   [--audit-file PATH | --audit-url URL | --audit-db URL]
   [--created-by NAME] --key FILE --key-id ID`。
   - `--agent-ref` 的租户段必须等于 `--tenant`，否则退出 1 `release_invalid`。
   - release 只接受带工件的 agent，因此发布时总是按 ADR-0044 验证工件签名与
     （`in_process` 的）构建签名，缺信任键或验证失败都退出 1，不写记录。
   - 未配置 release store（flag 与环境变量都缺）退出 1
     `release_store_unavailable`；`--agent-ref` 解析不到 agent 退出 1
     `release_not_found`；agent 无工件退出 1 `release_invalid`。
   - 连接器来源与 `console` 相同：`--connectors-dir` 或 `--registry-url`
     （HTTP 连接器控制面）；两者都没有时视为没有连接器来源，不读 `CONNECTOR_URL`。
   - `manifest.tool_grants` 非空时至少提供一个工具来源；为空时可以都不给。任何一条
     授予工具无法解析退出 1 `release_tools_unavailable`。静态目录与连接器来源可以
     同时给出。
   - 审计：`--audit-file`/`--audit-url`/`--audit-db` 三选一，语义与既有命令相同；
     都不给时审计只写进程内 sink。`releases verify` 接受同一组读取来源参数，但不
     接受签名私钥 `--key`/`--key-id`。
   - `--created-by` 缺省取 `$ADK_CREATED_BY`，再缺省为 `cli`。
   - `releases list --tenant T`、`show --tenant T --id ID --version V` 需要 store
     （`--releases-dir`/`--release-db`，规则同上）；`verify --tenant T --id ID
     --version V` 还必须给出与 publish 相同的 `--registry`/`--registry-url`、
     `--artifact-keys`/`--builder-keys`、策略、工具与模型来源，重新计算并逐项列出
     不匹配，任一不符合退出 1。verify 的 release 策略为空时必须显式 `--no-policy`，
     非空时必须给 `--policy`。

8. **控制台按 release 加载。** `console --release-ref
   TENANT/RELEASE_ID@VERSION`（与 agent ref 同形），与 `--agents`/`--agent-ref`
   互斥，冲突时退出 1 `release_invalid`；可重复。`--releases-dir`/`--release-db`
   规则与发布相同。校验顺序固定：

   1. 先要求 `ref.tenant == "local"`（v1 单租户），否则退出 1 `release_invalid`；
      再用该租户从 store 取 release，校验 `record.tenant == ref.tenant`。未配置
      store（flag 与环境变量都缺）或记录不可解析退出 1
      `release_store_unavailable`，可读但没有记录 `release_not_found`，租户不符
      `release_invalid`。多个 release 全部取出。
   2. 对每个 release 重算 `canonical_digest(payload)` 并要求等于 `record.digest`，
      再验证 `signature`；任一失败 `release_untrusted`。
   3. 跨 release 一致性：所有 `model.default_model` 必须相同（或全部 null），否则
      `release_model_conflict`；所有 `policy_digest` 必须相同（或全部 null），否则
      `release_policy_conflict`；解析出的 agent **manifest id**（控制台按 agent 名
      索引，不是 `id@version`）必须互不相同，否则 `release_duplicate_agent`。同一
      id 的不同版本也不能同时加载；store 仍允许同一 agent 版本存在多条 release，
      需要同时使用不同工具钉或不同版本时拆成不同控制台。
   4. 按 tenant/id/version 取每个 agent 记录：文件后端用 `list(tenant)` 按
      id/version 匹配，HTTP 后端用按路径 `get`（不过滤 digest）；不要用
      `FileAgentRegistry.get(ref)` 的 digest 过滤分支。按 ADR-0044 验证工件信任；
      再比较 `record.digest == agent_ref.digest` 与
      `record.artifact.digest == agent_ref.artifact_digest`。取不到
      `release_not_found`，不同 `release_mismatch`。
   5. 按第 3 条比对模型；不同 `release_model_mismatch`。
   6. 按第 4 条比对策略；不同 `release_policy_mismatch`。
   7. 按第 2 条比对工具/连接器钉；来源缺失 `release_tools_unavailable`，缺失或不同
      `release_tools_mismatch`（连接器被停用也归为 `release_tools_mismatch`）。
   8. 全部通过后才启动；失败不提供聊天。

   **按 release 启动的控制台限制按需加载。** 现有 `POST /api/registry/load` 与市场
   入口在 release 模式下只允许加载已被某个 `--release-ref` 钉住的
   `tenant/id@version`，其余返回 403 `release_pinned`；已钉 ref 的加载仍要比较
   `record.digest`/`artifact.digest` 与 release 的 `agent_ref`，不同
   `release_mismatch`。这样控制台不会在启动后通过按需加载绕过 release。
   `--agents` 文件与 `--agent-ref` 已与 release ref 互斥。
   聊天与运行接口仍按既有 RBAC 与租户过滤。矩阵从第 2 步开始；第 1 步的 store
   读取与租户校验不重复列出。

   | 检查 | 规则 |
   | --- | --- |
   | Release 签名 | 重算摘要 + 验签，失败 `release_untrusted` |
   | 跨 release | 模型与策略一致、agent manifest id 唯一；否则 `release_model_conflict` / `release_policy_conflict` / `release_duplicate_agent` |
   | Agent/工件 | 按 tenant/id/version 取，缺失 `release_not_found`；验签并比对 digest，失败 `release_mismatch` |
   | 模型 | 比对 `model`；为空跳过 |
   | 策略 | 非空必须 `--policy` 且 digest 相等；为空不得给 `--policy` |
   | 工具/连接器 | 有钉就必须给出来源并比对；来源缺失 `release_tools_unavailable`，不同 `release_tools_mismatch` |
   | 按需加载 | 只允许已钉 agent ref，其他 `release_pinned`；已钉 ref 仍比对 digest，不同 `release_mismatch` |

9. **固定错误码。** `release_not_found`、`release_invalid`、
   `release_untrusted`、`release_mismatch`（agent/工件）、`release_model_mismatch`、
   `release_model_conflict`、`release_model_locked`、`release_model_unavailable`、
   `release_policy_mismatch`、
   `release_policy_conflict`、`release_policy_locked`、
   `release_tools_mismatch`、`release_tools_unavailable`、`release_duplicate_agent`、
   `release_pinned`、`release_conflict`、`release_store_unavailable`。启动路径退出 1；
   控制台接口按
   `console.md` 映射状态码；策略与模型锁返回 409。失败一律不启动、不提供聊天。

10. **审计与不回显。** 发布写 `release.publish`（`target` 为
    `<tenant>/<release_id>@<version>`，`args_hash` 覆盖整份记录）；`releases verify`
    写 `release.verify`，控制台按 release 启动时用自己的审计配置写 `release.load`，
    状态 `ok`/`error`。
    审计只记 digest、组件计数与结果，不记策略 bindings、工具参数或任何密钥。
    release 的 CLI 输出只含记录本身与校验结果。

11. **向后兼容与 v1 范围缩减。** 现有 `--agent-ref`、无 release 的控制台、既有策略
    文件与工具目录行为不变；没有既有数据迁移或回填。控制台只有显式给出
    `--release-ref` 时才应用模型 store 的启动 override、策略/模型锁与按需加载限制。
    **未使用 `--release-ref` 的部署与 `serve*`/工具网关仍不会被 FR-014 的“未签名或
    发布不匹配拒绝”覆盖。** 这是 v1 的明确范围缩减，需要用户在确认本 ADR 时一并
    接受；后续切片提供控制台 `--require-release` 与迁移手册，运行时钉另开 ADR，
    最终再讨论默认打开。

12. **v1 不做。** 不提供独立 prompt store 或编辑器；不做 release 渠道/灰度/
    canary；不新增 `serve-registry` 的 `/v1/releases` HTTP 接口（多副本用共享
    Postgres）；不做控制台 release 面板；不做发布时自动生成 release；不做触发器
    release ref；不支持跨租户 release 或 OIDC 多租户控制台的 release 钉；不把
    release 钉到 `serve*` 或 `serve-tool-gateway`；不钉函数工具实现代码与模型
    提供方记录。

## 备选与否决

- **把 release 塞进 `PublishedAgent`**：否决。release 可以在发布后创建，且一份
  release 可能钉同一 agent 版本的不同策略/工具组合；塞进不可变 agent 记录会让
  “同一版本多条 release”无处安放。
- **新建独立 prompt store**：否决 v1。prompt 目前就是代码，独立存储会引入新的
  版本漂移、ACL 与密钥面；先用工件哈希固定。
- **不签名，只存 digest**：否决。FR-014 明确要求未签名拒绝。
- **只做文件 release，不做 Postgres**：否决。多副本控制台需要共享同一份 release。
- **v1 同时钉 `serve*` 与工具网关**：否决。它们不拥有模型、策略与工具目录，单条
  release 无法约束实际服务的 agent；假安全比不钉更糟，留到后续 ADR。
- **给 `serve*` 也加载工具目录**：否决 v1。会把部署复杂度转移到运行时。

## 安全风险（需要用户确认）

- release 的签名密钥与工件发布密钥同级。密钥泄露意味着攻击者可以发布钉住弱策略
  或旧工具版本的 release。v1 复用现有可信公钥存储与发布审计；独立 release 密钥与
  轮换留给后续 ADR。这是本 ADR 接受的新风险面。
- 策略快照包含租户的角色 allow/deny 规则，不含密钥；release store 按租户隔离，
  CLI 读接口需要对应租户权限。若部署把 release store 放在共享目录，需按文件权限
  保护。
- 控制台按 release 启动时，策略或模型配置漂移会拒绝启动，并被两个 PUT 锁住。这是
  有意的：运维必须先发布新 release 再切换。锁定只覆盖 API，不防直接写 store；
  多副本控制台必须使用相同配置。
- 工具钉固定治理元数据与连接器命令/操作形状，但不固定连接器地址、凭据值、模型
  提供方地址或函数工具实现代码；这些由连接器审计、部署与后续工具工件摘要负责。
- `serve*` 与工具网关不加载 release，运行时配置漂移不会被它们拒绝；这是 v1 的
  明确边界，需要运维手册与确认本 ADR 时接受。
- Postgres 后端会新增 `adk_releases` 表，只新增、不改也不删既有表。按硬规则，实现
  SLICE-365 真正建表前会单独向你确认迁移语句与回滚方式。

## 后果

- 新增一个 release store、一条 CLI 命令、控制台启动参数与契约；agent 版本、工件
  签名与现有加载链不变。
- 控制台按 release 启动时，模型 store 在工件加载之前生效；未按 release 启动的控制台
  保持现状。
- 控制台的策略与默认模型变更会失败关闭；工具/连接器漂移由控制台拒绝。
- 管理员多了一步“发布 release”，换取可审计的配置关联与漂移拒绝。
- 未使用 release 的控制台、`serve*` 与工具网关不受影响，但也不受 FR-014 保护。
- 函数工具实现代码、模型提供方地址与运行时服务不在 v1 钉内，这是明确的已知边界。

## 切片

1. SLICE-365：`ConfigRelease` 模型、`canonical_digest`、`ReleaseStore` 文件/Postgres
   后端（create-if-absent）、`docs/contracts/release.md` 与 schema。
2. SLICE-366：`releases publish/list/show/verify` CLI、工具/连接器/策略/模型快照
   收集、签名、审计、冲突与幂等。
3. SLICE-367：`console --release-ref`、摘要重算与签名校验、模型配置提前接线、
   策略/模型锁、按需加载限制；同步更新 `cli.md` 与 `console.md`。
4. SLICE-368：控制台 `--require-release` 强制模式与迁移手册；运行时服务的 release
   钉单独开 ADR。
5. 后续（不在本 ADR 的 v1 交付）：控制台 release 列表/详情/发布面板与运行时钉，
   需单独确认。

用户已于 2026-12-03 确认 Accepted；实现从 SLICE-365 开始。
