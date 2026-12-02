# SLICE-355 运行路径模型降级（FR-010）

状态: in_progress
风险级别: medium（改变控制台模型调用的失败语义；策略拒绝仍立即停止）
档位: full
依据: 产品规格 FR-010；ADR-0033 已有 `resolve_candidates` 与 HTTP 网关降级

## 意图

HTTP 模型网关早已支持 alias 候选与降级（ADR-0033），但控制台运行路径仍把一个具体
模型包成单 provider 的 `GatewayLlm`：主模型故障直接 500，manifest 的 alias 与
`data_scopes` 不参与。本切片让运行路径复用同一候选解析：按顺序降级、按数据分类准入、
审计 `fallback_count`，并在部分输出后不再降级。

## 完成判据

- [x] 首个候选在输出前失败时切换到下一个并成功 ->
  `test_gateway_llm_falls_back_to_the_next_candidate`
- [x] 已产出部分输出后失败不再降级 ->
  `test_gateway_llm_does_not_fall_back_after_partial_output`
- [x] 无准入候选时拒绝且不尝试 provider ->
  `test_gateway_llm_denies_an_alias_with_no_admitted_candidate`
- [x] 数据分类不匹配的候选被跳过 ->
  `test_gateway_llm_filters_candidates_by_data_class`
- [x] 控制台按 manifest 的 alias 与 data_scopes 包模型 ->
  `test_wrap_model_uses_the_manifest_alias`
- [x] 无 manifest 的文件 Agent 保持单 provider ->
  `test_wrap_model_without_manifest_keeps_single_provider`
- [x] 候选构建失败也写 error 审计 ->
  `test_gateway_llm_audits_a_candidate_that_cannot_build`
- [x] 单 provider 失败保留原异常 ->
  `test_single_provider_failure_keeps_the_original_error`
- [x] 控制台用 spec 字符串构建后续候选 ->
  `test_wrap_model_builds_later_candidates_with_a_spec_string`
- [x] alias 准入被拒时不回落到具体模型 ->
  `test_wrap_model_keeps_alias_mode_when_admission_denies`
- [x] 子 Agent 不继承根 manifest ->
  `test_wrap_model_does_not_share_the_manifest_with_sub_agents`
- [x] 无 alias 的 manifest 使用其策略 ->
  `test_wrap_model_without_alias_uses_the_manifest_policy`
- [x] 首个候选也延迟构建，构建失败可降级 ->
  `test_wrap_model_defers_the_first_candidate_build`
- [x] `--full` 门禁通过

## 反例

实现前 `GatewayLlm` 没有 `candidates`/`model_alias`/`data_classes` 字段，
`_wrap_model` 也不接收 manifest：5 条用例因 `TypeError`/断言失败而红，另 1 条
（部分输出后不降级）守护既有行为。契约先于实现更新。

## 契约（如涉及对外接口）

- 新增 `docs/contracts/model_routing.md`：候选解析、降级条件、审计字段、运行接线。
- 不改 `ModelRequest`/`ModelPolicy` schema；审计字段 `model_alias`/`fallback_count`
  已存在。

## 5 问威胁建模

1. **数据**：候选 provider/model、data classes、审计字段；不含 prompt 正文（仍走
   `args_hash`）。
2. **调用方**：控制台运行；策略来自 Agent manifest，不信任请求体。
3. **信任边界**：降级只在同一策略的准入候选内进行；策略拒绝不降级。
4. **恶意输入最坏结果**：候选全部失败只返回 503/500，不扩大 egress；部分输出后失败
   不重复调用。
5. **失败是否泄露信息**：审计只记 provider/model 与固定错误码；异常文本不进审计。

## 证据

- `docs/evidence/SLICE-355-model-fallback.txt`
