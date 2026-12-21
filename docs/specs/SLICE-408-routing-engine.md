# SLICE-408 强化路由与治理过滤（ADR-0065 切片 3）

状态: in_progress
风险级别: medium（路由决策行为变化；治理过滤必须前置，授权判定不变）
档位: full
依据: `docs/decisions/ADR-0065-intent-agent-routing.md`（2026-12-21 用户确认 Accepted）

## 意图

把 `route_request` 的子串匹配升级为可审计、可治理的确定性 `route_decision`：

1. 归一化：NFKC 全角/大小写折叠后再匹配标签（`matched_label` 保留术语表原值）。
2. 标签命中与否定：`pref_labels > alt_labels > hidden_labels` 加权；匹配位置前 4 字内出现中文否定词
   （不要/不用/不需要/无需/不是/别/…，单字"别"避开"特别/区别"等前缀）或前 24 字符内出现英文否定词
   （do not/don't/not/without/no need）时抑制该次命中；同一概念仍有非否定命中则保留。
3. 打分排序：`score = 标签权重(3/2/1) + 0.5 × 概念层级深度 + 0.1 × 命中标签数`；
   `broader` 链越深越具体，越优先。
4. 概念 → 能力 → 绑定 → 候选 Agent：`agent_ref` 为空或治理过滤掉的绑定不进入候选；
   匹配到概念但全部候选被过滤 → `fallback`；无标签命中 → `none`。
5. **治理过滤在决策之前**：`required_capability` 不在调用方能力集合时剔除；绑定的 `data_classes`
   （缺省时取同概念 `DataDomain` 的 `sensitivity`）与调用方数据范围无交集时剔除；
   `capabilities=None` 或 `data_classes=None` 表示该维度不限制。
6. 决策：排序后最高候选 Agent 与次高不同 Agent 分数比 ≥ 0.8 → `clarify`（返回候选、无选中项）；
   否则 `single` 选中最高候选；同 Agent 多绑定不构成歧义（同分时按概念/绑定稳定顺序取首个）。
7. 评估集切到 `route_decision`（用例 `roles` 用内建角色能力表映射，`data_classes` 作为调用方范围），
   种子评估集 60 条达到五项门槛：top-1 = 100%、top-k 召回 = 100%、误路由 = 0%、澄清 = 0%、
   空命中/兜底 = 0%。

既有 `route_request`、`RoutedCapability` 行为保持不变；不引入新依赖，不改测试判据。

## 完成判据（可执行）

- [ ] 标签权重优先于概念顺序：较晚概念的 pref 标签胜过较早概念的 alt 标签
  -> `tests/test_semantic_routing_engine.py::test_route_decision_prefers_pref_label_over_earlier_alt_concept`
- [ ] 概念层级深度参与打分：更具体的子概念胜过父概念
  -> `tests/test_semantic_routing_engine.py::test_route_decision_prefers_specific_child_concept`
- [ ] 中文与英文否定词抑制对应命中，非否定概念仍被选中；复合 `别*` 词生效，
  常见含 `别` 词（特别/分别/识别/别人的）不误判为否定
  -> `tests/test_semantic_routing_engine.py::test_route_decision_ignores_negated_mentions`
  -> `tests/test_semantic_routing_engine.py::test_route_decision_ignores_english_negation`
  -> `tests/test_semantic_routing_engine.py::test_route_decision_still_honors_compound_bie_negation`
  -> `tests/test_semantic_routing_engine.py::test_route_decision_negation_cues_ignore_common_bie_words`
- [ ] 两个不同 Agent 分数接近时返回 `clarify` 且无选中项；差距明显时 `single`
  -> `tests/test_semantic_routing_engine.py::test_route_decision_clarifies_on_close_scores`
  -> `tests/test_semantic_routing_engine.py::test_route_decision_single_when_score_gap_is_clear`
- [ ] 无标签命中返回 `none`
  -> `tests/test_semantic_routing_engine.py::test_route_decision_none_when_no_labels_match`
- [ ] 治理过滤发生在决策之前：`required_capability` 不足时剔除候选
  -> `tests/test_semantic_routing_engine.py::test_route_decision_filters_by_required_capability_before_selection`
- [ ] 治理过滤发生在决策之前：`data_classes` 无交集时剔除候选；显式空允许列表
  `data_classes: []` 始终剔除
  -> `tests/test_semantic_routing_engine.py::test_route_decision_filters_by_data_classes_before_selection`
  -> `tests/test_semantic_routing_engine.py::test_route_decision_rejects_empty_data_classes_allowlist`
- [ ] 全部候选被治理过滤时返回 `fallback`；无调用方上下文时按不限制处理
  -> `tests/test_semantic_routing_engine.py::test_route_decision_falls_back_when_governance_filters_all_candidates`
- [ ] 绑定未声明 `data_classes` 时消费同概念 `DataDomain.sensitivity`；绑定显式声明时以绑定为准
  -> `tests/test_semantic_routing_engine.py::test_route_decision_consumes_data_domain_sensitivity_when_binding_has_no_data_classes`
- [ ] NFKC 与大小写归一化
  -> `tests/test_semantic_routing_engine.py::test_route_decision_normalizes_case_and_fullwidth`
- [ ] 无 `agent_ref` 的旧绑定不进入候选，但同概念的新绑定仍可路由
  -> `tests/test_semantic_routing_engine.py::test_route_decision_skips_binding_without_agent_ref`
- [ ] 种子评估集达到 ADR-0065 门槛，`route-eval` CLI 退出 0
  -> `tests/test_routing_eval_seed_goals.py::test_seed_eval_set_meets_thresholds`
  -> `tests/test_routing_eval_seed_goals.py::test_seed_eval_set_passes_route_eval_cli`
- [ ] `docs/contracts/semantics.md` 先于代码记录强化路由、治理过滤、打分与阈值/决策规则及守护用例。
- [ ] 证据 `docs/evidence/SLICE-408-routing-engine.txt` 记录红态（407 基线 17 条误路由、指标不达标）、
  实现、达标指标与门禁结果。
- [ ] `python scripts/check.py --fast` 与 `--full` 全绿。

## 反例（先红）

- 407 基线没有 `route_decision`；新增引擎测试在基线上因导入失败而红。
- 407 基线 `evaluate_routing` 走子串路由器：种子集 60 条中 17 条误路由（top-1 71.67%、误路由 28.33%），
  `test_seed_eval_set_meets_thresholds` 与 `test_seed_eval_set_passes_route_eval_cli` 均失败。

## 5 问威胁建模（10 分钟）

1. **数据**：请求文本、术语表、能力绑定、`DataDomain` 与调用方能力/数据分级；不落盘用户原文，
   审计由 SLICE-409 接入。
2. **调用方**：控制台路由入口、Ask AI、未来移动入口与 `route-eval`；本切片只新增纯函数
   `route_decision` 与评估器内部切换，不新增 HTTP 端点。
3. **信任边界**：`capabilities` / `data_classes` 由入口层从已鉴权 `Principal` 推导，本层只按传入
   上下文过滤；调用方不得从请求体自报能力或数据分级（由 SLICE-409 的入口测试守护）。
4. **恶意 / 异常输入最坏结果**：超长文本与重复标签做线性 `find`，无正则回溯风险（英文否定仅固定词表）；
   否定词误判最坏导致该概念不命中而不是路由到未授权 Agent；治理过滤失败一律剔除候选，全部剔除返回
   `fallback`，不会放行越权候选。
5. **失败是否泄露信息**：`reason` 只含分数、Agent id、计数字段，不含请求原文；`none`/`fallback`
   不泄露被过滤候选的详细信息。

## 证据

`docs/evidence/SLICE-408-routing-engine.txt`：红态输出、实现摘要、种子评估集指标与 `check.py --fast` /
`--full` 结果。
