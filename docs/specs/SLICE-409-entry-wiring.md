# SLICE-409 入口接入与路由审计（ADR-0065 切片 4）

状态: in_progress
风险级别: high（改 `/api/chat` 与 `/api/chat/stream` 入口行为并新增绑定导入端点；授权判定不变）
档位: full
依据: `docs/decisions/ADR-0065-intent-agent-routing.md`（2026-12-21 用户确认 Accepted）

## 意图

把 SLICE-406/407/408 的契约、评估与强化路由接到真实入口，并让每次路由决策可回查：

1. 控制台新增 `--bindings-dir` / `--bindings-db`（互斥）构建 `CapabilityBindingStore` 并注入
   `build_console_app(..., bindings=...)`；沿用 `terminology` 参数与 CLI helper 模式。
2. `/api/chat` 与 `/api/chat/stream`：显式给出非空 `agent` 时行为不变且不走路由；
   未给 `agent`（缺省、`null` 或空串）时以租户第一个术语表 + 绑定 store + 调用方能力
   （`_caps_for`）与 `data_classes`（OIDC attributes，缺省不限制）调用 `route_decision`：
   - `single` → 用选中 `agent_ref.id` 作为 agent 运行，响应/`done` 事件带 `agent` 字段；
   - `clarify` → 409 `{"error":"agent_ambiguous","decision": ...}`；
   - `none` / `fallback` → 400 `{"error":"no_agent_route","decision": ...}`；
   - 路由未配置 → 400 `{"error":"agent_required"}`；store 不可用 → 503 `{"error":"routing_unavailable"}`。
3. 新增 `POST /api/semantics/decide`：按 `scheme_id` + `text` 用租户绑定与治理上下文产出
   `RouteDecision` JSON；需要 `chat.run`。
4. 新增 `POST /api/import/bindings`：需要 `semantics.write`；要求 `agent_ref` 必填、概念存在、
   已加载 Agent 存在；配置了工具目录时校验 `tool_id` 存在；原子替换租户绑定并写 `bindings.import` 审计。
5. `/api/ask-ai`：`bindings` 为空或缺省时读取租户绑定 store；响应新增 `decision` 字段；
   保留既有 `hits` / `scheme_id` 兼容。
6. 每次路由决策写 `routing.decision` 审计事件：`target` 为 `single:<agent_id>` 或决策类型，
   `args_hash = hash(utterance)`，`result_hash = hash(decision JSON)`，`agent_ref` 为选中 Agent
   （非 single 用 `routing@0` 占位）。不写原文。
7. Vue 控制台对话页增加“自动路由”选项（默认），Ask AI 展示 `decision` 摘要；重新构建 `web/dist`。

不改既有授权判定（`/api/chat*` 仍需 `chat.run`，`/api/ask-ai` 维持现有校验），
不新增依赖，不改测试判据（仅按既有 authz 矩阵约定登记新路由）。

## 完成判据（可执行）

- [ ] 缺省 agent 的 `/api/chat` 走路由到绑定 Agent，并在响应与审计中留痕
  -> `tests/test_console_intent_routing.py::test_chat_without_agent_routes_to_bound_agent`
- [ ] 显式 agent 跳过路由与 `routing.decision` 审计
  -> `tests/test_console_intent_routing.py::test_chat_explicit_agent_skips_routing`
- [ ] 歧义路由返回 409 与候选列表，并写 `routing.decision`
  -> `tests/test_console_intent_routing.py::test_chat_ambiguous_route_returns_candidates`
- [ ] 无命中返回 400 `no_agent_route`；治理过滤全部候选时返回 `fallback`
  -> `tests/test_console_intent_routing.py::test_chat_no_route_returns_400`
  -> `tests/test_console_intent_routing.py::test_chat_route_applies_governance_filter`
- [ ] `/api/semantics/decide` 按调用方 `data_classes` 在决策前剔除候选
  -> `tests/test_console_intent_routing.py::test_semantics_decide_endpoint_applies_data_class_filter`
- [ ] `/api/ask-ai` 读取绑定 store 并返回 `decision`，保留 `hits`；无术语表时同样写
  `routing.decision` 审计
  -> `tests/test_console_intent_routing.py::test_ask_ai_returns_decision_and_uses_stored_bindings`
  -> `tests/test_console_intent_routing.py::test_ask_ai_no_scheme_audits_routing_decision`
- [ ] 绑定导入需要 `semantics.write`，拒绝缺 `agent_ref` 或未知概念，成功后写审计
  -> `tests/test_console_intent_routing.py::test_import_bindings_requires_semantics_write`
  -> `tests/test_console_intent_routing.py::test_import_bindings_validates_agent_ref_and_concept`
- [ ] SSE 入口同样支持缺省 agent 路由并在 `done` 中带 `agent`
  -> `tests/test_console_intent_routing.py::test_chat_stream_without_agent_routes`
- [ ] CLI 接受 `--bindings-dir` / `--bindings-db` 且互斥
  -> `tests/test_console_intent_routing.py::test_console_parser_accepts_bindings_flags`
  -> `tests/test_console_intent_routing.py::test_bindings_store_flags_are_mutually_exclusive`
- [ ] `docs/contracts/console.md`、`docs/contracts/semantics.md` 先于代码记录新端点、入口路由、
  审计事件与构建参数；`tests/security/test_authz_matrix.py` 登记新路由。
- [ ] Vue 视图与 `web/dist` 重新构建并纳入变更。
- [ ] 证据 `docs/evidence/SLICE-409-entry-wiring.txt` 记录红态、实现、门禁结果。
- [ ] `python scripts/check.py --fast` 与 `--full` 全绿。

## 反例（先红）

- 408 结束时 `build_console_app` 没有 `bindings` 参数，`FileCapabilityBindingStore` 未接入，
  `/api/semantics/decide` 与 `/api/import/bindings` 不存在，缺省 agent 的 `/api/chat` 返回 400
  `unknown agent`，CLI 不识别 `--bindings-dir`；新增测试在基线上因 TypeError / 404 / 解析失败而红。

## 5 问威胁建模（10 分钟）

1. **数据**：对话消息、路由决策、绑定列表；审计只落 `args_hash` 与 `result_hash`，不落消息原文。
2. **调用方**：控制台登录用户（Bearer/OIDC）、Vue 前端、运维通过 CLI 配置；`bindings` 导入是管理动作。
3. **信任边界**：能力与数据分级只从已鉴权 `Principal`（`_caps_for` 与 OIDC attributes）推导，
   不接受请求体自报；绑定导入先校验 `semantics.write` 再解析请求体；租户来自 `Principal.tenant`，
   绑定 store 按租户隔离；`_resolve_chat_agent` 只接受路由产物里的 `agent_ref.id`，并仍需经过既有
   runtime 查找、策略 `allowed` 与配额检查。
4. **恶意 / 异常输入最坏结果**：伪造 `agent_ref` 或跨租户概念在导入校验被拒；请求体注入
   `capabilities`/`data_classes` 字段被忽略（模型 `extra="forbid"` 或在端点不读取）；store 不可用
   返回 503 且不落半成品；路由失败返回 400/409 不执行任何 Agent。
5. **失败是否泄露信息**：错误响应只含固定错误码与 `RouteDecision`（候选为已授权范围内的绑定
   agent id / capability id），不回显存储 DSN、文件路径或异常文本；审计事件不落消息原文。

## 证据

`docs/evidence/SLICE-409-entry-wiring.txt`：红态输出、实现摘要、Vue 构建结果与 `check.py --fast` /
`--full` 结果。
