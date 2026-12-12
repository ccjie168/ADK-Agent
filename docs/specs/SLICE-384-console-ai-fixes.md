# SLICE-384 控制台 Ask AI 能力一致性与浅色主题对比度修复

状态: implemented（待独立只读验证；未合并）
风险级别: low（只改 Vue 前端壳、主题 token 与静态测试，不动鉴权、后端接口、依赖）
档位: standard（修复已合并切片的验证问题，新增可见行为一致性；无新 ADR、无新依赖）

## 意图

修复 SLICE-383 验证者提出的两个问题：

1. Ask AI 入口能力不一致：右上角「问 AI」胶囊用 `chat.run`，但首页 AI 工作台、
   命令面板与侧栏 Ask AI 入口走共享导航数据里的 `runs.read`，`AskAiView` 的
   拒绝态也用 `runs.read`。统一为 `chat.run`，不改后端能力映射与接口。
2. 浅色主题对比度不足：`.ai-eyebrow` 用 `--coral-strong: #cc4426` 前景配
   `--coral-soft: #fff1ec` 背景，WCAG 比值 4.31:1，低于 AA 的 4.5:1。把浅色主题
   的 `--coral-strong` 改为 `#c33f22`（4.70:1）。深色主题保持不变。

## 完成判据（可执行）

- [ ] 右上角「问 AI」胶囊、侧栏 Ask AI 入口、`AskAiView` 拒绝态与共享导航数据中的
  `/ask-ai` 条目全部使用 `chat.run`；承载侧栏 Ask AI 的「运行」分组在
  `chat.run` 时也渲染 ->
  `test_ask_ai_entry_points_share_chat_run`
- [ ] 浅色主题 `--coral-strong`/`--coral-soft` 配 `.ai-eyebrow` 的 WCAG 对比度
  不低于 4.5:1；深色主题 token 不变 ->
  `test_ai_eyebrow_meets_light_theme_contrast`
- [ ] `docs/contracts/console.md` 前端壳一节记录 Ask AI 入口统一为 `chat.run`
- [ ] 重新构建 `web/dist` 并提交新产物
- [ ] `python scripts/check.py --fast` 与 `--full` 全绿

## 反例（必须在实现前跑红）

- [ ] 反例 1：只有 `chat.run`、没有 `runs.read` 的主体能看到右上角「问 AI」胶囊，
  但侧栏 Ask AI、命令面板与首页入口被 `runs.read` 过滤，`/ask-ai` 页面还提示需要
  `runs.read` -> 期望四个入口都只要求 `chat.run` ->
  `test_ask_ai_entry_points_share_chat_run`
- [ ] 反例 2：浅色主题 `.ai-eyebrow` 的珊瑚色文字对比度 4.31:1，低于 WCAG AA
  4.5:1 -> 期望 token 调整后达到 4.5:1 以上，且深色主题不变 ->
  `test_ai_eyebrow_meets_light_theme_contrast`

## 既有测试判据变更（需确认）

两个旧用例把 Ask AI 的旧能力写死为 `runs.read`，与本切片要求的 `chat.run` 冲突。
为保持用例与目标行为一致，做了最小修改，其余断言不变：

- `tests/test_console_vue_askai.py::test_ask_ai_view_fetches_ask_ai`：
  `assert "runs.read" in src` -> `assert "chat.run" in src`。
- `tests/test_console_vue_nav_capabilities.py::ENTRIES`：
  `("/ask-ai", "runs.read")` -> `("/ask-ai", "chat.run")`。

这是本切片唯一改动的既有测试判据；不做修改则门禁会继续验证旧行为。
对比度既有用例未改动、未放宽。

## 契约（如涉及对外接口）

- `docs/contracts/console.md`「前端壳（`--ui`）」一节：Ask AI 的四个入口
  （右上角胶囊、侧栏、命令面板/首页共享导航数据、`/ask-ai` 页面）统一要求
  `chat.run`。后端 `POST /api/ask-ai` 的能力检查不变（该接口本身仍是
  `runs.read` 语义，切片不改服务端）。

## 5 问威胁建模（10 分钟）

1. 数据：当前 principal 的能力清单；页面导航数据与主题 token。无用户输入新增。
2. 调用方：已登录的控制台用户；入口过滤在浏览器本地执行。
3. 信任边界：浏览器与后端 HTTP 之间。前端过滤只影响可见性，不构成授权；
   `POST /api/ask-ai` 仍由服务端按既有能力检查拒绝。
4. 恶意输入最坏结果：无新增输入通道。误改前端过滤最坏是入口显示或隐藏错误，
   不会绕过服务端授权。
5. 失败是否泄露信息：不新增错误通道；能力解析失败时仍按无能力处理，与服务端
   拒绝结果一致。

## 证据

- 反例红: `docs/evidence/SLICE-384-console-ai-fixes.txt`（新增用例在实现前失败）
- 实现后绿: `docs/evidence/SLICE-384-console-ai-fixes.txt`（`check --fast`/`--full`
  输出尾巴与构建产物）
