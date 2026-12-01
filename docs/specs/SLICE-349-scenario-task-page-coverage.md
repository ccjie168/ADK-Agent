# SLICE-349 场景与任务页纳入通用覆盖（micro）

状态: in_progress
风险级别: low（只改测试与文档，不改运行时）
档位: micro
依据: SLICE-348 验证发现的同类缺口

## 意图

`ScenariosView.vue` 与 `TasksView.vue` 在路由里、也有共享页头与描述，但不在
`tests/test_console_vue_pages.py` 的 `VIEWS`，通用页面检查漏掉了它们。补上成员并新增
一条锁定用例。

## 完成判据

- [x] 两个视图都在 `VIEWS`，通用页头与描述检查覆盖它们 ->
  `test_scenario_and_task_views_are_covered`、
  `test_every_view_uses_the_shared_header`、`test_views_describe_themselves`
- [x] `--full` 门禁通过

## 反例

先加 `test_scenario_and_task_views_are_covered`，实现前红（两个视图都不在 `VIEWS`）；
加入后连同既有两条通用检查转绿。

## 5 问威胁建模

只改测试清单；无数据、调用方、信任边界与泄露面变化。

## 证据

- micro 档位：证据写在 PR 描述里，不另建证据文件。
