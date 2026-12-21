# SLICE-406 意图路由契约、模型与能力绑定存储（ADR-0065 切片 1）

状态: in_progress
风险级别: medium（新增契约字段与存储；不改变既有路由行为与授权判定）
档位: full
依据: `docs/decisions/ADR-0065-intent-agent-routing.md`（2026-12-21 用户确认 Accepted）

## 意图

为 ADR-0065 的意图 → Agent 路由补齐数据模型与存储基础：

1. `CapabilityBinding` 增加 `agent_ref`（AgentRef 锚点，缺省 `None` 兼容既有调用方）、
   `data_classes`（候选允许的数据分级，缺省 `None` 不限制）与 `required_capability`
   （调用方必须具备的能力，缺省 `None`）。新导入路径要求 `agent_ref` 必填。
2. 新增 `RouteCandidate` 与 `RouteDecision`（`single / clarify / none / fallback`），
   承载候选、选中项与原因，供后续强化路由与入口接入使用。
3. 新增 `RoutingEvalCase` / `RoutingEvalSet` 模型，供 `route-eval` 评估集使用。
4. 新增 `CapabilityBindingStore` 端口与文件 / Postgres 双后端实现，
   按租户原子替换、读取与按 capability_id 查询；复用 `safe_join` 与 `LazyPool` 模式。
5. 导出 `capability_binding.schema.json`、`route_decision.schema.json`、
   `routing_eval_set.schema.json`，更新 `docs/contracts/semantics.md`。

不改 `route_request` 的既有行为，不改控制台现有端点，不改授权判定。
不引入新依赖，不改测试判据。

## 完成判据（可执行）

- [ ] `CapabilityBinding` 接受 `agent_ref`、`data_classes`、`required_capability` 并校验
  -> `tests/test_semantic_capability_agent_ref.py::test_binding_accepts_agent_ref_and_governance_fields`
- [ ] `validate_capability_bindings` 在 `require_agent_ref=True` 时拒绝缺少 `agent_ref` 的绑定
  -> `tests/test_semantic_capability_agent_ref.py::test_binding_requires_agent_ref_when_required`
- [ ] `validate_capability_bindings` 在给定 `agent_refs` 时拒绝悬空的 `agent_ref`
  -> `tests/test_semantic_capability_agent_ref.py::test_binding_rejects_dangling_agent_ref`
- [ ] 非法 `required_capability` 与非法 `data_classes` 被拒绝
  -> `tests/test_semantic_capability_agent_ref.py::test_binding_rejects_bad_required_capability`
  -> `tests/test_semantic_capability_agent_ref.py::test_binding_rejects_unknown_data_class`
- [ ] `RouteDecision` 约束：`single` 必须有选中项且在候选中；`clarify` 至少两个候选且无选中项
  -> `tests/test_semantic_routing_decision.py::test_route_decision_single_requires_matching_selected`
  -> `tests/test_semantic_routing_decision.py::test_route_decision_clarify_requires_two_candidates`
  -> `tests/test_semantic_routing_decision.py::test_route_decision_roundtrip`
- [ ] `RoutingEvalSet` 校验用例 id 唯一并可往返序列化
  -> `tests/test_routing_eval_model.py::test_routing_eval_set_rejects_duplicate_case_ids`
  -> `tests/test_routing_eval_model.py::test_routing_eval_set_roundtrip`
- [ ] 文件绑定存储支持按租户原子替换、读取、按 id 查询与租户隔离
  -> `tests/test_semantic_binding_store.py::test_binding_store_replace_and_get`
  -> `tests/test_semantic_binding_store.py::test_binding_store_missing_tenant_returns_empty`
  -> `tests/test_semantic_binding_store.py::test_binding_store_roundtrip_preserves_new_fields`
- [ ] 文件绑定存储遇到损坏 JSON 统一抛 `CapabilityBindingStoreUnavailable`
  -> `tests/test_semantic_binding_store.py::test_binding_store_corrupt_file_raises_unavailable`
- [ ] Postgres 绑定存储（设置 `TEST_POSTGRES_URL` 时）往返一致
  -> `tests/test_semantic_binding_store.py::test_postgres_binding_store_roundtrip`
- [ ] 三份新 schema 已由 `scripts/export_contracts.py` 导出并与模型同步（`test_contracts_in_sync`）。
- [ ] `docs/contracts/semantics.md` 记录新字段、决策模型、评估集、绑定存储与守护用例。
- [ ] 证据 `docs/evidence/SLICE-406-semantic-bindings.txt` 记录红态、实现、门禁结果。
- [ ] `python scripts/check.py --fast` 与 `--full` 全绿。

## 反例（先红）

- 基线 `CapabilityBinding` 的 `extra="forbid"` 会拒绝 `agent_ref`、`data_classes`、
  `required_capability`，`RouteDecision` / `RoutingEvalSet` / `CapabilityBindingStore`
  尚不存在，新增测试在基线上因导入或校验失败而红。
- `validate_capability_bindings` 基线没有 `agent_refs` / `require_agent_ref` 参数，
  无法拦截缺 agent 或悬空 agent 的绑定；实现后必须拦截，同时既有三参调用保持通过。

## 5 问威胁建模（10 分钟）

1. **数据**：能力绑定（capability_id、concept_id、tool_id、agent_ref、data_classes、
   required_capability）与评估集文本；不含密钥、凭据值或用户隐私数据。
2. **调用方**：后续由控制台导入 / 查询接口、CLI 与 `route-eval` 读写；本切片只提供模型与
   存储端口，不新增对外 HTTP 端点。
3. **信任边界**：租户目录与 Postgres 库；文件后端用 `safe_join` 校验租户段防路径逃逸，
   Postgres 全部参数化查询；绑定中的 `agent_ref.version` 与 `digest` 经既有 AgentRef 校验。
4. **恶意 / 异常输入最坏结果**：超大或损坏 JSON 导致读取失败 → 统一抛
   `CapabilityBindingStoreUnavailable`，不返回部分数据；非法 capability_id / required_capability
   在校验层拒绝；绑定不能指向不存在的 agent（由 `validate_capability_bindings` 的
   `agent_refs` 检查拦截）。
5. **失败是否泄露信息**：异常消息只含类型名，不含路径内容或绑定内容；不改既有错误码。

## 证据

`docs/evidence/SLICE-406-semantic-bindings.txt`：红态测试输出、实现摘要、`check.py --fast` /
`--full` 结果与新增契约文件清单。
