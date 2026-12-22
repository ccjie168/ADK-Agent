# SLICE-412 封闭候选集模型选择器与门禁（ADR-0066 切片 3）

状态: in_progress
风险级别: high（调用模型参与路由决策、涉及出网与预算；越界必须回退确定性结果）
档位: full
依据: `docs/decisions/ADR-0066-routing-feedback-and-model-selector.md`（2026-12-22 用户确认 Accepted）

## 意图

在确定性路由之上加一层受治理约束的模型选择器，默认关闭，失败一律回退：

1. `RoutingConfig`（`selector`: `off` / `clarify_only`，默认 `off`）与
   `RoutingConfigStore` 端口、文件后端 `<root>/<tenant>/routing_config.json`（原子写、损坏抛
   `RoutingConfigStoreUnavailable`）与 Postgres 后端 `adk_routing_config`。
2. `RouteDecision` 新增可选字段 `selector`（`deterministic` / `model`，默认 `deterministic`）与
   `model_alias`（可空；仅 `selector="model"` 时允许）。重导出
   `docs/contracts/route_decision.schema.json`。
3. `RouteSelector` 端口、`RouteSelection`（决策 + 选择器元数据：是否尝试、是否回退、是否越界、
   模型别名、token、成本、延迟）与 `ModelRouteSelector`：
   - 只在确定性结果为 `clarify` 或 `none` 时调用；
   - 封闭候选：`clarify` 取确定性候选；`none` 取 `governance_filter` 过滤后按 Agent 去重、上限 50 的
     绑定（超过上限或为空时跳过模型并保留确定性结果）；候选出网前剔除 `restricted`/`confidential`
     敏感绑定，除非模型别名出网策略显式允许；
   - 提示词只把 `utterance` 作为结构化 JSON 数据字段，候选只含 `capability_id`、概念首选标签与
     Agent id；输出必须是合法 JSON（紧凑 `{decision, capability_id|capability_ids, reason}` 或完整
     `RouteDecision`），未知字段、非法决策、候选外 id、超时或网关失败均回退确定性结果
     （越界同时记 `out_of_set`）；
   - 复用既有 `PolicyModelGateway`、`ModelPolicy`、provider allowlist、预算与 `model.call` 审计；
     默认超时 3 秒；`model_alias` 记录别名或 `provider:model`。
4. 控制台接线：`build_console_app` 新增 `routing_config` 与 `route_selector` 参数；路由入口
   `/api/chat`、`/api/chat/stream`、`/api/semantics/decide`、`/api/ask-ai` 共用带选择器的路由：
   仅当租户配置 `clarify_only` 且注入了选择器且确定性结果为 `clarify`/`none` 时调用；配置 store
   读取失败按 `off` 处理（记日志）；`routing.decision` 审计填入 `model_alias` 与 `fallback_count`
   （模型尝试后回退记 1）。
5. 端点：`GET /api/routing/config`（`ops.read`）与 `PUT /api/routing/config`（`semantics.write`，
   写入 `routing.config.update` 审计：target=`selector:<selector>`，`args_hash=hash(请求体)`，
   `result_hash=hash(配置 JSON)`）；CLI 控制台新增 `--routing-config-dir` / `--routing-config-db`
   （互斥）、`--routing-selector-model SPEC`（`litellm:MODEL` 或裸 `MODEL`，构造
   `ModelRouteSelector` 并复用 `LiteLlmProvider` 通道与 `model.call` 审计）与
   `--routing-selector-budget-usd F`（默认 `0.05`，经 `BudgetTracker` 执行租户预算上限；非正数或
   非法模型规格退出 1）。
6. 评估：`RoutingThresholds` 增加 `max_fallback_rate=0.30`；`RoutingEvalReport` 增加
   `selector_mode`、`selector_calls`、`selector_fallbacks`、`selector_fallback_rate`、
   `out_of_set_selections`、`selector_input_tokens`、`selector_output_tokens`、`selector_cost_usd`、
   `selector_latency_ms`（确定性模式为 0）；模型模式候选外选择 > 0 或回退率超门槛即失败。
   `evaluate_routing_with_selector` 异步版支持注入选择器；CLI `route-eval` 新增
   `--selector deterministic|model`（默认 deterministic）与 `--selector-model SPEC`（模型模式必填，
   缺失退出 1）、`--max-fallback-rate`。
7. 扩展评估集 `examples/semantics/routing_eval_set_model.json`（覆盖同义改写、歧义澄清、无命中、
   否定、治理拒绝场景），供受控环境手动模型模式评估；CI 仍只跑确定性模式。
8. 契约先改：`docs/contracts/semantics.md`、`docs/contracts/console.md`、`docs/contracts/cli.md`；
   authz 矩阵登记 `/api/routing/config` 的 GET/PUT。

不新增模型通道或依赖；不改变确定性结果；模型输出永不新增候选。

## 完成判据（可执行）

- [ ] `RoutingConfig` 默认 `off` 且拒绝未知 selector；文件 store 往返/租户隔离/损坏抛错
  -> `tests/test_routing_selector.py::test_routing_config_default_off_and_model_validation`
  -> `tests/test_routing_selector.py::test_routing_config_store_roundtrip_and_isolation`
  -> `tests/test_routing_selector.py::test_routing_config_store_corrupt_file_raises_unavailable`
- [ ] Postgres 配置 store（设置 `TEST_POSTGRES_URL` 时）往返一致
  -> `tests/test_routing_selector.py::test_postgres_routing_config_store_roundtrip`
- [ ] `RouteDecision.selector` 默认 deterministic、model 必须带 model_alias
  -> `tests/test_routing_selector.py::test_route_decision_selector_fields_default_and_validate`
- [ ] 只有 clarify/none 调用选择器；模型单选返回封闭候选且标记 selector=model/model_alias
  -> `tests/test_routing_selector.py::test_selector_called_only_for_clarify_and_none`
  -> `tests/test_routing_selector.py::test_selector_single_decision_from_closed_candidates_sets_model_fields`
- [ ] 候选外选择、非法 JSON、超时、网关失败均回退确定性结果；越界单独计数
  -> `tests/test_routing_selector.py::test_selector_rejects_out_of_set_selection_and_falls_back`
  -> `tests/test_routing_selector.py::test_selector_fallback_on_invalid_json`
  -> `tests/test_routing_selector.py::test_selector_fallback_on_timeout`
  -> `tests/test_routing_selector.py::test_selector_fallback_on_model_error`
- [ ] `none` 候选经治理过滤并按 Agent 去重；超过上限跳过模型
  -> `tests/test_routing_selector.py::test_selector_none_candidates_are_governance_filtered_and_deduped`
  -> `tests/test_routing_selector.py::test_selector_skips_when_more_than_max_candidates`
- [ ] 提示词把用户文本当数据字段、候选只含最小字段；敏感候选默认不出网，混合别名候选按封闭候选
  数据分级并集执行出网策略
  -> `tests/test_routing_selector.py::test_selector_prompt_keeps_utterance_as_data_and_candidates_minimal`
  -> `tests/test_routing_selector.py::test_selector_excludes_restricted_candidates_unless_egress_allows`
  -> `tests/test_routing_selector.py::test_selector_mixed_alias_egress_denies_leak_and_falls_back`
- [ ] 复用 `PolicyModelGateway` 的策略、预算与 `model.call` 审计
  -> `tests/test_routing_selector.py::test_selector_uses_model_gateway_policy_and_audit`
  -> `tests/test_routing_selector.py::test_selector_respects_tenant_budget_via_gateway`
- [ ] 报告默认字段、越界/回退率门槛与异步模型评估指标；模型模式缺 selector 显式报错
  -> `tests/test_routing_eval_selector.py::test_report_defaults_selector_fields_for_deterministic`
  -> `tests/test_routing_eval_selector.py::test_report_fails_when_out_of_set_or_fallback_over_threshold`
  -> `tests/test_routing_eval_selector.py::test_evaluate_routing_with_model_selector_reports_latency_cost_and_fallback`
  -> `tests/test_routing_eval_selector.py::test_evaluate_routing_with_selector_requires_selector_in_model_mode`
- [ ] 扩展模型评估集加载并覆盖五类场景
  -> `tests/test_routing_model_eval_set.py::test_model_eval_set_loads_and_covers_scenarios`
- [ ] CLI `route-eval --selector` 默认确定性、模型模式缺配置退出 1、模型模式输出选择器指标；
  控制台 `--routing-selector-model` / `--routing-selector-budget-usd` 正确接线
  -> `tests/test_cli_route_eval.py::test_cli_route_eval_model_mode_requires_model_config`
  -> `tests/test_cli_route_eval.py::test_cli_route_eval_model_mode_reports_selector_metrics`
  -> `tests/test_cli_route_eval.py::test_cli_console_selector_flags_are_wired`
- [ ] 控制台 GET/PUT 配置能力门控、校验、审计与存储错误码
  -> `tests/test_console_routing_selector.py::test_put_and_get_routing_config_requires_caps_and_audits`
  -> `tests/test_console_routing_selector.py::test_routing_config_invalid_body_and_unavailable`
- [ ] 控制台路由在 `clarify_only` 时调用选择器，`off` 不调用；回退写 `fallback_count`
  -> `tests/test_console_routing_selector.py::test_chat_clarify_only_uses_selector_and_audits_model_fields`
  -> `tests/test_console_routing_selector.py::test_chat_selector_fallback_audits_fallback_count`
  -> `tests/test_console_routing_selector.py::test_chat_off_config_does_not_call_selector`
- [ ] `/api/semantics/decide` 与 `/api/ask-ai` 共用选择器并返回 selector/model_alias
  -> `tests/test_console_routing_selector.py::test_decide_and_ask_ai_use_selector_when_enabled`
- [ ] authz 矩阵登记新路由
  -> `tests/security/test_authz_matrix.py::test_every_api_route_is_classified`

## 反例（先红）

实现前先运行新用例，出现收集期失败（缺少 `RoutingConfig`、`RouteSelector`、
`routing_config` store 模块与 `evaluate_routing_with_selector`，CLI 无 `--selector`），
而后实现至全绿；核心反例是候选外 `capability_id` 必须触发回退且计入 `out_of_set`，
以及超时/非法 JSON/网关异常时用户可见决策仍是确定性结果。

## 5 问威胁建模

1. **模型能否绕过治理选到未授权 Agent？** 不能。候选在调用前经 `governance_filter`
   （`agent_ref`、`required_capability`、`data_classes`/`DataDomain`）过滤，输出只允许封闭集合内的
   `capability_id`，候选外 id 直接回退并计入越界次数。
2. **提示注入能否改变选择规则或泄露数据？** 用户文本只作为 JSON 数据字段 `utterance`，系统提示固定；
   候选只含 `capability_id`、概念首选标签与 Agent id，不含工具 id、凭据或密钥。
3. **敏感数据会不会经模型出网？** `restricted`/`confidential` 有效分级的候选默认剔除，只有模型别名
   出网策略显式允许时才保留；网关继续执行既有 provider/model allowlist、预算与 `model.call` 审计。
4. **模型故障会不会阻断对话路由？** 不会。超时（默认 3 秒）、非法 JSON、未知字段、越界与网关异常
   都回退到确定性结果，并只在审计中记录 `model_alias` 与 `fallback_count=1`。
5. **配置能否被低权限用户篡改或跨租户读取？** `GET /api/routing/config` 需要 `ops.read`，
   `PUT` 需要 `semantics.write`，store 按调用方租户作用域读写，修改写 `routing.config.update`
   审计；默认 `off`，读取配置失败按关闭处理。

## 证据

- 证据文件：`docs/evidence/SLICE-412-routing-selector.txt`（快/全门禁输出、定向用例结果与评估集命令）。
- 红态记录：实现前的收集失败与候选外回退用例；全绿后重跑并将门禁数字写入证据。

## 边界与不变量

- 模型永不新增候选、Agent 或工具；输出里的 `capability_id` 必须属于封闭候选集合。
- 选择器任何失败（超时、异常、非法 JSON、未知字段、越界）都返回确定性 `RouteDecision`。
- 选择器关闭时 `RouteDecision` 与第一阶段完全一致（`selector="deterministic"`、`model_alias=None`）。
- 不在日志、审计、提示词或错误消息中输出密钥、工具参数或用户原文（只有 hash）。
