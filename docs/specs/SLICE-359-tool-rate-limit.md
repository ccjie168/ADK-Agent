# SLICE-359 工具级限流（FR-006）

状态: in_progress
风险级别: medium（新增拒绝路径；未声明的工具行为不变）
档位: full
依据: 产品规格 FR-006「工具调用与目录」；架构复查要求工具调用受控

## 意图

平台已有入口限流（按 HTTP surface）与租户运行配额，但没有按工具、按租户的调用频次
限制。本切片让 `ToolSpec` 声明 `max_calls_per_window` 与 `rate_window_seconds`
（默认 60 秒），`FunctionToolGateway.invoke` 在授权与审批通过后、幂等 claim 前按
`(tenant, tool_id)` 计数：超过上限拒绝并审计 `tool_rate_limited`，HTTP 网关映射为
429 并带 `Retry-After`。未声明上限的工具行为不变。

限流是运营保护，不是授权：它不改变谁可以调用哪件工具，只限制单位时间内的调用次数。

## 完成判据

- [ ] 精确上限内允许，第 N 次仍成功 ->
  `test_tool_rate_limit_allows_up_to_the_limit`
- [ ] 第 N+1 次拒绝、审计 `tool_rate_limited`、处理器不再调用 ->
  `test_tool_rate_limit_denies_the_next_call`
- [ ] 窗口滚动后同一租户恢复调用 ->
  `test_tool_rate_limit_window_rolls_over`
- [ ] 计数按租户隔离，一个租户耗尽不影响另一个 ->
  `test_tool_rate_limit_is_per_tenant`
- [ ] 未声明上限的工具不受影响 ->
  `test_tools_without_a_limit_are_unaffected`
- [ ] HTTP 网关把拒绝映射为 429 `tool_rate_limited` 并带 `Retry-After` ->
  `test_rate_limit_denial_maps_to_429`
- [ ] 非法上限（0 或负窗口）在构造期被拒 ->
  `test_tool_spec_rejects_invalid_rate_limits`
- [ ] `--full` 门禁通过

## 反例

实现前 `ToolSpec` 是冻结 dataclass，不认识 `max_calls_per_window`/`rate_window_seconds`
（构造即 `TypeError`），`ToolRateLimited` 不存在：新用例文件在切片前基线 `8004541`
上整体收集失败，执行器也不会限流。实现后 7 条用例全部转绿。契约
`docs/contracts/tool_gateway.md` 先于实现更新。

## 契约（如涉及对外接口）

- `docs/contracts/tool_gateway.md` 增加「工具级限流」一节：字段、默认值、检查顺序、
  审计码、HTTP 429 与 `Retry-After`、单副本与幂等交互的边界。

## 5 问威胁建模

1. **数据**：租户标识与工具 id；不读取参数或输出。
2. **调用方**：任何已认证主体；租户取自 `principal.tenant`。OIDC 模式下租户来自
   验签后的 claim；静态共享 token 模式下 principal 由调用方在请求体声明，按租户的
   桶是协作式的，不是服务端权威。
3. **信任边界**：计数在进程内，单副本有效；多副本各自计数，跨副本共享需要 Redis，
   本切片不做（入口限流已有 Redis 选项）。限流在授权与审批之后，不改变授权结果；
   幂等重放同样计数。
4. **恶意输入最坏结果**：持有合法 token 的调用方可以耗尽本租户某件工具的窗口；
   按租户分键使影响限制在本租户、本工具。计数表按工具隔离、按时间滚动清理陈旧键，
   但没有硬上限：静态 token 模式下调用方轮换租户声明会放大内存，由部署侧信任边界
   兜底。
5. **失败是否泄露信息**：拒绝只返回固定错误码与 `Retry-After` 秒数；审计只记租户、
   工具与 `tool_rate_limited`，不记参数或输出。

## 证据

- `docs/evidence/SLICE-359-tool-rate-limit.txt`
