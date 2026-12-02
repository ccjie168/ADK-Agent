# 工具网关客户端

`tools/client.py` 的 `ToolGatewayClient` 是父进程调用工具网关的唯一入口，用于沙箱工具中介。

## `POST /v1/invoke`

请求体是 `ToolGatewayRequest`（`invocation`、`request.tool_id`、`request.args`、`grants`），结构见
`tool_gateway_request.schema.json`。客户端带 `Authorization: Bearer <token>`，token 由调用方从环境变量读取。

自 ADR-0028 起，`grants` 字段被忽略：服务端按 `invocation.agent_ref` 从注册表解析 manifest
`tool_grants` 并从 `ToolGrantStore` 读取临时授权，缺授权权威 fail-closed 403 `grant_unavailable`，
权威不可达 503 `grant_store_unavailable`。

自 ADR-0029 起，manifest 授权中 `risk_level="L4"` 的工具在授权决策点默认拒绝（`error_code=
l4_default_deny`），同一 `tool_id` 取最高风险等级；拒绝仍映射为 403 `tool_denied`。L4 特批流程另行切片。

- 200：响应是 `ToolResponse`，客户端返回 `output`。
- 403：抛 `ToolDenied`，执行器映射为 `tool_denied`。
- 429：抛 `ToolRateLimited`（`ToolGatewayError` 子类），`retry_after` 取 `Retry-After`
  头的非负有限秒数，缺失或非法（HTTP-date、负数、`inf`、`nan`）为 `None`；执行器映射
  为 `SandboxToolError("tool_rate_limited")`，消息在已知秒数时附带重试提示。工具级
  限流与入口限流的 429 都按这个映射处理。
- 5xx 或其他非 200：抛 `ToolGatewayError`，执行器映射为 `tool_gateway_unavailable`。
- 连接失败或超时：抛 `ToolGatewayError`，消息不包含地址以外的内部细节。
- 响应不是合法 `ToolResponse`：抛 `ToolGatewayError`。

执行器 `tools/executor.py` 的 `gateway_executor(client)` 返回
`async (manifest, tool_id, args, invocation) -> Mapping`：没有 `invocation` 时抛
`SandboxToolError("tool_principal_unavailable")`；非映射输出包装成 `{"output": ...}`。

## 数据分类边界（SLICE-356）

`FunctionToolGateway.invoke` 在授权决策前检查数据分类：

- 调用方在 `principal.attributes["data_classes"]` 用逗号分隔声明自己的数据范围，
  允许空白与重复项（去空白、去重）。
- 工具 `ToolSpec.data_classes` 必须全部落在该范围内，否则拒绝：HTTP 403
  `tool_denied`，审计 `error_code=data_class_denied`，工具处理器不会被调用；检查在
  授权决策、幂等 claim 与审批检查之前。
- 没有 `data_classes` 属性的调用方不做限制（兼容旧 token 与本地文件 Agent）；
  属性存在但为空字符串时是空范围（只能调用未声明分类的工具）。
- 工具没有声明分类时始终允许。
- 生产者：OIDC 模式把 token 的 `data_classes_claim`（默认 `data_classes`，字符串或
  字符串数组）映射进 principal 属性。静态共享 token 模式下 principal 由调用方在
  `ToolGatewayRequest.invocation` 中声明，边界是协作式的，不是服务端权威。
- 覆盖范围：检查只在 `FunctionToolGateway.invoke`；ADK 进程内工具（`ToolGuard`）
  尚未执行该检查，`ToolGrant.data_classes` 也尚未作为服务端限制生效。

## 工具级限流（SLICE-359）

`ToolSpec` 可声明每租户的调用频次上限：

- `max_calls_per_window`：窗口内允许的调用次数，正整数；缺省为 `None`（不限）。
- `rate_window_seconds`：窗口长度（按时间滚动），正有限数，默认 `60`。

`FunctionToolGateway.invoke` 在数据分类、授权决策与审批检查通过后、幂等 claim 之前
按 `(principal.tenant, tool_id)` 计数；每个工具一份进程内窗口计数（保留窗口内的命中
记录，比严格固定窗口稍严）。计数保存在进程内，内存随活跃租户数增长；没有跨工具共享
的总上限。

- 超过上限：拒绝并抛 `ToolRateLimited`，审计 `error_code=tool_rate_limited`，处理器
  不执行；HTTP 网关返回 429 `{"error":"tool_rate_limited"}`，并带 `Retry-After`
  秒数（向上取整、至少 1）。
- 窗口滚动后恢复；拒绝本身不延长窗口。
- 计数按租户隔离；幂等重放同样计数（限流先于幂等 claim）。
- 租户键的权威性与数据分类边界相同：OIDC 模式下租户来自验签后的 claim；静态共享
  token 模式下 principal 由调用方在请求体声明，按租户的桶是协作式的，不是服务端
  权威。
- 计数只在进程内：多副本各自计数，未共享窗口。需要跨副本一致时按既有入口限流的
  Redis 方案另做切片。
- 未声明 `max_calls_per_window` 的工具完全不受影响。

## 守护用例

- `tests/test_hitl_gate.py::test_l3_tool_requires_approval`
- `tests/tools/test_tool_gateway.py::test_allowed_tool_is_audited`
- `tests/tools/test_tool_rate_limit.py::test_tool_rate_limit_denies_the_next_call`
- `tests/tools/test_client.py::test_rate_limited_maps_to_tool_rate_limited`
- `tests/tools/test_gateway_executor.py::test_executor_maps_rate_limits`
