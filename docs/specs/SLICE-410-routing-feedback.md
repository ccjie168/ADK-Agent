# SLICE-410 路由反馈模型、存储与检查接口（ADR-0066 切片 1）

状态: in_progress
风险级别: medium（新增反馈数据存储与两个新端点；不改既有路由决策与授权判定）
档位: full
依据: `docs/decisions/ADR-0066-routing-feedback-and-model-selector.md`（2026-12-22 用户确认 Accepted）

## 意图

为 ADR-0066 的反馈闭环打底座，并补上控制台检查能力绑定所需的只读接口：

1. 新增 `RoutingFeedbackSignal` 模型与 `FEEDBACK_RETENTION_DAYS = 90`：字段 `signal_id`、`tenant`、
   `utterance`（1–2000 字）、`kind`（clarify_choice / user_correction / manual_escalation /
   low_success_rate / negative_feedback）、`source`（console_chat / ask_ai / api / eval）、可选
   `chosen_agent` / `expected_agent` / `decision_snapshot`（`RouteDecision`）、`data_class`
   （默认 `internal`）、带时区的 `created_at`、`review_status`（默认 `pending`）。
2. 新增 `RoutingFeedbackStore` 端口与 `RoutingFeedbackStoreUnavailable`、文件 / Postgres 双后端：
   按租户追加、列出、按时间清理过期反馈；损坏文件与连接失败统一 unavailable。
3. 控制台新增 `--routing-feedback-dir` / `--routing-feedback-db`（互斥），注入
   `build_console_app(..., routing_feedback=...)`。
4. 控制台端点：
   - `POST /api/routing/feedback`（`chat.run`）：服务端强制 `tenant = caller.tenant`、
     `signal_id`、`created_at`、`review_status`；校验请求字段白名单；写入前按 90 天惰性清理
     过期反馈；写 `routing.feedback` 审计（`args_hash=hash(utterance)`、`result_hash=hash(signal)`，
     不落原文到审计）。
   - `GET /api/routing/feedback`（`semantics.write`）：可带 `?status=pending|accepted|rejected` 过滤。
   - `GET /api/bindings`（`ops.read`）：返回租户能力绑定列表供后续控制台 UI 检查。
5. 导出 `routing_feedback_signal.schema.json`，更新 `docs/contracts/semantics.md` 与
   `docs/contracts/console.md`（先于代码），并在 authz 矩阵登记新路由。

不引入新依赖，不改既有路由决策、能力绑定导入与审计行为。

## 完成判据（可执行）

- [ ] `RoutingFeedbackSignal` 校验字段、时区与枚举
  -> `tests/test_routing_feedback.py::test_feedback_signal_roundtrip_and_defaults`
  -> `tests/test_routing_feedback.py::test_feedback_signal_rejects_bad_kind_and_naive_time`
- [ ] 文件反馈存储支持追加、按租户隔离、按时间清理
  -> `tests/test_routing_feedback.py::test_feedback_store_add_list_tenant_isolation`
  -> `tests/test_routing_feedback.py::test_feedback_store_purge_expired`
- [ ] 文件反馈存储损坏 JSON 统一抛 `RoutingFeedbackStoreUnavailable`
  -> `tests/test_routing_feedback.py::test_feedback_store_corrupt_file_raises_unavailable`
- [ ] Postgres 反馈存储（设置 `TEST_POSTGRES_URL` 时）往返一致
  -> `tests/test_routing_feedback.py::test_postgres_feedback_store_roundtrip`
- [ ] `POST /api/routing/feedback` 强制租户、白名单校验、写审计并给固定错误码
  -> `tests/test_console_routing_feedback.py::test_post_feedback_uses_caller_tenant_and_audits`
  -> `tests/test_console_routing_feedback.py::test_post_feedback_rejects_unknown_fields_and_bad_kind`
  -> `tests/test_console_routing_feedback.py::test_post_feedback_requires_store`
- [ ] `GET /api/routing/feedback` 需要 `semantics.write` 并支持状态过滤
  -> `tests/test_console_routing_feedback.py::test_get_feedback_requires_semantics_write_and_filters`
- [ ] `GET /api/bindings` 需要 `ops.read` 并返回租户绑定，未配置/不可用错误码固定
  -> `tests/test_console_routing_feedback.py::test_get_bindings_lists_tenant_bindings`
  -> `tests/test_console_routing_feedback.py::test_get_bindings_requires_ops_read`
- [ ] CLI 接受 `--routing-feedback-dir` / `--routing-feedback-db` 且互斥
  -> `tests/test_console_routing_feedback.py::test_console_parser_accepts_routing_feedback_flags`
  -> `tests/test_console_routing_feedback.py::test_routing_feedback_store_flags_are_mutually_exclusive`
- [ ] authz 矩阵与新 schema 同步通过
  -> `tests/security/test_authz_matrix.py::test_every_api_route_is_classified`
  -> `tests/core/test_contracts.py::test_contracts_in_sync`
- [ ] `docs/contracts/semantics.md`、`docs/contracts/console.md` 先记录模型、存储、端点、flag 与守护用例。
- [ ] 证据 `docs/evidence/SLICE-410-routing-feedback.txt` 记录红态、实现、门禁结果。
- [ ] `python scripts/check.py --fast` 与 `--full` 全绿。

## 反例（先红）

- 基线没有 `RoutingFeedbackSignal`、`RoutingFeedbackStore`、反馈 store 模块，也没有
  `/api/routing/feedback`、`/api/bindings` 与 `--routing-feedback-dir/--routing-feedback-db`；
  新增测试在基线上因 ImportError、404/405 与 argparse 未知参数失败。

## 5 问威胁建模（10 分钟）

1. **数据**：用户反馈文本（含 `utterance`、可选决策快照与 Agent id）、`data_class` 标注与
   90 天保留期；审计只落哈希，不落原文。
2. **调用方**：控制台/API 调用方（`chat.run` 提交反馈）、语义管理员（`semantics.write` 读取反馈）、
   运维读取绑定（`ops.read`）。
3. **信任边界**：租户只能来自已鉴权 `Principal.tenant`，请求体白名单拒绝 `tenant`、`signal_id`、
   `created_at`、`review_status` 注入；文件后端 `safe_join` 防路径逃逸；Postgres 全部参数化查询；
   `GET /api/bindings` 不返回其他租户绑定。
4. **恶意 / 异常输入最坏结果**：超长文本被模型限制 2000 字；非法枚举/字段/无时区时间被 400 拒绝；
   损坏或不可达存储返回 503 固定错误码，不返回半成品或路径/DSN；反馈写入失败不影响已有数据。
5. **失败是否泄露信息**：错误信息只含固定错误码；审计 `target` 只含 kind，`args_hash`/`result_hash`
   为哈希；响应不回显存储内部信息。

## 证据

`docs/evidence/SLICE-410-routing-feedback.txt`：红态测试输出、实现摘要、`check.py --fast` / `--full`
结果与变更文件清单。
