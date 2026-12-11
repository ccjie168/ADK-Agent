# SLICE-383 控制台 AI 工作台（问 AI 入口、命令面板兜底与首页重构）

状态: in_progress
风险级别: low（只改 Vue 前端壳与静态测试，不动鉴权、后端接口、依赖）
档位: full（新增可见行为与前端契约；不新增后端接口或依赖）

## 意图

把控制台首页从运维仪表盘改成以「问 AI」为中心的工作台：右上角常驻「问 AI」
胶囊按钮，首页给出大号输入框与建议词，命令面板对自由文本给出「问 AI」兜底，
Ask AI 页接收 `?q=` 预填。所有导航候选复用 `web/src/nav.ts` 这一份数据，不复制
页面清单；权限仍由 `auth.hasCapability` 决定，服务端接口不变。

## 完成判据（可执行）

- [ ] 右上角出现仅在 `chat.run` 能力下显示的「问 AI」按钮，点击进入 `/ask-ai`；
  侧栏既有 Ask AI 入口保留 ->
  `test_app_ask_ai_pill_is_capability_gated`
- [ ] 侧栏顶部有「快速搜索… Ctrl K」触发器，点击打开命令面板；Ctrl/Cmd+K 快捷键
  保持可用 ->
  `test_palette_shortcut_is_wired`
- [ ] 命令面板输入非空文本时在页面结果末尾追加「问 AI：<query>」兜底；无页面匹配
  时兜底是唯一结果；Enter 落在兜底时跳 `/ask-ai?q=<encoded>`，落在页面时仍跳页面；
  Ctrl/Cmd+K、上下键、Enter、Esc、焦点归还、`aria-modal`、背景滚动锁定全部保留 ->
  `test_palette_offers_ask_ai_fallback`、`test_palette_locks_background_scroll`
- [ ] 首页（运维与业务待办两种分支）顶部都有 AI 工作台：标题、一句说明、大号
  输入框与 3–4 个建议词；输入精确的导航名或路径时跳该页，否则跳
  `/ask-ai?q=<encoded>`；原指标卡、快捷操作与待办区块保留且视觉次之 ->
  `test_ai_home_composer_routes_navigation_and_free_text`
- [ ] `/ask-ai` 读取路由 `?q=`，预填输入框并聚焦，不自动发送 ->
  `test_ask_ai_view_prefills_from_query`
- [ ] 首页建议词、命令面板页面结果与侧栏入口都来自 `web/src/nav.ts`，不各自
  复制路由清单 ->
  `test_ai_entry_points_use_the_shared_nav_source`
- [ ] 重新构建 `web/dist`，产物包含新入口与文案 ->
  `test_console_ai_entries_are_built`
- [ ] 使用手册补「生态市场」页：签名目录、连接器安装需 `connectors.manage`、
  安装后默认停用并在连接器页启用、`--market-catalog`/`--market-keys` 启动参数、
  非连接器条目显示「需在 CLI 安装」 ->
  `test_guide_covers_the_market_page`
- [ ] `docs/contracts/console.md` 的前端壳一节记录新入口、问 AI 兜底与 `?q=`
- [ ] `python scripts/check.py --full` 全绿

## 反例（必须在实现前跑红）

- [ ] 反例 1：命令面板只列页面时，输入「总结最近失败的运行」按 Enter 只会提示
  「没有匹配的页面」，用户需要另找 Ask AI -> 期望出现「问 AI：<query>」兜底并
  跳转 -> `test_palette_offers_ask_ai_fallback`
- [ ] 反例 2：面板打开后页面仍可滚动，移动端背景随滚轮乱动 -> 期望打开时锁住
  `body` 滚动、关闭与卸载时恢复 -> `test_palette_locks_background_scroll`
- [ ] 反例 3：首页只有指标卡，无法从首页直接提问 -> 期望有输入框，自由文本跳
  `/ask-ai?q=` -> `test_ai_home_composer_routes_navigation_and_free_text`
- [ ] 反例 4：`/ask-ai?q=术语` 打开后输入框为空，用户要重打一遍 -> 期望预填并
  聚焦、不自动发送 -> `test_ask_ai_view_prefills_from_query`
- [ ] 反例 5：首页、面板、侧栏各维护一份页面清单，能力或文案漂移 -> 期望都从
  `web/src/nav.ts` 读取 -> `test_ai_entry_points_use_the_shared_nav_source`

## 契约（如涉及对外接口）

- `docs/contracts/console.md`「前端壳（`--ui`）」一节：新增右上角「问 AI」按钮
  （`chat.run`）、侧栏「快速搜索… Ctrl K」触发器、命令面板的「问 AI：<query>」
  兜底与 `/ask-ai?q=` 跳转、首页 AI 工作台与导航名/自由文本两种提交方向、
  `/ask-ai` 的 `?q=` 预填不自动发送。不新增 HTTP 接口，不改鉴权与能力映射。

## 5 问威胁建模（10 分钟）

1. 数据：页面标题/路径、用户在首页或命令面板输入的自由文本（可能含敏感内容）、
   当前 principal 的能力清单。输入只在前端路由与查询串中传递。
2. 调用方：已登录的控制台用户；点击或键盘操作由浏览器本地发起。
3. 信任边界：浏览器与后端 HTTP 之间。`?q=` 只作为前端预填，提交仍走既有
   `POST /api/ask-ai` 与服务端授权；导航候选只影响前端展示，不参与授权。
4. 恶意输入最坏结果：把自由文本拼进路由/HTML 导致注入或越权。缓解：Vue 模板
   默认转义，不新增 `v-html`；查询串用 `encodeURIComponent`/router query 对象；
   目标能力仍由 `auth.hasCapability` 过滤，深链接仍由接口拒绝。
5. 失败是否泄露信息：不新增错误通道；能力清单缺失时仍只显示无能力约束入口，
   自由文本只进入既有的 Ask AI 请求，不回显服务端错误细节。

## 证据

- 反例红: `docs/evidence/SLICE-383-console-ai-home.txt`（新增用例在实现前失败）
- 实现后绿: `docs/evidence/SLICE-383-console-ai-home.txt`（`check --full` 输出尾巴）
