# SLICE-407 路由评估集与 route-eval（ADR-0065 切片 2）

状态: in_progress
风险级别: medium（新增 CLI 子命令与评估模型；不改既有路由行为与授权判定）
档位: full
依据: `docs/decisions/ADR-0065-intent-agent-routing.md`（2026-12-21 用户确认 Accepted）

## 意图

把"路由选得对不对"变成可执行的门禁：

1. 新增路由评估报告模型与指标计算：top-1 命中率（只在 `single` 决策中统计选对比例）、
   top-k 召回率（默认 k=3，按去重后的候选 Agent 计算）、误路由率、澄清率、空命中/兜底率；
   门槛默认 `top-1 ≥ 85%`、`top-k ≥ 95%`、`误路由 ≤ 2%`、`澄清 ≤ 20%`、`空命中/兜底 ≤ 10%`，
   可经参数覆盖；边界值按闭区间判定（恰好等于门槛通过）。
2. 新增 `route-eval` CLI 子命令：读取 `RoutingEvalSet`、`ConceptScheme`、绑定列表三个 JSON 文件，
   输出 `RoutingEvalReport` JSON（`--out` 同时写文件），任一门槛未达标退出 1；`--json` 下失败走
   既有 JSON 错误信封（stdout 为空）。
3. 提供五场景（客服工单、合同审阅、费用报销、员工入职、采购询价）手工标注的种子评估集
   （60 条用例、12 个概念、12 条带 `agent_ref` 的能力绑定），放在 `examples/semantics/`。
4. 用 `route-eval` 量化当前子串路由器的红态基线并写入证据
   `docs/evidence/SLICE-407-routing-eval.txt`。

本切片评估器先度量当前子串路由器（`route_request`）；强化路由与治理过滤在 SLICE-408 切换到
`route_decision`，届时同一评估集必须达标。不引入新依赖，不改测试判据。

## 完成判据（可执行）

- [ ] 报告只对 `single` 决策统计 top-1，澄清/无命中/误选分别计数
  -> `tests/test_routing_eval_metrics.py::test_report_counts_top1_only_single_decisions`
- [ ] 决策数与用例数不一致时拒绝生成报告
  -> `tests/test_routing_eval_metrics.py::test_report_rejects_misaligned_decisions`
- [ ] top-k 召回按 k 截断且对同一 Agent 的重复候选去重
  -> `tests/test_routing_eval_metrics.py::test_report_topk_recall_uses_k_and_unique_agents`
- [ ] 五项门槛在恰好边界时通过、收紧微小量即失败
  -> `tests/test_routing_eval_metrics.py::test_report_thresholds_at_exact_boundary_pass`
  -> `tests/test_routing_eval_metrics.py::test_report_thresholds_just_inside_fail`
  -> `tests/test_routing_eval_metrics.py::test_report_clarify_and_nomatch_boundaries_are_inclusive`
  -> `tests/test_routing_eval_metrics.py::test_report_clarify_and_nomatch_just_inside_fail`
- [ ] `evaluate_routing` 用当前路由器跑评估集并产出报告
  -> `tests/test_routing_eval_metrics.py::test_evaluate_routing_runs_current_router_on_suite`
- [ ] 种子术语表、绑定（`agent_ref` 必填且不悬空）与评估集通过模型校验，覆盖五个场景、用例数不少于 50
  -> `tests/test_routing_eval_seed.py::test_seed_scheme_and_bindings_validate`
  -> `tests/test_routing_eval_seed.py::test_seed_eval_set_loads_and_covers_five_scenarios`
- [ ] `route-eval` 输出报告并写 `--out`，未达标退出 1，参数可覆盖门槛，`--json` 失败为错误信封
  -> `tests/test_cli_route_eval.py::test_cli_route_eval_reports_metrics`
  -> `tests/test_cli_route_eval.py::test_cli_route_eval_exits_one_when_threshold_missed`
  -> `tests/test_cli_route_eval.py::test_cli_route_eval_overrides_thresholds`
  -> `tests/test_cli_route_eval.py::test_cli_route_eval_json_failure_is_an_envelope`
- [ ] `docs/contracts/cli.md` 与 `docs/contracts/semantics.md` 先于代码记录 `route-eval`、
  指标定义与门槛，并登记守护用例。
- [ ] 证据 `docs/evidence/SLICE-407-routing-eval.txt` 记录红态、基线指标与门禁结果。
- [ ] `python scripts/check.py --fast` 与 `--full` 全绿。

## 反例（先红）

- 基线不存在 `route-eval` 子命令，也没有 `RoutingThresholds`、`build_report`、
  `evaluate_routing`；新增测试导入失败或 CLI 以用法错误退出。
- 基线子串路由器不做否定与权重判断：种子集中 16 条用例（否定句、偏好/层级权重、数据分级治理）
  会把请求交给错误 Agent，预期基线 top-1 与误路由门槛不达标；记录具体数字到证据文件。

## 5 问威胁建模（10 分钟）

1. **数据**：评估集文本、术语表与能力绑定；不含密钥、凭据值或真实客户隐私，种子集为手工构造。
2. **调用方**：开发者与 CI 在本地/流水线执行 `route-eval`；只读三个 JSON 文件并输出报告。
3. **信任边界**：三个输入文件来自本地路径，按 Pydantic 模型校验；错误只报文件名与类型名，
   不回显文件内容；`--out` 路径由调用方显式给出。
4. **恶意 / 异常输入最坏结果**：非法 JSON、超范围门槛或被篡改绑定导致快速失败并退出 1；
   门槛越界由 `RoutingThresholds` 拦截；评估只做确定性匹配，不触发 Agent 执行或模型调用。
5. **失败是否泄露信息**：错误消息只含失败指标名与数值或校验消息，不含请求正文之外的敏感字段；
   报告中的 utterance 来自调用方自己的评估集文件。

## 证据

`docs/evidence/SLICE-407-routing-eval.txt`：红态测试输出、种子评估集基线指标、实现摘要、
`check.py --fast` / `--full` 结果与变更文件清单。
