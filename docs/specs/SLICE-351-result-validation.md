# SLICE-351 任务结果校验（FR-005）

状态: in_progress
风险级别: medium（任务完成判据变化；拒绝只影响单任务，不改变鉴权与工具边界）
档位: full
依据: 产品与架构规格 FR-005；架构复查缺口 2（结果校验能力，不是 Reviewer Agent）

## 意图

高风险结果需要有可判定的校验：结论必须带来源；空结果或超长结果不能算完成。本切片给
`/v1/tasks` 加一个可选的、由调用方声明的校验策略，在任务转 `COMPLETED` 之前执行。校验
不通过时任务转 `FAILED_FINAL`，`error_code` 固定为 `validation_failed`，返回给调用方的
是“退回”而不是带病完成。校验策略随任务记录持久化，重启后仍按提交时的策略判定。

不做的事：独立 Reviewer Agent、模型二次评审、审批升级。FR-005 的“升级”留到 Kill
Switch 与审批联动之后再评估。

## 完成判据

- [x] 空结果不通过校验 -> `test_result_validation_rejects_an_empty_result`
- [x] `require_citations` 且无来源不通过，来源数量到 `min_citations` 才通过 ->
  `test_result_validation_requires_citations`、
  `test_result_validation_passes_with_enough_citations`
- [x] `max_chars` 超限不通过 -> `test_result_validation_enforces_max_chars`
- [x] 任务提交带校验策略，结果被退回时转 `FAILED_FINAL`/`validation_failed` 且不写
  `result` -> `test_task_fails_when_validation_rejects_the_result`
- [x] 任务带校验策略且结果合格时正常 `COMPLETED`，`result` 完整 ->
  `test_task_completes_when_validation_passes`
- [x] 幂等比较纳入校验策略 -> `test_idempotency_conflicts_on_a_different_validation`
- [x] 已取消任务不被校验失败覆盖，终态审计只出现一次 ->
  `test_cancel_is_not_overwritten_by_validation_failure`
- [x] 空白引用不计入来源数 -> `test_result_validation_ignores_empty_citations`
- [x] `--full` 门禁通过

## 反例

实现前 `core/validation.py` 不存在，四条校验用例因导入失败而红；任务侧两条用例在
`TaskRequest` 没有 `validation` 字段时分别得到 400（`extra="forbid"`）与任务仍
`COMPLETED` 的错判。先红后绿。

## 契约（如涉及对外接口）

- 更新 `docs/contracts/task_api.md`：`POST /v1/tasks` 请求体新增可选 `validation`
  对象（`require_citations`、`min_citations`、`max_chars`）；任务 `error_code` 增加
  `validation_failed`；说明校验在完成写回之前执行。
- 无 CLI 新参数；`serve-tasks` 不变。

## 5 问威胁建模

1. **数据**：校验策略与结果文本、引用数量。策略随任务记录落盘，字段有硬上限
   （`min_citations` 0..50、`max_chars` 1..100000）。
2. **调用方**：渠道适配器与第三方；沿用 bearer/OIDC，校验策略只能约束自己的任务。
3. **信任边界**：校验只判断结果形态（来源数量、长度、非空），不执行结果内容，也不
   调用模型；恶意输入最坏结果是自己的任务被退回。
4. **失败是否泄露信息**：退回只给固定 `error_code=validation_failed` 与审计，不回显
   结果正文或来源列表；跨租户仍 404。
5. **绕过**：不同校验策略的同一幂等键返回 409，避免用宽松策略复用严格策略的任务。

## 证据

- `docs/evidence/SLICE-351-result-validation.txt`
