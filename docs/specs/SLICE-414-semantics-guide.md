# SLICE-414 语义层页内使用说明与试算示例（用户请求，2026-12-22）

状态: in_progress
风险级别: low（只读说明与前端示例填充，无新增接口、无写路径变化）
档位: full
依据: 用户 2026-12-22 会话请求“做使用说明”（在 SLICE-413 控制台入口之上的页内说明）

## 意图

在 `/semantics` 语义层页顶部增加页内使用说明，让首次进入的运营/管理员能按流程理解和使用：

1. 说明语义层的定位与六步流程：术语表 → 能力绑定 → 路由试算 → 对话/Ask AI 使用 →
   反馈与建议人工审核 → 路由设置与评估（`route-eval`、`selector` 默认 `off` / `clarify_only`）。
2. 给出权限说明：查看需要 `ops.read`，导入绑定、审核建议与修改路由设置需要 `semantics.write`。
3. 提供可折叠的示例：
   - 路由试算示例文本按钮（点击填充输入框，不自动发送）：`帮我查订单物流`、`我要查订单和退款`、
     `今天天气怎么样`；
   - 能力绑定 JSON 片段示例（只读展示，说明 `capability_id`、`concept_id`、`tool_id`、`agent_ref`、
     `data_classes`、`required_capability` 字段）。
4. 保留现有术语表、能力绑定、路由试算、反馈与建议、路由设置区块与所有权限门控不变；不新增
   后端接口或数据写入入口。
5. 更新 `docs/contracts/console.md` 的 Vue 页面说明，重建 `web/dist`，补充源级与产物级守护用例。

## 完成判据（可执行）

- [ ] 语义层页包含使用说明标题、六步流程、权限说明、可折叠试算示例与绑定 JSON 示例，并暴露
  示例填充按钮
  -> `tests/test_console_routing_ui.py::test_semantics_view_includes_inline_usage_guide`
- [ ] 构建产物包含“使用说明”与示例文本
  -> `tests/test_console_routing_ui.py::test_built_bundle_includes_routing_ui_entries`

## 反例（先红）

先追加 `test_semantics_view_includes_inline_usage_guide` 并运行：当前 `SemanticsView.vue` 不含
“使用说明”、流程说明、`REPLAY_EXAMPLES` 或 `<details>` 示例区，测试失败；实现并重建 `web/dist`
后转绿。该用例同时锁定权限说明与关键流程文字，删掉说明区即失败。

## 5 问威胁建模

1. **是否新增写入口或绕过权限？** 否。仅展示静态说明与填充本地输入，不调用写接口；原写操作仍由
   服务端 `semantics.write` 强制。
2. **示例内容是否可能注入脚本？** 示例为静态常量与 Vue 文本插值，不使用 `v-html`，无用户输入拼
   HTML。
3. **示例填充是否会误触发请求？** 不会。按钮只把文本写入试算输入框，仍需用户点击“试算”才调用
   `POST /api/semantics/decide`。
4. **是否泄露密钥或敏感数据？** 示例绑定仅含演示字段与占位 Agent 引用，不含密钥、凭据或真实
   租户数据。
5. **是否影响现有页面行为或实时刷新？** 不修改数据加载、权限门控与 `useLiveRefresh` 逻辑，仅新增
   静态区块和本地输入填充函数。

## 证据

- 证据文件：`docs/evidence/SLICE-414-semantics-guide.txt`（红态、`npm run build`、定向用例与全量门禁输出）。

## 边界与不变量

- 不新增后端路由、依赖或 store；`web/dist` 与源码同步提交。
- 既有 Vue 守护（`ops.read`、`术语表存储不可用`、`EmptyState`、`useLiveRefresh`、页面 header 等）
  全部保持通过。
