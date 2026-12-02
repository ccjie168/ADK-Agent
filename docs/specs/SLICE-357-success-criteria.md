# SLICE-357 计划的成功条件（FR-003）

状态: in_progress
风险级别: medium（新增执行期拒绝路径；未声明条件的计划行为不变）
档位: full
依据: 产品规格 FR-003「结构化任务规划」；架构复查要求步骤带成功条件与风险分级

## 意图

FR-003 要求计划产出「步骤 + 成功条件 + 风险分级」。风险分级已由 `PlanStep.risk_level`
与 `needs_approval` 交付；成功条件还只是散文。本切片让 `PlanStep` 声明
`success_criteria`，由执行器在每个步骤输出后校验：不满足即按步骤失败处理，可计入既有
`max_attempts` 重试，最终失败写 `success_criteria_failed`。没有条件的计划行为不变。

条件是有界的形状检查，不做语义判断：`must_contain`（必须出现的文本）、
`must_not_contain`（禁止出现的文本）、`min_chars`（去首尾空白后的最少字符数）。
三条都区分大小写。

## 完成判据

- [x] 合法条件被接受；空条件、空白项、重复项、超长项、越界字符数被拒 ->
  `test_success_criteria_reject_invalid_shapes`
- [x] 精确边界（200 字符项、10 项、`min_chars` 1 与 100000）被接受 ->
  `test_success_criteria_accept_the_boundary_values`
- [x] 校验函数返回第一条不满足的规则码 ->
  `test_success_criteria_check_reports_the_failed_rule`
- [x] 未声明条件的计划摘要与切片前一致；声明或改动条件会改变摘要 ->
  `test_plan_digest_ignores_absent_success_criteria`
- [x] 输出满足条件时步骤成功 ->
  `test_executor_accepts_output_that_meets_its_criteria`
- [x] 输出不满足条件时步骤失败并审计 `success_criteria_failed` ->
  `test_executor_rejects_output_that_misses_its_criteria`
- [x] 条件失败在 `max_attempts` 内重试，重试后满足则成功 ->
  `test_criteria_failure_is_retried_within_max_attempts`
- [x] 路由计划同样执行条件检查 ->
  `test_routing_plan_enforces_step_criteria`
- [x] `--full` 门禁通过

## 反例

实现前 `PlanStep` 禁止额外字段，`SuccessCriteria` 不存在：新用例文件在切片前基线
`9e9e993` 上整体收集失败（导入错误），无法构造带条件的计划；执行器也不校验任何输出
形状。实现后 8 条用例全部转绿。既有 `tests/orchestration/test_plan.py` 的摘要用例在
基线上本来就是绿的，但它们不锁定新增字段；摘要兼容由本切片的
`test_plan_digest_ignores_absent_success_criteria` 用切片前字面哈希锁定。

## 契约（如涉及对外接口）

- 新增 `docs/contracts/orchestration_plan.md`：`success_criteria` 形状、校验顺序、
  失败错误码、重试语义与摘要兼容规则；`docs/contracts/orchestration_plan.schema.json`
  重新生成。
- `docs/contracts/README.md` 的文件清单加入该契约。

## 5 问威胁建模

1. **数据**：计划里的条件文本与步骤输出文本。条件由发布者写在计划里，输出来自 agent；
   本切片不持久化正文，只把失败码写进审计。
2. **调用方**：计划发布者与运行触发者。条件与风险等级一样属于计划数据，随计划摘要
   固定；执行器不信任 agent 的自我声明。
3. **信任边界**：条件在进程内求值，没有外部依赖。发布者可以写任意文本条件；这只是
   对输出的形状约束，不构成安全控制，不能替代工具授权、数据边界与审批。空条件被
   拒绝，避免“看起来有校验、实际不检查”。
4. **恶意输入最坏结果**：条件文本过大或过多会消耗内存与 CPU；用最多 10 项、单项
   200 字符、`min_chars` 上限 100000 约束。输出过长只在 `min_chars` 检查时读取长度，
   不做正则，避免回溯型拒绝服务。
5. **失败是否泄露信息**：失败审计只写固定错误码 `success_criteria_failed` 与步骤 id；
   具体规则码（`missing_required_text`、`contains_forbidden_text`、`output_too_short`）
   只留在进程内异常里，条件文本与输出正文都不写进审计。

## 证据

- `docs/evidence/SLICE-357-success-criteria.txt`
