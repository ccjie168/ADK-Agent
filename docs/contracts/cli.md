# CLI 契约

## 机器可读输出与退出码（ADR-0060）

每个叶子命令都接受 `--json`。未给时保持本文各节的人读输出。

- 退出码：`0` 成功，`1` 业务失败，`2` 用法错误（缺参数、非法组合、未知选项）。
- 失败时 stderr 只输出一个 JSON 文档：

  ```json
  {"error": {"code": "market_invalid", "detail": "market verify failed: ..."}}
  ```

  `code` 优先取既有错误码（消息里的 `<code>:`），否则 `cli_failed`；用法错误固定
  `cli_usage`。`detail` 是该命令原本写到 stderr 的人读文本；不新增敏感字段。
- `--json` 下成功时 stdout 只输出一个 JSON 文档，stderr 不输出人读进度；未给
  `--json` 时行为与退出码不变。`--json` 写在叶子命令之后，例如
  `adk-agent market list --json`。未预料的异常也收束为 `cli_failed`，不输出
  traceback。
- 已经是 JSON 输出的命令（`plugins list`、`market list/show`、`connectors *`、
  `credentials *`、`peers *`、`releases *`、`tool-grants *`、`templates list`、
  `eval` 等）字段不变，只是额外接受 `--json`。
- 本次新增 JSON 字段：

  | 命令 | 输出 |
  | --- | --- |
  | `market verify` | `{kind, id, version, package_digest, key_id}` |
  | `market install` | `{id, version, target, path}` |
  | `market bundle` | `{path}` |
  | `market import-bundle` | `{imported}` |
  | `verify-audit` | `{records}` |
  | `approvals prune` | `{archived, deleted}` |
  | `compose` | `{tenant, id, version, digest, artifact_digest}` |
  | `publish` | `{tenant, id, version, digest, artifact_digest}` |
  | `lifecycle set` | `{tenant, id, version, status}` |
  | `sessions enable-rls` | `{session_rls: "enabled"}` |
  | `releases publish` | `{tenant, id, version, digest}` |
  | `releases verify` | `{tenant, id, version, verified: true}` |
  | `eval` | 评估报告 JSON（`--out` 时同时写文件） |
  | `route-eval` | 路由评估报告 JSON（`--out` 时同时写文件） |
  | `validate` | `{tenant, id, version, digest}` |
  | `backup` | `{path, digest}` |
  | `restore` | `{files, destination}` |
  | `new` | `{created: [path...]}` |

- 守护用例 `tests/test_cli_json_contract.py::test_every_cli_leaf_accepts_json`
  递归枚举叶子命令，新增命令漏加 `--json` 时失败。

## 审计后端选择

接受 `--audit-file`/`--audit-url` 的命令同时接受 `--audit-db URL`，三者互斥。

- `--audit-file PATH` 追加 JSONL；`--audit-url URL` 发给审计服务；`--audit-db URL` 直接写 `adk_audit_records`。
  `--audit-file` 写的是**裸审计事件**（没有 `prev_hash`/`hash`/签名），因此它不是审计链；
  `verify-audit` 只接受链记录（`serve-audit --out` 或 `--audit-db` 的产物）。读取端
  （`/api/audit`、runs、trace、审计服务的 `GET /v1/events`）同时接受裸事件与链记录；
  但 `serve-audit --out` 启动时会按链重建，不能直接托管纯裸事件文件（会以校验错误退出），
  托管 `--audit-file` 产物应改用控制台的读接口或重新采集。
- 三者都未显式给出时读 `AUDIT_DATABASE_URL`；给了 file 或 url 时忽略该环境变量。显式参数与环境变量冲突也退出 2。
- DB 模式使用 `PostgresAuditSink`/`PostgresAuditQuery`，链语义与文件模式相同，每个租户一条链。
- 签名沿用 `ADK_AUDIT_KEYRING`/`ADK_AUDIT_SIGNING_KEY`。使用签名时，所有写者必须共享同一个密钥环，否则后续 `verify-audit --audit-db` 会按断链或签名失败拒绝。
- 错误消息不回显 DSN 或密钥。

## `adk-agent validate <path>`

解析并校验 `AgentManifest` JSON。

- 成功：stdout 输出 `tenant/id@version sha256:<digest>`，退出 0。
- 失败：stderr 输出 `invalid manifest: <原因>`，退出 1。
- 未知字段、非法 `id` / `version` / `tenant`、缺失必填字段都算失败。

## `adk-agent publish <path> [--registry DIR] [--eval-report FILE] [--artifact DIR|ZIP --key FILE --key-id ID [--builder-key FILE --builder-key-id ID --builder-keys FILE]] [--artifact-dir DIR | $ARTIFACT_URL]`

校验 manifest，跑评测门禁，计算 digest，写入注册表。

- manifest 缺省 `execution_tier` 时按 `sandboxed` 处理；声明 `sandboxed` 而本地没有 agent 沙箱后端时退出 1（ADR-0024）。
- `in_process` 且带工件时必须提供 `--builder-key`/`--builder-key-id` 与 `--builder-keys`（或 `ADK_BUILDER_KEYS`），
  构建签名验证失败退出 1；不带工件的 `in_process` 记录是元数据，不要求构建签名。
- manifest 声明 `eval_suite` 时必须给 `--eval-report`，且报告的 `suite_id`、`version` 一致，`score` 不低于 `pass_threshold`。否则退出 1，不写注册表。
- 成功：stdout 输出 `published tenant/id@version sha256:<digest>`，退出 0。
- 重复发布相同内容：幂等成功，返回已存记录。
- 同版本不同内容：stderr 输出 `publish failed: <原因>`，退出 1。
- 通过门禁的报告写到 `<registry>/<tenant>/<id>/<version>.eval.json`。相同报告重复发布幂等，不同报告退出 1。
- 报告写失败退出 1，版本可能已写入；重新发布同一 manifest 会把报告补上。
- `--artifact DIR|ZIP` 附加工件。`DIR` 必须含 `manifest.json` 和入口 `agent.py`，可选 `requirements.txt`、`README.md`；打包成字节级确定的 zip（条目排序、时间戳 1980-01-01、权限 0644、不压缩）。`ZIP` 输入必须是同一 manifest 的工件，内容不符退出 1。工件上限 8 MiB。
- 带工件发布必须给 `--key FILE`（PEM Ed25519 私钥）和 `--key-id ID`；签名是私钥对 `sha256:<hex>` 摘要的 Ed25519 签名，128 hex。缺任一参数退出 1。`--key` 配 `--key-id` 但不给 `--artifact` 也退出 1。
- 工件字节写到 `--artifact-dir DIR`（内容寻址目录）或 `ARTIFACT_URL`（`postgresql://` 共享库），两者只能给一个；带工件发布且都没给时退出 1。
- 成功输出第一行不变，有工件时第二行输出 `artifact sha256:<hex>`。
- 默认注册表目录是 `$ADK_REGISTRY_DIR`，否则 `./registry`。
- 存储布局是 `<registry>/<tenant>/<id>/<version>.json`。租户目录来自 manifest，不受调用方控制。

## `adk-agent eval <suite> --agents FILE [--out FILE]`

跑一个 `EvalSuiteSpec` 并输出 `EvalReport`。

- `suite.agent` 必须在 `--agents` 的映射里，否则退出 1。
- 用例判定是 `exact` 或 `contains`，不做模型裁判。
- 调用抛异常的用例记为失败，`error` 是异常类名。
- 给了 `--out` 写入文件并输出 `wrote <path>`，否则报告 JSON 写 stdout。

## `adk-agent route-eval <suite> --scheme FILE --bindings FILE [--out FILE] [--selector deterministic|model] [--selector-model SPEC] [--routing-selector-budget-usd F] [--max-fallback-rate F] [--min-top1 F] [--min-topk-recall F] [--max-misroute F] [--max-clarify F] [--max-nomatch F] [--top-k N] [--audit-file FILE | --audit-url URL | --audit-db URL]`

按 `RoutingEvalSet` 评估意图到 Agent 路由质量（ADR-0065 / ADR-0066）。

- 三个输入分别是 `RoutingEvalSet`、`ConceptScheme`、`CapabilityBinding` 数组的 JSON 文件，均按模型校验；非法输入写 stderr 并退出 1（`--json` 下为错误信封）。
- 门槛默认：`--min-top1 0.85`、`--min-topk-recall 0.95`、`--max-misroute 0.02`、`--max-clarify 0.20`、`--max-nomatch 0.10`、`--max-fallback-rate 0.30`、`--top-k 3`；比率门槛取值须在 `[0, 1]`，`--top-k` 在 `[1, 20]`，越界即模型校验失败退出 1。
- 指标：top-1 命中率只在 `single` 决策中统计选对比例；top-k 召回按去重后的候选 Agent 前 k 个计算；误路由是 `single` 且未选中期望/可接受 Agent；澄清是 `clarify`；空命中/兜底是 `none` / `fallback`。比率分母分别是 `single` 数或用例总数；边界值按闭区间判定（恰好等于门槛通过）。
- `--selector deterministic`（默认）只跑确定性路由器；`--selector model` 启用封闭候选集模型选择器，必须显式给 `--selector-model SPEC`（`litellm:MODEL` 或裸 `MODEL`，经既有 LiteLLM 通道），缺失或格式非法退出 1。模型模式复用五项门槛并额外要求 `out_of_set_selections == 0` 且 `selector_fallback_rate <= --max-fallback-rate`；报告记录 `selector_calls`、`selector_fallbacks`、`selector_fallback_rate`、`out_of_set_selections`、`selector_input_tokens`、`selector_output_tokens`、`selector_cost_usd` 与 `selector_latency_ms`。`--routing-selector-budget-usd F`（默认 `0.05`，须为正数）设置租户预算上限，经 `BudgetTracker` 由 `PolicyModelGateway` 执行。模型调用通过既有 `PolicyModelGateway` 写 `model.call` 审计，审计后端由 `--audit-file` / `--audit-url` / `--audit-db`（或 `AUDIT_DATABASE_URL`）选择。CI 默认只跑确定性模式。
- 输出 `RoutingEvalReport` JSON 到 stdout（含各指标计数与比率、`thresholds`、`passed`、`failures` 与逐用例结果 `cases`）；给 `--out` 时同时写文件。已通过时退出 0。
- 任一门槛未达标退出 1。未给 `--json` 时仍把报告 JSON 写 stdout 便于排查；`--json` 下失败只输出既有错误信封到 stderr，stdout 为空。

## `adk-agent new <name> [--template minimal] [--tenant TENANT]`

生成一个模板项目。

- `name` 和 `tenant` 都必须匹配 `^[A-Za-z0-9][A-Za-z0-9._+-]*$`。
- `--tenant` 默认 `local`，写入生成的 `manifest.json`。
- 生成 `agent.py`、`manifest.json`、`README.md`、`tests/test_agent.py`。
- 生成的 `manifest.json` 必须通过 `AgentManifest` 校验，并声明 `execution_tier: "in_process"`。
- `agent.py` 已存在时退出 1。
- 未知模板退出 1。
- 成功时逐行输出 `created <path>`，退出 0。

## `adk-agent serve-model-gateway [--provider NAME]... [--vllm-url URL] [--breaker-failures N] [--breaker-reset SECONDS] [--audit-file PATH | --audit-url URL] [--audit-token-env VAR] [--oidc-config FILE] [--rate-limit N --rate-limit-window SECONDS] [--registry DIR | --registry-url URL] [--trust-caller-policy]`

把模型网关作为独立服务运行。

- 每个 provider 有独立的熔断器。连续失败 N 次后打开，`--breaker-failures` 默认 5，`--breaker-reset` 默认 30 秒。
- 打开期间不调用 provider，直接返回 503 `{"error":"model_unavailable"}`。重置时间过后放行一次探测，成功关闭，失败重新打开。
- 两个参数都必须大于 0，否则退出 1。短路计数见 `metrics.md`。

- 默认 provider 是 `litellm`。`--provider vllm` 需要 `--vllm-url` 或 `$VLLM_BASE_URL`。
- 只有 `/healthz` 开放。`POST /v1/complete` 需要 bearer token，非回环地址没 token 拒绝启动。
- 策略拒绝返回 403 `{"error":"model_denied"}`，provider 失败返回 502 `{"error":"model_call_failed"}`。
- 请求策略的 `budget_usd` 由进程内 `BudgetTracker` 按租户累计执行：已花费达到上限时返回 403
  `{"error":"model_denied"}`，审计 `error_code=budget_exceeded`。多副本各自记账。
- `GET /metrics` 需要 token，指标见 `metrics.md`。
- 给了 `--audit-file` 时每个 `model.call` 事件追加一行 JSON。
- 给了 `--audit-url` 时每个事件 `POST` 到 `<url>/v1/events`，期望 202。非 202 或连不上抛 `AuditSinkUnavailable`，当前请求以 502 结束。
- `--audit-file` 和 `--audit-url` 互斥，同时给退出 2。
- 审计 token 从 `--audit-token-env` 指定的环境变量读，默认 `ADK_AUDIT_AUTH_TOKEN`。非回环 URL 没有 token 拒绝启动，退出 1。
- 给了 `--oidc-config` 就改用 OIDC 鉴权，忽略 `--auth-token-env`。和 `--allow-unauthenticated` 互斥，同时给退出 1。
- OIDC 模式下，请求体的 `invocation.principal` 的 `tenant` 和 `subject` 必须与 token 一致，否则返回 403 `principal_mismatch`。角色、kind、attributes 以 token 为准。
- `--registry` 或 `--registry-url` 提供服务端策略权威（ADR-0028）：网关按 `agent_ref` 从注册表解析 `manifest.model_policy`，忽略请求体 policy；缺权威 403 `policy_unavailable`，权威不可达 503 `policy_store_unavailable`。
- `--trust-caller-policy` 是回环开发逃生门：不配注册表时回退到信任请求体 policy，仅允许回环地址，非回环启动退出 1。

## `adk-agent serve-audit (--out FILE | --audit-db URL) [--audit-max-records N] [--oidc-config FILE] [--rate-limit N --rate-limit-window SECONDS]`

把审计管线作为独立服务运行。

- `--out` 与 `--audit-db` 二选一；两者都不给时读 `AUDIT_DATABASE_URL`，仍没有则退出 2。
- 只有 `/healthz` 开放。`POST /v1/events` 需要 bearer token，非回环地址没 token 拒绝启动。
- 成功返回 202 `{"hash":"..."}`。写入失败返回 502 `{"error":"audit_write_failed"}`。DB 模式返回的哈希与写入 `adk_audit_records` 的 `hash` 相同。
- `FILE` 每行一条 `AuditRecord`，同租户串成哈希链，每租户首条 `prev_hash` 为空串。
- DB 模式写入 `adk_audit_records`，每租户按 `sequence` 串链；`GET /v1/events` 从同一后端读取。
- `--audit-max-records` 只适用于文件模式，与 `--audit-db` 同时给出退出 2。大于 0 时按段轮转。当前段写满 N 条后改名为 `FILE.000001`、`FILE.000002`，新记录继续写 `FILE`。哈希链跨段连续。
- 设置了 `ADK_AUDIT_KEYRING` 时使用密钥环：值是 JSON `{"active": "<kid>", "keys": {"<kid>": "<key>", ...}, "legacy": "<kid>"}`。新记录用 `active` 对应的密钥对 `hash` 做 HMAC-SHA256，并把 `active` 写入 `kid`。`legacy` 可选，指定没有 `kid` 的旧记录用哪把密钥验签。`active` 必须在 `keys` 里，`legacy` 给了也必须在 `keys` 里，密钥不能为空，`kid` 必须匹配 `^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$`。
- 没有密钥环但设置了 `ADK_AUDIT_SIGNING_KEY` 时，沿用单密钥模式：签名写入 `signature`，`kid` 为 `null`。
- 两个变量同时设置时退出 1。密钥只从环境变量读，不出现在命令行和仓库里。
- 给了 `--oidc-config` 就改用 OIDC 鉴权，忽略 `--auth-token-env`。和 `--allow-unauthenticated` 互斥。
- OIDC 模式下，事件的 `tenant` 和 `principal.subject` 必须与 token 一致，否则返回 403 `principal_mismatch`。角色、kind、attributes 以 token 为准。

## 连接器工具（`serve-tool-gateway`）

`serve-tool-gateway` 可以把已注册的连接器暴露为工具。

- `--connectors-dir DIR` 或 `$CONNECTOR_URL` 选择连接器存储，二选一；都不给时只加载 `--tools`。
- `--connector-tenant TENANT` 决定加载哪些连接器（全局 + 该租户），默认 `local`。两段租户引用在取用时按该租户校验，不符按 `secret_unavailable` 拒绝；单段全局引用不受影响。
- 每个启用的连接器生成一个工具，工具 id 是 `connector_id`，参数是 `path`、`method`、`query`、`json_body`。
- 出站只允许 `methods` 与 `path_prefixes` 覆盖的请求，host/scheme 固定，禁止重定向；超时与响应大小按连接器配置。
- 凭据用 `secret://a/b` 引用。配置了凭据库时先解析存储里的密文：记录带密文而缺 keyring（`ADK_SECRET_KEKS`/`ADK_SECRET_KEKS_FILE` 都没设）、绑定禁用或解密失败都按 `secret_unavailable` 拒绝，不回退。没有密文时映射到环境变量 `ADK_SECRET_A_B`；凭据库读取失败同样按 `secret_unavailable` 拒绝。
- 连接器工具的 `tool.call` 审计带 `egress=third_party`；越界错误码是 `egress_denied`、`method_denied`、`path_denied`、`response_too_large`、`secret_unavailable` 或 `connector_unavailable`。声明了 `oauth` 的连接器在 `serve-tool-gateway` 配置了凭据库与 keyring 时走运行时刷新（SLICE-354）；否则返回 `oauth_not_wired` 失败关闭。

## `GET /v1/events`（审计服务的只读查询）

审计服务在 `POST /v1/events` 之外提供只读查询，供控制台和其他治理视图使用。

查询参数，全部可选：

- `tenant`：租户。OIDC 模式下缺省取 token 的租户；非 `admin` 角色查询其他租户返回 403 `tenant_forbidden`。静态 token 和回环免鉴权模式不做租户限制。
- `trace_id`、`run_id`、`action`：精确匹配。
- `status`：`ok`、`error` 或 `denied`，其他值返回 400 `invalid_status`。
- `since`、`until`：ISO-8601 时间，必须带时区，闭区间，非法值返回 400 `invalid_time`。
- `limit`：1 到 1000，默认 100，越界返回 400 `invalid_limit`。
- `order`：`desc`（默认，最新在前）或 `asc`，其他值返回 400 `invalid_order`。
- `before_timestamp` 与 `before_event_id`：游标，必须成对出现，只在 `order=desc` 时有效；
  开区间，只返回 `(timestamp, event_id)` 严格小于游标的事件。缺一半、时间不带时区、
  event_id 为空或与 `order=asc` 同用返回 400 `invalid_cursor`。

成功返回 200 `{"events": [AuditEvent], "count": <本次返回条数>}`。事件按
`(timestamp, event_id)` 排序并截断，`desc` 时先取该序最大的 `limit` 条。读取正在写入的
当前段时，末尾未写完的半行被忽略；其他解析失败返回 502 `audit_read_failed`。

鉴权规则与写入相同，见上一节。

## `adk-agent tool-grants list|request|decide [--tool-grants-dir DIR | $GRANT_URL]`

管理工具临时授权请求。存储配置与 `console` 相同，二选一。

- `list --tenant T [--status S]` 打印 JSON 数组。
- `request --tenant T --id ID --version V --digest D --tool TOOL --reason TEXT [--expires-hours N]` 创建 pending 请求并打印记录。不校验版本是否存在；服务端与控制台的 `POST /api/tool-grants` 会校验。
- `decide REQUEST_ID (--approve | --deny) [--reason TEXT]` 审批，打印更新后的记录。
- 非法状态、过期小时越界、存储错误都退出 1。

## `adk-agent lifecycle set --tenant T --id ID --version V --status S [--reason TEXT] [--registry DIR | --registry-url URL [--registry-token-env VAR]]`

修改已发布版本的生命周期状态，语义见 ADR-0010 与 `registry_service.md`。

- `--status` 取 `published`、`deprecated`、`retired`，其他值退出 1。
- `--registry-url` 走控制面 `PUT .../lifecycle`；否则用 `--registry` 目录下的文件实现。
- 版本不存在、非法转换或服务不可达退出 1。成功打印 `TENANT/ID@VERSION status=STATUS`。
- `changed_by` 在文件模式下是 `cli`；HTTP 模式由服务端按调用方记录。

`console`、`serve`、`serve-many` 从注册表加载时也会检查状态：退役版本启动失败退出 1。控制台按需加载对退役版本返回 409。

## `adk-agent backup --out FILE [--registry DIR] [--approvals DIR] [--audit FILE]`

把文件型状态打成一个 gzip tar 包。

- 至少给一个来源，否则退出 1。来源不存在也退出 1。
- 归档内用 `registry/`、`approvals/`、`audit/` 前缀。`--audit` 会连同 `<FILE>.000001` 这类轮转段一起打包。
- 包里有 `manifest.json`，内容至少包含 `version`（当前是 1）、`created_at` 和每个来源的文件数与字节数。
- 成功后 stdout 输出 `wrote <path> sha256:<hex>`，退出 0。文件权限设为 0600（POSIX）。
- 不包含 Postgres 里的会话和配额数据。这些用 `pg_dump` 单独备份。

## `adk-agent restore --archive FILE --dest DIR [--force]`

把备份解到 `DIR`。

- `DIR` 必须不存在或为空，否则退出 1。`--force` 时先完整解到临时目录，成功后替换 `DIR`。
- 解包使用安全过滤器，拒绝绝对路径和 `..`，失败退出 1。
- 必须有版本为 1 的 `manifest.json`，缺失或版本不符退出 1。
- 成功后 stdout 输出 `restored <N> files to <path>`，退出 0。
- 解包失败不留下半成品目录。

## `adk-agent market list|show|install|bundle|import-bundle`

- `market list [--catalog DIR|URL] [--market-keys FILE]` 输出已认证条目 JSON 数组；
  目录同级有已验签 `revocations.json` 时过滤已撤销条目。**不按平台范围过滤**：
  范围外的条目仍展示原始 `platform`，由用户判断能否安装。
- `market show ID [--version V] [--catalog DIR|URL] [--market-keys FILE]` 输出一个
  条目 JSON；缺省取未撤销的最高 semver；指定版本被撤销时退出 1
  `market_revoked`。与 `list` 一样不按平台范围隐藏条目。
- `market install ID --catalog DIR|URL --market-keys FILE --target
  connectors|templates|policies|evals|cli --target-dir DIR [--cli-path DIRS]
  [--version V] [--force] [--allow-downgrade]`；规则见
  `docs/contracts/market.md` 的“安装”。安装强制检查 `platform.min/max`，范围外
  固定 `market_invalid`，不落盘。`--target cli` 写
  `<target-dir>/<id>.json`（`InstalledCliTool` 六个字段），默认不启用、不注册
  网关工具。
- `--target cli` 的 `requires.os` 与 `requires.binaries` 名称解析**只在给了
  `--cli-path` 时**检查；未给时整段跳过，安装成功。`requires.binaries[].version`
  始终是 advisory：安装、验包与目录 CI 都不执行外部命令，也不比较版本。
  未给 `--cli-path` 时，运行能力由网关启用时的命令路径解析与
  `<command> --version` 检查决定。
- `<target-dir>/<id>.json` 与 `.market/installed.json` 是**本地写信任**状态
  （ADR-0061 第 3 节）：安装时的验签、包摘要与一致性认证是信任建立点；网关
  加载不复核目录、不联网，文件也不携带签名或摘要。安装后能写该目录的主体可
  替换工具定义，部署必须按 `docs/guides/operations.md` 的「市场安装与 CLI
  工具信任」收紧权限或只读挂载。
- `market bundle --out FILE --catalog DIR` 生成离线包。
- `market import-bundle FILE --market-keys FILE --target ... --target-dir DIR
  [--cli-path DIRS] [--force] [--allow-downgrade]` 校验后逐包安装。仍是非原子：
  一个包失败继续处理其余包，最后输出汇总。
  - `--json` 输出 `{imported, ok, succeeded:[{id,version,path}],
    failed:[{id,version,error}]}`。
  - 人读逐包输出 `installed <id>@<version> -> <path>` 或
    `failed <id>@<version>: <code>: <detail>`，末尾汇总
    `imported <n>/<total> packages`。
  - 任一项失败时最终退出 1；成功的包不回滚。
- 安装临界区由 `<target-dir>/.market/install.lock` 保护（ADR-0062，见
  `docs/contracts/market.md` 的“安装状态与并发”），线程锁与 OS 锁共享同一个
  30 秒预算：
  - `market_lock_timeout`：同一预算内拿不到锁，退出 1，文本
    `market <verb> failed: market_lock_timeout: ...`，不写任何内容。
  - `market_lock_unavailable`：平台/文件系统不支持 advisory lock，或锁文件
    创建/写入因权限失败，退出 1，不写任何内容。
- 失败统一 `market <verb> failed: <code>: <detail>` 退出 1；码与 `market verify`
  相同。撤销命中额外有 `market_revoked`；`--force` 与 `--allow-downgrade`
  不能覆盖撤销，已安装文件不会自动停用或删除。
- 目录 CI 用 `python scripts/check_market.py --catalog DIR|URL --market-keys FILE`
  校验索引与每个包，不经过 `adk-agent` 子命令。

## `adk-agent market verify PATH [--market-keys FILE] [--market-revocations FILE]`

校验生态市场包（ADR-0059）：`market.json` 模型、成员集合与 `package_digest`、
Ed25519 发布者签名、平台范围、路径与归档限制。信任键来自 `--market-keys FILE`
或 `$ADK_MARKET_KEYS`，格式见 `docs/contracts/market.md`（`catalogs` 与
`publishers` 两组）。

- `platform.min`/`platform.max` 是唯一强制的兼容检查，按
  `adk_agent.__version__` 判断；范围外固定 `market_invalid`。schema 没有新增
  依赖/工具兼容字段；`requires.binaries[].version` 不执行、不比较。

- 给了 `--market-revocations FILE` 时，在包校验之后用撤销列表的 `catalog_id`
  找 `catalogs` 组验签并检查目标 `(id, version)`；命中退出 1 `market_revoked`。
  文件不存在或不可读按 `market_unavailable`，不能当作“没有撤销”。
- 成功输出 `verified <kind> <id>@<version> package_digest=<hex> key=<key_id>`。
- 失败向 stderr 输出 `market verify failed: <code>: <detail>` 并退出 1；码为
  `market_invalid`、`market_untrusted`、`market_mismatch`、`market_unsafe`、
  `market_limit`、`market_unavailable`、`market_revoked`。
- 未给信任键（flag 与环境变量都为空）按 `market_invalid` 退出 1。

## `adk-agent connectors list|register|disable`

管理外部 API 连接器（ADR-0013）。

- `--connectors-dir DIR` 用文件存储；`--registry-url URL` 用控制面服务。二选一，必须提供一个。
- `connectors list --tenant TENANT` 输出 JSON 数组，含全局与租户连接器。
- `connectors register` 接受 `--id`、`--kind`（http/openapi/mcp）、`--base-url`、`--auth-ref`、`--methods`（逗号分隔）、`--path-prefixes`（逗号分隔）、`--data-classes`（逗号分隔）、可选 `--risk-level`（`L1`–`L4`，缺省按 L2 的治理下限）、`--timeout-seconds`、`--max-response-bytes`、可选 `--tenant`；MCP 连接器另接受 `--mcp-transport`（`stdio`/`http`）、`--mcp-command` 与 `--mcp-args`（逗号分隔）。输出已存记录的 JSON；同 id 不同定义退出 1。
- 同时给了 `--credentials-dir` 或 `--credential-db` 时，两段租户引用必须有同租户的启用绑定，否则退出 1；全局连接器不得使用两段租户引用。
- `connectors disable --id ID` 输出停用后的 JSON。未知 id 退出 1。
- `connectors check --id ID` 输出 `ConnectorHealth` JSON，从 CLI 进程探测第一个路径前缀，不带凭据、不跟随重定向、超时不超过 5 秒。未知 id 退出 1；探测失败也输出结果并退出 0，因为结果本身就是检查结论。
- 成功写 `connector.register` 或 `connector.disable` 审计；控制面模式下写端要求 admin。

## `adk-agent credentials list|register|disable|rewrap`

管理租户凭据引用（ADR-0022 决定 5）。记录只含元数据，不存密钥值。

- 后端二选一：`--credentials-dir DIR`（文件）或 `--credential-db URL`（Postgres）。都未显式给出时读 `CREDENTIAL_DATABASE_URL`。显式文件与数据库同时给出，或显式参数（目录或数据库）与环境变量同时给出，退出 2。
- `credentials list --tenant TENANT` 输出 JSON 数组。
- `credentials register` 接受 `--tenant`、`--id`、`--secret-ref`、可选 `--description`。引用的租户段必须等于 `--tenant`，否则退出 1。同 id 已存在退出 1（`credential_conflict`），重发不会覆盖。
- `credentials disable --tenant TENANT --id ID` 输出停用后的 JSON。未知 id 退出 1，重复停用幂等。
- `credentials migrate --to vault --tenant TENANT [--dry-run] [--credentials-dir DIR | --credential-db URL]`
  把该租户的 `v: 1` 本地 KEK 记录转到 Vault Transit：用本地 KEK 解封数据密钥、再用 Transit 封装，
  凭据值密文与 nonce 不变；没有 `wrapped_secret` 或已是 `v: 2`（`backend: vault`）的记录计入
  `skipped`；结构损坏（缺 nonce/ciphertext 或 `v: 2` 但 backend 不是 vault）与后端失败一样立即
  停止，保留未处理记录，重跑幂等；失败时 stderr 输出带 `error: migration_failed` 的部分计数
  `{tenant, migrated, skipped, dry_run, error}`；`--dry-run` 只计数不写入；成功输出
  `{tenant, migrated, skipped, dry_run}`。
  该命令是唯一允许同时给出 `ADK_SECRET_KEKS`/`ADK_SECRET_KEKS_FILE` 与 Vault 配置的入口
  （`ADK_SECRET_BACKEND=vault` 必须有），其他命令与服务仍要求二者互斥。失败不打印明文或令牌。
- `credentials rewrap --tenant TENANT [--dry-run]` 把该租户下非当前 KEK 的凭据数据密钥重新包裹，
  输出 `{"tenant", "rewrapped", "skipped", "dry_run"}`；缺 `ADK_SECRET_KEKS` 与 `ADK_SECRET_KEKS_FILE` 退出 1；
  已是当前 key id 或没有密文的记录只计入 `skipped`，不解密明文。
- 成功输出记录 JSON；失败 stderr 输出原因并退出 1。错误消息不回显环境变量值。
- 以下命令在读取 keyring 时（`credentials register --secret-stdin`、`credentials rewrap`、配置了凭据存储的控制台、`serve-registry`、配置了连接器与凭据存储的 `serve-tool-gateway`、`remote-agents register|refresh`）遇到 keyring 格式非法或同时设置 `ADK_SECRET_KEKS` 与 `ADK_SECRET_KEKS_FILE` 时退出 1，错误文案同时提到两个变量名，不回显内容。不使用 keyring 的子命令（`credentials list|disable`、不带 `--secret-stdin` 的 register、`remote-agents list|disable` 等）不受影响。
- `ADK_SECRET_BACKEND=vault` 时改为校验 Vault 配置（见 `credentials.md` 的密钥后端段），
  配置缺失、令牌来源冲突或与本地 keyring 同时设置同样退出 1；错误文案只给变量名与固定原因。
- CLI 直接写存储，不产生审计，与现有 `connectors`、`lifecycle` 命令一致。

## `adk-agent serve-triggers`

启动 webhook 触发执行服务。端点、幂等与错误码见 `trigger_service.md`。

- 触发存储：`--triggers-dir DIR` 或 `--trigger-db URL`，未给时读 `TRIGGER_DATABASE_URL`。
- 注册表与工件：`--registry DIR` 或 `--registry-url URL`；`--artifact-dir DIR` 或 `ARTIFACT_URL`；`--artifact-keys FILE` 或 `ADK_ARTIFACT_KEYS`；`--builder-keys FILE` 或 `ADK_BUILDER_KEYS`。
- 触发执行 `in_process`（含未声明 `execution_tier` 的历史）记录时要求构建信任集（ADR-0044）：
  未配置或构建签名不可信时该次 fire 不载入、不执行，按 `trigger_service.md` 报 `agent_load_failed`（502）。
  `sandboxed` 记录不要求构建签名。
- 授权与审计：`--tool-grants-dir DIR` 或 `GRANT_URL`；`--audit-file`、`--audit-url` 或 `--audit-db`。
- 会话、配额与限流：`--session-db URL`；`--quota-config FILE`；`--rate-limit N --rate-limit-window SECONDS`。
- 调度：`--schedule-tick SECONDS`（默认 15，最小 5）；`--trigger-attempts N`（默认 3，最小 1）；`--no-scheduler` 只开 webhook。
- 沙箱：`--agent-sandbox` 让 `sandboxed` 记录在子进程运行；父进程用 `build_model()` 提供模型。
  非 POSIX 平台默认拒绝，需显式 `--allow-unsandboxed` 才允许本地开发，并在 stderr 提示降级。
- 检索：`--rag-*` 对沙箱与非沙箱触发都生效，按 pinned manifest 预取；检索失败返回
  `rag_unavailable`（500），不会把空上下文静默传给沙箱。
- 监听：`--host`、`--port`。缺少必要后端或参数越界时退出 1。

## `adk-agent triggers list|register|disable`

管理定时与 webhook 触发定义（ADR-0022 决定 6）。记录只引用 pinned 版本，webhook 令牌只存哈希。形状见 `triggers.md`。

- 后端：`--dir DIR` 或 `--db URL`，未显式给出时读 `TRIGGER_DATABASE_URL`。显式冲突退出 2。
- `list --tenant TENANT` 输出 JSON 数组，按触发 id 排序。
- `register` 接受 `--tenant`、`--id`、`--agent-id`、`--version`、`--digest`，以及二选一的 `--every-seconds N` 或 `--webhook-token-env VAR`，可选 `--input TEXT`。webhook 令牌从命名环境变量读取，缺失或短于 16 字符退出 1。输出不含明文令牌。
- `disable --tenant TENANT --id ID` 输出停用后的 JSON。未知 id 退出 1，重复停用幂等。
- 失败 stderr 输出原因并退出 1。

## `adk-agent templates`

列出组合模板与参数，输出 `[TemplateInfo]` JSON。形状见 `compose.md`。

## `adk-agent compose`

从受控模板生成并发布签名工件。参数与错误语义见 `compose.md`。

`adk-agent compose --template single-llm --tenant TENANT --id ID --version VERSION --instruction TEXT [--owner OWNER] [--description TEXT] [--tools LIST] [--data-classes LIST] --key FILE --key-id ID --builder-key FILE --builder-key-id ID [--registry DIR] [--registry-url URL] [--artifact-dir DIR | ARTIFACT_URL]`

- 组合器输出 `in_process`，因此必须用构建密钥签名；缺 `--builder-key`/`--builder-key-id` 退出 1。
- 成功输出 `composed tenant/id@version sha256:<digest>` 与 `artifact sha256:<hex>`，退出 0。
- 未知模板、非法参数、非法 name、未声明工具、缺 key、冲突或存储不可达退出 1。
- `--registry-url` 时字节由注册表上传；文件模式要求 `--artifact-dir` 或 `ARTIFACT_URL`，二选一。

## `adk-agent connector-requests list|request|decide`

租户提交连接器登记申请，管理员批准或拒绝（ADR-0022 决定 5）。批准时才写连接器存储。

- 申请存储：`--dir DIR`（文件）或 `--db URL`（Postgres）。都未显式给出时读 `CONNECTOR_REQUEST_DATABASE_URL`。显式文件与数据库同时给出，或显式参数与环境变量冲突，退出 2。
- `list --tenant TENANT [--status STATUS]` 输出 JSON 数组，按申请时间倒序。
- `request` 接受 `--tenant`、`--id`、`--kind`（http/openapi/mcp）、`--base-url`、可选 `--auth-ref`、`--methods`、`--path-prefixes`、`--data-classes`、必填 `--reason`。`requested_by` 是 `cli`，`request_id` 随机生成。`--tenant` 与 spec 租户不一致退出 1。
- `decide REQUEST_ID --approve|--deny [--reason TEXT]` 用 `--connectors-dir` 或 `--registry-url` 找到连接器存储；批准时还需要与直接登记相同的凭据绑定检查（`--credentials-dir` 或 `--credential-db`）。拒绝不写连接器存储。
- 成功输出记录 JSON；失败 stderr 输出原因并退出 1。
- CLI 直接写存储，不产生审计，与现有 `connectors`、`lifecycle` 命令一致。

## `adk-agent peers list|register|disable|grant|revoke`

管理 A2A peer 与其动作授权（ADR-0014）。

- `--peer-dir DIR` 或 `--peer-db URL` 指定存储，二选一，必须提供一个。控制台 `console` 也接受同样两个参数。
- `peers list [--tenant T]` 输出 `[{"peer": PeerIdentity, "grants": [PeerGrant]}]`，按 `peer_id` 排序。
- `peers register --id ID --tenant T [--subject S] [--kind service|human|agent] [--roles A,B]` 输出 peer。已存在但改租户退出 1。
- `peers disable --id ID` 输出停用后的 peer，幂等。
- `peers grant --id ID --agent AGENT --actions read,invoke` 输出授权。未知动作或空列表退出 1。
- `peers revoke --id ID --agent AGENT` 输出 `{"revoked": bool}`，授权不存在也退出 0。
- 控制台的写操作写 `peer.register`、`peer.disable`、`peer.grant` 或 `peer.revoke` 审计。CLI 直接写存储，不产生审计，与现有 `connectors`、`lifecycle` 命令一致。

## `adk-agent remote-agents list|register|refresh|disable`

管理远端 A2A agent 的目录记录（ADR-0015）。

- 存储参数复用 `--peer-dir DIR` 或 `--peer-db URL`，二选一；记录写在 `<DIR>/remote-agents/<remote_id>.json` 或 `adk_remote_agents` 表。
- `remote-agents list [--tenant T]` 输出 JSON 数组，按 `remote_id` 排序；`list` 与 `disable` 不读凭据库，也不接受凭据库参数。
- `remote-agents register --id ID --tenant T --peer P --card-url URL [--credential-ref REF] [--label L] [--credentials-dir DIR | --credential-db URL | $CREDENTIAL_DATABASE_URL]` 拉取 card、校验名称并输出记录；已存在记录改租户退出 1；其他失败按契约错误退出 1；keyring 非法时退出 1。
- `remote-agents refresh --id ID [--credentials-dir DIR | --credential-db URL | $CREDENTIAL_DATABASE_URL]` 输出刷新后的记录；`changed` 与 `unreachable` 也退出 0，结论写在记录里。
- `remote-agents disable --id ID` 输出停用后的记录，幂等；未知 id 退出 1。
- 凭据引用按记录租户解析：两段 `secret://tenant/name` 的首段必须等于记录租户，否则按不可用处理。配置凭据库时先解析存储密文（缺 keyring、绑定禁用、解密失败或凭据库读取失败都按不可用拒绝，不回退），没有密文时走 `ADK_SECRET_<TENANT>_<NAME>` 环境变量；未配置凭据库时只走环境变量。命令不打印凭据。

## `adk-agent approvals prune (--dir DIR | --db URL) --older-than SECONDS [--delete]`

归档或删除已经终结、且超过保留期的审批记录。

- `--dir` 默认 `$ADK_APPROVAL_DIR`；`--db` 默认 `$APPROVAL_DATABASE_URL`。
- 显式 `--db` 优先于 `ADK_APPROVAL_DIR`，显式 `--dir` 优先于 `APPROVAL_DATABASE_URL`。两个显式 flag 同时给出退出 1；只有环境变量时 `APPROVAL_DATABASE_URL` 优先；两个后端都没有时退出 1。
- `--older-than` 必须是大于 0 的秒数，否则退出 1。
- 终结时间取决定的 `decided_at`；没有决定但已过期的请求取 `expires_at`。没有决定且未过期的请求永远保留。数据库模式用数据库的 `now()` 计算保留期。
- 默认把文件移到 `<dir>/archive/`，或把数据库行搬到 `adk_approvals_archive`。归档里已有同名记录时跳过该条，源记录保留。
- `--delete` 改为删除，不归档。
- 成功输出 `archived N requests` 或 `deleted N requests`，退出 0。
- 数据库不可达或 schema 初始化失败时退出 1，只打印固定错误种类。
- 这个命令不写审计事件。

## `adk-agent verify-audit FILE | --audit-db URL`

逐条重算审计链，包括 `FILE.000001` 这类轮转段，按序号顺序处理。

- `FILE` 与 `--audit-db` 二选一，同时给或都不给退出 2。
- `--audit-db` 接受 `postgresql://` 或 `postgresql+asyncpg://`，按租户读取 `adk_audit_records` 并按 `sequence` 遍历，链算法与文件模式相同。
- 数据库模式下的输出与退出码与文件模式一致；断链时报告租户与记录序号。

- 通过：stdout 输出 `ok <N> records`，退出 0。
- 断链或文件非法：stderr 输出原因，退出 1。
- 设置了 `ADK_AUDIT_KEYRING` 时按记录的 `kid` 选密钥验签：未知 `kid` 退出 1；没有 `kid` 的记录用 `legacy` 指定的密钥，没给 `legacy` 时退出 1。`ADK_AUDIT_SIGNING_KEY` 单密钥模式要求每条记录都没有 `kid` 且签名匹配。两个变量同时设置时退出 1。都设置时以外的缺失签名也退出 1。没设置任何密钥时只验哈希链。
- 轮换步骤：把新密钥加进 `keys`，把 `active` 指向它，保留旧密钥；如果旧历史没有 `kid`，把 `legacy` 指向旧密钥。全部旧记录验完之前不要删掉旧密钥。

## `adk-agent serve-tool-gateway [--tools FILE] [--connectors-dir DIR | $CONNECTOR_URL] [--connector-tenant TENANT] [--cli-tools-dir DIR --cli-enable ID ... --cli-path DIRS] [--credentials-dir DIR | --credential-db URL | $CREDENTIAL_DATABASE_URL] [--audit-file PATH | --audit-url URL] [--audit-token-env VAR] [--oidc-config FILE] [--rate-limit N --rate-limit-window SECONDS] [--registry DIR | --registry-url URL] [--tool-grants-dir DIR] [--trust-caller-policy]`

把工具网关作为独立服务运行。

- `FILE` 定义 `tools` 映射，值是 callable 或 `ToolSpec`。
- 只有 `/healthz` 开放。`POST /v1/invoke` 需要 bearer token，非回环地址没 token 拒绝启动。
- 授权以 grants 过线，服务端用 `GrantPolicyEngine` 判定。拒绝和未注册工具返回 403 `{"error":"tool_denied"}`。
- `--registry` 或 `--registry-url` 提供服务端授权权威（ADR-0028）：网关按 `agent_ref` 从注册表解析 manifest `tool_grants`，`--tool-grants-dir`/`GRANT_URL` 提供临时授权 overlay；忽略请求体 grants，缺权威 403 `grant_unavailable`，权威不可达 503 `grant_store_unavailable`。
- `--trust-caller-policy` 是回环开发逃生门：不配注册表时回退到信任请求体 grants，仅允许回环地址，非回环启动退出 1。
- 执行失败返回 502 `{"error":"tool_call_failed"}`，输出不可 JSON 序列化返回 502 `{"error":"tool_output_invalid"}`。
- `--credentials-dir`、`--credential-db` 与 `CREDENTIAL_DATABASE_URL` 只能给一个，冲突退出 2；配置后连接器的两段凭据先解析存储密文，失败按 `secret_unavailable` 拒绝。
- 凭据参数只在配置了连接器（`--connectors-dir` 或 `CONNECTOR_URL`）时有意义；只有 `--tools` 时给出凭据参数退出 1，这个检查先于凭据来源冲突的退出 2。keyring 非法时启动退出 1。
- `GET /metrics` 需要 token，指标见 `metrics.md`。
- 给了 `--audit-file` 时每个 `tool.call` 事件追加一行 JSON。
- 给了 `--audit-url` 时每个事件 `POST` 到 `<url>/v1/events`，期望 202。非 202 或连不上抛 `AuditSinkUnavailable`，当前请求以 502 结束。
- `--audit-file` 和 `--audit-url` 互斥，同时给退出 2。
- 审计 token 从 `--audit-token-env` 指定的环境变量读，默认 `ADK_AUDIT_AUTH_TOKEN`。非回环 URL 没有 token 拒绝启动，退出 1。
- 给了 `--oidc-config` 就改用 OIDC 鉴权，忽略 `--auth-token-env`。和 `--allow-unauthenticated` 互斥。
- OIDC 模式下，请求体的 `invocation.principal` 的 `tenant` 和 `subject` 必须与 token 一致，否则返回 403 `principal_mismatch`。角色、kind、attributes 以 token 为准。

### 声明式 CLI 工具（ADR-0060）

- `--cli-tools-dir DIR` 读取 `DIR/<id>.json`。每个文件结构：
  `{"id","version","risk_level","data_classes","network_hosts","spec": CliToolSpec}`，
  其中 `spec` 是 `docs/contracts/market.md` 的 `cli.json`。文件名必须等于 `id`。
- `--cli-enable ID` 必须是安全 id：小写字母/数字开头，只含 `a-z0-9._-`，至少
  三个点分段，且不含空段或 `..`；路径分隔符、盘符与绝对路径一律拒绝
  （`cli_unavailable`）。解析后的 `<id>.json` 必须仍在 `--cli-tools-dir` 内，
  符号链接指向目录外同样拒绝。
- `<id>.json` 是本地可信状态。`--cli-enable` 加载只做结构、id/路径与命令
  存在性校验，不读取目录、不访问网络、不重算摘要，也不接受 `signature`/
  `package_digest` 字段（`extra="forbid"`）。这是 ADR-0061 第 3 节接受的安全
  边界：信任来自安装时的校验与安装目录写权限，不来自加载时复核。部署补偿与
  残余风险见 `docs/guides/operations.md` 的「市场安装与 CLI 工具信任」。
- 只有 `--cli-enable ID` 列出的包才注册；未列出的包不读命令、不注册工具。
  `--cli-enable` 没有 `--cli-tools-dir`、或列出的 id 未安装时启动退出 1
  `cli_unavailable`。
- `--cli-path DIRS` 是裸命令的搜索目录（`os.pathsep` 分隔，默认
  `$ADK_CLI_PATH`）。绝对路径直接使用。Windows 只接受 `.exe`；POSIX 要求
  可执行位。找不到时启动退出 1。启用只解析 `command` 并做版本检查，不读取
  也不强制执行已安装文件的 `requires.os`/`requires.binaries`；这些声明只在
  安装时给了 `--cli-path` 才检查，二进制版本始终是 advisory。
- 每个子命令注册为工具 `<id>.<subcommand>`，只读、`egress` 在
  `network_hosts` 非空时为 `third_party`。
- 启用时执行一次 `<command> --version`，5 秒、64 KiB 上限，审计
  `cli.version_check`（`tool_kind=cli`、退出码）；非 0 拒绝启动。
  `--no-cli-version-check` 跳过。
- 调用 argv 为 `[command, subcommand, arg..., flag...]`；`args` 必须全部提供，
  未声明的键拒绝，`boolean` flag 为 true 时只放 flag 名、false 时省略。
  单个值 ≤256 字符且不含 NUL/换行，argv ≤64 项、单项 ≤512 字符。
- 环境不继承父进程。Windows 只保留 `SYSTEMROOT`/`TEMP`/`TMP`；所有平台设
  `PATH=--cli-path`，再加 manifest 的 `secret://` 变量（v1 只从
  `ADK_SECRET_*` 环境变量解析）。密钥不进 argv、错误与审计。
- 超时 `timeout_seconds`（1–120 秒），终止整棵进程树：POSIX `os.killpg`，
  Windows Job Object。stdout 上限 `max_output_bytes`，stderr 上限 64 KiB；
  边读边截断，超限终止并返回 `cli_output_limit`。Windows 上 Job Object 分配
  失败时终止已启动的子进程并以 `cli_unavailable` 拒绝，不留孤儿进程；细节见
  下方「Windows Job Object 要求」。Windows 上 `taskkill /T` **不是** v1 的
  进程树终止回退。
- 错误码：`cli_not_allowed`（未声明/缺参/值不符）、`cli_timeout`、
  `cli_output_limit`、`cli_failed`（非 0 退出，带退出码）、
  `cli_output_invalid`（`output=json` 但 stdout 不是 JSON）、
  `cli_unavailable`（命令/密钥/版本检查失败）。
- `tool.call` 审计新增 `tool_kind=cli`、`exit_code`、`truncated`；只记退出码与
  输出哈希，不记原始输出或密钥。

#### Windows Job Object 要求（v1）

- Windows 上执行 CLI 工具前，网关为每个子进程创建一个 Job Object 并立即
  `AssignProcessToJobObject`。超时、stdout/stderr 超限或取消时用
  `TerminateJobObject` 终止整个 Job，因此孙进程也被收束；只 `proc.kill()`
  不够。Job Object 是该平台执行 CLI 工具的**强制要求**。
- 若分配失败（典型是网关进程自身已在一个不允许 breakaway 的 Job 中，例如
  IDE 终端或 CI runner 为清理进程创建的 Job），网关先终止已经启动的子进程、
  等待其退出，再以 `cli_unavailable` 失败关闭。这是预期的拒绝而不是崩溃：
  网关继续提供服务，只有该 CLI 工具调用不可用；不留孤儿进程。
- 支持的部署方式是让 `serve-tool-gateway` 作为 Windows 服务或独立进程运行，
  不要从会限制子进程的 IDE 终端或 CI Job 沙箱里直接拉起。v1 不请求
  `CREATE_BREAKAWAY_FROM_JOB`，也不设置 `JOB_OBJECT_LIMIT_BREAKAWAY_OK`：
  宿主的进程清理边界优先，平台不为拿到独立 Job 而削弱它。
- 诊断：失败调用带固定错误码 `cli_unavailable`（detail 含
  `cannot assign the job object`）。用 `IsProcessInJob(OpenProcess(
  PROCESS_QUERY_LIMITED_INFORMATION), NULL, &in_job)` 确认网关进程是否在 Job
  中；具体命令见 `docs/guides/operations.md` 的「Windows Job Object 与 CLI
  执行」。
- 非回退：`taskkill /T` 按 PID 树竞态终止，PID 可被复用且不覆盖 Job 语义；
  v1 不提供该回退，也不因分配失败降级为只杀直接子进程。
- 残余风险：在受限 Job 中部署时 CLI 工具按设计不可用，重试无益；从 spawn 到
  分配完成之间子进程极短时间不受网关 Job 约束（失败时会立即终止）；外层
  Job 的 kill-on-close 等策略仍由宿主决定；不同 Windows 版本的嵌套 Job 行为
  可能不同，本契约只承诺上文的失败关闭语义。

## `adk-agent serve-registry --database-url URL [--artifact-dir DIR | $ARTIFACT_URL] [--artifact-keys FILE | $ADK_ARTIFACT_KEYS] [--credentials-dir DIR | --credential-db URL | $CREDENTIAL_DATABASE_URL] [--oidc-config FILE] [--rate-limit N --rate-limit-window SECONDS]`

启动注册表控制面服务，接口见 `registry_service.md`。

- `--database-url` 指向 Postgres，接受 `postgresql://` 或 `postgresql+asyncpg://`；默认取 `$REGISTRY_DATABASE_URL`。缺失或非 Postgres 退出 1。
- 工件字节存储用 `--artifact-dir DIR` 或 `$ARTIFACT_URL`，二选一；都不给时带工件的发布和工件上传返回 503 `artifact_store_unavailable`，不带工件的发布与读取照常。两者同时给退出 1。
- `--artifact-keys` 或 `$ADK_ARTIFACT_KEYS` 提供可信公钥，用于发布与上传时验签。
- `--credentials-dir`、`--credential-db` 与 `CREDENTIAL_DATABASE_URL` 只能给一个，冲突退出 2；配置后开放 `/v1/credentials` 写入与停用端点。`ADK_SECRET_KEKS` 或 `ADK_SECRET_KEKS_FILE` 是服务端加密明文的 KEK keyring（二选一），格式非法或同时设置时启动退出 1；都不设时端点只接受元数据。
- 鉴权、`/healthz`、限流与其他服务一致。

## 客户端 `--registry-url URL [--registry-token-env VAR]`

`console`、`serve`、`serve-many`、`serve-a2a` 和 `publish` 接受这两个参数。给了 `--registry-url` 时注册表元数据走 HTTP，忽略 `--registry DIR`；`--registry-token-env` 默认 `ADK_REGISTRY_AUTH_TOKEN`，token 只从环境变量读。

- `console`、`serve`、`serve-many`、`serve-a2a` 的运行工件仍从 `--artifact-dir` 或 `$ARTIFACT_URL` 读取，可信公钥仍为必需。
- `publish --registry-url` 先 `POST /v1/agents`；带 `--artifact` 时再用 `PUT /v1/artifacts/{digest}` 上传字节。此模式下 `--artifact-dir` 与 `$ARTIFACT_URL` 不参与，同时给退出 1。
- `publish --registry-url` 带 `--eval-report` 时在发布记录后用 `PUT /v1/agents/{tenant}/{id}/{version}/eval` 上传报告，顺序是记录、报告、工件字节。

## 从注册表启动（`console` / `serve` / `serve-many` / `serve-a2a`）

`console`、`serve`、`serve-many` 和 `serve-a2a` 可以用 `--agent-ref TENANT/ID@VERSION` 代替本地 agent 文件。`serve` 与 `serve-a2a` 只接受一个，其余可重复。

- `--agent-ref` 与 `--agents`（或 `serve`/`serve-a2a` 的 `--agent`、`serve` 的 `--config`）互斥，同时给退出 1。二者都不给也退出 1。
- 加载前要求两个配置：工件字节来源 `--artifact-dir DIR` 或 `ARTIFACT_URL`（互斥，必须给一个），以及可信公钥 `--artifact-keys FILE` 或 `ADK_ARTIFACT_KEYS`（JSON 映射 `key_id -> 64 hex 公钥`）。缺任一项退出 1。
- 载入 `in_process` 工件（含未声明 `execution_tier` 的历史记录）时还要求可信构建公钥 `--builder-keys FILE` 或 `ADK_BUILDER_KEYS`（同格式）。缺失退出 1 且 stderr 指明缺少 `--builder-keys`；构建签名缺失或不可信同样退出 1，工件字节不执行。`sandboxed` 记录不要求构建签名，与 `serve-registry` 一致（ADR-0044）。
- 解析顺序：按租户列出注册表，找 `id@version`，用记录摘要调 `load_agent`；工件必须存在，发布签名与（`in_process` 时）构建签名必须被信任，否则退出 1。
- agent 的名字取 manifest 的 `id`；同一批里重名退出 1。
- `serve` 只接受一个 `--agent-ref`。
- 记录声明 `sandboxed` 时需要 `--agent-sandbox`；加载结果是沙箱代理，每次调用起一个子进程，工件字节不在控制台或 MCP 进程内执行。未加该 flag 时退出 1。
- 声明工具授权的 `sandboxed` 记录只有在沙箱后端带工具执行器时才加载；当前 CLI 构造的 `ProcessAgentSandbox`
  默认没有执行器，因此默认配置下加载时退出 1；给了 `--tool-gateway-url` 才放行。
- `--agent-sandbox` 在非 POSIX 平台默认退出 1；`--allow-unsandboxed` 才允许本地开发并在 stderr 提示降级。
- `--tool-gateway-url` 让沙箱后端带工具执行器，工具授权记录因此可加载；token 只从
  `--tool-gateway-token-env`（默认 `ADK_TOOL_GATEWAY_TOKEN`）指向的环境变量读取。
- 该 flag 适用于 `console`、`serve`、`serve-many` 与 `serve-a2a`。

## `serve` / `serve-a2a` 的 release 钉（ADR-0058）

`serve` 与 `serve-a2a` 接受：

```
--release-ref TENANT/RELEASE_ID@VERSION
--require-release
[--releases-dir DIR | --release-db URL]
[--model-config-dir DIR | --model-config-db URL]
```

`serve-a2a` 另有既有的 `--agent-ref`、`--registry`、`--artifact-dir`、
`--artifact-keys`、`--builder-keys`。

- 恰好一个 `--release-ref`，且必须同时给一个 `--agent-ref`；重复或缺 `--agent-ref`
  退出 1 `release_invalid`。
- `--release-ref` 与 `--agent` 互斥，`serve` 还与 `--config` 互斥；同时给退出 1
  `release_invalid`。原因是这些来源会让进程服务与记录不同的 agent。
- `release.tenant` 必须等于 `--agent-ref` 的租户段，且记录的 `agent_ref.id`/
  `version` 必须等于 `--agent-ref` 的 id/version；否则退出 1 `release_invalid`。
- `--releases-dir`/`--release-db` 规则与 `releases` 命令相同（显式 flag 优先于
  `RELEASE_DATABASE_URL`）。未配置 store 退出 1 `release_store_unavailable`。
- 启动顺序：读记录并重算 `release_digest`、按 `record.key_id` 用 `--artifact-keys`
  验签 → 若给出模型 store（`--model-config-dir`/`--model-config-db`），读取并
  `set_default_model` → `--agent-sandbox` 安装 → 注册表摘要/工件摘要/生命周期
  比对 → ADR-0044 工件信任与加载。模型 store 的读取与默认模型生效必须早于沙箱
  安装与任何 agent 工件导入。
- 模型钉只钉默认模型：`release.model` 为 null 跳过比对；非空时要求
  `effective_default_model()` 等于 `release.model.default_model`，否则退出 1
  `release_model_mismatch`；模型 store 读取失败退出 1 `release_model_unavailable`。
- 注册表记录缺失或版本已退役退出 1 `release_not_found`；记录摘要或工件摘要与
  release 不同退出 1 `release_mismatch`；记录没有工件退出 1 `release_invalid`。
- 摘要不匹配、签名不可信、工件字节/工件信任/构建信任失败退出 1
  `release_untrusted`；工件 store 未配置同样退出 1 `release_untrusted`。
- `--require-release` 要求同时给出 `--release-ref` 与 `--agent-ref`，并拒绝
  `--agent`/`--config`，退出 1 `release_invalid`。它不限制 OIDC。
- 审计：记录读入后成功启动写 `release.load`（`target` 为
  `<tenant>/<release_id>@<version>`，`status=ok`）；记录读入后的校验失败写
  `status=error` 与固定 `error_code`。记录读入前失败（例如 store 未配置）不写
  `release.load`。
- release 的 `policy`/`tools`/`connectors` 快照不进入运行时；工具守卫仍按 manifest
  的 `tool_grants` 执行。
- `serve-many`、`serve-triggers`、`serve-tasks`、`serve-tool-gateway`、
  `serve-model-gateway`、`serve-registry`、`serve-audit` 接受 `--release-ref` 与
  `--require-release` 只为明确拒绝：给了任一个退出 1 `release_invalid`，错误说明该
  服务在 v1 不支持 release 钉。`serve-tasks` 的 `--agent`/`--tasks-dir` 是
  argparse 必需参数，会先于拒绝检查报错（退出 2）；给全必需参数后按上述规则退出 1。
  迁移步骤见 `docs/guides/release-migration.md` 第 5 节，回滚见同文件的「回滚」
  一节。

## `serve` / `serve-many` / `serve-a2a` 的运行时检索（ADR-0036）

- 三个命令都接受 `--rag-db URL --rag-dimensions N --rag-model MODEL [--rag-provider NAME]`（默认
  `litellm`）。不给 `--rag-db` 不启用；给了但缺维度或模型退出 1；维度必须是正整数，0 或负数退出 1。
- 只对 `--agent-ref` 加载的注册表记录生效，且要求该记录的 manifest `rag.enabled=true`；`--agent`/
  `--agents` 文件加载没有 manifest，不检索。`serve-many` 按每个 agent 各自的记录生效。
- 检索在调用模型前做一次，结果作为固定边界块拼在用户消息前面；`top_k`、`min_confidence`、
  `data_classes` 取自 manifest。配置了审计后端时每次检索写 `rag.retrieve`（计数、状态、延迟，
  不含查询与片段）。
- 失败语义与 `console` 一致：`on_error=deny` 让本次运行失败并审计 `agent.run` error；`degrade` 记审计后
  不带上下文继续。

## `adk-agent serve` / `serve-many` 的 MCP HTTP 鉴权

`serve` 和 `serve-many` 的 `streamable-http` 传输支持 `--oidc-config FILE`。

- 给了就改用 OIDC 鉴权，忽略 `--auth-token-env`，允许绑定非回环地址。
- 只对 `streamable-http` 生效。stdio 传输同时给 `--oidc-config` 退出 1。
- 和 `--allow-unauthenticated` 互斥，同时给退出 1。
- 没有 token 或 token 不合法返回 401 `{"error":"unauthorized"}`，签发方不可达返回 503 `{"error":"identity_unavailable"}`。
- `/healthz` 保持开放。
- OIDC 模式下，agent 运行的用户 id 是 token 的 `subject`，会话按 subject 隔离。创建会话时把 `principal` 写进会话 state，键名是 `principal`。
- 静态 token 和未鉴权模式仍使用 ADK 的 `mcp_user`。

## `serve` / `serve-many` / `serve-a2a` 的工具授权

三个运行命令在启动时给 agent 树安装工具守卫。

- 允许清单：按 `--agent-ref` 加载时取已发布 manifest 的 `tool_grants`；否则取 agent 树声明的工具（`BaseTool`、toolset 与函数工具）。
- 清单外的工具调用返回 `{"error": "tool_denied", ...}`，工具不执行。
- 配置审计时写 `tool.call` 事件，`status=ok` 或 `denied`；没有审计时仍然拦截。
- 控制台行为不变，仍然按声明工具安装守卫。

## `console` / `serve` / `serve-many` 的临时工具授权

三个命令接受 `--tool-grants-dir DIR` 或 `GRANT_URL`（`postgresql://` 或 `postgresql+asyncpg://`），二选一，都不给时只用 manifest 与声明工具。

- 配置后，工具调用在 manifest 授权之外再查一次“已批准且未过期”的临时授权，锚点是 `(tenant, agent_id, version, digest, tool_id)`。
- 每次调用查询，不加缓存；存储不可达时拒绝，审计错误码为 `grant_store_unavailable`。
- 两者同时给退出 1；`GRANT_URL` 需要 `asyncpg`，缺失时退出 1。

## `adk-agent serve` / `serve-many` 的审计、配额与指标

两个命令都接受 `--audit-file PATH | --audit-url URL`、`--audit-token-env VAR`、`--quota-config FILE`、`--metrics`、`--rate-limit N --rate-limit-window SECONDS`、`--session-tenant-scope` 和 `--session-rls`。

- 每次 MCP 工具调用在 agent 运行前后写一条 `agent.run` 审计。`target` 是 `<agent>@dev`，`args_hash` 是请求文本的哈希，成功时写 `result_hash`。
- 运行失败写 `status=error`，`error_code` 是异常类名。配额用尽写 `status=denied`、`error_code=quota_exceeded`，并且不运行 agent。
- tenant 取 token 的 principal。没有 principal 的模式（stdio 和静态 token）用 `local`，principal 是 `local` 下的 `mcp_user`。
- `--quota-config` 见 `quota_config.schema.json`，只有列出的租户受限制。`QUOTA_URL` 选择共享后端，规则同控制台。缺 `asyncpg` 时退出 1。
- `--audit-file` 和 `--audit-url` 互斥，同时给退出 2。审计 token 规则同模型网关。
- `--metrics` 在 streamable-http 服务上暴露 `GET /metrics`，并记录运行计数、耗时和配额拒绝。stdio 下只计数，没有端点。
- 指标名和聚合边界见 `metrics.md`。聚合由抓取端做，应用不跨副本共享计数。
- 配置了审计、配额或指标时，`serve` 改用 `serve-many` 的单 agent 形态，以获得同样的运行包装。
- `--rate-limit N --rate-limit-window SECONDS` 只对 `streamable-http` 生效，语义见「入口限流」。
  配 `stdio` 同时给 `--rate-limit` 退出 1。
- `--session-tenant-scope` 只对 OIDC 模式的 `streamable-http` 生效。打开后 OIDC 会话键从 `<subject>` 变成 `<tenant>:<subject>`，同一 subject 跨租户的会话和会话缓存互不可见。默认关闭；开启后旧会话按旧键存在，不会出现。
- `--session-rls` 需要 `--session-tenant-scope` 和 Postgres 的 `SESSION_URL`，语义见「会话存储的租户 RLS」。
- 审计的 `trace_id` 取 `traceparent` 的 trace-id，规则见 `tracing.md`。没有时每次调用新生成。
- `serve` 和 `serve-many` 的 A2A 路径不在这一节范围内。

## `adk-agent serve-a2a (--agent FILE | --agent-ref TENANT/ID@VERSION | --release-ref TENANT/RELEASE_ID@VERSION --agent-ref TENANT/ID@VERSION) [--require-release] [--releases-dir DIR | --release-db URL] [--model-config-dir DIR | --model-config-db URL] [--registry DIR | --registry-url URL] [--artifact-dir DIR | $ARTIFACT_URL] [--artifact-keys FILE | $ADK_ARTIFACT_KEYS] [--builder-keys FILE | $ADK_BUILDER_KEYS] [--agent-sandbox | --allow-unsandboxed] [--rpc-path PREFIX] [--host H] [--port P] [--audit-file PATH | --audit-url URL] [--audit-token-env VAR] [--quota-config FILE] [--rate-limit N --rate-limit-window SECONDS]`

把一个 agent 暴露成 A2A 端点。

- 需要可选依赖 `a2a-sdk[http-server]>=0.3.4,<2`。没装时退出 1 并给出安装命令。
- `--agent` 与 `--agent-ref` 二选一，同时给退出 1；`--agent-ref` 只接受一个，重复退出 1。
- `--agent-ref` 的注册表、工件字节与可信公钥要求同「从注册表启动」一节。
- `--agent-sandbox` 让 `sandboxed` 引用加载为沙箱代理，工件不在 A2A 进程内执行；非 POSIX 门槛同其他命令。
- peer 模式下用 `--agent-ref` 时，agent 名必须等于 `--manifest` 的 `id`，否则退出 1。
- 非回环地址必须提供 `--auth-token-env` 指向的 token。loopback 可以 `--allow-unauthenticated`（仅开发）。
- token 保护所有路径，包括 `/.well-known/agent-card.json` 和 JSON-RPC。
- 审计和配额规则同 MCP 一节。tenant 固定 `local`，principal 是 `local` 下的 `a2a_user`，kind 是 `service`。
- 审计的 `args_hash` 取 A2A 消息里文本 part 的拼接，`result_hash` 取最终回复文本。
- 审计的 `trace_id` 取请求头 `traceparent` 的 trace-id，规则见 `tracing.md`。
- 配额拒绝在 A2A 里表现为 task 的 `status.state="failed"`，消息是 `tenant '<name>' exceeded <limit>`，HTTP 状态仍是 200。审计里是 `status=denied`、`error_code=quota_exceeded`。
- 配置了审计或配额且没有传入 runner 时，服务自行构建默认 runner 并包一层。`--audit-file` 和 `--audit-url` 互斥，同时给退出 2。
- `--rate-limit N --rate-limit-window SECONDS` 按客户端地址计数，对所有路径生效。A2A 没有 `/healthz` 和 `/metrics`，没有豁免路径。

peer 模式（ADR-0014，见 `a2a.md`）：

- `--peer-dir DIR` 或 `--peer-db URL` 提供 peer 与授权存储，二选一。
- 身份用 `--oidc-config FILE` 或 `--peer-token-file FILE`，二选一，且都必须配合 peer 存储。
- 必须同时提供 `--manifest FILE`，manifest 的 `exposure` 必须是 `a2a`。
- peer 模式与 `--auth-token-env`、`--allow-unauthenticated` 互斥，同时给出退出 2。
- peer 模式下 principal、审计身份、动作映射与拒绝规则见 `a2a.md`；legacy 模式保持本节原有行为。

## `adk-agent console [--agents FILE | --agent-ref TENANT/ID@VERSION | --release-ref TENANT/RELEASE_ID@VERSION ...] [--require-release] [--releases-dir DIR | --release-db URL] [--policy FILE] [--role ROLE] [--allow-mcp-stdio] [--mcp-allow-command COMMAND] [--registry DIR] [--tool-catalog FILE] [--market-catalog DIR|URL --market-keys FILE] [--oidc-config FILE] [--quota-config FILE] [--approval-dir DIR | --approval-db URL] [--sse-queue-size N] [--rate-limit N --rate-limit-window SECONDS] [--session-tenant-scope] [--session-rls] [--builder-keys FILE | $ADK_BUILDER_KEYS] [--compose-key FILE --compose-key-id ID --compose-builder-key FILE --compose-builder-key-id ID] [--ui {legacy,vue}]`

启动私有控制台。

- `--ui {legacy,vue}` 选择前端壳，默认 `vue`（ADR-0063 S1）。`--ui legacy` 仍可用，
  但进程启动时向 stderr 打一次固定弃用警告：legacy 已弃用、默认已是 Vue、移除触发为
  包含本弃用的已发布版本（至少 `0.2.0`）或 2026-12-13 起 90 天（先到者），迁移方式是
  去掉 `--ui` 或改用 `--ui vue`。警告不含 token 或配置内容。窗口内 `web/dist/assets`
  缺失会警告并回落 legacy；S3 后 `--ui legacy` 与缺产物都启动失败。前端壳细节见
  `console.md`。
- `--registry` 指向注册表根目录，默认 `$ADK_REGISTRY_DIR`，否则 `./registry`。只读运营视图从这里读已发布 agent 和评测报告。
- `--market-catalog` 与 `--market-keys` 启用控制台市场页（ADR-0059）。`--market-keys`
  回退 `$ADK_MARKET_KEYS`；给了 `--market-keys` 没给 `--market-catalog`、或
  `--market-catalog` 没有可用信任键时退出 2。安装还需要 `--connectors-dir`。
  接口语义见 `console.md`「市场目录」。
- `--tool-catalog` 指向只读工具目录 JSON，结构是 `{"version": 1, "tools": [ToolEntry...]}`。`ToolEntry` 字段：`tool_id`、`description`、`source`（`function`/`openapi`/`mcp`/`connector`）、`data_classes`、`requires_approval`、可选 `risk_level`（`L1`/`L2`/`L3`/`L4`）、可选 `tenant`、`write`、`idempotency_required`、`delegation`（`service`/`controlled-service`/`obo-later`）、可选 `input_schema`（JSON 对象，序列化后 ≤64 KiB）、`version`（默认 `1`）、`owner`（≤200 字符）、可选 `timeout_seconds`（0–3600，不含 0）。`input_schema`、版本、Owner 与超时是展示元数据，不改变执行语义。重复 `tool_id` 或非法字段退出 1。不给时工具面板返回 404。
- `--oidc-config` 指向一个 `OidcConfig` JSON，见 `oidc_config.schema.json`。给了就改用 OIDC 鉴权，忽略 `--auth-token-env` 和 `--role`。
- `--oidc-config` 和 `--allow-unauthenticated` 互斥，同时给退出 1。OIDC 模式允许绑定非回环地址，因为每个请求都验证 token。
- `--quota-config` 指向一个 `QuotaConfig` JSON，见 `quota_config.schema.json`。只有列出的租户受配额限制，没列出的不限额。
- `QUOTA_URL` 选择共享配额后端，接受 `postgresql://` 或 `postgresql+asyncpg://`。不设置时用进程内计数，只约束单进程。缺少 `asyncpg` 时退出 1 并给出安装提示。
- `--approval-dir` 指向审批收件箱目录，默认 `$ADK_APPROVAL_DIR`。`--approval-db` 指向 Postgres 审批库，默认 `$APPROVAL_DATABASE_URL`。两者二选一：显式 flag 优先于环境变量，两个显式 flag 同时给出退出 1。都不设置时审批接口返回 404，收件箱禁用。目录在第一次写入时创建。
- `--approval-ttl` 是控制台侧的兜底过期秒数，只作用于没有 `expires_at` 的请求。请求自带 `expires_at` 时以请求为准。不设置时这类请求一直待决。数据库模式把派生出的截止时间写入行。
- `--sse-queue-size` 是每条 SSE 流最多缓冲的 `progress` 事件数，默认 512。必须大于 0，否则退出 1。慢客户端超过缓冲时丢弃最早的 `progress`，丢弃数在终结事件里报，见 `console.md`。
- `--audit-file PATH` 把审计事件追加到 JSONL；`--audit-url URL` 改建到审计服务，读面板（审计、运行、trace）也从该服务查询。两者互斥，同时给退出 2。审计 token 从 `--audit-token-env` 指定（默认 `ADK_AUDIT_AUTH_TOKEN`），非回环地址没有 token 时拒绝启动。都不给时审计只留在进程内，多副本之间不共享。
- `--session-tenant-scope` 打开后，控制台的会话键从 `<subject>` 变成 `<tenant>:<subject>`，同一 subject 在不同租户下的会话互不可见。默认关闭。开启后已有会话按旧键存在，不会出现在列表里，等价于让所有用户重新开始会话。
- `--session-rls` 需要 `--session-tenant-scope` 和 Postgres 的 `SESSION_URL`，语义见「会话存储的租户 RLS」。
- `--rate-limit` 和 `--rate-limit-window` 启用入口限流，语义见下面的「入口限流」一节。不给 `--rate-limit` 时不限流。
- 配置文件缺失或非法退出 1。
- `--policy` 指向一个 `AccessPolicy` JSON 文件。给了才启用 RBAC 和 `/api/policy`。
- `--release-ref TENANT/RELEASE_ID@VERSION` 按已签名配置发布记录启动（ADR-0057），
  可重复，且与 `--agents`/`--agent-ref` 互斥；冲突退出 1 `release_invalid`。
  v1 只支持静态 token/未鉴权控制台的租户 `local`，OIDC 控制台给 release ref 同样
  退出 1 `release_invalid`。`--releases-dir`/`--release-db` 规则与 `releases` 命令
  相同（显式 flag 优先于 `RELEASE_DATABASE_URL`）。启动时按 ADR-0057 §8 的顺序
  校验摘要与签名、跨 release 一致性、agent/工件 digest、模型、策略与工具钉，
  任一失败退出 1，不注册 agent：
  `release_store_unavailable`/`release_not_found`/`release_invalid`/
  `release_untrusted`/`release_model_conflict`/`release_policy_conflict`/
  `release_duplicate_agent`/`release_mismatch`/`release_model_unavailable`/
  `release_model_mismatch`/`release_policy_mismatch`/`release_tools_unavailable`/
  `release_tools_mismatch`。
  模型 store 在任何 agent 工件导入之前读取并 `set_default_model`。release 模式下的
  策略/模型更新锁与按需加载限制见 `console.md`。未给 `--release-ref` 时行为不变。
- `--require-release` 声明本控制台必须按 release 启动：没有 `--release-ref`，或
  同时给了 `--agents`/`--agent-ref`/`--oidc-config`，退出 1 `release_invalid`。
  与 `--release-ref` 同用时沿用上面的启动校验。不给该开关时行为不变。迁移步骤见
  `docs/guides/release-migration.md`。
- `--compose-key` / `--compose-key-id` / `--compose-builder-key` / `--compose-builder-key-id` 启用页面一键发布（`POST /api/compose`，ADR-0043）。四个参数必须同时给出：只给一部分退出 2；全部缺失时该端点返回 404 `compose_not_configured`，模板列表与预览不受影响。两个 `--compose-*-key` 都只从文件读 Ed25519 私钥 PEM，不接受环境变量，且与审计签名密钥、凭据 KEK 分离；文件不可读或不是 Ed25519 私钥退出 1。`--compose-builder-key` 用于 `in_process` 工件的构建签名。
- `--role` 可重复，设置控制台 principal 的角色。默认 `requester`（最低权限）；admin 能力必须显式 `--role admin` 或由 OIDC claim 映射。
- `--allow-mcp-stdio` 默认关闭。只有它打开、并且 stdio 连接器的 `mcp_command` 出现在
  `--mcp-allow-command`（可重复）里时，控制台才允许登记该 stdio 连接器；登记仍要求
  风险 L3/L4 与表单确认。两个参数只影响登记，不启动 MCP 进程；实际执行仍由
  `serve-tool-gateway` 自己的 `--mcp-allow-command` 决定。`GET /api/connectors/mcp-config`
  返回当前放行状态与命令列表。多副本控制台必须使用相同的两个参数。
- `--agent-sandbox` 注册 `ProcessAgentSandbox(model=build_model())`，`--agent-ref` 与按需加载都可运行 `sandboxed` 记录；
  非 POSIX 平台默认退出 1，`--allow-unsandboxed` 才降级并在 stderr 提示。
- `GET /api/policy` 返回当前策略。`PUT /api/policy` 校验、原子落盘、热替换并写 `policy.update` 审计。
- 聊天按 `agent.run:<agent>` 检查策略。拒绝返回 403 `policy_denied`，并写 `agent.run` `denied` 审计。
- 没给 `--policy` 时控制台不做 RBAC，`/api/policy` 返回 404。

M1 的 `signature` 是 `sha256:<digest>` 完整性标记。它不是密钥签名，M4 会替换。

## 会话存储的租户 RLS（ADR-0019、ADR-0020）

`console`、`serve`、`serve-many` 接受 `--session-rls`。它只在 `SESSION_URL` 是 `postgresql://` 或 `postgresql+asyncpg://` 且 `--session-tenant-scope` 打开时可用，其他组合退出 1。

- 打开后，`sessions`、`events`、`user_states` 三张表启用并强制 RLS，策略是 `split_part(user_id, ':', 1) = current_setting('app.tenant_id', true)`，`USING` 与 `WITH CHECK` 都要。
- `app_states` 同样启用并强制 RLS，策略用 `split_part(app_name, ':', 1) = current_setting('app.tenant_id', true)`。
- 开启后，会话服务看到的 `app_name` 是 `<tenant>:<agent>`，由 wrapper 从已认证 principal 改写。控制台、MCP、审计与 manifest 里的 agent 名不变。
- 租户取自已认证 principal。运行外的会话调用由控制台与 MCP 的调用点设置请求上下文；运行路径回退到 `current_invocation().principal.tenant`。`user_id` 与 `app_name` 只用于行匹配，不决定租户。
- 每个事务设置 `set_config('app.tenant_id', <tenant>, true)`。没有租户时读到 0 行。
- 启动时检查四张表的 `relrowsecurity`、`relforcerowsecurity` 与策略存在；缺失时退出 1，提示先运行 `adk-agent sessions enable-rls`。
- 打开后没有冒号前缀的 `user_id` 行与没有租户前缀的 `app_name` 行都不可见，不自动迁移。已经按旧 `app_name` 存的会话也会读不到。

## `adk-agent sessions enable-rls --database-url URL`

为 ADK 会话表安装 RLS 策略。

- URL 必须是 Postgres；不给时读 `SESSION_URL`。两者都没有退出 1，SQLite 与内存存储退出 1。
- 执行角色必须是 `sessions`、`events`、`user_states`、`app_states` 的属主，不能是 superuser，不能有 `BYPASSRLS`；否则退出 1。
- 表不存在时退出 1，提示先创建一次会话。
- 幂等：重复运行先 `DROP POLICY IF EXISTS` 再重建。
- 成功输出 `session rls enabled`，退出 0。

## 模型提供方解析（ADR-0045）

`console`、`serve`、`serve-many`、`serve-a2a`、`serve-triggers` 接受
`--model-providers-dir DIR`（方案 A 记录，方案 B 密钥同目录）。解析顺序：

1. 启用记录中同 `kind`、同模型名的第一条（按 `provider_id` 排序）提供 `api_base` 与密钥；
   记录的 `model` 可带 `kind:` 前缀，匹配时去掉。
2. 没有匹配记录时用现有环境变量（`ADK_AGENT_MODEL`、各 provider key）。
3. 最后是内置默认（`litellm:deepseek/deepseek-v4-pro`）。

记录只补充调用方没有显式给出的 `api_key` / `api_base`，不改变模型名。密钥来源：
先看 `<DIR>/keys/<provider_id>.json`（方案 B，需要 KEK；无 KEK 或解密失败时跳过密钥并写日志，
解密失败写 `model.key_failed`，不含值），否则用记录的 `secret_ref` 映射到
`ADK_SECRET_<TENANT>_<NAME>`。记录文件损坏或停用时跳过该记录，行为回落到环境变量。

`console --model-key-entry` 仍只控制控制台写入密钥；其他命令只读。

## `console` 与 `serve-triggers` 的 RAG 参数（ADR-0036）

两个命令都接受 `--rag-db URL`、`--rag-dimensions N`、`--rag-model MODEL`、`--rag-provider NAME`（默认
`litellm`）。

- 不给 `--rag-db` 时不启用检索，行为不变；给了但缺 `--rag-dimensions` 或 `--rag-model` 退出 1；
  `--rag-dimensions` 必须是正整数（0 或负数退出 1）；未知 provider 退出 1。
- 只对 manifest 里 `rag.enabled=true` 的 agent 生效。控制台的 `--agents` 文件加载没有 manifest，
  因此不启用；按需加载的注册表记录按自己的 manifest 生效。触发服务按 pinned 记录生效。
- 检索结果注入格式、失败语义与审计见 `rag_service.md`。

## `adk-agent rag ingest --database-url URL --dimensions N --model MODEL --tenant T [--source-id ID] [--provider litellm] [--text FILE | --dir DIR] [--data-class CLASS ...] [--subject S ...] [--chunk-chars N] [--budget-usd F] [--audit-file PATH | --audit-url URL | --audit-db URL] [--audit-token-env VAR]`

把一份文本分块、嵌入并写入 `adk_rag_chunks`（ADR-0035）。

- `--database-url` 必填，指向装了 pgvector 的 Postgres。`--dimensions` 必须等于 embedding 模型输出维度，`--model` 是传给模型通道的模型名。摄取与检索必须用同一个 `--model`，换模型等于换向量空间。
- 单个文件模式：正文来自 `--text FILE`，不给时读 stdin，`--source-id` 必填（缺失退出 1）。文件读不到、空文本或只有空白都退出 1，不写存储，stderr 分别为 `could not read text: <异常类型>` 与 `empty text`。
- 目录模式：`--dir DIR` 递归摄取根目录下所有普通文件，按相对路径字符串排序依次处理，每个文件的 `source_id` 是相对路径（`/` 分隔）。符号链接跳过；空文件或只有空白的文件跳过并在 stderr 记一行 `skipped <相对路径>: empty text`；读取失败与非 UTF-8 文件按 `could not read <相对路径>: <异常类型>` 退出 1。打开文件时从根目录起逐段用 `dir_fd` 打开，每一段都带 `O_NOFOLLOW`（POSIX），并校验末段是普通文件：列目录之后被换成符号链接的文件或父目录都按读取失败退出 1，不会读到根目录之外的目标；路径不在根目录下时直接拒绝。Windows 没有这些标志，打开时仍会跟随符号链接，但打开后仍用 `fstat` 校验普通文件、用 `lstat` 拒绝符号链接，列出时的检查同样保留。`--dir` 与 `--text` 互斥，与 `--source-id` 同时给出退出 2（空串也算给出）。
- 目录模式某个文件摄取失败时退出 1，之前的文件已写入，不打印汇总；重跑是幂等的。
- 同一 `--source-id`（目录模式下是同一相对路径）重新摄取时整源替换：新的分块集合写入的同一事务里删除该来源不再存在的分块，文件变短不会留下陈旧尾部分块；其他来源不受影响。没有内容时仍然拒绝，不删除已有分块。
- `--tenant` 同时是存储租户与嵌入审计的租户；两者由同一次调用给出，不做推导。
- `--data-class` 可重复，取值来自 `core.policy.DataClass`（`public`、`internal`、`confidential`、`restricted`），其他值由 argparse 拒绝（退出 2），缺省为空列表。`--subject` 可重复，缺省时不写 `allowed_subjects`，分块对租户内全部主体可见。
- `--chunk-chars` 是每块最大字符数，默认 800，必须大于 0，否则退出 1。
- `--budget-usd` 写入 `ModelPolicy.budget_usd`，并让 `EmbeddingGateway` 带一个进程内 `BudgetTracker`。一次性命令看不到历史花费，实际只能拦住 `0` 这种本次就超限的配置；正数上限要生效需要共享花费来源，属后续切片。
- 嵌入经 `EmbeddingGateway`。配置了 `--audit-file`、`--audit-url`、`--audit-db` 或 `AUDIT_DATABASE_URL` 时，每次嵌入写一条 `model.embed`；都没配置时不写审计，与其它命令一致。
- 成功：单文件模式 stdout 输出 `{"tenant":"T","source_id":"ID","chunks":N}`；目录模式输出 `{"tenant":"T","sources":S,"chunks":N}`（`sources` 是被摄取的文件数，跳过的空文件不计）。两种模式都退出 0。
- 失败：`RagStoreUnavailable`（扩展缺失、维度不符、驱动或 SQL 错误）、`ModelDenied`（防御性映射：provider 未配置或预算超限；允许清单固定为 `--provider`）与运行期非法参数都退出 1；argparse 层的取值错误（如非法 `--data-class`）退出 2。stderr 只给安全文案或异常类型，不回显 DSN、正文或向量；模型通道的网络与认证错误按 `rag failed: <异常类型>` 输出，不打印栈；未安装 `litellm` extra 时提示 `pip install 'adk-agent[litellm]'`。
- CLI 不做额外授权：`--data-class` 是调用方的自述，使用前必须已获得对应租户与分级的授权。

## `adk-agent rag search --database-url URL --dimensions N --model MODEL --tenant T [--provider litellm] [--subject S] [--query TEXT] [--data-class CLASS ...] [--limit N] [--min-confidence F] [--budget-usd F] [--audit-file PATH | --audit-url URL | --audit-db URL] [--audit-token-env VAR]`

按查询文本检索引用（ADR-0035 的 `PgVectorRagService`）。

- 查询来自 `--query`，不给时读 stdin。空查询退出 1（`empty query`）。
- 检索用 principal 的租户与 `--subject`（缺省 `rag-search`）做 ACL 过滤，`--data-class` 声明调用方持有的数据分级，取值同 `rag ingest`，缺省为空列表。空列表下 `data_classes <@ '{}'` 为真，只命中没有分级的分块；未分级语料因此对声明“无分级”的调用方可见。
- `--limit` 默认 10，必须大于 0，否则退出 1（在读取 stdin 之前校验）。`--min-confidence` 默认 0.5，传给 `RagGuard`；低于阈值的引用与命中提示注入模式的引用都被丢弃。
- `--budget-usd` 与审计语义同 `rag ingest`：查询嵌入同样经 `EmbeddingGateway` 受预算检查并写 `model.embed`。
- 成功：stdout 输出引用 JSON 数组，元素为 `{"source_id","snippet","acl_checked":true,"confidence"}`，退出 0。空结果输出 `[]`。
- 失败：`RagStoreUnavailable`、`ModelDenied` 与运行期非法参数退出 1，argparse 层取值错误退出 2，stdout 不输出数组，空结果与故障不能混淆。

## 入口限流

`console`、`serve-model-gateway`、`serve-tool-gateway` 和 `serve-audit` 接受 `--rate-limit N` 和 `--rate-limit-window SECONDS`（默认 60）。

- 不给 `--rate-limit` 时不限流。`--rate-limit` 必须是大于 0 的整数，`--rate-limit-window` 必须是大于 0 的秒数，否则退出 1。只给 `--rate-limit-window` 也退出 1。
- 计数键是 principal 的 `tenant:subject`；没有 principal 的模式（静态 token、未鉴权）用客户端地址。
- 固定窗口。超过上限返回 429 `{"error":"rate_limited"}`，并带 `Retry-After` 秒数。
- `/healthz` 不限流。暴露 `/metrics` 的服务也豁免 `/metrics`，避免抓取被限流。鉴权在限流之前，没有 token 的请求仍返回 401。
- 计数默认在进程内。设置 `RATE_LIMIT_URL`（`redis://` 或 `rediss://`）后改用 Redis 共享计数，副本间共享一个窗口；未设置时行为不变。
- Redis 不可达时退回进程内计数并记 `adk_rate_limit_backend_errors_total{surface}`，不会因为缓存故障拒绝全部请求。缺少 `redis` 客户端时配置了 URL 的启动会失败并提示安装 `adk-agent[redis]`。
- MCP 的 streamable-http 也支持这两个参数，计数键优先用 OIDC principal，否则用客户端地址；`/healthz` 和 `/metrics` 豁免。A2A 端点只支持静态 token，按客户端地址计数，无豁免路径。
- 拒绝计数见 `metrics.md`。

## `adk-agent releases publish|list|show|verify`（ADR-0057）

把某个带工件的 agent 版本与默认模型、工具/连接器钉和策略快照绑定成一条已签名
`ConfigRelease`。记录与 store 语义见 `release.md`；本命令只写/读 store，不启动
任何进程。

### publish

`adk-agent releases publish --tenant T --id ID --version V
--agent-ref T/AGENT@VERSION (--policy FILE | --no-policy)
[--tool-catalog FILE] [--connectors-dir DIR] [--registry DIR | --registry-url URL]
[--model-config-dir DIR | --model-config-db URL | --no-model-pin]
[--releases-dir DIR | --release-db URL] [--artifact-dir DIR | $ARTIFACT_URL]
[--artifact-keys FILE | $ADK_ARTIFACT_KEYS] [--builder-keys FILE | $ADK_BUILDER_KEYS]
[--audit-file PATH | --audit-url URL | --audit-db URL] [--created-by NAME]
--key FILE --key-id ID`

- `--agent-ref` 的租户段必须等于 `--tenant`，否则退出 1 `release_invalid`。
- release 只接受带工件的 agent。发布时按 ADR-0044 验证工件签名、`in_process`
  构建签名与工件字节；缺信任键、缺工件 store 或验证失败退出 1
  `release_untrusted`，不写记录。`--key`/`--key-id` 是 release 记录的签名密钥，
  它不需要出现在 `--artifact-keys` 中（发布不验自己的公钥）。
- `--artifact-dir` 或 `ARTIFACT_URL` 提供工件字节用于校验；两者都没给时同样
  `release_untrusted`。
- 未配置 release store（flag 与 `RELEASE_DATABASE_URL` 都缺）退出 1
  `release_store_unavailable`；`--agent-ref` 解析不到 agent（含退役版本）退出 1
  `release_not_found`；记录无工件退出 1 `release_invalid`。
- 连接器来源与 `console` 相同：`--connectors-dir` 或 `--registry-url`；都没有视为
  没有连接器来源。`manifest.tool_grants` 非空时至少提供一个工具来源，任何一条授予
  无法按 ADR-0057 §2 解析退出 1 `release_tools_unavailable`；工具目录文件不可
  解析同样按该码处理。注册表、生命周期或连接器后端不可达时同样退出 1，分别按
  `release_store_unavailable` / `release_tools_unavailable` 处理。
- `--policy` 与 `--no-policy` 必须恰好给一个，否则退出 1 `release_invalid`。
- `--model-config-dir`/`--model-config-db` 与 `--no-model-pin` 互斥，否则退出 1
  `release_invalid`。给了模型 store 就读取其默认模型（裸 LiteLLM id 规范成
  `litellm:<id>`）后记录；未给 store 记录环境有效默认模型；`--no-model-pin` 写
  null。release store 的 flag/环境变量规则与 `release.md` 相同。
- `--created-by` 缺省取 `$ADK_CREATED_BY`，再缺省为 `cli`。
- 审计：给了 audit 来源写 `release.publish`（`target` 为
  `<tenant>/<release_id>@<version>`，`args_hash` 覆盖整份记录，只含摘要/计数/结果），
  都不给时只写进程内 sink。
- 成功 stdout 输出 `published TENANT/ID@VERSION DIGEST`，退出 0。同一内容重复发布
  幂等成功并保留第一次的 `created_at`；同 id/version 不同内容退出 1
  `release_conflict`。

### list / show

`adk-agent releases list --tenant T [--releases-dir DIR | --release-db URL]`
输出该租户全部记录的 JSON 数组，按 `(release_id, version)` 排序。

`adk-agent releases show --tenant T --id ID --version V [--releases-dir DIR | --release-db URL]`
输出单条记录 JSON；缺失退出 1 `release_not_found`。

### verify

`adk-agent releases verify --tenant T --id ID --version V
--agent-ref T/AGENT@VERSION (--policy FILE | --no-policy)
[--tool-catalog FILE] [--connectors-dir DIR] [--registry DIR | --registry-url URL]
[--model-config-dir DIR | --model-config-db URL] [--no-model-pin]
[--releases-dir DIR | --release-db URL] [--artifact-dir DIR | $ARTIFACT_URL]
[--artifact-keys FILE | $ADK_ARTIFACT_KEYS] [--builder-keys FILE | $ADK_BUILDER_KEYS]
[--audit-file PATH | --audit-url URL | --audit-db URL] [--created-by NAME]`

- 不接受 `--key`/`--key-id`；store、来源与审计 flag 规则同 publish。`--created-by`
  只用于 `release.verify` 审计的调用方标识。
- `--artifact-keys` 同时是 release 记录的信任键：记录的 `key_id` 必须在该文件里。
  `--no-model-pin` 只为与 publish 参数对称而接受，verify 始终比较记录里的模型钉。
- 读取记录后重算摘要并验证签名，失败 `release_untrusted`；agent/工件缺失或 digest
  不同 `release_not_found`/`release_mismatch`；模型不同 `release_model_mismatch`；
  策略不同 `release_policy_mismatch`；工具/连接器来源缺失
  `release_tools_unavailable`、不同 `release_tools_mismatch`。
- release 策略为空必须显式 `--no-policy`，非空必须给 `--policy`（digest 相等），
  否则 `release_policy_mismatch`。
- 写 `release.verify` 审计；全部一致 stdout 输出 `release verified TENANT/ID@VERSION`
  退出 0，任一不符把错误码逐行写 stderr 并退出 1。

## 守护用例

- `tests/test_new_cli.py::test_new_rejects_unsafe_tenant`
- `tests/test_cli_connectors.py::test_cli_file_flow`
- `tests/test_market_catalog.py::test_market_install_cli_writes_the_gateway_file`
- `tests/test_market_revocations.py::test_market_verify_rejects_a_revoked_package`
- `tests/test_cli_tools.py::test_cli_tools_reject_unsafe_package_ids`
- `tests/test_cli_tools.py::test_cli_tools_reject_an_escaped_tool_file`
- `tests/test_cli_job_limit.py::test_job_assignment_failure_maps_to_cli_unavailable_and_cleans_child`
- `tests/test_cli_route_eval.py::test_cli_route_eval_reports_metrics`
- `tests/test_cli_route_eval.py::test_cli_route_eval_exits_one_when_threshold_missed`
