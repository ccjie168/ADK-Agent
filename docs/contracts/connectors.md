# 连接器契约

连接器是外部 HTTP API 的受治理声明：租户、`base_url`、方法/路径白名单、密钥引用、
风险等级与审批继承。定义在 `adk_agent.core.connectors.ConnectorSpec`。

## ConnectorSpec

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `connector_id` | string，`^[A-Za-z0-9][A-Za-z0-9._+-]*$` | 连接器 id，同时是连接器级工具名 |
| `tenant` | string 或 null | 不填即全局 |
| `kind` | `http` / `openapi` / `mcp` | 执行方式；`openapi` 与 `http` 同一执行路径，`mcp` 见下文 |
| `base_url` | string | 必须 https，或回环 host 上的 http；禁止内嵌凭据 |
| `auth_ref` | `secret://...` 或 null | Bearer 令牌的密钥引用 |
| `methods` | 列表 | 允许的 HTTP 方法；`http`/`openapi` 必填，`mcp` 忽略 |
| `path_prefixes` | 列表 | 允许的路径前缀，不得含 `..`；`http`/`openapi` 缺省 `["/"]`，`mcp` 忽略 |
| `data_classes` | 列表 | 数据分级 |
| `timeout_seconds` / `max_response_bytes` | int | 请求限制 |
| `risk_level` | `L1`..`L4` 或 null | 工具级风险；L3/L4 需要审批 |
| `delegation` | `service` / `controlled-service` / `obo-later` | 委派模式 |
| `enabled` | bool | 停用的连接器不生成工具 |
| `operations` | 列表（additive，缺省 `[]`） | OpenAPI 导入产物，见下 |
| `oauth` | 对象或 null（SLICE-353） | OAuth 声明，与 `auth_ref` 互斥，见下 |

场景实例化会用模板里的连接器声明登记**占位**：`enabled=false`、`tenant=null`、
`auth_ref` 只取模板里的 `secret://` 引用（模板不含密钥值）。占位在运维
填好该引用并启用前不生成工具，见 `docs/contracts/scenarios.md`。

### oauth（SLICE-353 新增，ADR-0055）

`http`/`openapi` 连接器可声明 `oauth`，此时必须给出非空 `tenant`（只允许
`[A-Za-z0-9][A-Za-z0-9._-]{0,127}`，与凭证存储的段规则一致，首字符须字母/数字），
且不能再有 `auth_ref`；`mcp` 连接器不允许声明。

| 字段 | 必需 | 说明 |
| --- | --- | --- |
| `token_url` | 是 | token 端点；https，或回环 host 上的 http；回环仅在 `ADK_ALLOW_LOOPBACK_TOKEN_URL=1` 时可用于 seed 与 token 交换；不得内嵌凭据 |
| `client_id_ref` | 是 | `secret://...` 引用 |
| `client_secret_ref` | 是 | `secret://...` 引用 |
| `grant` | 是 | `client_credentials` 或 `refresh_token` |
| `scopes` | 否 | 最多 20 项，每项 1..200 字符 |
| `audience` | 否 | 1..200 字符 |

令牌束 `OAuthTokenBundle`：`access_token`（1..8192）、`refresh_token`（可选，
1..8192）、`token_type`（默认 `Bearer`，1..32）、`scope`（最多 20 项，每项
1..200）、`expires_at`（带时区或 null）。三个 token 字段不得含换行；`expires_at`
为 null 视为立即过期，运行时每次调用都刷新。

令牌束加密存放在凭证存储。凭证 id 为 `oauth.<connector_id>`；当整段
`oauth.<connector_id>` 不是 `[A-Za-z0-9._-]{1,128}` 内的安全段（例如连接器 id 含
`+`，或 `oauth.` 前缀后总长超过 128）时，id 取 `oauth.<sha256(connector_id)[:32]>`
以避免路径拒绝。`secret_ref` 为 `secret://<tenant>/<凭证 id>`，AAD 为
`adk-connector-oauth:<connector_id>`。
令牌值不进日志、审计与任何响应；解密失败与 JSON 非法只给固定错误，不保留带明文的
异常链。被 `credentials disable` 的令牌束读取时按不可用处理（`OAuthTokenError`）。

### 导入令牌束（`connectors oauth seed`）

    adk-agent connectors oauth seed --connector <id> --bundle-file <json> \
        [--connectors-dir DIR | --registry-url URL] \
        [--credentials-dir DIR | --credential-db URL]

- `--bundle-file` 是上面的令牌束 JSON；读取后按模型校验，非法即退出 1。
- 连接器必须存在、声明了 `oauth` 且有 `tenant`；否则退出 1。
- KEK 由 `ADK_SECRET_KEKS`/Vault 提供；不可用时退出 1。
- 成功输出 `{"connector", "tenant", "expires_at"}`，不含令牌值；再次运行替换旧束。

### 运行时刷新（SLICE-354 新增，ADR-0055）

配置了凭据库与 keyring 的 `serve-tool-gateway` 会为声明 `oauth` 的连接器接入运行时：

- 调用前取 access token：令牌束未过期直接复用；距过期不足 60 秒（或缺
  `expires_at`）先刷新。刷新在 `(tenant, connector_id)` 上单飞，每个连接器一个
  provider、所有 operation 共享一把锁。
- 刷新成功经 `CredentialStore.replace_wrapped` 写回；失败保留旧束，对外仍是
  `secret_unavailable`。
- 连接器返回 401 且方法是 GET/HEAD 时，强制刷新并重试一次；写调用不自动重试。
- token 交换只发往 `spec.oauth.token_url`，`follow_redirects=False`、
  `trust_env=False`。
- 刷新写 `connector.token_refreshed` 审计（连接器 id、结果、scope 哈希，不含令牌）
  与指标 `adk_connector_token_refresh_total{outcome}`（`ok`/`error`）。
- 未配置凭据库/keyring 时 OAuth 连接器失败关闭（`oauth_not_wired`）。

### operations（SLICE-320 新增）

```json
{
  "tool_id": "itsm.ticket.create",
  "path": "/tickets/{id}",
  "method": "POST",
  "risk_level": "L3",
  "data_classes": ["confidential"],
  "write": true
}
```

- `tool_id` 符合工具名规则，且以 `<connector_id>.` 开头；同一次导入里不得重复。
- `path` 以 `/` 开头，可含 `{name}` 形式的路径参数；路径段不得为 `..`，不得含反斜杠。
- `method` 是 `HttpMethod`。
- `risk_level` / `data_classes` / `write` 是操作的治理属性；网关注册的工具有同样的
  `risk_level`、`data_classes`、`write`、`requires_approval`，L3/L4 需要 HITL 审批与
  幂等键（与工具目录展示的值一致）。连接器自身的 `risk_level`/`data_classes` 是下限：
  工具的有效风险取两者较高者，数据分级取并集（`ConnectorSpec.operation_governance`）。
- 同一个连接器里 `operations` 的 `tool_id` 必须唯一，模型校验即拒绝重复。
- 工具名在工具网关里全局唯一，由**存储层**保证：`FileConnectorStore.add` 与
  `PostgresConnectorStore.add` 都会拒绝新连接器的 id 或任一操作 `tool_id` 已被另一个
  连接器占用的情况（`ConnectorToolIdConflict`）。控制面 `POST /v1/connectors`、控制台
  `POST /api/connectors` 与连接器申请批准都走 `add`，因此都被覆盖。
  `connectors import-openapi` 在存储支持列出全部连接器时（文件目录）写入前再预检一次，
  冲突报 `tool_id_conflict` 且不写入；走 `--registry-url` 时由服务端拒绝，返回
  409 `tool_id_conflict`，导入命令同样不写入。
- 有 `operations` 的连接器在网关里为每个操作生成一个工具：工具名即 `tool_id`，
  调用参数为 `query`、`path_params`、`json_body`；方法固定、路径参数拒绝 `/`、`\`、
  `..` 后 URL 编码，再过连接器的 `path_prefixes` 校验。没有 `operations` 的连接器仍
  生成连接器级工具（`path`、`method`、`query`、`json_body`）。
- `connector_tool_entries()` 对含 `operations` 的连接器同样按操作展开，不再产出
  连接器级条目。

## 启用占位（SLICE-325）

场景实例化登记的是禁用占位。运维填好密钥引用后用
`adk-agent connectors enable --id <id> --auth-ref secret://...` 启用：

- 只对已存在的**禁用**连接器生效；已经启用时返回原定义。
- `auth_ref` 必须是 `secret://` 引用；其它值拒绝（退出 1）。
- 其余定义（方法、路径、操作、风险）不变；启用后按定义生成工具。
- 只有文件后端提供该操作；`--registry-url` 的注册表服务没有启用端点，命令直接
  提示改用 `--connectors-dir`。
- 控制台的 `POST /api/scenarios/{id}/connectors/{connector_id}/provision`（场景向导
  的「保存密钥」）把凭据写入与这里的 `enable` 合成一步；业务用户不直接接触
  `enable`，见 `docs/contracts/scenarios.md`。

## OpenAPI 导入

```
adk-agent connector import-openapi --spec FILE --connector-id ID \
    [--tenant T] [--base-url URL] \
    (--connectors-dir DIR | --registry-url URL) \
    [--tool-catalog PATH] [--dry-run]
```

规则：

- `base_url` 取 `--base-url`，否则 `servers[0].url`；相对地址或缺省即 `missing_server`。
- 每个含 `operationId` 的操作生成一个工具：方法取操作键（`get`/`put`/`post`/`delete`/
  `patch`/`head`），路径取文档路径（`{name}` 原样保留）。
- `methods` 与 `path_prefixes` 取所有生成操作的集合；路径前缀截到第一个 `{` 之前
  （`/tickets{id}` → `/tickets`，`/tickets/{id}` → `/tickets/`）。
- `data_classes` 取操作、path item、文档顶层的 `x-data-classes`（必须是合法分级）；
  否则 `internal`。
- `risk_level` 取操作、path item、文档顶层的 `x-risk-level`，都没有则 L2；
  L3/L4 的工具 `requires_approval=true`。
- 没有 `operationId` 的操作跳过并在输出里列出（`skipped`）；同一个文档里两次出现
  同一个 `operationId` 即 `duplicate_operation_id`。
- 超过 200 个生成操作即 `too_many_operations`，不写入任何东西。
- `--dry-run` 只打印将写入的连接器与工具，不落盘。

错误码（固定字符串）：`spec_unreadable`、`spec_invalid`、`missing_server`、
`no_operations`、`too_many_operations`、`invalid_data_class`、`invalid_risk_level`、
`duplicate_operation_id`、`catalog_unreadable`、`catalog_conflict`、`tool_id_conflict`。

## 工具目录合并

`--tool-catalog PATH` 给出时，导入的工具条目合并进该文件的 `tools` 数组：

- 相同 `tool_id` 且内容相同：幂等，不重复写入。
- 相同 `tool_id` 但内容不同：`catalog_conflict`，整次导入失败，连接器也不写入。
- 目录文件不是合法 JSON：`catalog_unreadable`，同样不写入连接器。
- 新文件：创建 `{"version": 1, "tools": [...]}`。

## 回滚注意

`operations` 是 additive 字段，但 `ConnectorSpec` 是 `extra="forbid"`：回退到不认识该
字段的版本后，导入过的连接器记录会让 `FileConnectorStore.list()` 整体失败（一条坏记录
连坐全部），`serve-tool-gateway` 与 `connectors list` 都会起不来。回退前先删除或用
旧版重新登记这些连接器；更长期的修法是让文件存储逐条容错（记录为后续项）。

## MCP 连接器（SLICE-321 新增）

| 字段 | 说明 |
| --- | --- |
| `mcp_transport` | `stdio` 或 `http`；`kind="mcp"` 可省略（省略即惰性：不产出工具、不发起连接，兼容 SLICE-321 之前的标签记录） |
| `mcp_command` | `stdio` 必填，要启动的可执行文件 |
| `mcp_args` | `stdio` 的参数列表 |
| `base_url` | `stdio` 用 `stdio://<name>` 占位；`http` 是服务器地址（https 或回环 http） |

规则：

- `mcp` 连接器不声明 `operations`，也不参与 HTTP 连接器工具；`connector_tool_entries()`
  不为它们产出静态目录条目。没有 `mcp_transport` 的 `mcp` 记录视为标签：网关不连接、
  不注册工具，健康检查返回 `unconfigured`。
- 网关启动（`serve-tool-gateway`）时对每个启用的 `mcp` 连接器 `list_tools`，为每个
  服务器工具注册一个工具，名字 `<connector_id>.<tool>`；工具风险取连接器的
  `risk_level`（缺省 L2），工具一律按写操作处理（L3/L4 需审批，所有调用需幂等键）。
- 工具名全局唯一：与其他连接器或彼此冲突即报错，不启动网关。
- 某个服务器启动时不可达：打印 `skipping mcp connector <id>` 并跳过该连接器，其余
  照常（不要让一个坏端点拖垮整个网关）。
- `stdio` 连接器等同本地代码执行：`serve-tool-gateway` 只启动
  `--mcp-allow-command` 显式列出的命令（缺省为空 = 一个都不启动），未列入的连接器打印
  `skipping mcp connector <id>` 并跳过；控制台的健康检查从不传白名单，因此探测
  `stdio` 连接器只返回 `unconfigured`，不会执行本地代码。
- 控制台登记 MCP（ADR-0056）：`console` 同样接受 `--allow-mcp-stdio` 与
  `--mcp-allow-command`，`POST /api/connectors` 对 stdio 连接器要求两者同时满足、
  风险 L3/L4，并带 `confirm_stdio=true`；连接器申请的批准路径执行同一检查。控制台只写
  记录，不启动 MCP 服务器；工具仍在 `serve-tool-gateway` 启动时发现。错误码与字段见
  `console.md`。
- 每次工具调用新建一个 MCP 会话，调用结束即关闭；`stdio` 子进程只继承 SDK 的默认
  环境变量，`http` 的 `auth_ref` 解析后作为 Bearer 头发送。
- 调用失败（连接错误、超时、`isError`）分别映射为 `connector_unavailable` 与
  `tool_error`，与 HTTP 连接器的拒绝语义一致。

## 守护用例

- `tests/test_cli_connectors.py::test_cli_file_flow`
- `tests/tools/test_connector_tools.py::test_path_denied`
- `tests/test_connector_oauth.py::test_oauth_block_requires_tenant_and_excludes_auth_ref`
- `tests/test_connector_oauth.py::test_oauth_token_bundle_round_trips_through_the_credential_store`
- `tests/test_oauth_runtime.py::test_oauth_refresh_caches_a_fresh_token`
- `tests/test_oauth_runtime.py::test_oauth_handler_retries_a_get_401_once`
