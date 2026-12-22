# Console HTTP 契约

`GET /`、`GET /healthz`、`GET /auth/config`、`GET /auth/callback` 和 `POST /auth/token` 开放。`--ui vue` 且 `web/dist/assets` 存在时，`/assets/*` 前缀同样开放（静态产物，无敏感信息）。其余 `/api/*` 需要 `Authorization: Bearer <token>`。

鉴权有两种模式。静态 token 模式比较启动时给的单一 token。OIDC 模式验证 JWT，把解析出的 `Principal` 挂到请求上。OIDC 模式下 token 不合法返回 401 `{"error":"unauthorized"}`，签发方不可达返回 503 `{"error":"identity_unavailable"}`。

OIDC 模式下，会话按 principal 的 `subject` 隔离。非 `admin` 身份只能读自己租户的注册表，越权返回 403 `{"error":"tenant_forbidden"}`。策略更新仍由 `policy.update` 的 RBAC 判定，角色来自 token。

## 前端壳（`--ui`）

`console` 命令加 `--ui {legacy,vue}`，默认 `vue`（ADR-0063 S1）。

- `vue`：当 `web/dist/assets` 存在时，`GET /` 与 `GET /auth/callback` 返回 `web/dist/index.html`，`/assets` 挂载 `web/dist/assets`。`/api/*` 路由两种模式相同。
- `legacy`：**已弃用**。仍可用且行为不变：`GET /` 与 `GET /auth/callback` 返回内联 HTML 壳；内联壳的「Ask AI」标签页与面板按 `chat.run` 显示，`POST /api/ask-ai` 的服务端授权不变。显式传 `--ui legacy` 时，进程启动向 stderr 打一次固定警告：legacy 已弃用、默认已是 Vue、移除触发、迁移方式（去掉 `--ui` 或改用 `--ui vue`）。警告不含 token 或配置内容。
- 移除触发：包含本弃用的已发布版本（至少 `0.2.0`）发布，或 ADR-0063 确认日 2026-12-13 起满 90 天，二者先到。S3 后 `--ui legacy` 启动失败（argparse 退出 2）。
- 弃用窗口内，`ui == "vue"` 且 `web/dist/assets` 不存在时记录警告并回落 legacy；警告写明正在回落到已弃用的 legacy 壳、期望路径与移除触发。S3 后同一情况改为启动失败（退出 1），不再回落。
- 库 API `build_console_app(ui=...)` 的 Python 默认值仍是 `legacy`，仅为窗口内的测试与库调用兼容保留；用户可见默认以 `console --ui` 为准。S3 后传 `legacy` 将被拒绝（`ValueError` 或等价专用异常）。
- `vue` 壳保留 legacy 的 `GET /api/live` 自动刷新：总览（`ops.read`）、配额、检索、
  语义层（均 `ops.read`）与模型/默认模型（`model.read`）在对应视图挂载且主体具备能力时
  订阅同一个 SSE 流，收到 `tick` 后重新加载；视图卸载即断开，流断开按 3 秒起步、30 秒
  上限退避重连。无能力时不建立连接，也不新增轮询定时器。`/api/live` 需要 Bearer 头，
  浏览器 `EventSource` 无法携带该头，因此 Vue 与 legacy 一样用 fetch + ReadableStream
  读取，不把 token 放进查询串。
- `vue` 壳在 960px 以下把侧栏收成抽屉；在 640px 以下显示底部四项导航（总览、我的
  任务、审批、更多；前三项按能力显示，「更多」打开侧栏抽屉），表格改为卡片（隐藏
  表头、按行成块、不横向滚动），触控目标不小于 44px。600px 以下继续使用纵向页头、
  单列表单、贴底聊天输入；视口声明 `viewport-fit=cover`。
- 治理分组内按「访问控制 / 审计与合规 / 集成与配额」三个子标题排列；治理列表页在无数据或
  未配置时用带说明的空状态给出前置配置与下一步动作，不显示内部错误串。
- `/` 对没有 `ops.read` 但有 `runs.read` 的主体显示业务待办，而不是运维指标：
  待我审批（`GET /api/approvals`）、未就绪场景（`GET /api/scenarios`）、最近失败
  （`GET /api/runs`）。三个来源各自失败时只把该区块显示为固定提示，不影响其他区块，
  也不回显服务端错误。有 `ops.read` 的主体仍是原运维总览。
- `/tasks`（`runs.read`）是业务语言的任务列表：合并 `GET /api/runs` 与
  `GET /api/approvals`，状态只用「等待审批 / 进行中 / 已完成 / 失败」四词，未知状态
  归入「进行中」；run id、trace id 等技术字段放在折叠区，默认不展开。不新增后端接口。
- Vue 与 legacy 两种壳的 Ask AI/问 AI 入口统一按 `chat.run` 显示；
  `POST /api/ask-ai` 的服务端授权不变。
- `vue` 壳右上角常驻「问 AI」胶囊按钮，只在 `chat.run` 能力下显示，点击进入
  `/ask-ai`；侧栏 Ask AI 入口、命令面板与首页共用的 `/ask-ai` 导航数据、以及
  `/ask-ai` 页面的拒绝态同样以 `chat.run` 为准；侧栏「运行」分组在具备
  `chat.run` 时也渲染。侧栏顶部的「快速搜索… Ctrl K」触发器与全局 Ctrl/Cmd+K
  打开同一个命令面板。
- 命令面板与侧栏共用 `web/src/nav.ts` 的页面数据，只列当前角色有能力的入口。
  输入匹配页面时 Enter 跳转；输入非空自由文本时结果末尾追加「问 AI：<query>」，
  无页面匹配时它是唯一结果，Enter 跳 `/ask-ai?q=<query>`（查询串按 URL 编码）。
  面板保持 dialog/aria-modal、上下键、Enter、Esc、焦点归还，并在打开时锁住背景滚动。
- `/` 的运维总览与业务待办两种分支上方都有 AI 工作台：标题、一句说明、大号输入框
  与 3–4 个建议词。输入精确的页面名或路径时跳该页，否则跳
  `/ask-ai?q=<query>`。原有指标卡、快捷操作、待办与最近活动保留在下方，视觉次之。
- `/ask-ai` 读取 `?q=` 作为输入框预填并聚焦，不自动发送；`q` 只用于前端预填，
  提交仍走 `POST /api/ask-ai` 与既有授权。
- `/chat` 的 Agent 下拉默认「自动路由」（空值）；发送时不带 `agent` 走意图路由，显式选择
  Agent 时带 `agent`；路由歧义/失败在对话日志显示错误与候选 Agent。`/ask-ai` 在结果顶部显示
  `decision` 摘要（路由到的 Agent、澄清候选或未路由原因、`selector`、`model_alias` 与回退标记），
  并保留完整响应 JSON。`/chat` 与 `/ask-ai` 在澄清/未路由结果与收到回复后提供反馈入口，可提交
  `clarify_choice` / `user_correction` / `negative_feedback` 到 `POST /api/routing/feedback`
  （`source` 分别为 `console_chat` / `ask_ai`）。`/semantics` 提供能力绑定查看/导入、路由试算、
  反馈与建议审核、路由 `selector` 设置，写操作按 `semantics.write` 门控；页面顶部提供只读使用
  说明（六步流程、权限说明、可折叠的路由试算示例与能力绑定 JSON 示例，示例按钮只填充试算输入，
  不自动发请求）；`/import` 支持「能力绑定」类型。

## `GET /guide` -> HTML

返回单文件使用手册 `docs/guides/console-ui.html`（`text/html`）。

- 无需鉴权，`legacy` 与 `vue` 两种模式都提供；文件缺失返回 404 `{"error":"guide_not_found"}`。
- 手册自包含：不引用外部脚本、样式或字体，不读取任何存储。
- 侧栏「设置」组有「使用说明」入口，在新标签页打开本页。

## `GET /api/me` -> 能力清单

```json
{
  "tenant": "acme",
  "subject": "console_user",
  "roles": ["operator"],
  "capabilities": ["approvals.decide", "approvals.read", "audit.read", "chat.run"]
}
```

- 鉴权与其他 `/api/*` 相同，缺少或错误的 token 返回 401 `{"error":"unauthorized"}`。
- `capabilities` 由服务端按角色映射计算，映射只在一处定义。同一主体有多个角色时取并集。未知角色只得到基础能力。
- 能力来源：未配置角色定义 store 时用内置角色表（即下文 `operator`/`publisher`/`admin` 三档）；配置了
  `--role-store-dir` 或 `--role-store-db`（env `ROLE_DATABASE_URL`）后改读 store，每个角色取其定义中的能力集合，
  角色定义缺省的能力不会被补上。store 中未定义的角色贡献空集；并集为空时回落基础能力。
- store 读失败时 **fail-closed**：返回基础能力并记录类型级日志，不回落到内置角色表（否则 store 故障期间
  `admin` 仍能管理，违背 fail-closed 方向）。启动时 `console` 会把内置角色幂等写入 store，因此空 store 上
  `admin` 仍可用。
- 有效角色 = token 里的角色 ∪ 该主体在当前租户的用户绑定角色（配置了
  `--user-binding-store-dir|--user-binding-store-db` 时；绑定按 `caller.tenant` 查，请求参数不能指定租户）。
  并集只做加法，不会削减 token 已有角色的能力。绑定 store 读失败时只用 token 角色继续解析（既不放行也不剥夺），
  并记录类型级日志。启动种子对已存在的内置角色只增不减地补齐当前种子新增的能力。
- 基础能力是 `chat.run`、`runs.read`、`sessions.read`。
- 读接口按消费它的面板检查能力：审计 `audit.read`，策略 `policy.read`，注册表与评测 `registry.read`，工具目录 `tools.read`，工具授权 `grants.read`，连接器、连接器申请与凭据 `connectors.read`，对端与远程目录 `peers.read`，总览/配额/RAG/语义 `ops.read`，模型 `model.read`。
- 写接口按操作检查能力：注册表按需加载与卸载 `registry.load`，工具授权申请 `grants.request`、决定 `grants.decide`，连接器/凭据/连接器申请决定 `connectors.manage`，对端/远程目录 `peers.manage`，全局默认模型 `model.write`，术语表导入 `semantics.write`，agent 导入 `registry.publish`，页面一键发布 `registry.compose`。能力检查一律先于请求体解析、配置 404、非法参数 400 与租户检查。
- 运行、计划、trace、会话与聊天接口检查基础能力 `runs.read`、`sessions.read`、`chat.run`。这些能力按现有角色表对每个主体都为真，检查用于未来增加受限角色时的防御；租户可见性仍由既有的租户过滤决定。带显式租户参数的读接口同样能力检查先于租户检查。
- 内置角色表（未配置角色 store 时生效，也是 store 的默认种子定义）包括 `admin`、
  `operator`/`ops`/`approver`、`publisher`/`developer`、`base` 与只读的 `business`。
- `business` 恰好只有 `chat.run`、`runs.read`、`sessions.read`、`approvals.read`、
  `audit.read`；不含任何写能力、管理能力或 `ops.read`。启动种子对已有 store 只增不减，
  因此新增的 `business` 会幂等写入而不改动已有角色。
- `operator`、`ops`、`approver` 加 `approvals.read`、`approvals.decide`、`grants.read`、`audit.read`、`connectors.read`、`peers.read`、`registry.read`、`policy.read`。另含 `model.read`、`semantics.write`、`ops.read`。
- `publisher`、`developer` 加 `registry.read`、`registry.publish`、`registry.compose`、`registry.load`、`eval.read`、`tools.read`、`lifecycle.read`、`grants.read`、`grants.request`、`ops.read`。
- 其余管理能力只由 `admin` 得到，包括 `grants.decide`、`connectors.manage`、`peers.manage`、`policy.write`、`ops.status`。`admin` 隐含全部能力。
- 工具授权的申请与决定分离：有 `grants.request` 的角色可以提交，只有 `admin` 能批准或拒绝；
  面板上的 Approve/Deny 按钮按 `grants.decide` 显示。
- 控制台的前端只按 `capabilities` 显示导航与按钮：侧栏每个入口声明所需能力，缺能力时整项隐藏，分组为空时整组隐藏；入口过滤不参与授权，深链接仍由接口拒绝。每个接口仍各自授权，403 语义不变。能力清单不能替代接口检查。
- 侧栏分「业务」与「管理」两区。业务区固定为场景、对话、审批、记录（审计），
  这些条目的能力要求都在 `business` 角色内；总览仍是管理区的运维视图，ADR-0051 会把它
  改成业务视图后移入业务区。管理区放注册表、运行/计划/会话、工具、连接器、凭据、对端、
  配额、策略、角色、用户、开发与设置，按能力出现；分组的所有显示条件都必须能被组内
  某个入口满足，不出现空分组。
- 无权访问的页面不再只显示空白占位，统一显示
  「无访问权限：需要 <能力> 能力，向管理员申请。」；能力名来自页面自身的门控常量，
  不显示服务端错误细节。
- 能力清单获取失败时按空能力渲染：侧栏只保留无能力约束的入口（设置），各页面按自己的失败提示处理，不阻断接口调用。
- `roles.read`、`roles.manage` 属于管理能力，默认只发给 `admin`。

## `GET /api/security` -> 安全合规聚合

需要 `ops.read`，缺少返回 403 `forbidden`，先于任何读取。返回四块：

```json
{
  "audit": {"backend": "file|http|db|memory|none|unknown", "records": 0, "last_event_at": null,
            "verified": null},
  "keys": {"audit_signing": {"active": "k2", "kids": ["k1", "k2"], "legacy": false},
           "credentials": {"active_key_id": "kek-2", "by_key_id": {"kek-2": 5, "kek-1": 3},
                           "needs_rewrap": 3}},
  "policy": {"version": "v3", "bindings": 4},
  "scans": {"generated_at": "...", "codeql": {"open": 0}, "dependencies": {"vulnerabilities": 0}}
}
```

- `audit.records` 是最近 1000 条窗口内的条数；审计查询失败时为 `null` 并附 `error: "audit_unavailable"`（`last_event_at` 也为 `null`），不把后端故障显示成空审计。`last_event_at` 是最新事件的提交时间。
- 只有 `?verify=1` 才校验审计链：当前仅文件后端支持，返回 `verified: true|false` 与 `checked_records`（校验条数，
  与窗口计数 `records` 区分）；校验超过 10 秒返回 `verified: null, error: "verify_timeout"`，
  链断裂返回 `error: "chain_broken"`，非文件后端返回 `error: "backend_unsupported"`，
  其他校验失败返回 `error: "verify_failed"`，`ADK_AUDIT_KEYRING` 非法返回 `error: "invalid_keyring"`。
  同一文件 60 秒内复用上次结果。
- `keys` 只给 key id、计数与布尔状态，**绝不返回密钥材料**；`needs_rewrap` 是 `secret_key_id` 与当前
  KEK 不同且已有密文的凭据数；未配置凭据 store 或 KEK 时相应字段为 `null` / 空对象。
  凭据 store 读取失败（含非法租户路径）时 `credentials.error` 为 `credential_store_unavailable`。
- `policy` 未配置时为 `null` 字段。
- `scans` 按 `security_report.schema.json` 严格校验：未配置、读不出、不是 JSON 对象、必填字段
  (`generated_at`/`codeql`/`dependencies`) 缺失或类型不符、`generated_at` 为空或仅空白、`notes` 不是字符串、
  出现未定义字段时一律为 `null`；深层嵌套导致解析溢出同样按 `null` 处理。
  `scans.codeql` / `scans.dependencies` 只回传 `open` / `vulnerabilities` 两个计数，其余字段不回显。
- `scans` 来自 `console --security-report PATH` 指向的 JSON（见 `security_report.schema.json`），
  文件缺失或无法解析时为 `null`，不报错。

## 角色与用户管理

需要 `console --role-store-dir|--role-store-db`；用户绑定接口另需
`--user-binding-store-dir|--user-binding-store-db`（env `ROLE_DATABASE_URL` /
`USER_BINDING_DATABASE_URL`）。能力检查一律先于配置检查与请求体解析。

`GET /api/roles`（`roles.read`）-> `{"roles": [{name, capabilities, builtin, description}]}`。
未配置 store 返回 404 `role_store_not_configured`，store 不可用 503 `role_store_unavailable`。

`PUT /api/roles/{name}`（`roles.manage`），请求体 `{"capabilities": [...], "description"?: str}`，
返回角色定义。非法 name/能力名 400 `invalid_role`，store 冲突 409 `role_conflict`，写成功审计
`role.define`（`target` 为角色名）。已存在的角色会被覆盖写（先删后加，新定义生效）。

`DELETE /api/roles/{name}`（`roles.manage`）：不存在 404 `role_not_found`；内置角色（`builtin: true`）
拒绝 409 `builtin_role_immutable`；成功返回 `{"removed": name}` 并审计 `role.remove`。

`GET /api/users`（`roles.read`）-> `{"users": [{tenant, subject, roles}]}`，默认只列调用方租户；
`admin` 可用 `?tenant=` 指定，非 admin 带该参数返回 403 `forbidden`，非法租户 400 `invalid_tenant`。
未配置 store 返回 404 `user_binding_store_not_configured`。

`PUT /api/users/{subject}`（`roles.manage`），请求体 `{"roles": [...]}`，返回
`{tenant, subject, roles}`；非法 400 `invalid_user_binding`，冲突 409 `user_binding_conflict`，
成功审计 `user.bind`（`target` 为 `<tenant>/<subject>`）。已存在的绑定被覆盖写。

`DELETE /api/users/{subject}`（`roles.manage`）：不存在 404 `user_binding_not_found`，
成功返回 `{"removed": subject}` 并审计 `user.unbind`。

## 浏览器登录（PKCE）

配置文件的 `browser` 段（见 `oidc_config.schema.json`）存在时，控制台启用授权码加 PKCE（S256）登录。浏览器用 `/auth/config` 拿公开参数，跳转到授权端点，回调页用 code 和 sessionStorage 里的 verifier 换 token，再把 token 当作后续 `/api/*` 的 bearer token。`token_endpoint` 与 `client_secret_env` 不下发浏览器。

- `GET /auth/config`：没有浏览器配置时返回 `{"enabled": false}`；否则返回 `{enabled: true, client_id, authorization_endpoint, redirect_uri, scopes}`。
- `GET /auth/callback`：返回控制台 HTML，不校验查询参数。
- `POST /auth/token`：请求 `{code, code_verifier, redirect_uri}`。`redirect_uri` 必须与配置一致，verifier 长度 43 到 128。服务端以 `grant_type=authorization_code` 调 token endpoint；成功返回 `{access_token, token_type, expires_in?}`。字段缺失或不是非空字符串返回 400 `{"error":"invalid_request"}`；兑换失败返回 401 `{"error":"oidc_login_failed"}`，不返回上游错误细节；没有配置登录返回 404 `{"error":"oidc_not_configured"}`。

## `GET /metrics` -> `text/plain`

Prometheus 文本格式 0.0.4。和其他 `/api/*` 一样需要 bearer token。

- `adk_agent_runs_total{source,tenant,agent,status}`：agent 运行计数，`status` 是 `ok`、`error` 或 `denied`。
- `adk_agent_run_duration_seconds`：summary，只有 `_sum` 和 `_count`。
- `adk_agent_quota_denials_total{tenant,limit}`：配额拒绝计数，`limit` 是 `max_runs` 或 `max_concurrent`。
- `adk_agent_plan_runs_total{tenant,plan,status}`：计划运行计数，由 `PlanExecutor` 注入同一个注册表时才出现。
- `adk_plan_duration_seconds`：计划耗时 summary。

每个控制台进程各自计数，不做跨副本聚合。MCP 和网关的 `/metrics` 不在本契约内。

## `GET /api/overview` -> 聚合卡片

```json
{"cards": [{"key": "approvals", "label": "待审批", "value": 3, "panel": "approvals"}]}
```

- 返回四张卡片，`key` 顺序固定为 `approvals`、`agents`、`tools`、`grants`。
- 需要 `ops.read` 能力（admin + operator + publisher），缺少返回 403 `forbidden`，先于任何数据读取。
- 每张卡片有 `key` / `label` / `value` / `panel`，`panel` 是深链目标面板 id。
- 仅当调用方具备对应能力（`approvals.read` / `registry.read` / `tools.read` / `grants.read`）且对应 store 已配置时，`value` 才是计数，否则为 `null`。
- store 不可用也返回 `null`，不报错、不泄露细节。

## `GET /api/agents` -> `[{name, description}]`

## `POST /api/chat`

请求：`{agent?, message, session_id?}`
响应：`{session_id, reply, run_id, trace_id, agent}`

需要 `chat.run` 能力，缺少返回 403 `forbidden`，先于请求体解析。

- 显式给出非空字符串 `agent` 时按该 Agent 运行，行为与之前一致，不写 `routing.decision` 审计。
- `agent` 缺省、`null` 或空串时走确定性路由（ADR-0065）：取调用方租户第一个 `ConceptScheme` 与
  `--bindings-dir` / `--bindings-db` 的绑定列表，用 `_caps_for(caller)` 与 OIDC `data_classes` 属性
  （缺省不限制）作为治理上下文调用 `route_decision`。
  - `single` → 用选中 `agent_ref.id` 运行，响应带 `agent`；
  - `clarify` → 409 `{"error":"agent_ambiguous","decision": <RouteDecision>}`；
  - `none` / `fallback` → 400 `{"error":"no_agent_route","decision": <RouteDecision>}`；
  - 路由依赖（术语表或绑定 store）未配置 → 400 `{"error":"agent_required"}`；
  - 路由 store 不可用 → 503 `{"error":"routing_unavailable"}`。
- 路由仍受既有 runtime 查找、策略 `allowed` 与配额约束；拒绝/歧义/无路由不执行 Agent。
- 每次路由决策（含 `clarify` / `none` / `fallback`）写一条 `routing.decision` 审计：`target` 为
  `single:<agent_id>` 或决策类型，`args_hash = hash(utterance)`，`result_hash = hash(RouteDecision JSON)`，
  `agent_ref` 为选中 Agent（无选中时用 `routing@0` 占位）；审计不含消息原文。

租户配额用尽时返回 429 `{"error":"quota_exceeded"}`，并写一条 `agent.run` 的 `denied` 审计，`error_code` 是 `quota_exceeded`。配额在模型调用前检查，超限的请求不会触发模型。配额后端不可用返回 503 `{"error":"quota_unavailable"}`。

可选请求头 `X-Trace-Id`，必须匹配 `^[A-Za-z0-9._-]{1,128}$`。没有合法值时读 `traceparent` 的 trace-id，规则见 `tracing.md`。两者都没有时自动生成。

## `POST /api/chat/stream`

请求同 `/api/chat`。响应 `text/event-stream`。同样需要 `chat.run` 能力，缺少返回 403 `forbidden`，先于请求体解析。缺省 `agent` 时的路由、错误码（400/409/503 JSON，在建流前返回）与 `routing.decision` 审计规则同 `/api/chat`。

- `event: progress`，数据是 `ProgressEvent`（见 `progress_event.schema.json`）。
- `event: done`，数据是 `{session_id, reply, run_id, trace_id, dropped, agent}`，`dropped` 总是存在，`agent` 是实际运行的 Agent 名。
- `event: error`，数据是 `{error}`，文案固定。丢弃过进度时额外带 `dropped`（正整数）。配额用尽时是 `{"error":"quota_exceeded"}`。
- 每条流最多缓冲 `<sse-queue-size>` 条 `progress`。客户端读得慢时丢弃最旧的 `progress`，保留最新的和终结事件。`dropped` 是被丢掉的条数。
- `progress` 事件可能因慢客户端缺失，终结事件 `done` / `error` 不会丢。
- 鉴权和策略检查在建流前完成，拒绝返回普通 JSON 错误。

## `GET /api/approvals` -> `[ApprovalRequest]`

返回待决的人工审批请求，按 `requested_at` 正序。结构见 `approval_request.schema.json`。

- 已过期的请求不返回。`expires_at` 是有效截止时间。请求自带时原样返回；没有时由收件箱用 `requested_at` 加配置的 TTL 推算；两者都没有时为 `null`。
- 需要 `approvals.read` 能力，缺少返回 403 `forbidden`，先于任何存储访问与配置检查。
- 未配置审批目录或审批数据库时返回 404 `approvals_not_configured`。
- 非 `admin` 身份只看到自己租户的请求。
- 请求里的 `input` 是待审内容，只在这里返回给有权限的调用方。
- 收件箱后端在启动时确定。`--approval-db` 或 `$APPROVAL_DATABASE_URL` 使用 Postgres；`--approval-dir` 或 `$ADK_APPROVAL_DIR` 使用目录。显式 flag 优先于环境变量，两个显式 flag 同时给出时控制台退出 1；只有环境变量时 `APPROVAL_DATABASE_URL` 优先。
- 数据库不可达时返回 503 `approval_unavailable`，不返回空列表。

## `POST /api/approvals/{request_id}`

请求：`{approved, reason?}`
响应：`ApprovalDecision`，结构见 `approval_decision.schema.json`。`approver` 是当前 principal 的 `subject`，`decided_at` 由服务端生成。

- 需要 `approvals.decide` 能力，缺少返回 403 `forbidden`，先于请求体与 id 校验。
- 请求 id 必须匹配 `^[A-Za-z0-9._-]{1,128}$`，否则 400 `unsafe_request_id`。
- `approved` 缺失或不是布尔返回 400 `invalid decision`。
- `approved=false` 且 `reason` 为空或仅空白返回 400 `reason_required`，请求保持待决。
- 请求不存在返回 404 `approval_not_found`。
- 已决请求返回 409 `approval_already_decided`，决定不可改写。
- 已过期且未决的请求返回 410 `approval_expired`。
- 非 `admin` 身份决定其他租户的请求返回 403 `tenant_forbidden`。
- 配置了 `--policy` 时按 `approval.decide:<agent_id>` 判定，拒绝返回 403 `policy_denied`。
- 每次成功决定写一条 `approval.decide` 审计，`target` 是请求 id，`approver` 是审批人，`status` 是 `ok` 或 `denied`。审计不含待审 `input`。
- 未配置审批目录或审批数据库时返回 404 `approvals_not_configured`。
- 数据库不可达时返回 503 `approval_unavailable`。

审批页默认用人话卡片显示四行：谁发起（`principal.subject`）、要做什么
（`step_id` 与 `input`）、为什么需要审批（`reason`）、批准后会发生什么（按该步骤继续
执行并写审计）。run id、trace id 与原始参数放在「技术信息」折叠区。拒绝按钮要求一句
原因；前端先拦，服务端返回 `reason_required` 兜底。

## `GET /api/approvals/history?limit=50&status=<status>` -> `[ApprovalHistoryEntry]`

已决与已过期的审批记录，按终结时间倒序。`status` 取 `approved`、`denied`、`expired` 或 `cancelled`，其他值返回 400 `invalid_status`。`limit` 夹在 1 到 200。

```json
{
  "request": {"request_id": "r1", "...": "ApprovalRequest"},
  "decision": {"request_id": "r1", "approved": true, "approver": "alice", "...": "ApprovalDecision"},
  "status": "approved",
  "archived": false,
  "terminal_at": "2026-11-16T10:00:00Z"
}
```

- 需要 `approvals.read` 能力，缺少返回 403 `forbidden`，先于 `status` 校验与存储访问。
- 未配置审批存储返回 404 `approvals_not_configured`；存储不可达返回 503 `approval_unavailable`。
- 非 `admin` 只返回自己租户的记录，租户取 `request.principal.tenant`。`admin` 可看全部租户。
- 包含已归档记录，`archived` 为 true。`terminal_at` 取 `decision.decided_at`；过期记录取 `expires_at`；都没有时取 `requested_at`。
- 没有决定且未过期的待决请求不出现在历史里。
- 读取历史不写审计。

## `GET /api/plans?limit=50` -> `[PlanSummary]`

从当前进程的审计缓冲按 `trace_id` 聚合 `orchestration.run` 事件，按最后事件时间倒序。`limit` 夹在 1 到 200。需要 `runs.read` 能力，缺少返回 403 `forbidden`。

```json
{
  "trace_id": "tr1",
  "plan_id": "flow@1.0.0",
  "agent_id": "flow",
  "tenant": "local",
  "status": "ok",
  "error_code": null,
  "started_at": "2026-11-12T10:00:00Z",
  "last_at": "2026-11-12T10:00:01Z",
  "steps": 3,
  "approvals": 1,
  "latency_ms": 120,
  "cost_usd": 0.001
}
```

- `steps` 和 `approvals` 数同一 trace 的 `orchestration.step` 和 `orchestration.approval` 事件。
- 非 `admin` 身份只看到自己租户的计划。
- 计划历史只覆盖当前控制台进程。

## `GET /api/traces/{trace_id}` -> `{trace_id, root, total_ms, error}`

根是最后一条 `agent.run` 或 `orchestration.run` 事件，`children` 是同一 trace 的其余事件。
需要 `runs.read` 能力，缺少返回 403 `forbidden`，先于 `trace_id` 格式检查。
非 `admin` 身份只能看到自己租户的事件，别的租户的 trace 视为找不到。
找不到根时 `root` 为 `null`，`error` 为 `trace_not_found`。配置了 `--audit-url` 时服务不可用返回 502 `audit_unavailable`。`trace_id` 必须匹配
`^[A-Za-z0-9._-]{1,128}$`。

每个节点在原有字段外带两个瀑布图字段：

- `start_offset_ms`：相对根事件时间戳的起点，整数毫秒；早于根的节点夹为 0。
- `duration_ms`：`latency_ms` 的副本，缺失时为 0。

顶层 `total_ms` 是所有节点 `start_offset_ms + duration_ms` 的最大值。全部节点都没有延迟时，取最晚起点的偏移。

```json
{
  "trace_id": "trace-1",
  "error": null,
  "total_ms": 50,
  "root": {
    "id": "probe@dev", "kind": "agent", "status": "ok",
    "start_offset_ms": 0, "duration_ms": 50,
    "latency_ms": 50, "cost_usd": 0.001, "error_code": null,
    "timestamp": "2026-01-01T00:00:00Z",
    "children": [
      {
        "id": "litellm:deepseek", "kind": "model", "status": "ok",
        "start_offset_ms": 10, "duration_ms": 20,
        "latency_ms": 20, "cost_usd": 0.001, "error_code": null,
        "timestamp": "2026-01-01T00:00:00.010000Z"
      }
    ]
  }
}
```

节点还带下列审计字段，供运行详情下钻使用。事件没有值时可空字段为 `null`。

- `event_id`、`run_id`、`action`、`target`、`tenant`
- `principal`：`{subject, kind}`
- `agent`：`{id, version}`
- `approver`、`args_hash`、`result_hash`、`policy_decision_id`、`policy_version`
- `data_classes`：字符串数组
- `tokens`、`egress`

这些字段只来自审计事件，不包含 prompt、completion 或工具参数原文。

## `GET /api/audit?limit=50` -> `[AuditEvent]`

`limit` 上限 200。事件按时间正序，同一时间戳按 `event_id` 升序，最多返回最近 200 条。
控制台读取窗口与截断顺序统一为 `(timestamp, event_id)`，并通过内部游标分页向前读取，
同一时间戳超过 1000 条时仍能取到契约意义上的最近事件。需要 `audit.read` 能力，缺少返回 403 `forbidden`。非 `admin` 身份只返回自己租户的事件。聊天面板的 Recent audit 区块同样按 `audit.read` 隐藏。配置了 `--audit-url` 时从审计服务读取，服务不可用返回 502 `audit_unavailable`。`--audit-file` 写入的裸事件与链记录都可读取（见 `audit_chain.md`）。

事件结构见 `audit_event.schema.json`。

## `GET /api/quota` -> `QuotaUsage`

```json
{"window_runs": 0, "active_leases": 0, "max_runs": 3, "max_concurrent": null, "window_seconds": 60}
```

- 返回调用方租户的配额用量与策略上限：`window_runs`（窗口内运行数）、`active_leases`（活跃并发租约）、`max_runs` / `max_concurrent` / `window_seconds`（来自该租户的 `QuotaPolicy`）。
- 需要 `ops.read` 能力（admin + operator + publisher），缺少返回 403 `forbidden`，先于配置检查。
- 未配置 `--quota-config` 或租户不在配置里时返回 404 `{"error":"quota_not_configured"}`。
- 配额后端不可用返回 503 `{"error":"quota_unavailable"}`。

## `GET /api/rag` -> RAG 检索摘要

```json
{"recent_retrievals": 3, "last_top_k": 5, "last_returned": 2}
```

- 返回最近审计窗口内 `rag.retrieve` 事件的条数，以及最近一次检索的 `rag_top_k` / `rag_returned`（无事件时 `last_top_k` / `last_returned` 为 `null`）。
- 需要 `ops.read` 能力（admin + operator + publisher），缺少返回 403 `forbidden`，先于审计读取。
- 统计基于最近 200 条审计事件，是窗口摘要，不是全局计数器。审计不可用返回 502 `audit_unavailable`。

## `GET /api/model` -> 模型调用摘要

```json
{"recent_calls": 10, "aliases": ["litellm:gemini-2.5-pro"], "fallbacks": 2}
```

- 返回最近审计窗口内 `model.call` 事件的条数、用到的 `model_alias` 去重集合、`fallback_count` 总和。
- 需要 `model.read` 能力（admin + operator），缺少返回 403 `forbidden`，先于审计读取。
- 统计基于最近 200 条审计事件，是窗口摘要。审计不可用返回 502 `audit_unavailable`。

## `GET /api/model-config` -> `{model}`

```json
{"model": "litellm:deepseek/deepseek-v4-pro"}
```

- 返回当前全局默认模型字符串（`provider:name` 语法，见 ADR-0040）。
- 取值优先级：持久化 store（`--model-config-dir` / `--model-config-db` 配置且非空）> 运行时生效值
  （内存 override > `ADK_AGENT_MODEL` > fallback）。
- 需要 `model.read` 能力（admin + operator），缺少返回 403 `forbidden`。
- 未配置 store 时不报错，回落到运行时生效值。

## `PUT /api/model-config` -> `{model}`

请求：`{"model": "<provider>:<name>"}`。需要 `model.write` 能力（仅 admin），缺少返回 403 `forbidden`。

- 校验 provider 前缀合法（`:` 前段须在 `gemini|litellm|claude|vertex`，无 `:` 按 litellm 接受），
  非法或空返回 400 `invalid_model`。
- 写持久化 store（若配置）+ 更新内存 override（动态生效），并写一条 `model.configure` 审计。
- store 不可用返回 503 `model_config_unavailable`；未配置 store 时仅更新内存 override。
- 控制台按 `--release-ref` 启动时（ADR-0057），先把请求值用无副作用函数规范成
  `effective_default_model()` 形式，再与所有已钉模型比较；不等（或不是全部已钉模型）
  返回 409 `release_model_locked`，`store.put` 与 `set_default_model` 都不执行。
  比较在写 store 与改 override 之前完成，被拒绝的值不会生效。控制台与单 agent
  运行时的迁移步骤见 `docs/guides/release-migration.md`。

## `GET /api/model-providers` -> `{providers}`

返回模型提供方记录数组（ADR-0045，方案 A：只存引用）。需要 `model.read` 能力。
未配置 `--model-providers-dir` 返回 404 `{"error":"model_providers_not_configured"}`。
顶层另有 `key_entry`（布尔），等于 `--model-key-entry` 的开关值。

`ModelProviderRecord` 字段：`provider_id`（安全名，1–64 字符）、`kind`
（`litellm|gemini|claude|vertex`）、`model`、`base_url`（可选）、`secret_ref`（可选，
`secret://tenant/name`）、`enabled`、`updated_at`、`updated_by`。记录不含密钥值。

每个记录另带响应字段 `key_configured`（布尔）与 `key_hint`（掩码字符串或 null）；
密钥录入未开启时固定 `false` / `null`。掩码形如 `sk-…abcd`，不是明文也不是密文。

## `PUT /api/model-providers/{provider_id}/key` -> `{provider_id, key_configured, key_hint}`

只写录入模型密钥（ADR-0045 方案 B）。需要 `model.write`，缺少返回 403 `forbidden`。
密钥明文只在请求体与加密瞬间存在；持久层只存信封密文与掩码。

- 未开启 `console --model-key-entry` 返回 503 `{"error":"model_key_entry_disabled"}`。
- 提供方记录不存在返回 404 `provider_not_found`（先于 key 校验）。
- 密钥后端未配置（无 `ADK_SECRET_KEKS` / `ADK_SECRET_KEKS_FILE`，或
  `ADK_SECRET_BACKEND=vault` 的配置不完整）返回 503 `model_key_entry_unavailable`。
- 请求体 `api_key` 不是字符串、为空或超过 512 字符返回 400 `invalid_key`。
- 成功返回 200 与掩码，并写一条 `model.key.set` 审计：只有 provider_id 与类型。
- 密文写入 `<providers>/keys/<provider_id>.json`，AAD 为 `adk-model-provider:<provider_id>`；
  目录必须在仓库之外，`--model-key-entry` 的启动检查会拒绝仓库内路径。

## `DELETE /api/model-providers/{provider_id}/key` -> `{provider_id, key_configured: false}`

吊销已录入的密钥，幂等；需要 `model.write` 与开启的密钥录入。写 `model.key.revoke` 审计；
后端未配置时仍可删除（不需要解密）。

## `PUT /api/model-providers/{provider_id}` -> `ModelProviderRecord`

新建或覆盖一条提供方记录。需要 `model.write` 能力（仅 admin），缺少返回 403 `forbidden`。

- 请求体：`kind`、`model`、可选 `base_url`、`secret_ref`、`enabled`（默认 true）。
- `provider_id` 不匹配安全名、`kind` 不在枚举、`model` 未通过 `is_valid_model_spec`、
  `secret_ref` 不是 `secret://tenant/name`，都返回 400 `{"error":"invalid_provider"}`。
- 未配置存储返回 404 `model_providers_not_configured`。
- 成功返回 200 与记录，并写一条 `model.configure` 审计：`target` 是 provider_id，
  `provider_kind` 记录类型，`secret_ref` 记录引用键名（均不含密钥值与密文）。
- 存储为文件后端（`--model-providers-dir`）；Postgres 后端不在本切片范围。

## `GET /api/semantics` -> `[ConceptScheme]`

返回当前租户的术语表列表，结构见 ADR-0038 的 `ConceptScheme`。需要 `ops.read` 能力（admin + operator + publisher），缺少返回 403 `forbidden`，先于配置检查。未配置 `--terminology-dir` / `--terminology-db` 返回 404 `{"error":"terminology_not_configured"}`；存储不可用返回 503 `{"error":"terminology_unavailable"}`。

## `POST /api/semantics/route` -> `[RoutedCapability]`

请求：`{scheme_id, text, bindings}`。`bindings` 是 `CapabilityBinding` 数组，由调用方随请求传入。用 `route_request` 做确定性路由回放，返回命中的 `RoutedCapability` 列表（需求 → 概念 → 能力 → 工具）。只做映射，不执行工具。字段缺失或非法返回 400 `invalid_request` / `invalid_binding`，`scheme_id` 不存在返回 404 `scheme_not_found`。

## `POST /api/semantics/decide` -> `RouteDecision`

请求：`{scheme_id, text}`。需要 `chat.run` 能力，缺少返回 403 `forbidden`，先于配置检查与请求体解析。用调用方租户的术语表与 `--bindings-dir` / `--bindings-db` 绑定列表，以及 `_caps_for(caller)` 与 OIDC `data_classes` 属性作为治理上下文调用 `route_decision`，返回 `RouteDecision` JSON 并写 `routing.decision` 审计（规则同 `/api/chat`）。未配置术语表返回 404 `terminology_not_configured`，未配置绑定返回 404 `bindings_not_configured`；store 不可用返回 503 `terminology_unavailable` / `bindings_unavailable`；`scheme_id` 不存在返回 404 `scheme_not_found`。

## `POST /api/import/bindings` -> `[CapabilityBinding]`

请求体是 `CapabilityBinding` JSON 数组。需要 `semantics.write` 能力（admin + operator），缺少返回 403 `forbidden`，先于配置检查与请求体解析。未配置术语表返回 404 `terminology_not_configured`，未配置绑定 store 返回 404 `bindings_not_configured`。校验：结构非法、`agent_ref` 缺失、概念不存在、已加载 Agent 不存在（按 `agent_ref.id` 匹配，版本与 digest 不参与加载侧校验）、或配置了工具目录而 `tool_id` 不在目录中，统一返回 400 `invalid_binding`；空数组合法（清空租户绑定）。校验通过后原子替换调用方租户绑定，返回绑定数组并写一条 `bindings.import` 审计。

## `POST /api/import/terminology` -> `ConceptScheme`

请求体是 `ConceptScheme` JSON。校验后落到调用方租户的术语表 store，返回导入的 `ConceptScheme`，并写一条 `terminology.import` 审计。需要 `semantics.write` 能力（admin + operator），缺少返回 403 `forbidden`，先于配置检查与请求体解析。未配置返回 404 `terminology_not_configured`；结构非法返回 400 `invalid_scheme`。

## `POST /api/import/agent` -> `{id, version}`

请求体是 `AgentManifest` JSON。校验后走 registry publish（manifest-only，不含工件字节），返回 `{id, version}`，并写一条 `agent.import` 审计。需要 `registry.publish` 能力（publisher + admin），缺少返回 403 `forbidden`，先于配置检查与请求体解析。未配置返回 404 `registry_not_configured`；结构非法返回 400 `invalid_manifest`；跨租户且非 admin 返回 403 `tenant_forbidden`。

## `POST /api/ask-ai` -> `{hits, scheme_id, decision, selector_fallback}`

请求：`{text, bindings?}`。自动取第一个术语表：`bindings` 非空时使用请求内绑定，缺省或为空数组且配置了绑定 store 时读取租户绑定列表。返回 `hits`（`route_request` 命中的 `RoutedCapability` 列表）、`scheme_id`、`decision`（带可选模型选择器的 `RouteDecision`，含治理过滤与 `selector`/`model_alias`，调用上下文同 `/api/chat`）与 `selector_fallback`（模型选择器尝试后回退到确定性结果时为 `true`，未调用或模型采纳时为 `false`），并写 `routing.decision` 审计。无术语表返回 `{hits: [], scheme_id: null, decision: <none>, selector_fallback: false}`；`bindings` 结构非法返回 400 `invalid_binding`；绑定 store 不可用返回 503 `bindings_unavailable`。只映射不执行。

语义层绑定 store 由 `--bindings-dir` / `--bindings-db` 配置（互斥，同时给出进程退出 1），分别使用文件与 Postgres 后端。

## `GET /api/bindings` -> `[CapabilityBinding]`

返回当前租户能力绑定列表。需要 `ops.read` 能力，缺少返回 403 `forbidden`，先于配置检查。
未配置 `--bindings-dir` / `--bindings-db` 返回 404 `bindings_not_configured`；存储不可用返回 503
`bindings_unavailable`。

## 路由反馈（ADR-0066）

控制台以 `--routing-feedback-dir` / `--routing-feedback-db`（互斥，同时给出进程退出 1）配置
`RoutingFeedbackStore`。

### `POST /api/routing/feedback` -> `RoutingFeedbackSignal`

需要 `chat.run` 能力，缺少返回 403 `forbidden`，先于配置检查与请求体解析。请求体允许字段：
`utterance`（必填）、`kind`（必填）、`source`、`chosen_agent`、`expected_agent`、
`decision_snapshot`、`data_class`；`tenant`、`signal_id`、`created_at`、`review_status` 由服务端
生成，出现未知字段返回 400 `invalid_request`，模型校验失败返回 400 `invalid_feedback`。未配置反馈
store 返回 404 `routing_feedback_not_configured`，存储不可用返回 503 `routing_feedback_unavailable`。
写入前按 `FEEDBACK_RETENTION_DAYS = 90` 惰性清理调用方租户过期反馈；成功后返回信号 JSON 并写一条
`routing.feedback` 审计（`target` 为 kind，`args_hash = hash(utterance)`，
`result_hash = hash(signal JSON)`，`data_classes = [signal.data_class]`）。

### `GET /api/routing/feedback` -> `[RoutingFeedbackSignal]`

需要 `semantics.write` 能力，缺少返回 403 `forbidden`，先于配置检查。可选查询参数
`status=pending|accepted|rejected`，非法值返回 400 `invalid_request`；按写入顺序返回调用方租户的
反馈列表。未配置反馈 store 返回 404 `routing_feedback_not_configured`，存储不可用返回 503
`routing_feedback_unavailable`。

### 路由建议（SLICE-411）

控制台以 `--routing-suggestions-dir` / `--routing-suggestions-db`（互斥）配置
`RoutingSuggestionStore`，以 `--routing-eval-dir` 配置 `FileRoutingEvalSetStore`。以下端点均需要
`semantics.write` 能力，缺少返回 403 `forbidden`，先于配置检查与请求体解析：

- `POST /api/routing/suggestions/aggregate` -> `[RoutingSuggestion]`：读取租户反馈（需要反馈 store），
  对 `clarify_choice` / `user_correction` 且带 `chosen_agent` 或 `expected_agent` 的信号生成
  `add_eval_case`（id=`fb-<signal_id>`、utterance、expected_agent），按 kind+payload 去重并合并
  evidence signal ids；不修改语义资产。反馈/建议 store 未配置 404、不可用 503。
- `GET /api/routing/suggestions?status=pending|accepted|rejected` -> `[RoutingSuggestion]`：按写入
  顺序返回；非法状态 400 `invalid_request`；未配置 404、不可用 503。
- `POST /api/routing/suggestions/{suggestion_id}/decide`：body `{"decision": "accept"|"reject",
  "note"?: str}`，返回更新后的建议。`suggestion_not_found` 404、`suggestion_not_pending` 409。
  拒绝只记录状态/审核人/时间/理由；采纳按 kind 通过既有存储落库：`add_label` 写术语表
  （重复标签 409 `label_exists`，scheme/concept 缺失 404 `scheme_not_found` / `concept_not_found`），
  `add_binding`/`update_binding` 写绑定 store（重复/缺失 409 `binding_exists` / 404
  `binding_not_found`），`add_eval_case` 写 `tenant-feedback` 评估集新版本（重复 case 409
  `eval_case_exists`）。采纳/拒绝均写 `routing.suggestion.review` 审计（`target=<decision>:<kind>`，
  `args_hash=hash(请求体)`，`result_hash=hash(建议 JSON)`）。

### 路由配置与模型选择器（SLICE-412）

控制台以 `--routing-config-dir` / `--routing-config-db`（互斥，同时给出进程退出 1）配置
`RoutingConfigStore`，以 `--routing-selector-model SPEC`（`litellm:MODEL` 或裸 `MODEL`）启用
`ModelRouteSelector`（复用既有 `LiteLlmProvider` 通道、`ModelPolicy(provider_allowlist=["litellm"],
budget_usd=...)`、`PolicyModelGateway` 与进程内 `BudgetTracker` 按租户预算上限及 `model.call` 审计，
单次超时 3 秒）。`--routing-selector-budget-usd FLOAT` 设置每个租户的预算上限，默认 `0.05`；非正数
或非法 `--routing-selector-model` 规格在启动时退出 1。

- `GET /api/routing/config` -> `RoutingConfig`：需要 `ops.read`，缺少返回 403 `forbidden`，先于配置
  检查；未配置 `--routing-config-dir` / `--routing-config-db` 返回 404 `routing_config_not_configured`，
  存储不可用返回 503 `routing_config_unavailable`。未保存过返回缺省 `{"selector":"off"}`。
- `PUT /api/routing/config`：需要 `semantics.write`，缺少返回 403 `forbidden`，先于配置检查与请求体
  解析；body 为 `RoutingConfig` JSON（仅 `selector`：`off` / `clarify_only`），非对象或未知字段
  400 `invalid_request`，非法取值 400 `invalid_routing_config`；未配置/不可用错误码同上；成功后返回
  配置 JSON 并写 `routing.config.update` 审计（`target=selector:<selector>`，
  `args_hash=hash(请求体)`，`result_hash=hash(配置 JSON)`）。

路由行为：`/api/chat`、`/api/chat/stream`、`/api/semantics/decide`、`/api/ask-ai` 共用带选择器的
路由入口。仅当租户配置为 `clarify_only`、注入了 `--routing-selector-model` 且确定性结果为
`clarify` 或 `none` 时调用选择器；`off`、未配置、确定性 `single`/`fallback` 或配置 store 读取失败
时不调用，结果与第一阶段一致。返回与错误响应中的 `decision` 携带 `selector` 与 `model_alias`；
`routing.decision` 审计的 `result_hash` 覆盖含 `selector` 的完整决策 JSON，模型尝试后回退记
`model_alias` 与 `fallback_count=1`，模型采纳记 `model_alias`；模型调用另写 `model.call` 审计。

## `GET /api/live` -> `text/event-stream`

SSE 流，每 5 秒推一个 `tick` 事件（`event: tick`，`data: {"ts": <iso 时间戳>}`），客户端断开即停止。tick 只含时间戳，不含业务数据；业务数据仍由各 `/api/*` 按能力查询。

- 需要与其他 `/api/*` 相同的 Bearer 鉴权，缺少或错误 token 返回 401；不提供查询串 token。
- `vue` 与 `legacy` 两种壳都在具备对应能力时订阅：总览、配额、检索、语义层按
  `ops.read`，模型与默认模型按 `model.read`。收到 `tick` 后只重新调用这些面板已有的
  `/api/*` 读取，不做增量协议。
- 客户端在流结束后重连；Vue 的共享 composable 用 3 秒起步、30 秒上限的退避，
  组件卸载时中止连接并清理定时器。`EventSource` 不能携带 `Authorization` 头，
  因此两种壳都用 fetch + ReadableStream 读取本端点。

## `GET /api/policy` -> `AccessPolicy`

返回当前访问策略，结构见 `access_policy.schema.json`。仅在配置了 `--policy` 时存在。

- 需要 `policy.read` 能力，缺少返回 403 `forbidden`。
- 未配置策略文件时返回 404。
- `PUT /api/policy` 不走能力清单，仍由 `policy.update` 的 RBAC 判定；拒绝返回 403 `policy_denied`。
- 控制台按 `--release-ref` 启动时（ADR-0057），`PUT /api/policy` 在 RBAC 之后、落盘与
  热替换之前比较新策略的 `canonical_digest` 与所有已钉 `policy_digest`；不等返回
  409 `release_policy_locked`，store 与运行时策略都不改变。release 策略为空时控制台
  没有 `--policy`，因此该端点不存在。

## `GET /api/tenants` -> `[str]`

返回注册表里已发布租户的目录名，按字典序。注册表根目录不存在时返回空数组。非 `admin` 身份只返回自己的租户名。

未配置注册表时返回 404 `{"error":"registry_not_configured"}`。

## `GET /api/registry?tenant=<name>` -> `[RegistryEntry]`

返回该租户的已发布版本与远端目录记录。`tenant` 缺失时用当前 principal 的租户。需要 `registry.read` 能力，缺少返回 403 `forbidden`；能力检查先于租户参数检查。本地条目按 `(id, version)` 排序，远端条目按 `id` 排序；混合视图按 `id` 排序，同 `id` 时 `local` 在前。

```json
{
  "tenant": "team-a",
  "id": "support-bot",
  "source": "local",
  "version": "1.0.0",
  "digest": "sha256:...",
  "description": "support",
  "published_at": "2026-11-12T10:00:00Z",
  "has_eval_report": true,
  "manifest": {},
  "artifact": {"digest": "sha256:...", "size": 450, "key_id": "publisher-1", "status": "verified"},
  "lifecycle": {"status": "published", "changed_at": null, "changed_by": null, "reason": ""}
}
```

远端条目（ADR-0015）形状不同，`source` 为 `remote`：

```json
{
  "tenant": "team-a",
  "id": "crm-bot",
  "source": "remote",
  "peer_id": "crm",
  "label": "CRM bot",
  "agent_card_url": "https://crm.example.com/.well-known/agent-card.json",
  "enabled": true,
  "trust": {
    "status": "pinned",
    "card_digest": "sha256:...",
    "observed_digest": null,
    "checked_at": "2026-11-14T09:30:00Z"
  }
}
```

远端条目没有 `version`、`digest`、`published_at`、`manifest`、`artifact` 与 `lifecycle`。`trust.status` 为 `pinned`、`changed` 或 `unreachable`；后两种仍返回，由界面显示警告。停用的远端条目也返回，`enabled` 为 `false`。

`lifecycle` 是 ADR-0010 的状态；没有状态行时是默认的 `published`。`artifact` 为 `null` 表示该版本没有工件。`status` 是 `verified`、`untrusted`、`unknown`（控制台没有配置可信密钥）或 `unsigned`（工件没有签名）。

- 非法租户返回 400 `unsafe_tenant`。
- 非 `admin` 身份请求其他租户返回 403 `tenant_forbidden`。
- 记录损坏返回 500 `registry_corrupt`，响应不含文件路径。
- 生命周期存储不可用返回 503 `lifecycle_unavailable`。
- 远端存储不可用返回 503 `remote_agent_store_unavailable`。
- 注册表与远端目录都未配置返回 404 `registry_not_configured`；只配置其一则只返回该来源的条目。

## `GET /api/registry/{tenant}/{id}/{version}/eval` -> `EvalReport`

返回该版本的评测报告，结构见 `eval_report.schema.json`。

- 需要 `registry.read` 能力，缺少返回 403 `forbidden`。
- 非 `admin` 身份请求其他租户返回 403 `tenant_forbidden`。
- 没有报告返回 404 `eval_report_not_found`。
- 非法路径分量返回 400 `unsafe_tenant`。
- 未配置注册表返回 404 `registry_not_configured`。

## `POST /api/registry/load` -> `{"name", "version", "loaded"}`

按需把一个已发布版本加载成聊天目标。`in_process` 记录在控制台进程内执行；
`sandboxed` 记录返回沙箱代理，每次调用起一个子进程，见 `sandbox.md`。

```json
{"tenant": "team-a", "id": "support-bot", "version": "1.0.0"}
```

成功返回 200 `{"name": "support-bot", "version": "1.0.0", "loaded": true}`。同名 agent 已在控制台加载时返回 200 且 `loaded=false`，不切换版本。

- 需要 `registry.load` 能力，缺少返回 403 `forbidden`，先于请求体解析与配置检查。
- 控制台按 `--release-ref` 启动时（ADR-0057），只接受被某个 release 钉住的
  `tenant/id@version`，其余返回 403 `release_pinned`；已钉 ref 仍比较
  `record.digest`/`artifact.digest` 与 release 的 `agent_ref`，不同返回 409
  `release_mismatch`。
- 需要注册表、工件存储和可信公钥。缺注册表返回 404 `registry_not_configured`，缺存储返回 503 `artifact_store_unavailable`，缺公钥返回 503 `artifact_trust_unavailable`。
- 请求体不是 JSON 或字段不合法返回 400 `invalid_request`。
- 非 `admin` 身份加载其他租户返回 403 `tenant_forbidden`。
- 版本不存在返回 404 `not_found`。
- 该版本没有工件返回 409 `artifact_missing`；签名缺失或不可信返回 409 `artifact_untrusted`。
- `in_process`（含未声明 `execution_tier` 的历史记录）还要求控制台配置了构建信任集
  （`--builder-keys` 或 `ADK_BUILDER_KEYS`，ADR-0044）。缺少返回 503 `builder_trust_unavailable`，
  构建签名缺失或不可信返回 409 `artifact_untrusted`；两种情况都不载入、不执行。`sandboxed`
  记录不要求构建签名。
- 加载前比较工件内 `manifest.json` 与记录 manifest；不一致或字节缺失返回 500 `load_failed`。
- 记录声明 `sandboxed` 而控制台没有 agent 沙箱后端时返回 409 `sandbox_unavailable`（ADR-0024）。
- 记录声明 `sandboxed` 且声明了工具授权、而进程沙箱没有工具执行器时返回 409 `tool_mediation_unavailable`。
- 同名 agent 已按另一版本按需加载返回 409 `name_conflict`。
- 版本已退役返回 409 `version_retired`；`deprecated` 版本仍可加载。
- 已加载数量达到 `--max-loaded-agents` 返回 409 `load_limit`。
- 工件无法加载成同名 ADK agent 返回 500 `load_failed`。
- 生命周期存储不可用返回 503 `lifecycle_unavailable`。
- 成功加载写一条 `agent.load` 审计，`status=ok`，`target` 是 agent 名，`tenant` 是调用方的租户（审计事件要求租户等于 principal 的租户）。

## `GET /api/compose/templates` -> `{configured, templates}`

列出组合模板与参数（结构与 `compose.md` 的 `TemplateInfo` 相同），并报告控制台是否配置了发布密钥。

```json
{
  "configured": true,
  "templates": [
    {
      "template_id": "single-llm",
      "description": "Single LlmAgent with optional built-in ping tool",
      "parameters": [
        {"name": "name", "description": "agent id, ADK-safe", "required": true, "default": null}
      ],
      "tools": ["ping"]
    }
  ]
}
```

- 需要 `registry.publish` 能力，缺少返回 403 `forbidden`，先于其他检查。
- `configured` 为 `true` 仅当四个 compose 密钥参数都已提供（见 `cli.md`）。模板与预览不签名，未配置时仍可用。

## `POST /api/compose/preview` -> `{manifest, agent_py, artifact_digest}`

用 `single-llm` 模板渲染一次发布内容，不签名、不写注册表。

```json
{
  "template_id": "single-llm",
  "name": "support-bot",
  "version": "1.0.0",
  "tenant": "team-a",
  "owner": "team-a",
  "description": "support",
  "instruction": "You are helpful.",
  "tools": ["ping"],
  "data_classes": ["internal"]
}
```

```json
{
  "manifest": {"id": "support-bot", "version": "1.0.0"},
  "agent_py": "\"\"\"ADK agent generated from the single-llm template.\"\"\"\n...",
  "artifact_digest": "sha256:...",
  "size": 812
}
```

- 需要 `registry.publish` 能力，缺少返回 403 `forbidden`，先于请求体解析。
- 请求体不是 JSON 对象、字段类型不对、未知字段、未知或非法模板、非法参数、超过长度上限、渲染后工件超过 8 MiB 都返回 400 `compose_invalid`。错误体只有固定码，不回显异常原文。
- 长度上限（字符）：`template_id` 64，`name` 64，`version`/`tenant` 256，`owner`/`description` 2000，`instruction` 4000；`tools` 与 `data_classes` 各最多 16 项。`name`、`version`、`tenant` 另受 manifest 安全名模式约束。
- 非 `admin` 身份的 `tenant` 必须等于调用方租户，否则返回 403 `tenant_forbidden`。
- `artifact_digest` 与发布时写入注册表的工件 digest 相同；同参数同模板结果确定。
- 不需要签名密钥；不存在的 `template_id` 返回 400 `compose_invalid`，不返回 404。

## `POST /api/compose` -> `{tenant, id, version, digest, artifact_digest}`

用控制台专用密钥签名、发布并入库一个模板实例。请求体与预览相同。

```json
{
  "tenant": "team-a",
  "id": "support-bot",
  "version": "1.0.0",
  "digest": "sha256:...",
  "artifact_digest": "sha256:..."
}
```

- 需要 `registry.compose` 能力，缺少返回 403 `forbidden`，先于密钥与请求体检查。
- 未配置四个 compose 密钥参数时返回 404 `compose_not_configured`，不读取请求体。
- 未配置注册表返回 404 `registry_not_configured`。
- 请求体校验与预览相同：非法输入 400 `compose_invalid`，跨租户 403 `tenant_forbidden`。
- 既没有工件存储、注册表也不支持上传时返回 503 `artifact_store_unavailable`；工件存储写入失败同样返回该码。工件目的地检查在请求体校验之后。
- 同版本已发布不同内容返回 409 `registry_conflict`；注册表不可达返回 503 `registry_unavailable`。模板实例不带评测套件，评测门禁恒通过（与 CLI `compose` 一致）。
- 成功写一条 `agent.compose` 审计：`template_id` 为新字段，`agent_ref` 带 manifest digest 与 artifact digest，`target` 是 agent id，`tenant` 是调用方租户；不记录指令原文。
- 响应不回显私钥、宿主路径或注册表内部错误。

## `GET /api/tools?tenant=<name>` -> `[ToolEntry]`

只读工具目录。每个条目附带该租户已发布版本里引用它的 agent。需要 `tools.read` 能力，缺少返回 403 `forbidden`；能力检查先于租户参数检查。

```json
{
  "tool_id": "crm.read",
  "description": "read a CRM record",
  "source": "function",
  "data_classes": ["internal"],
  "requires_approval": false,
  "risk_level": "L1",
  "write": false,
  "idempotency_required": null,
  "requires_idempotency": false,
  "delegation": "service",
  "input_schema": {"type": "object", "properties": {"id": {"type": "string"}}},
  "version": "1",
  "owner": "integration-team",
  "timeout_seconds": 10.0,
  "tenant": null,
  "granted_agents": [{"id": "support-bot", "version": "1.0.0"}]
}
```

- 治理字段：`risk_level`、`write`、`idempotency_required`（原始声明）、
  `requires_idempotency`（有效值：L3/L4 恒为真；否则显式 `idempotency_required`
  优先，未声明时回落到 `write`）、`delegation`、`input_schema`、`version`、`owner`、
  `timeout_seconds`。连接器条目的 `timeout_seconds` 取连接器定义，
  `version`/`owner`/`input_schema` 取默认值。这些字段只用于展示，不改变执行语义。
- 目录由 `console --tool-catalog FILE` 和已配置的连接器存储共同提供。两者都未配置返回 404 `tool_catalog_not_configured`。
- `tenant` 为 `null` 的条目对所有租户可见；其他条目只在同名租户出现。
- `tenant` 缺失时用当前 principal 的租户。非 `admin` 身份请求其他租户返回 403 `tenant_forbidden`。
- 连接器条目只来自已启用的连接器，与工具网关暴露的范围一致。`source` 为 `connector`，`tool_id` 等于 `connector_id`，`description` 为 `<kind> connector to <base_url>`，`data_classes` 取连接器定义，`requires_approval` 为 `false`，`tenant` 取连接器租户（全局连接器为 `null`）。
- 同一 `tool_id` 同时出现在静态目录和连接器存储时，静态条目优先，连接器条目被跳过。
- 连接器存储不可达返回 503 `connector_store_unavailable`。
- `granted_agents` 来自该租户注册表记录中 `manifest.tool_grants` 的同名工具，按 `(id, version)` 排序。没有注册表时为空列表；注册表损坏返回 500 `registry_corrupt`。
- 结果按 `tool_id` 排序。

## 市场目录（ADR-0059）

启动参数 `--market-catalog DIR|URL` 与 `--market-keys FILE`（回退
`ADK_MARKET_KEYS`）启用市场面。二者是启动配置，不在页面里编辑。目录只用于
浏览与安装连接器包；安装还需要 `--connectors-dir`（`FileConnectorStore`），
`--registry-url` 存储不支持安装。

### `GET /api/market/catalog` -> `{catalog_id, generated_at, entries}`

需要 `connectors.read`。服务端用启动时的信任键验签目录后才返回条目：

```json
{
  "catalog_id": "official",
  "generated_at": "2026-12-07T10:00:00Z",
  "entries": [
    {
      "id": "connector.sap.material",
      "kind": "connector",
      "version": "1.0.0",
      "owner": "ADK First Party",
      "summary": "SAP material master, read-only",
      "platform": {"min": "0.1.0", "max": "0.2.0"},
      "permissions": {"read_only": true},
      "data_classes": ["internal"],
      "risk_level": "L2"
    }
  ]
}
```

- 条目不回传 `package_path`、`package_digest`、签名或信任键。
- 服务端按 ADR-0061 自动发现同级撤销列表：本地目录取
  `<catalog>/revocations.json`（目录参数指向 `index.json` 时取同目录），URL 目录取
  索引 URL 同级的 `revocations.json`；用 `catalogs[catalog_id]` 组内的目录键验签。
  已撤销的 `(id, version)` 条目不返回；撤销条目的 `package_digest` 与目录条目不一致
  时整体失败，不静默放行。
- 撤销文件不存在（本地 `FileNotFoundError`、HTTP 404）视为“没有撤销数据”，目录
  照常返回。文件存在但读取、解析或验签失败时 fail-closed，不返回任何条目，按上表
  映射 `market_*` 码。
- 未配置目录或信任键返回 404 `market_not_configured`。
- 目录读取或验签失败返回 `{"error": "<market_* 码>"}`，状态按下表：
  `market_invalid`/`market_unsafe` 400、`market_untrusted` 403、
  `market_mismatch` 409、`market_revoked` 409、`market_limit` 413、
  `market_unavailable` 502。错误不回显资产内容。
- 安装锁错误（ADR-0062）按同一张表映射：`market_lock_timeout` 409（可稍后
  重试）、`market_lock_unavailable` 503（平台/文件系统不支持）。
- 多写者检测只写服务端日志：`market.state_multi_writer`（不同 host）与
  `market.state_meta_mismatch`（状态摘要不一致）。它们不改变安装结果、不写审计
  成功事件、不是安全边界；控制台不因它们返回错误。

### `POST /api/market/install` -> `{id, version, connector_id}`

需要 `connectors.manage`。请求体：

```json
{"id": "connector.sap.material", "version": "1.0.0", "force": false, "allow_downgrade": false}
```

- `id` 必填；`version` 省略时取目录内该 id 的最高 semver。
- 包只从已验签目录读取并重新校验（摘要、发布者签名、一致性与平台）；
  请求体不能指定包路径或来源。
- 只接受 `kind=connector`，装到 `--connectors-dir`；写入的 `connector_id` 等于
  包 id，默认 disabled，不注册工具、不启用连接器。
- 选择条目、读取包并完成摘要/发布者签名/一致性与平台校验之后、写入之前，服务端用
  同一份同级撤销列表检查目标 `(id, version)` 与包摘要。命中返回 409
  `market_revoked`，错误体为 `{"error": "market_revoked"}`；`force` 与
  `allow_downgrade` 都不能绕过。失败不写连接器文件，也不更新
  `.market/installed.json`，已安装的版本与状态保持不变。
- 省略 `version` 时先选最高 semver 再做撤销检查；最高版本被撤销时返回 409
  `market_revoked`，不静默安装较旧的未撤销版本。
- 撤销文件缺失按“没有撤销数据”处理；文件存在但无效、签名不受信任、`catalog_id`
  或摘要不匹配、超限或不可读时按上表 fail-closed，且不写入任何内容。
- 成功返回 201 与 `{id, version, connector_id}`，并写审计事件
  `action=market.install`、`target=<catalog_id>/<id>@<version>`、
  `status=ok`。失败不写成功事件。
- 未配置市场返回 404 `market_not_configured`；没有本地连接器目录返回 400
  `market_install_requires_file_store`；请求体非法返回 400 `invalid_request`；
  市场类错误按上表映射；目标已存在且未给 `force` 返回 400 `market_invalid`。
- 安装与 CLI 共用 `install_market_package` 的同一把目标目录锁（ADR-0062）：
  同一 30 秒预算内拿不到锁返回 409 `market_lock_timeout`；平台/文件系统不支持
  advisory lock 或锁文件创建/写入因权限失败（`EACCES`/`EPERM`）返回 503
  `market_lock_unavailable`。都不写连接器文件或 `.market/installed.json`，也不写
  `market.install` 成功事件。多副本部署约束见 `docs/contracts/market.md`：
  只在一个管理副本开放安装，网关只读挂载安装目录。
- 能力检查先于请求体解析与配置检查。

## `GET /api/connector-examples` -> `[ConnectorExample]`

内置连接器示例目录。需要 `connectors.read` 能力；不要求配置连接器存储。

```json
{
  "name": "sap-purchase-orders.json",
  "kind": "openapi",
  "connector_id": "sap",
  "title": "SAP Purchase Orders (illustrative)",
  "description": "…",
  "illustrative": true,
  "importable": true,
  "server": "https://sap.example.internal/…",
  "transport": null,
  "risk_level": "L2",
  "tools": [
    {
      "tool_id": "sap.listPurchaseOrders",
      "risk_level": "L2",
      "data_classes": ["internal"],
      "write": false,
      "requires_approval": false
    }
  ],
  "note": "",
  "fields": null
}
```

- 示例来自仓库 `examples/connectors/`；安装包里是 `adk_agent/connector_examples/`。OpenAPI
  文档的 `x-connector-id` 决定 `connector_id`。
- `illustrative` 为真表示该文档描述里含 `not a vendor-certified`；MCP 记录恒为真。
- `importable` 只对 OpenAPI 为真；MCP 条目展示 `transport`/`risk_level`，控制台放行时
  可把 `fields` 填入登记表单，否则显示 CLI 提示。
- `fields` 只对 MCP 示例非空，是可直接填入登记表单的字段：`connector_id`、`tenant`、
  `mcp_transport`、`base_url`、`mcp_command`、`mcp_args`、`data_classes`、
  `risk_level`、`auth_ref`。OpenAPI 示例为 `null`。
- 目录不可读返回 500 `examples_unavailable`。

## `POST /api/connectors/import-openapi`

需要 `connectors.manage`；未配置连接器存储返回 404 `connectors_not_configured`。

请求体：

| 字段 | 必需 | 说明 |
| --- | --- | --- |
| `example` | 是 | 内置示例文件名，例如 `sap-purchase-orders.json` |
| `tenant` | 否 | 缺省为调用方租户；非 admin 指定其他租户 403 `tenant_forbidden` |
| `base_url` | 否 | 覆盖示例的 `servers[0].url` |
| `dry_run` | 否 | 布尔；为真只返回预览，不写存储、不写审计；非布尔 400 `invalid_request` |

- 未知示例 404 `example_not_found`；示例名按目录精确匹配，不接受路径。
- MCP 示例 400 `example_not_importable`；示例无法导入 400 `invalid_connector`。
- 响应 `{connector, tools, skipped, dry_run}`；成功导入 201 并写 `connector.register`
  审计，`connector` 是存储中的记录（同定义重发时包含原有的启用状态）。
- 同 id 同定义重发 201（幂等），不同定义 409 `connector_conflict`，工具 id 与其他
  连接器冲突 409 `tool_id_conflict`。
- 配置了凭据存储时沿用 `credential_unbound` 检查；内置示例本身没有 `auth_ref`。

## `GET /api/connectors/mcp-config`

返回控制台对 MCP 登记的放行状态。需要 `connectors.manage`，缺少返回 403 `forbidden`。

```json
{"stdio_enabled": true, "allowed_commands": ["npx"], "risk_floor": "L3"}
```

- `stdio_enabled` 对应控制台启动参数 `--allow-mcp-stdio`，默认 `false`。
- `allowed_commands` 是 `--mcp-allow-command` 的去重排序列表；空列表表示一个命令都不放行。
- `risk_floor` 固定 `L3`，是 stdio 连接器可接受的最低风险。
- 不依赖连接器存储；未配置存储也返回 200。
- 表单只在 `stdio_enabled` 为真且命令在 `allowed_commands` 中时允许提交 stdio；服务端
  仍独立校验，不依赖表单。

## `GET /api/connectors?tenant=<name>` -> `[ConnectorSpec]`

只读连接器列表，按 `connector_id` 排序。全局连接器（`tenant` 为 `null`）对所有租户可见。

- 需要 `connectors.read` 能力，缺少返回 403 `forbidden`；能力检查先于租户参数检查。
- 由 `console --connectors-dir DIR`（文件存储）或已有的 `--registry-url`（控制面）提供；都未配置时返回 404 `connectors_not_configured`。
- `tenant` 缺失时用当前 principal 的租户；非 `admin` 跨租户 403 `tenant_forbidden`。
- 存储不可达返回 503 `connector_store_unavailable`。

## `POST /api/connectors` -> `ConnectorSpec`

```json
{
  "connector_id": "crm",
  "tenant": "acme",
  "kind": "http",
  "base_url": "https://crm.example.com",
  "auth_ref": "secret://crm/token",
  "methods": ["GET"],
  "path_prefixes": ["/v1/crm/"],
  "data_classes": ["internal"],
  "timeout_seconds": 10,
  "max_response_bytes": 1048576
}
```

- 需要 `connectors.manage` 能力（仅 admin），缺少返回 403 `forbidden`，先于配置检查。
- 请求体不是 JSON 或不是对象 400 `invalid_request`；`ConnectorSpec` 校验失败 400 `invalid_connector`。
- 同 id 同定义重发 201，幂等；不同定义 409 `connector_conflict`。
- 成功 201，写 `connector.register` 审计，`target` 是 `<tenant>/<id>` 或 `global/<id>`。
- 配置了凭据存储时，`auth_ref` 是两段租户引用且没有同租户启用绑定时 400 `credential_unbound`；全局连接器不得使用两段租户引用，同样返回 400 `credential_unbound`。
- 未配置存储 404 `connectors_not_configured`；存储不可达 503 `connector_store_unavailable`。

MCP 登记也用这个端点，请求体是 `ConnectorSpec` 加一个可选信封字段 `confirm_stdio`：

```json
{
  "connector_id": "mcp-files",
  "tenant": "local",
  "kind": "mcp",
  "base_url": "stdio://files",
  "mcp_transport": "stdio",
  "mcp_command": "npx",
  "mcp_args": ["-y", "@modelcontextprotocol/server-filesystem", "/srv/adk-data"],
  "data_classes": ["confidential"],
  "risk_level": "L3",
  "confirm_stdio": true
}
```

- `confirm_stdio` 必须是布尔；非布尔 400 `invalid_request`。
- `kind="mcp"` 且 `mcp_transport="stdio"` 时，在 `ConnectorSpec` 校验后按顺序检查：
  - 控制台未开 `--allow-mcp-stdio`：403 `mcp_stdio_disabled`；
  - `mcp_command` 不在 `--mcp-allow-command`：403 `mcp_command_not_allowed`；
  - `risk_level` 不是 `L3`/`L4`（含缺省）：400 `mcp_stdio_risk_floor`；
  - `confirm_stdio` 不是 `true`：400 `confirmation_required`。
- HTTP MCP（`mcp_transport="http"`）不需要 `confirm_stdio`，凭据绑定检查与 HTTP 连接器相同。
- `kind="mcp"` 但没有 `mcp_transport` 的惰性标签记录保持旧行为，不受 stdio 策略影响。
- 登记只写记录，不启动 MCP 服务器、不调用 `list_tools`；`POST /api/connectors/{id}/check`
  的行为不变。

## `POST /api/connectors/{connector_id}/disable` -> `ConnectorSpec`

- 需要 `connectors.manage` 能力（仅 admin），缺少返回 403 `forbidden`，先于配置检查。
- 不存在 404 `connector_not_found`。
- 成功 200，重复停用幂等，写 `connector.disable` 审计。
- 未配置存储 404 `connectors_not_configured`；存储不可达 503 `connector_store_unavailable`。

## `POST /api/connectors/{connector_id}/check` -> `ConnectorHealth`

对一个连接器发出受约束的探测请求。

```json
{
  "connector_id": "crm",
  "status": "healthy",
  "status_code": 200,
  "latency_ms": 42,
  "checked_at": "2026-11-14T09:30:00Z",
  "reason": null
}
```

- 需要 `connectors.manage` 能力（仅 admin），缺少返回 403 `forbidden`，先于配置检查。
- 不存在 404 `connector_not_found`；属于其他租户且调用方不是 admin 403 `tenant_forbidden`。
- 未配置存储 404 `connectors_not_configured`；存储不可达 503 `connector_store_unavailable`。
- 探测从控制台进程发出，`GET` 连接器的第一个路径前缀，不带凭据，不跟随重定向，超时取连接器配置与 5 秒的较小值，不读取响应体。
- `status` 取 `healthy`、`unauthorized`、`not_found`、`redirect`、`server_error`、`unexpected_status`、`unreachable`。`reason` 只在 `unreachable` 时取 `timeout` 或 `connect_error`。
- 不写审计，不改连接器记录。

## `GET /api/credentials?tenant=<name>` -> `[CredentialBinding]`

只读凭据引用清单，按 `credential_id` 排序。记录只含元数据，没有密钥值。形状与存储见 `credentials.md`。

- 需要 `connectors.read` 能力，缺少返回 403 `forbidden`；能力检查先于租户参数检查。
- 由 `console --credentials-dir DIR` 或 `--credential-db URL`（都未给时读 `CREDENTIAL_DATABASE_URL`）提供；未配置返回 404 `credentials_not_configured`。
- `tenant` 缺失时用当前 principal 的租户；非 `admin` 跨租户 403 `tenant_forbidden`。
- 解析后的租户（显式 `tenant`，或调用方自己的租户）不符合安全字符集
  （`^[A-Za-z0-9][A-Za-z0-9._+-]{0,127}$`）返回 400 `unsafe_tenant`；显式空串同样 400。
  能力检查先于此校验，跨租户 403 先于 400。
- 存储不可达返回 503 `credential_store_unavailable`。

## `POST /api/credentials` -> `CredentialBinding`

- 需要 `connectors.manage` 能力（仅 admin），缺少返回 403 `forbidden`，先于配置检查。
- 请求体不是 JSON 或不是对象 400 `invalid_request`；`CredentialBinding` 校验失败（含跨租户引用）400 `invalid_credential`。
- 请求体不接受 `wrapped_secret`、`secret_key_id`、`secret_version` 等密文字段；出现即 400 `invalid_credential`。
  密文只由控制面在写入 `secret` 明文时加密产生，控制台只登记引用元数据。
- `created_by` 与 `created_at` 由服务端覆盖为调用主体与当前时间。
- 同键同定义重发 201，幂等；不同定义 409 `credential_conflict`。
- 成功 201，写 `credential.register` 审计，`target` 是 `<tenant>/<credential_id>`。
- 未配置存储 404 `credentials_not_configured`；存储不可达 503 `credential_store_unavailable`。

## `POST /api/credentials/{credential_id}/disable?tenant=<name>` -> `CredentialBinding`

- 需要 `connectors.manage` 能力（仅 admin），缺少返回 403 `forbidden`，先于配置检查。
- 非 `admin` 身份停用其他租户的凭据返回 403 `tenant_forbidden`，先于存储读取。
- `tenant` 缺失时用当前 principal 的租户；给了其他租户按该租户定位。解析后的租户不符合安全字符集
  （或显式空串）返回 400 `unsafe_tenant`，先于存储读取。
- `credential_id` 不符合安全字符集（与凭据 id 的模型约束相同）返回 400 `invalid_credential`，同样先于存储读取。
- 不存在 404 `credential_not_found`。
- 成功 200，重复停用幂等，写 `credential.disable` 审计。
- 未配置存储 404 `credentials_not_configured`；存储不可达 503 `credential_store_unavailable`。

## 连接器申请

形状与存储见 `connector_requests.md`。

`GET /api/connector-requests?tenant=<name>&status=<status>` -> `[ConnectorRequest]`：按 `requested_at` 倒序。需要 `connectors.read` 能力，缺少返回 403 `forbidden`；能力检查先于租户参数检查。`tenant` 缺失时用当前 principal 的租户；非 `admin` 跨租户 403 `tenant_forbidden`；`status` 不在 `pending`、`approved`、`denied` 中 400 `invalid_status`。由 `console --connector-requests-dir DIR` 或 `--connector-request-db URL`（都未给时读 `CONNECTOR_REQUEST_DATABASE_URL`）提供；未配置 404 `connector_requests_not_configured`；存储失败 503 `connector_request_store_unavailable`。

`POST /api/connector-requests` -> `ConnectorRequest`：请求 `{spec, reason}`，任何已认证主体可提交。服务端取调用主体作为 `tenant` 与 `requested_by`，生成 `request_id`；`spec.tenant` 必须等于调用方租户，否则 400 `invalid_connector_request`。成功 201，写 `connector.request` 审计。

`POST /api/connector-requests/{request_id}/decide` -> `ConnectorRequest`：需要 `connectors.manage` 能力（仅 admin），缺少返回 403 `forbidden`，先于请求体解析。请求 `{approved, reason}`。

- 拒绝把状态改为 denied，不写连接器存储，写 `connector.request.decide` 审计，状态 `denied`。
- 批准先执行 stdio 白名单检查（见下条），再查凭据绑定，未绑定 400 `credential_unbound`；然后登记连接器，冲突 409 `connector_conflict`；登记成功后标记 approved，写 `registered_connector`，并写 `connector.register` 与 `connector.request.decide` 审计。
- 请求的 spec 是 stdio MCP 时，执行与 `POST /api/connectors` 相同的白名单与风险下限
  检查（不需要 `confirm_stdio`，批准动作本身是确认）。未开 `--allow-mcp-stdio` 返回
  403 `mcp_stdio_disabled`，命令未放行返回 403 `mcp_command_not_allowed`，风险低于 L3
  返回 400 `mcp_stdio_risk_floor`；失败时申请保持 `pending`，不写连接器。
- 不存在 404 `connector_request_not_found`；已决定 409 `connector_request_already_decided`。

## `GET /api/peers?tenant=<name>` -> `[{"peer": PeerIdentity, "grants": [PeerGrant]}]`

只读 peer 与其授权。按 `peer_id` 排序。

- 需要 `peers.read` 能力，缺少返回 403 `forbidden`；能力检查先于租户参数检查。
- 由 `console --peer-dir DIR`（文件）或 `--peer-db URL`（Postgres）提供；都未配置返回 404 `peers_not_configured`。
- 非 `admin` 只返回自己租户的 peer；`admin` 可按 `tenant` 取一个租户，缺省返回全部。
- 存储不可达返回 503 `peer_store_unavailable`。

## `POST /api/peers` -> `PeerIdentity`

```json
{"peer_id": "peer-a", "tenant": "acme", "subject": "sub-1", "kind": "service", "roles": []}
```

- 需要 `peers.manage` 能力（仅 admin），缺少返回 403 `forbidden`，先于配置检查。
- 请求体不是对象 400 `invalid_request`；校验失败 400 `invalid_peer`。
- 新 peer 返回 200；已存在且字段一致幂等返回 200；已存在但改 `tenant` 返回 409 `peer_tenant_immutable`。
- 成功写 `peer.register` 审计，`target` 是 peer id，tenant 是调用方租户。

## `POST /api/peers/{peer_id}/disable` -> `PeerIdentity`

- 需要 `peers.manage` 能力（仅 admin），缺少返回 403 `forbidden`，先于配置与租户检查。
- 不存在 404 `peer_not_found`；重复停用幂等返回 200。
- 成功写 `peer.disable` 审计。

## `POST /api/peers/{peer_id}/grants` -> `PeerGrant`

```json
{"agent_id": "bot", "actions": ["read", "invoke"]}
```

- 需要 `peers.manage` 能力（仅 admin），缺少返回 403 `forbidden`，先于配置与租户检查。
- peer 不存在 404 `peer_not_found`；`actions` 为空或含未知值 400 `invalid_grant`。
- 授权记录的 `tenant` 取 peer 的租户，请求体不接受 `tenant`。
- 写入按 `(peer_id, agent_id)` 覆盖，成功返回 200 并写 `peer.grant` 审计，`target` 是 `<peer_id>/<agent_id>`。

## `DELETE /api/peers/{peer_id}/grants/{agent_id}` -> `{"revoked": bool}`

- 需要 `peers.manage` 能力（仅 admin），缺少返回 403 `forbidden`，先于配置与租户检查。
- peer 不存在 404 `peer_not_found`；授权不存在返回 `{"revoked": false}` 与 200。
- 实际删除时写 `peer.revoke` 审计。

## `GET /api/remote-agents?tenant=<name>` -> `[RemoteAgent]`

远端 A2A agent 的目录记录（ADR-0015）。按 `remote_id` 排序。

```json
{
  "remote_id": "crm-bot",
  "tenant": "acme",
  "peer_id": "crm",
  "agent_card_url": "https://crm.example.com/.well-known/agent-card.json",
  "credential_ref": "secret://acme/token",
  "label": "CRM bot",
  "card_digest": "sha256:<64 hex>",
  "observed_digest": null,
  "checked_at": "2026-11-14T09:30:00Z",
  "status": "pinned",
  "enabled": true
}
```

- 需要 `peers.read` 能力，缺少返回 403 `forbidden`；能力检查先于租户参数检查。
- 由 `console --peer-dir DIR` 或 `--peer-db URL` 提供；未配置返回 404 `remote_agents_not_configured`。
- 非 `admin` 只返回自己租户的记录；`admin` 可按 `tenant` 过滤，缺省返回全部。
- 存储不可达返回 503 `remote_agent_store_unavailable`。

## `POST /api/remote-agents` -> `RemoteAgent`

```json
{"remote_id": "crm-bot", "tenant": "acme", "peer_id": "crm",
 "agent_card_url": "https://crm.example.com/.well-known/agent-card.json",
 "credential_ref": "secret://acme/token", "label": "CRM bot"}
```

- 需要 `peers.manage` 能力（仅 admin），缺少返回 403 `forbidden`，先于配置与租户检查。
- 请求体非法 400 `invalid_request`；字段校验失败 400 `invalid_remote_agent`。
- peer 不存在或未启用 404 `peer_not_found`；记录租户与 peer 租户不一致 400 `tenant_mismatch`。
- 用 `credential_ref` 经 `SecretProvider` 解析凭据拉取 card，要求 card 的 `name` 等于 `remote_id`。引用是两段 `secret://tenant/name` 时首段必须等于记录租户，否则按解析失败处理。
- 拉取失败 502 `card_unreachable`、502 `card_unauthorized`、502 `card_too_large` 或 502 `card_invalid`；名称不符 400 `card_name_mismatch`；凭据解析失败 503 `secret_unavailable`。
- 成功返回 200，`status="pinned"`，`card_digest` 是 card 原始字节的 sha256，`observed_digest` 为空。已存在的 `remote_id` 重新注册即重新批准；已存在记录的 `tenant` 不可改，返回 409 `remote_agent_tenant_immutable`。
- 写 `remote_agent.register` 审计，`target` 是 `remote_id`。

## `POST /api/remote-agents/{remote_id}/refresh` -> `RemoteAgent`

- 需要 `peers.manage` 能力（仅 admin），缺少返回 403 `forbidden`，先于配置与租户检查。
- 不存在 404 `remote_agent_not_found`。
- 重新拉取并比较摘要。一致记 `pinned` 并清空 `observed_digest`；不一致保留 `card_digest`，把新摘要写入 `observed_digest` 并记 `changed`；拉取或凭据失败保留两个摘要，记 `unreachable`。三种情况都更新 `checked_at`。
- 写 `remote_agent.refresh` 审计。

## `POST /api/remote-agents/{remote_id}/disable` -> `RemoteAgent`

- 需要 `peers.manage` 能力（仅 admin），缺少返回 403 `forbidden`，先于配置与租户检查。
- 不存在 404 `remote_agent_not_found`；重复停用幂等。
- 写 `remote_agent.disable` 审计。

## `GET /api/tool-grants?tenant=<name>&status=<status>` -> `[ToolGrantRequest]`

列出工具临时授权请求，按 `requested_at` 倒序。`status` 取 `pending`、`approved`、`denied`、`expired`、`cancelled`，其他值 400 `invalid_status`。

- 需要 `grants.read` 能力，缺少返回 403 `forbidden`；能力检查先于租户参数检查。
- 未配置授权存储返回 404 `tool_grants_not_configured`。
- `tenant` 缺失时用当前 principal 的租户；非 `admin` 跨租户 403 `tenant_forbidden`。
- 存储不可达返回 503 `grant_store_unavailable`。

## `GET /api/tool-grants/usage?tenant=<name>` -> `[ToolUsage]`

按工具汇总最近的 `tool.call` 审计事件。`temporary` 是被临时授权放行的次数（`policy_version=grants-v2`）。

```json
{"tool_id": "crm.read", "allowed": 3, "denied": 1, "temporary": 2}
```

- 需要 `grants.read` 能力，缺少返回 403 `forbidden`；能力检查先于租户参数检查。
- 事件来源与控制台审计面板相同（共享审计或进程缓冲），上限 1000 条。
- 非 `admin` 只能看自己的租户；审计服务不可用返回 502 `audit_unavailable`。
- Grants 面板对已批准且 24 小时内到期的请求显示 expiring 徽标。

## `POST /api/tool-grants` -> `ToolGrantRequest`

```json
{
  "tenant": "acme",
  "agent_id": "support-bot",
  "version": "1.0.0",
  "digest": "sha256:...",
  "tool_id": "crm.read",
  "data_classes": ["internal"],
  "reason": "temporary support access",
  "expires_hours": 24
}
```

- 需要 `grants.request` 能力，缺少返回 403 `forbidden`，先于请求体解析与租户检查；工具授权面板的 Request 按钮按同一能力显示。
- 版本必须已发布且 `digest` 与记录一致，否则 404 `not_found`；退役版本 409 `version_retired`。
- `expires_hours` 默认 24，范围 1 到 168，否则 400 `invalid_request`；`reason` 不能为空。
- 申请人取 principal 的 `subject`，状态 `pending`。
- 成功 201。写 `tool_grant.request` 审计。
- 非 `admin` 跨租户 403 `tenant_forbidden`；未配置存储 404 `tool_grants_not_configured`；存储不可达 503 `grant_store_unavailable`。

## `POST /api/tool-grants/{request_id}/decide` -> `ToolGrantRequest`

```json
{"approved": true, "reason": "ok"}
```

- 需要 `grants.decide` 能力（仅 admin），缺少返回 403 `forbidden`，先于请求体解析。
- 请求不存在 404 `grant_not_found`；终态 409 `grant_already_decided`；待审但已过期 410 `grant_expired`。
- 成功 200，写 `tool_grant.decide` 审计。

## `POST /api/registry/unload` -> `{"name", "unloaded"}`

卸载一个按需加载的 agent，释放运行时与聊天目标。启动时加载的 agent 不能卸载。

```json
{"name": "support-bot"}
```

- 需要 `registry.load` 能力，缺少返回 403 `forbidden`，先于请求体解析。
- 成功 200 `{"name": "support-bot", "unloaded": true}`，写 `agent.unload` 审计。
- agent 不存在 404 `not_found`；启动时加载的 agent 409 `not_unloadable`；非 `admin` 加载其他租户的版本 403 `tenant_forbidden`。
- 正在进行的运行持有自己的运行时引用，不会被中断；卸载只影响后续加载与聊天选择。
- 市场页对按需加载的版本提供 Unload 按钮；Open chat 遇到 `name_conflict` 时先卸载再重试一次，实现同位置换版本。

## `GET /api/runs?limit=50` -> `[RunSummary]`

从审计缓冲或审计服务读出的事件按 `run_id` 聚合，按最后事件时间倒序。`limit` 夹在 1 到 200。需要 `runs.read` 能力，缺少返回 403 `forbidden`。配置了 `--audit-url` 时服务不可用返回 502 `audit_unavailable`。

```json
{
  "run_id": "r1",
  "trace_id": "tr1",
  "agent_id": "support-bot",
  "tenant": "local",
  "subject": "alice",
  "status": "ok",
  "started_at": "2026-11-12T10:00:00Z",
  "last_at": "2026-11-12T10:00:01Z",
  "latency_ms": 120,
  "cost_usd": 0.001,
  "events": 3
}
```

- `status` 取该 run 最后一条事件的 status。
- `latency_ms` 和 `cost_usd` 取最后一条有值的事件，没有则为 `null`。
- `agent_id` 取该 run 的 `agent_ref.id`；`subject` 取最后一条事件的主体，供「我的任务」
  区分发起人。
- 非 `admin` 身份只看到自己租户的 run。
- 运行历史只覆盖当前控制台进程。多副本部署各看各的。

## `GET /api/sessions?agent=<name>` -> `[SessionSummary]`

列出该 agent 在当前主体下的会话，按最后更新时间倒序。需要 `sessions.read` 能力，缺少返回 403 `forbidden`，先于 `agent` 参数检查。开启 `--session-tenant-scope` 时主体键是 `<tenant>:<subject>`，否则是 `<subject>`。

```json
{"session_id": "s1", "last_update_time": "2026-11-12T10:00:00Z"}
```

- 不返回 `state` 和 `events`。
- 只列当前 principal `subject` 的会话。
- 未知 agent 返回 400 `unknown_agent`。

## 守护用例

- `tests/test_console.py::test_api_requires_token`
- `tests/test_console_ui_deprecation.py::test_console_parser_defaults_to_vue`
- `tests/test_console_ui_deprecation.py::test_console_legacy_ui_warns_on_startup`
- `tests/test_console_ui_deprecation.py::test_vue_assets_missing_warns_loudly_and_falls_back`
- `tests/security/test_authz_matrix.py::test_every_api_route_is_classified`
- `tests/test_console_connector_examples.py::test_connector_examples_lists_builtin`
- `tests/test_console_connector_examples.py::test_import_connector_example_adds_it`
- `tests/test_console_mcp_registration.py::test_register_stdio_mcp_with_flags`
- `tests/test_console_mcp_registration.py::test_register_stdio_mcp_requires_the_flag`
- `tests/test_console_mcp_registration.py::test_approving_stdio_request_requires_the_flag`
- `tests/test_console_vue_connector_forms.py::test_connectors_view_registers_mcp_with_confirmation`
- `tests/test_console_vue_command_palette.py::test_app_ask_ai_pill_is_capability_gated`
- `tests/test_console_vue_command_palette.py::test_palette_offers_ask_ai_fallback`
- `tests/test_console_vue_command_palette.py::test_palette_locks_background_scroll`
- `tests/test_console_vue_command_palette.py::test_ai_home_composer_routes_navigation_and_free_text`
- `tests/test_console_vue_command_palette.py::test_ask_ai_view_prefills_from_query`
- `tests/test_console_vue_command_palette.py::test_ai_entry_points_use_the_shared_nav_source`
- `tests/test_console_vue_command_palette.py::test_console_ai_entries_are_built`
- `tests/test_console_vue_live_refresh.py::test_live_refresh_streams_from_live_endpoint`
- `tests/test_console_vue_live_refresh.py::test_live_refresh_wired_into_the_five_views`
- `tests/test_console_vue_live_refresh.py::test_built_bundle_includes_live_refresh`
- `tests/test_prove_p13_vue.py::test_prove_p13_uses_the_default_vue_shell`
- `tests/test_console_market.py::test_console_market_catalog_hides_revoked_entries`
- `tests/test_console_market.py::test_console_market_install_rejects_a_revoked_version`
- `tests/test_console_market.py::test_console_market_revocation_tamper_fails_closed`
- `tests/test_market_install_lock.py::test_console_market_lock_timeout_maps_to_409`
- `tests/test_market_install_lock.py::test_console_market_lock_unavailable_maps_to_503`
- `tests/test_console_intent_routing.py::test_chat_without_agent_routes_to_bound_agent`
- `tests/test_console_intent_routing.py::test_chat_ambiguous_route_returns_candidates`
- `tests/test_console_intent_routing.py::test_semantics_decide_endpoint_applies_data_class_filter`
- `tests/test_console_intent_routing.py::test_import_bindings_requires_semantics_write`
- `tests/test_console_intent_routing.py::test_ask_ai_returns_decision_and_uses_stored_bindings`
- `tests/test_console_routing_feedback.py::test_post_feedback_uses_caller_tenant_and_audits`
- `tests/test_console_routing_feedback.py::test_get_feedback_requires_semantics_write_and_filters`
- `tests/test_console_routing_feedback.py::test_get_bindings_lists_tenant_bindings`
- `tests/test_console_routing_suggestions.py::test_aggregate_creates_deduped_eval_suggestions`
- `tests/test_console_routing_suggestions.py::test_accept_eval_case_writes_new_version_and_audits`
- `tests/test_console_routing_suggestions.py::test_accept_label_and_binding_suggestions`
- `tests/test_console_routing_selector.py::test_put_and_get_routing_config_requires_caps_and_audits`
- `tests/test_console_routing_selector.py::test_chat_clarify_only_uses_selector_and_audits_model_fields`
- `tests/test_console_routing_selector.py::test_chat_selector_fallback_audits_fallback_count`
- `tests/test_console_routing_selector.py::test_decide_and_ask_ai_use_selector_when_enabled`
- `tests/test_console_routing_selector.py::test_ask_ai_reports_selector_fallback_flag`
- `tests/test_console_routing_ui.py::test_semantics_view_has_bindings_replay_review_and_config_entries`
- `tests/test_console_routing_ui.py::test_import_view_supports_bindings_kind`
- `tests/test_console_routing_ui.py::test_chat_and_ask_ai_offer_feedback_and_selector_display`
- `tests/test_console_routing_ui.py::test_built_bundle_includes_routing_ui_entries`
