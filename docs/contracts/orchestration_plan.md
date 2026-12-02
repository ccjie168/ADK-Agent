# 编排计划契约

`orchestration_plan.schema.json` 是 `OrchestrationPlan` 的机器可读形状。本页写 schema
表达不了的语义：步骤的成功条件、执行期校验与计划摘要的兼容规则。

## 计划与步骤

- 计划是数据，不是提示词逻辑：`strategy` 取 `single`、`sequential`、`routing`、
  `fan_out`、`supervisor`，步骤图在构造时校验（重复 id、未知依赖、环、策略约束）。
- 每个 `PlanStep` 带 `risk_level`（`L1`–`L4`，可选）；`needs_approval` 在
  `requires_approval` 为真或风险为 `L3`/`L4` 时为真。
- 计划摘要 `plan_digest` 是计划规范 JSON 的 SHA-256，`plan_ref` 用它锚定版本；检查点
  按摘要判断能否恢复。

## 成功条件

`PlanStep.success_criteria` 可选，未声明时不做检查。声明后是以下规则的非空组合：

| 字段 | 含义 | 约束 |
| --- | --- | --- |
| `must_contain` | 输出必须逐字包含的文本 | 去空白后最多 10 项，单项 1–200 字符，不得重复或为空 |
| `must_not_contain` | 输出不得包含的文本 | 同上 |
| `min_chars` | 去首尾空白后的最少字符数 | 1–100000 |

- 三条规则都区分大小写；至少声明一条，空条件在构造期被拒绝。
- `orchestration_plan.schema.json` 只表达机器形状；去空白、去重、单项 200 字符与
  “至少一条规则”由构造期校验器执行，schema 本身更宽。
- 检查顺序固定：先 `must_contain`，再 `must_not_contain`，最后 `min_chars`；返回第一条
  不满足的规则码 `missing_required_text`、`contains_forbidden_text` 或
  `output_too_short`。
- 校验发生在步骤调用返回之后、写入输出之前。失败按普通步骤失败处理：计入
  `max_attempts` 重试，重试用尽后计划以 `success_criteria_failed` 失败；步骤审计的
  `error_code` 为同一码。已经消耗的模型成本不退还。
- 所有策略（含 `routing`、`fan_out`、`supervisor`）都经过同一校验点。
- 失败尝试已产生的模型成本不退还，也不计入 `PlanResult.cost_usd` 与计划级
  `budget_usd` 检查（与既有异常/超时重试口径一致）；租户级预算跟踪仍按每次真实调用
  记账。
- 条件只是输出形状约束，不是安全控制，不能替代工具授权、数据边界与人工审批。

## 摘要兼容

`success_criteria` 是后加字段。`plan_digest` 在步骤的 `success_criteria` 为 `None`
时把它从规范 JSON 中剔除，因此未声明条件的存量计划摘要不变，旧检查点仍可恢复；
声明条件的计划得到新的摘要，条件变化也会改变摘要。

## 守护用例

- `tests/orchestration/test_success_criteria.py::test_success_criteria_reject_invalid_shapes`
- `tests/orchestration/test_success_criteria.py::test_plan_digest_ignores_absent_success_criteria`
- `tests/orchestration/test_success_criteria.py::test_executor_rejects_output_that_misses_its_criteria`
