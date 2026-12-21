# SLICE-411 路由建议聚合与人工审核（ADR-0066 切片 2）

状态: in_progress
风险级别: high（审核采纳会改写租户术语表/能力绑定/评估集；必须人工审核、不自动应用）
档位: full
依据: `docs/decisions/ADR-0066-routing-feedback-and-model-selector.md`（2026-12-22 用户确认 Accepted）

## 意图

把反馈信号转为可审核建议，并只通过人工采纳写回既有语义层存储：

1. 新增 `RoutingSuggestion`（`kind`: add_label / add_binding / update_binding / add_eval_case；
   `payload`、`evidence_signal_ids`、`status`: pending / accepted / rejected、`reviewer`、`created_at`、
   `reviewed_at`、`review_note`），按 kind 校验 payload（add_label 必填 scheme_id/concept_id/label；
   add_binding/update_binding 校验为 `CapabilityBinding`；add_eval_case 校验为 `RoutingEvalCase`）。
2. 新增 `RoutingSuggestionStore` 端口与文件/Postgres 双后端（按租户保存，支持 add/save/list/get）。
3. 新增 `FileRoutingEvalSetStore`（`<root>/<tenant>/eval_sets.json`，按 suite_id 保留多版本，
   支持 current/save，供 add_eval_case 采纳写回新版本并保留旧版本可回滚）。
4. 控制台新增 `--routing-suggestions-dir` / `--routing-suggestions-db`（互斥）与
   `--routing-eval-dir`，注入 `build_console_app(..., routing_suggestions=..., routing_eval=...)`。
5. 端点（均需 `semantics.write`）：
   - `POST /api/routing/suggestions/aggregate`：读取租户反馈，对 `clarify_choice` /
     `user_correction` 且有 chosen/expected Agent 的信号生成 `add_eval_case` 建议
     （id=`fb-<signal_id>`、utterance、expected_agent），按 kind+payload 去重并合并 evidence；
     不改变术语表/绑定/评估集。
   - `GET /api/routing/suggestions?status=`：列出建议，支持状态过滤。
   - `POST /api/routing/suggestions/{suggestion_id}/decide`：body `{"decision": "accept"|"reject",
     "note"?: str}`；拒绝只记录状态/审核人/时间/理由并写审计；采纳按 kind 写回：
     add_label 更新术语表 store（新增标签，重复标签 409 `label_exists`）；
     add_binding/update_binding 更新绑定 store（校验概念/配置工具目录时的工具/已加载 Agent 与 agent_ref 必填；
     重复/缺失 409 `binding_exists` / 404 `binding_not_found`）；
     add_eval_case 以 suite_id `tenant-feedback` 追加新版本（重复 case id 409 `eval_case_exists`）；
     已处理建议再审 409 `suggestion_not_pending`；成功后写 `routing.suggestion.review` 审计
     （target=`<decision>:<kind>`，args_hash 为决策请求哈希，result_hash 为建议 JSON 哈希）。
6. 导出 `routing_suggestion.schema.json`，先更新 `docs/contracts/semantics.md` 与
   `docs/contracts/console.md`，authz 矩阵登记三条新路由。

不自动应用任何建议；未配置对应 store 返回 404 固定错误码，存储不可用返回 503。

## 完成判据（可执行）

- [ ] `RoutingSuggestion` 校验三种 payload 形态、状态、审核字段与枚举
  -> `tests/test_routing_suggestions.py::test_suggestion_model_validates_kinds_and_payloads`
- [ ] 文件建议存储 add/save/list/get 与租户隔离；损坏文件抛 unavailable
  -> `tests/test_routing_suggestions.py::test_suggestion_store_roundtrip_and_isolation`
  -> `tests/test_routing_suggestions.py::test_suggestion_store_corrupt_file_raises_unavailable`
- [ ] 文件评估集存储保留多版本且 current 返回最新版本
  -> `tests/test_routing_suggestions.py::test_eval_set_store_versions`
- [ ] Postgres 建议存储（设置 `TEST_POSTGRES_URL` 时）往返一致
  -> `tests/test_routing_suggestions.py::test_postgres_suggestion_store_roundtrip`
- [ ] 聚合从反馈生成去重 add_eval_case 建议且不修改语义资产
  -> `tests/test_console_routing_suggestions.py::test_aggregate_creates_deduped_eval_suggestions`
- [ ] 审核接口需要 `semantics.write`，支持状态过滤与 404/409 错误码
  -> `tests/test_console_routing_suggestions.py::test_suggestions_require_semantics_write_and_filter`
  -> `tests/test_console_routing_suggestions.py::test_decide_errors_and_not_pending`
- [ ] 采纳 add_eval_case 写入评估集新版本并写审计；拒绝留痕不写资产；审核输入非法或长
  signal_id 时不产生部分写入
  -> `tests/test_console_routing_suggestions.py::test_accept_eval_case_writes_new_version_and_audits`
  -> `tests/test_console_routing_suggestions.py::test_reject_suggestion_records_note_and_audit`
  -> `tests/test_console_routing_suggestions.py::test_decide_invalid_note_does_not_mutate_assets`
  -> `tests/test_console_routing_suggestions.py::test_aggregate_long_signal_id_uses_safe_case_id`
- [ ] 采纳 add_label 与 add_binding/update_binding 通过既有 store 落库并校验
  -> `tests/test_console_routing_suggestions.py::test_accept_label_and_binding_suggestions`
- [ ] CLI 接受建议/评估集 store flag 且建议 flag 互斥
  -> `tests/test_console_routing_suggestions.py::test_console_parser_accepts_suggestion_flags`
  -> `tests/test_console_routing_suggestions.py::test_suggestion_store_flags_are_mutually_exclusive`
- [ ] authz 矩阵与新 schema 同步通过；证据 `docs/evidence/SLICE-411-routing-suggestions.txt` 记录红态与门禁。
- [ ] `python scripts/check.py --fast` 与 `--full` 全绿。

## 反例（先红）

- 基线没有 `RoutingSuggestion`、建议/评估集 store、`/api/routing/suggestions*` 端点与对应 CLI flag；
  新增测试在基线上因 ImportError 与路由缺失失败。

## 5 问威胁建模（10 分钟）

1. **数据**：反馈派生的建议 payload（评估用例、绑定、术语标签）与审核备注；不存密钥或用户原文之外的新数据。
2. **调用方**：语义管理员（`semantics.write`）聚合、查看与审核；普通对话用户不能读取或采纳建议。
3. **信任边界**：租户来自 `Principal.tenant`；suggestion_id 路径参数校验安全模式；文件 store 用 `safe_join`；
   采纳写回前校验绑定概念/工具/已加载 Agent 与 agent_ref 必填，术语表/评估集经模型校验；Postgres 参数化。
4. **恶意 / 异常输入最坏结果**：未经审核不会改写任何术语/绑定/评估集；重复审核被 409 拦住；重复标签/
   重复绑定/重复评估用例被拒绝；损坏存储返回 503 固定错误码；缺少 store 返回 404，不产生旁路写入。
5. **失败是否泄露信息**：错误码固定；审计只落哈希与 kind/decision，不落审核备注原文；响应只含租户自身建议。

## 证据

`docs/evidence/SLICE-411-routing-suggestions.txt`：红态输出、实现摘要、`check.py --fast` / `--full` 结果。
