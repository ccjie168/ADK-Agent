# SLICE-356 工具执行的数据分类边界（FR-004）

状态: in_progress
风险级别: medium（新增拒绝路径；未声明范围的调用方行为不变）
档位: full
依据: 产品规格 FR-004；架构复查"数据边界未执行"

## 意图

工具与数据分类标签已存在，但执行时没有校验：调用方可以调用声明了超出自己数据范围的
工具。本切片在 `FunctionToolGateway.invoke` 里加一条边界：调用方在
`principal.attributes["data_classes"]` 声明自己的数据范围（逗号分隔），工具声明的
data classes 必须是它的子集，否则拒绝并审计。没有该属性的调用方保持现状（兼容旧
token 与本地文件 Agent）。

## 完成判据

- [x] 工具分类在范围内允许 -> `test_tool_within_the_data_scope_is_allowed`
- [x] 工具分类超出范围拒绝并审计 `data_class_denied` ->
  `test_tool_above_the_data_scope_is_denied`
- [x] 范围属性缺省时行为不变 -> `test_missing_scope_keeps_current_behaviour`
- [x] 工具未声明分类时始终允许 -> `test_tool_without_classes_is_allowed`
- [x] 范围属性的空白与重复项被规范化，大小写不匹配视为越界 ->
  `test_scope_attribute_is_parsed_strictly`
- [x] 拒绝先于授权决策与幂等 claim ->
  `test_data_class_denial_runs_before_policy_and_idempotency`
- [x] HTTP 网关把拒绝映射为 403 `tool_denied` ->
  `test_gateway_service_maps_a_data_class_denial_to_403`
- [x] OIDC `data_classes` claim 映射进 principal 属性 ->
  `test_data_classes_claim_populates_principal_attributes`
- [x] 畸形 claim 被拒绝 -> `test_malformed_data_classes_claim_is_rejected`
- [x] `--full` 门禁通过

## 反例

实现前 `FunctionToolGateway.invoke` 不读 `data_classes` 属性：超范围的工具照常执行，
2 条用例（超范围拒绝、严格解析）红；另 3 条守护既有行为。

## 契约（如涉及对外接口）

- 更新 `docs/contracts/tool_gateway.md`：服务端数据分类边界、错误码
  `data_class_denied`、属性格式与缺省语义。
- 不新增请求字段；调用方范围来自已认证 principal 的属性。

## 5 问威胁建模

1. **数据**：principal 属性中的范围声明与工具分类；不涉及正文。
2. **调用方**：OIDC 模式下属性来自服务端验签后的 claims（`data_classes_claim`）；
   静态共享 token 模式下 principal 由调用方在请求体声明，边界是协作式的。
3. **信任边界**：只有 OIDC 验签后的 principal 是服务端权威；静态共享 token 的信任锚
   是 token 本身，请求体里的属性可被调用方自授范围，因此该模式下的边界不防恶意
   调用方。未声明范围的调用方维持旧行为，避免破坏既有部署。检查只在
   `FunctionToolGateway.invoke`；ADK 进程内工具（`ToolGuard`）与
   `ToolGrant.data_classes` 尚未执行该边界。
4. **恶意输入最坏结果**：OIDC 下伪造范围需控制 token claims（等价于已有身份伪造
   风险）；静态 token 下调用方可自授范围，只影响自己的工具可用性，不扩大平台权限。
5. **失败是否泄露信息**：拒绝给固定错误码；审计只记 tool id 与 `data_class_denied`。

## 证据

- `docs/evidence/SLICE-356-data-boundary.txt`
