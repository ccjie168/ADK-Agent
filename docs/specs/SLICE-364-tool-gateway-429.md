# SLICE-364 工具网关客户端映射 429 与 Retry-After

状态: in_progress
风险级别: low（客户端错误分类与提示，不新增出网或权限）
档位: full（改契约与执行器可见错误码）
依据: SLICE-359 记录的后续缺口：`ToolGatewayClient` 把 429 归为网关不可用并丢弃 `Retry-After`

## 意图

工具网关在工具级限流（SLICE-359）或入口限流时返回 429 与 `Retry-After`。沙箱执行器
目前把所有非 200 都映射成 `tool_gateway_unavailable`，调用方看不出“被限流、可以稍后
重试”，也拿不到等待秒数。

本切片让客户端区分 429：

- `ToolGatewayClient.invoke` 遇到 429 抛 `ToolRateLimited`（仍是 `ToolGatewayError`
  子类，既有宽泛捕获不受影响），`retry_after` 取 `Retry-After` 头的非负有限秒数，
  缺失或非法为 `None`。
- `gateway_executor` 把 `ToolRateLimited` 映射为
  `SandboxToolError("tool_rate_limited")`，消息在已知时带重试秒数。
- 其他错误映射不变：403 `tool_denied`，5xx/其他非 200 `tool_gateway_unavailable`。

## 完成判据

- [ ] 429 映射到 `ToolRateLimited` 并带 `Retry-After` 秒数 ->
  `test_rate_limited_maps_to_tool_rate_limited`
- [ ] 429 没有 `Retry-After` 时 `retry_after` 为 `None` ->
  `test_rate_limited_without_retry_after`
- [ ] 非法 `Retry-After`（HTTP-date、负数、`inf`、`nan`）被忽略 ->
  `test_rate_limited_ignores_invalid_retry_after`
- [ ] 执行器映射为 `tool_rate_limited` 且消息含重试秒数 ->
  `test_executor_maps_rate_limits`
- [ ] 没有重试秒数时执行器消息不带猜测值 ->
  `test_executor_maps_rate_limits_without_retry`
- [ ] `--full` 门禁通过

## 反例（必须在实现前跑红）

- [ ] 基线上 429 抛裸 `ToolGatewayError`、执行器给 `tool_gateway_unavailable`：
  新增的客户端与执行器用例全部红。

## 契约（如涉及对外接口）

- `docs/contracts/tool_gateway.md`：新增 429 的错误类型、`Retry-After` 解析规则与
  执行器映射；其他状态码语义不变。

## 5 问威胁建模

客户端只改错误分类，不新增请求、不改变鉴权与重试；`Retry-After` 只解析为非负有限数，
非法值忽略，不进入日志或审计的敏感字段。最坏情况是提示里的秒数不准确，调用方仍可
重试；服务端限流语义不变。

## 证据

- `docs/evidence/SLICE-364-tool-gateway-429.txt`
