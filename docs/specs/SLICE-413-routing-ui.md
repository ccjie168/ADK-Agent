# SLICE-413 控制台 Vue 检查与更新入口（ADR-0066 切片 4）

状态: in_progress
风险级别: medium（前端写操作入口：绑定导入、建议审核与路由配置切换；全部由服务端能力门控）
档位: full
依据: `docs/decisions/ADR-0066-routing-feedback-and-model-selector.md` §5（2026-12-22 用户确认 Accepted）

## 意图

在控制台 Vue 提供意图路由语义层的检查与更新入口，而不是只有 API：

1. `/semantics` 语义层页（`ops.read` 可见；写操作按 `semantics.write` 门控）：
   - 术语表：保留现有只读列表；
   - 能力绑定：通过 `GET /api/bindings` 查看当前租户绑定（capability_id、concept_id、tool_id、
     agent_ref、data_classes、required_capability），支持粘贴/导入 JSON 调用
     `POST /api/import/bindings` 原子替换；
   - 路由试算：输入文本与 scheme_id，调用 `POST /api/semantics/decide` 展示 decision、候选、
     分数、原因、selector 与 model_alias；
   - 反馈与建议：查看反馈列表（`GET /api/routing/feedback`）与建议队列
     （`GET /api/routing/suggestions`），支持触发聚合（`POST /api/routing/suggestions/aggregate`）
     与对建议接受/拒绝（`POST /api/routing/suggestions/{id}/decide`，可填审核备注）；
   - 路由设置：通过 `GET /api/routing/config` 查看、`PUT /api/routing/config` 切换本租户
     `selector`（off / clarify_only）。
2. `/import` 导入页新增「能力绑定」类型，复用 `POST /api/import/bindings`。
3. `/chat` 与 `/ask-ai` 在澄清/未路由与收到回复后提供反馈入口：选择正确 Agent 或负反馈，提交
   `clarify_choice` / `user_correction` / `negative_feedback` 到 `POST /api/routing/feedback`
   （`source` 分别为 `console_chat` / `ask_ai`，带 utterance 与可用时 decision_snapshot）。
4. Ask AI 结果展示 `selector` / `model_alias` 与回退标记；`/api/ask-ai` 响应新增
   `selector_fallback: bool`（选择器尝试后回退为 true），契约先更新 `docs/contracts/console.md`。
5. `web/dist` 随源码重建并提交；更新 `docs/contracts/console.md`（Ask AI 响应字段与守护用例）。
6. 新增源级与产物级守护用例覆盖上述入口。

不改变既有接口授权判定；不新增后端路由（复用 410–412 已登记路由），authz 矩阵维持覆盖。

## 完成判据（可执行）

- [ ] 语义层页包含绑定查看/导入、路由试算、反馈与建议审核、路由设置入口，写操作按
  `semantics.write` 门控
  -> `tests/test_console_routing_ui.py::test_semantics_view_has_bindings_replay_review_and_config_entries`
- [ ] 导入页支持 `bindings` 类型
  -> `tests/test_console_routing_ui.py::test_import_view_supports_bindings_kind`
- [ ] 聊天与 Ask AI 提供反馈入口（三种反馈类型）与 selector / 回退展示
  -> `tests/test_console_routing_ui.py::test_chat_and_ask_ai_offer_feedback_and_selector_display`
- [ ] 构建产物包含新增路由入口
  -> `tests/test_console_routing_ui.py::test_built_bundle_includes_routing_ui_entries`
- [ ] `/api/ask-ai` 在模型选择器回退时返回 `selector_fallback=true`，正常时为 false
  -> `tests/test_console_routing_selector.py::test_ask_ai_reports_selector_fallback_flag`

## 反例（先红）

在实现前运行 `tests/test_console_routing_ui.py` 与新增 `/api/ask-ai` 用例：语义层页尚无
`/api/bindings`、`/api/semantics/decide`、`/api/routing/config` 等入口，导入页无 bindings 选项，
聊天/Ask AI 无反馈与回退展示，响应无 `selector_fallback`，用例失败；实现并重建 `web/dist` 后转绿。

## 5 问威胁建模

1. **低权限用户能否通过 UI 改语义资产？** 页面写操作按 `semantics.write` 渲染，服务端仍按
   `semantics.write` / `chat.run` / `ops.read` 强制鉴权，绕过 UI 直接调 API 仍被拒绝。
2. **反馈是否会把用户原文或敏感数据带进日志/审计？** 反馈走既有限额与白名单，审计只记哈希；
   UI 只提交当前会话文本与既有决策快照，不额外拼接密钥或凭据。
3. **路由试算/绑定导入的粘帖 JSON 是否有注入或 XSS？** 使用 Vue 文本插值渲染，不拼 HTML；
   JSON 由服务端 Pydantic 白名单校验，错误只显示固定错误码。
4. **模型选择器回退是否可见？** Ask AI 展示 `selector`、`model_alias` 与 `selector_fallback`
   标记，用户能区分确定性结果与模型选择/回退。
5. **构建产物是否与源码一致？** `npm run build` 重建 `web/dist`，守护用例检查源码与产物都含新入口。

## 证据

- 证据文件：`docs/evidence/SLICE-413-routing-ui.txt`（红态、`npm run build`、定向用例与全量门禁输出）。
- 源级用例与产物用例全绿后重跑全量门禁并写入证据。

## 边界与不变量

- 不新增依赖、模型通道或后端路由；`web/dist` 与源码同提交。
- 既有 Vue 守护（语义层 `ops.read`、导入页 `runs.read`、Ask AI `runAskAi(` 仅定义一次、聊天
  `chat-composer`、实时刷新）保持通过。
- 写操作入口只在具备对应能力时显示，服务端授权保持唯一判定点。
