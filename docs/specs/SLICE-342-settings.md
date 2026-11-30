# SLICE-342 设置页替换占位符

状态: in_progress
风险级别: low（纯前端页面，不涉鉴权、密钥、出网与租户隔离）
档位: full
依据: 用户 2026-11-30 确认：`/settings` 仍是 `PlaceholderView`，补一个最小设置页

## 意图

控制台的 `/settings` 现在只渲染「此面板将在后续切片迁到 Vue」的占位文案，是侧栏里
唯一的死入口。替换为真实设置页：外观（浅色/深色，与顶栏共用同一状态）、身份
（`/api/me` 的租户、主体、角色、能力清单）、关于（前端包版本）。不新增后端接口。

## 完成判据

- [x] `/settings` 使用设置页而不是占位组件 ->
  `test_settings_route_uses_the_settings_view`
- [x] 设置页提供浅色/深色选项 ->
  `test_settings_page_offers_theme_choices`
- [x] 顶栏与设置页共用同一份主题状态（provide/inject）->
  `test_settings_theme_state_is_shared_with_the_topbar`
- [x] 设置页显示身份与能力清单 ->
  `test_settings_page_shows_identity_and_capabilities`
- [x] 设置页显示前端包版本 ->
  `test_settings_page_shows_the_build_version`
- [x] `--full` 门禁通过

## 反例

实现前 `/settings` 指向 `PlaceholderView`，页面只有占位文案；设置页与主题 composable
不存在，五条用例红。

## 契约（如涉及对外接口）

- 无后端接口变化；沿用 `/api/me` 与既有 `adk_theme` localStorage 键。

## 5 问威胁建模

1. **数据**：当前主体的租户、角色与能力清单，来自已认证的 `/api/me`。
2. **调用方**：浏览器里的已登录控制台用户。
3. **信任边界**：无新增；页面只读 store 里已取回的数据。
4. **恶意输入最坏结果**：无用户输入；主题值只接受 `light`/`dark` 两个字面量。
5. **失败是否泄露信息**：只展示调用方自己的主体信息，不新增请求。

## 证据

- `docs/evidence/SLICE-342-settings.txt`
