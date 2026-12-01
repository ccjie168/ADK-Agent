# SLICE-348 设置页纳入通用页面覆盖（micro）

状态: in_progress
风险级别: low（只改测试与文档，不改运行时）
档位: micro
依据: SLICE-342 验证记录 N2

## 意图

`tests/test_console_vue_pages.py` 的 `VIEWS` 漏了 `SettingsView.vue`，设置页没有卷入
「每个页面用共享页头并自带描述」的通用检查。补上成员并新增一条锁定用例。

## 完成判据

- [x] `SettingsView.vue` 在 `VIEWS` 里，通用页头与描述检查覆盖它 ->
  `test_settings_view_is_covered`、`test_every_view_uses_the_shared_header`、
  `test_views_describe_themselves`
- [x] `--full` 门禁通过

## 反例

先加 `test_settings_view_is_covered`，实现前红（`SettingsView.vue` 不在 `VIEWS`）；
加入后连同既有两条通用检查转绿。

## 5 问威胁建模

只改测试清单；无数据、调用方、信任边界与泄露面变化。

## 证据

- micro 档位：证据写在 PR 描述里，不另建证据文件。
