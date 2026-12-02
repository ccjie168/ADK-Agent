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
- 5xx 或非 200：抛 `ToolGatewayError`，执行器映射为 `tool_gateway_unavailable`。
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
  `tool_denied`，审计 `error_code=data_class_denied`，工具处理器不会被调用。
- 没有 `data_classes` 属性的调用方不做限制（兼容旧 token 与本地文件 Agent）。
- 工具没有声明分类时始终允许。

## 守护用例

- `tests/test_hitl_gate.py::test_l3_tool_requires_approval`
- `tests/tools/test_tool_gateway.py::test_allowed_tool_is_audited`
