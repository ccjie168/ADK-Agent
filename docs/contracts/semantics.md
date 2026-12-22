# 语义层契约

依据：ADR-0038。语义层分术语、能力、数据本体、编排四层；本契约先定义术语层与能力层的类型与校验。

## 术语层

`Term` 是一个语言里的一个标签：

- `value`（非空）：标签文本。
- `language`（非空）：语言代码，如 `en`、`zh`。

`Concept` 是一个概念：

- `concept_id`：稳定标识，`^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$`。
- `pref_labels`：首选标签，**每语言最多一个**，不能为空。
- `alt_labels`：同义/缩写标签，可多个。
- `hidden_labels`：拼写变体/口语叫法，用于检索不用于展示。
- `notation`（可选）：代码。
- `definition`（可选）：定义。
- `broader`：父概念 `concept_id` 列表，不能包含自身。
- `related`：相关概念 `concept_id` 列表，不能包含自身。

`ConceptMapping` 是两个概念间的一条映射：

- `source_id`、`target_id`：两端概念的 `concept_id`。
- `kind`：`exact` / `close` / `broad` / `narrow` / `related`。

`ConceptScheme` 是一个概念体系，承载集合级约束：

- `scheme_id`：体系标识。
- `concepts`：概念列表，`concept_id` 在体系内唯一。
- `mappings`：映射列表。

集合级校验：

- **层级无环**：`broader` 关系构成的有向图不能成环。
- **映射两端存在**：`source_id` / `target_id` 必须指向体系内的概念。
- **`exact` 一致**：`exact` 映射不允许 `source_id == target_id`；同一对两端之间，`exact` 不得与
  `broad` / `narrow` 同时存在（`exact` 是相等，`broad`/`narrow` 是严格包含，语义矛盾）。

## 能力层

`CapabilityId` 是 dot-namespaced 的能力标识，如 `order.lookup`：

- 形状 `^[a-z][a-z0-9_]*(?:\.[a-z][a-z0-9_]*)*$`：小写字母开头，段内小写字母、数字与下划线，段间点分隔。
- 它是术语与工具之间的锚点；与 A2A `skills`、MCP `tools/list` 的关联由 SLICE-220 定义。

`CapabilityBinding` 把一个能力 id 显式绑定到概念、工具与 Agent（ADR-0065）：

- `capability_id`：dot-namespaced 能力 id。
- `concept_id`：关联的术语层概念。
- `tool_id`：关联的具体工具，对应 `tool_grants` 的 `tool_id` 或 A2A skill id。
- `agent_ref`（可选，缺省 `None`）：目标 Agent 的 `AgentRef`（`id`、`version`、`digest`）。
  为兼容 v0.2.0 的既有调用方允许缺省；新绑定导入路径要求必填。
- `data_classes`（可选，缺省 `None`）：候选允许的数据分级列表（`DataClass`）；`None` 表示不限制。
- `required_capability`（可选，缺省 `None`）：调用方必须具备的 RBAC 能力，形如
  `^[a-z][a-z0-9_.-]{0,63}$`；缺失或不满足时该候选在治理过滤阶段被剔除。

`validate_capability_bindings(bindings, *, concept_ids, tool_ids, agent_refs=None, require_agent_ref=False)`
做集合级校验：能力 id 唯一、概念引用存在、工具引用存在；`require_agent_ref=True` 时拒绝缺少
`agent_ref` 的绑定；给出 `agent_refs`（形如 `"id@version"`）时拒绝悬空的 `agent_ref`；任一违规抛
`ValueError`。既有三参调用语义不变。

契约 schema：`docs/contracts/capability_binding.schema.json`。

## 数据本体层

`DataDomain` 是一条数据的领域标注，两维正交：

- `concept_id`（非空）：所属领域，引用术语层的概念 `concept_id`。租户可扩展，不限制在平台枚举。
- `sensitivity`：敏感度，`DataClass` 四值之一，缺省 `internal`。平台固定，租户不能自定义敏感度语义。

同一领域可配不同敏感度，同一敏感度可配不同领域，两者独立。

## 编排层（确定性路由）

`RoutedCapability` 是一次命中，含 `capability_id`/`concept_id`/`tool_id` 与命中的 `matched_label`，
让「需求 → 概念 → 能力 → 工具」整条链可审计。

`route_request(text, scheme, bindings)` 做确定性映射：需求文本大小写不敏感地匹配概念标签
（`pref_labels`/`alt_labels`/`hidden_labels`），命中的概念经 `CapabilityBinding` 映射到工具，返回按
概念顺序排列的 `RoutedCapability` 列表，无命中返回空列表。只做映射，不执行工具。

`RouteCandidate` 是候选：`capability_id`、`concept_id`、`tool_id`、可选 `agent_ref`、命中的
`matched_label`、`score`（≥0）与 `reason`。`RouteDecision` 是一次路由决策，字段为 `decision`
（`single` / `clarify` / `none` / `fallback`）、`candidates`、可选 `selected`、`reason`（非空），
以及可选 `selector`（`deterministic` / `model`，缺省 `deterministic`）与 `model_alias`（可空，仅
`selector="model"` 时允许）。约束：`single` 必须有 `selected` 且它在 `candidates` 中；`clarify`
至少两个候选且没有 `selected`；`none` / `fallback` 的 `selected` 必须为空。契约 schema：
`docs/contracts/route_decision.schema.json`。

### 强化路由与治理过滤（SLICE-408）

`route_decision(text, scheme, bindings, *, capabilities=None, data_classes=None, domains=()) -> RouteDecision`
面向 Agent 做确定性路由；`route_request` 保持原有子串行为不变。流程：

1. **归一化**：请求文本与标签做 NFKC 与大小写折叠后匹配；`matched_label` 保留术语表原值。
2. **否定抑制**：匹配位置前 4 字内出现中文否定词（`不要`/`不用`/`不需要`/`无需`/`不是`/`不查`/
   `不看`/`不审`/`不报`/`没有`/`没要` 与复合 `别查`/`别审`/`别报修`/`别开发票`/`别报销`/`别提交`；
   不设单字 `别`，`别*` 复合词前一字为 `特别/分别/区别/类别/识别/辨别/鉴别` 等前缀时不算否定）
   或前 24 字符内出现英文否定词（`do not`/`don't`/`not`/`without`/`no need`，按词边界）时
   该次命中视为否定；同一概念仍有非否定命中则保留。
3. **打分**：`score = 标签权重（pref=3, alt=2, hidden=1）+ 0.5 × broader 链深度 + 0.1 × 命中标签数`
   （同一概念多标签命中取最高权重并累加命中数）。
4. **候选与治理过滤（决策之前）**：概念经 `CapabilityBinding` 展开为 `RouteCandidate`；`agent_ref`
   为空的旧绑定不进入候选；`required_capability` 不在 `capabilities`（`None` 视为不限制）时剔除；
   绑定的 `data_classes`（缺省时取同概念 `DataDomain.sensitivity` 集合）与调用方 `data_classes`
   （`None` 视为不限制）无交集时剔除；显式 `data_classes: []` 表示允许集合为空，候选始终剔除。
   匹配到概念但全部候选被剔除 → `fallback`；无标签命中 → `none`。
5. **决策**：候选按 `score` 降序，同分保持概念/绑定顺序。最高候选 Agent 与次高不同 Agent 的分数比
   `>= 0.8` → `clarify`（返回候选、无 `selected`）；否则 `single` 选中最高候选；同一 Agent 的多个
   绑定不算歧义。`reason` 只含分数或计数字段，不含请求原文。

`evaluate_routing` 使用 `route_decision`：用例 `roles` 非空时经 `capabilities_for_roles` 映射为能力
集合，`roles=[]` 视为不限制（`capabilities=None`）；`data_classes` 作为调用方数据范围。

控制台接入契约（`/api/chat` 与 `/api/chat/stream` 缺省 Agent 路由、`/api/semantics/decide`、
`/api/import/bindings`、`/api/ask-ai` 的 `decision`、`routing.decision` 审计与
`--bindings-dir`/`--bindings-db`）见 `docs/contracts/console.md`。

## 路由评估集（ADR-0065）

`RoutingEvalCase` 是一个标注样例：`id`、`utterance`（非空）、`expected_agent`、可选
`expected_version`、`acceptable_agents`、`roles` 与可选 `data_classes`。
`RoutingEvalSet` 含 `suite_id`、`version` 与非空 `cases`，`id` 在集合内唯一；JSON 形如
`{"suite_id": "...", "version": "1.0.0", "cases": [...]}`。契约 schema：
`docs/contracts/routing_eval_set.schema.json`。

### 指标、门槛与 route-eval（SLICE-407）

`RoutingThresholds` 默认门槛：`min_top1=0.85`、`min_topk_recall=0.95`、`max_misroute=0.02`、
`max_clarify=0.20`、`max_nomatch=0.10`、`top_k=3`，比率在 `[0, 1]`、`top_k` 在 `[1, 20]`。
`build_report(eval_set, decisions, thresholds=None)` 按与用例一一对齐的 `RouteDecision` 计算：

- `top1_rate`：`single` 决策中选中 Agent 匹配 `expected_agent`（给定 `expected_version` 时校验
  版本）或 `acceptable_agents` 的比例；无 `single` 时为 0。
- `topk_recall`：按 Agent 去重后的前 k 个候选中包含期望/可接受 Agent 的用例比例（分母为总用例数）。
- `misroute_rate`：`single` 且未选对的比例（分母总用例数）；`clarify` / `none` / `fallback` 不计误路由。
- `clarify_rate`：`clarify` 比例；`nomatch_rate`：`none` / `fallback` 比例（分母总用例数）。
- 门槛比较含 `1e-9` 容差，恰好等于门槛视为通过；`passed` 为全部通过，`failures` 逐条列出未达项。

`evaluate_routing(eval_set, scheme, bindings, thresholds=None)` 用当前确定性路由器跑完评估集并返回
`RoutingEvalReport`（含逐用例 `RoutingEvalCaseResult`）。CLI 入口为
`adk-agent route-eval`（契约见 `docs/contracts/cli.md`）。五场景种子评估集、术语表与绑定位于
`examples/semantics/`（`routing_eval_set.json`、`concept_scheme.json`、`bindings.json`，60 条用例、
12 个概念、12 条绑定）。`capabilities_for_roles(roles)` 把内建角色名映射为控制台能力集合供评估用例使用
（`admin` → 全部；`operator`/`ops`/`approver` → operator；`publisher`/`developer` → publisher；
`business` → business；其余或空 → base；评估器对 `roles=[]` 传 `capabilities=None` 表示不限制）。

### 路由反馈（ADR-0066 / SLICE-410）

`RoutingFeedbackSignal` 是租户级反馈信号（schema：`docs/contracts/routing_feedback_signal.schema.json`）：

- `signal_id`（安全标识）、`tenant`、`utterance`（1–2000 字）、`kind`（`clarify_choice` /
  `user_correction` / `manual_escalation` / `low_success_rate` / `negative_feedback`）、
  `source`（`console_chat` / `ask_ai` / `api` / `eval`，缺省 `api`）、可选 `chosen_agent` /
  `expected_agent` / `decision_snapshot`（`RouteDecision`）、`data_class`（`DataClass`，缺省
  `internal`）、带时区的 `created_at`、`review_status`（`pending` / `accepted` / `rejected`，缺省
  `pending`）。`FEEDBACK_RETENTION_DAYS = 90` 为默认保留期。

`RoutingFeedbackStore` 端口按租户保存反馈：`add(tenant, signal)` 追加、`list(tenant)` 按写入顺序
列出、`purge_expired(tenant, before)` 删除 `created_at < before` 的信号并返回删除数。文件后端
`<root>/<tenant>/feedback.json`（JSON 数组，`safe_join` 校验租户段，原子写）与 Postgres 后端
`adk_routing_feedback`（主键 `(tenant, signal_id)`，`payload` jsonb，`created_at` timestamptz）。
文件损坏、DSN 错误或驱动缺失统一抛 `RoutingFeedbackStoreUnavailable`。

### 路由建议与人工审核（ADR-0066 / SLICE-411）

`RoutingSuggestion`：`suggestion_id`（安全标识）、`tenant`、`kind`（`add_label` / `add_binding` /
`update_binding` / `add_eval_case`）、`payload`、`evidence_signal_ids`、`status`（`pending` /
`accepted` / `rejected`，缺省 `pending`）、可选 `reviewer`、带时区 `created_at`、可选带时区
`reviewed_at`、可选 `review_note`。payload 按 kind 校验：`add_label` 需含 `scheme_id`、`concept_id`、
`label`（可选 `label_kind` 为 `pref`/`alt`/`hidden` 缺省 `alt`、`language` 缺省 `zh`）；
`add_binding`/`update_binding` 校验为 `CapabilityBinding`；`add_eval_case` 校验为 `RoutingEvalCase`。
schema：`docs/contracts/routing_suggestion.schema.json`。

`RoutingSuggestionStore` 端口按租户保存建议：`add`、`save`（upsert）、`list`、`get`。文件后端
`<root>/<tenant>/suggestions.json` 与 Postgres 后端 `adk_routing_suggestions`（主键
`(tenant, suggestion_id)`，payload jsonb）；损坏/不可用统一抛 `RoutingSuggestionStoreUnavailable`。

`FileRoutingEvalSetStore` 按租户保存多版本 `RoutingEvalSet`（`<root>/<tenant>/eval_sets.json`，
JSON 数组；`current(tenant, suite_id)` 返回版本号最大者，`save(tenant, eval_set)` 追加或覆盖同
`suite_id`+`version`），供 `add_eval_case` 采纳生成新版本并保留旧版本。

### 约束模型选择器（ADR-0066 / SLICE-412）

`governance_filter(scheme, bindings, *, capabilities=None, data_classes=None, domains=()) -> list[CapabilityBinding]`
返回通过治理过滤（`agent_ref` 非空、`required_capability`、绑定 `data_classes` 与 `DataDomain` 敏感级）
的绑定，供选择器在 `none` 场景构造封闭候选；`binding_data_classes(binding, domains)` 返回绑定的有效
数据分级集合。

`RoutingConfig` 是租户路由配置：`selector`（`off` / `clarify_only`，缺省 `off`；schema：
`docs/contracts/routing_config.schema.json`）。`RoutingConfigStore`
端口按租户读写：`get(tenant) -> RoutingConfig`（未设置返回缺省 `off`）与
`put(tenant, config) -> RoutingConfig`。文件后端 `<root>/<tenant>/routing_config.json`（原子写）与
Postgres 后端 `adk_routing_config`（主键 `tenant`，`payload` jsonb，`updated_at` timestamptz）；
损坏/不可用统一抛 `RoutingConfigStoreUnavailable`。

`RouteSelection` 是路由结果与选择器元数据：`decision`（`RouteDecision`）、`selector_attempted`、
`fallback`、`out_of_set`、`model_alias`、`input_tokens`、`output_tokens`、`cost_usd`、`latency_ms`。
`RouteSelector` 端口方法
`select(text, scheme, bindings, deterministic, *, capabilities=None, data_classes=None, domains=(), invocation=None) -> RouteSelection`。
`route_with_selector(text, scheme, bindings, *, selector=None, capabilities=None, data_classes=None,
domains=(), invocation=None) -> RouteSelection` 先做确定性路由，仅当确定性结果为 `clarify` 或 `none`
且传入 `selector` 时调用选择器。

`ModelRouteSelector(gateway, *, policy, provider=None, model=None, alias=None, timeout_s=3.0,
max_candidates=50, data_classes=None)`：

- 调用 `gateway.complete(invocation, request, policy, alias=..., data_classes=...)`，复用
  `PolicyModelGateway` 的 provider allowlist、模型允许清单、预算与 `model.call` 审计；`alias` 为空时
  用 `provider:model` 直接调用，`model_alias` 取别名或 `provider:model`；使用别名时把封闭候选的
  有效数据分级并集作为请求 `data_classes` 传给网关（叠加构造参数 `data_classes`），由
  `resolve_candidates` 过滤别名候选，任一别名候选无法覆盖全部请求分级时网关拒绝并回退；
- 封闭候选：`clarify` 取确定性候选；`none` 取 `governance_filter` 结果按 Agent 去重，为空或超过
  `max_candidates` 时跳过模型并返回确定性结果；`restricted`/`confidential` 有效分级候选默认剔除，
  仅当模型别名候选的 `allowed_data_classes` 显式允许该分级时保留（`allowed_data_classes` 为空按
  既有 `resolve_candidates` 语义视为允许全部）；
- 系统提示固定；用户文本作为 JSON 数据字段 `utterance`，候选只含 `capability_id`、概念首选标签
  `concept_labels` 与 `agent_id`；不发送工具 id、密钥或凭据；
- 模型输出必须是 JSON：紧凑对象 `{"decision": "single", "capability_id": "...", "reason": "..."}`
  或 `{"decision": "clarify", "capability_ids": [...], "reason": "..."}` 或
  `{"decision": "none", "reason": "..."}`，也接受完整 `RouteDecision` JSON（候选需在封闭集合内）。
  校验通过后构造并校验 `RouteDecision`（`selector="model"`、`model_alias`）；出现候选外 id 记
  `out_of_set` 并回退；非法 JSON、未知字段、未知决策、超时（`timeout_s`）或网关异常回退确定性结果
  （`fallback=True`），不重试、不改候选集。

`RoutingThresholds` 增加 `max_fallback_rate=0.30`。`RoutingEvalReport` 增加 `selector_mode`、
`selector_calls`、`selector_fallbacks`、`selector_fallback_rate`、`out_of_set_selections`、
`selector_input_tokens`、`selector_output_tokens`、`selector_cost_usd`、`selector_latency_ms`
（确定性模式为 0）。`out_of_set_selections > 0` 或模型模式 `selector_fallback_rate` 超门槛即失败。
`evaluate_routing_with_selector(eval_set, scheme, bindings, thresholds=None, *, selector,
selector_mode="model", tenant="eval")` 为异步评估入口；`selector` 为必填关键字参数，模型模式下为
`None` 抛 `ValueError`。扩展评估集
`examples/semantics/routing_eval_set_model.json` 覆盖同义改写、歧义澄清、无命中、否定与治理拒绝场景。

## 存储

`ConceptSchemeStore` 端口存整个 `ConceptScheme`，键是 `(tenant, scheme_id)`；`tenant` 是存储键，
不在 `ConceptScheme` 模型里：

- `put(tenant, scheme) -> ConceptScheme`：upsert，同键覆盖，术语表是声明式可更新的。
- `get(tenant, scheme_id) -> ConceptScheme | None`：缺失返回 `None`。
- `list(tenant) -> list[ConceptScheme]`：列出该租户全部术语表。

两个实现：文件后端（`<root>/<tenant>/<scheme_id>.json`，`safe_join` 原子写）与 Postgres 后端
（`adk_terminology` 表，jsonb，`ON CONFLICT DO UPDATE`）。租户隔离靠应用层 `WHERE tenant` 过滤，
MVP 不引入 RLS。存储不可用（坏 DSN、驱动缺失）统一抛 `ConceptSchemeStoreUnavailable`。

`CapabilityBindingStore` 端口按租户存一份能力绑定列表：

- `replace(tenant, bindings) -> list[CapabilityBinding]`：原子替换该租户全部绑定。
- `list(tenant) -> list[CapabilityBinding]`：读取该租户绑定；缺失返回空列表。
- `get(tenant, capability_id) -> CapabilityBinding | None`：按能力 id 查询，缺失返回 `None`。

两个实现：文件后端（`<root>/<tenant>/bindings.json`，JSON 数组，`safe_join` 校验租户段，
临时文件 + `os.replace` 原子写）与 Postgres 后端（`adk_capability_bindings` 表，主键 `tenant`，
`bindings` 为 jsonb 数组，`ON CONFLICT (tenant) DO UPDATE`）。文件损坏、DSN 错误或驱动缺失统一抛
`CapabilityBindingStoreUnavailable`，不返回部分数据。

## 分层边界

- `adk_agent.semantics` 依赖 `adk_agent.core`；`core` 不得反向依赖 `semantics`（`.importlinter` 的
  `core-isolation` 已把 `adk_agent.semantics` 列入 forbidden）。

## 守护用例

- `tests/test_semantics_model.py::test_scheme_rejects_cycle_in_broader`
- `tests/test_semantic_capability_agent_ref.py::test_binding_accepts_agent_ref_and_governance_fields`
- `tests/test_semantic_capability_agent_ref.py::test_binding_requires_agent_ref_when_required`
- `tests/test_semantic_capability_agent_ref.py::test_binding_rejects_dangling_agent_ref`
- `tests/test_semantic_routing_decision.py::test_route_decision_single_requires_matching_selected`
- `tests/test_semantic_routing_decision.py::test_route_decision_clarify_requires_two_candidates`
- `tests/test_routing_eval_model.py::test_routing_eval_set_rejects_duplicate_case_ids`
- `tests/test_semantic_binding_store.py::test_binding_store_replace_and_get`
- `tests/test_semantic_binding_store.py::test_binding_store_roundtrip_preserves_new_fields`
- `tests/test_semantic_binding_store.py::test_binding_store_corrupt_file_raises_unavailable`
- `tests/test_routing_eval_metrics.py::test_report_counts_top1_only_single_decisions`
- `tests/test_routing_eval_metrics.py::test_report_thresholds_at_exact_boundary_pass`
- `tests/test_routing_eval_seed.py::test_seed_scheme_and_bindings_validate`
- `tests/test_routing_eval_seed.py::test_seed_eval_set_loads_and_covers_five_scenarios`
- `tests/test_semantic_routing_engine.py::test_route_decision_filters_by_required_capability_before_selection`
- `tests/test_semantic_routing_engine.py::test_route_decision_ignores_negated_mentions`
- `tests/test_routing_eval_seed_goals.py::test_seed_eval_set_meets_thresholds`
- `tests/test_routing_feedback.py::test_feedback_signal_roundtrip_and_defaults`
- `tests/test_routing_feedback.py::test_feedback_store_add_list_tenant_isolation`
- `tests/test_routing_feedback.py::test_feedback_store_corrupt_file_raises_unavailable`
- `tests/test_console_routing_feedback.py::test_post_feedback_uses_caller_tenant_and_audits`
- `tests/test_routing_suggestions.py::test_suggestion_model_validates_kinds_and_payloads`
- `tests/test_routing_suggestions.py::test_suggestion_store_roundtrip_and_isolation`
- `tests/test_routing_suggestions.py::test_eval_set_store_versions`
- `tests/test_console_routing_suggestions.py::test_accept_eval_case_writes_new_version_and_audits`
- `tests/test_routing_selector.py::test_routing_config_default_off_and_model_validation`
- `tests/test_routing_selector.py::test_selector_rejects_out_of_set_selection_and_falls_back`
- `tests/test_routing_selector.py::test_selector_none_candidates_are_governance_filtered_and_deduped`
- `tests/test_routing_eval_selector.py::test_evaluate_routing_with_model_selector_reports_latency_cost_and_fallback`
- `tests/test_routing_model_eval_set.py::test_model_eval_set_loads_and_covers_scenarios`
- `tests/test_console_routing_selector.py::test_put_and_get_routing_config_requires_caps_and_audits`
- `tests/test_console_routing_selector.py::test_chat_selector_fallback_audits_fallback_count`
