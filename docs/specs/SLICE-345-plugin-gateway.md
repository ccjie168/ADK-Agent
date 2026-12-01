# SLICE-345 工具网关接入插件宿主（ADR-0054 slice 2）

状态: in_progress
风险级别: high（插件执行路径换成隔离子进程，涉及审批/幂等/审计边界）
档位: full
依据: ADR-0054 已确认（2026-12-01）；SLICE-344 已交付宿主协议

## 意图

把 SLICE-344 的 `PluginHost` 接进 `serve-tool-gateway`：`--plugins` 仍是总开关，
`--plugin-allow <name>`（可重复）按名称放行；放行的插件各起一个宿主子进程，网关只拿
工具元数据，审批、幂等键、授权与审计仍在网关执行。未放行的插件不启动。旧的同进程
加载路径保留一个版本，只通过隐藏开关 `--plugin-in-process` 使用。

## 完成判据

- [x] `--plugins` 不带放行名单时不启动任何插件，并提示用 `--plugin-allow` ->
  `test_gateway_starts_no_plugin_without_allow`
- [x] `--plugin-allow` 只启动列出的插件；未列出的不加载 ->
  `test_plugin_allow_filters_entry_points`
- [x] 宿主工具变成网关 `ToolSpec`，handler 经 `host.invoke` 调用 ->
  `test_host_tools_are_gateway_tools`
- [x] 插件加载失败审计 `plugin.load_failed` 并跳过，不阻断其它插件 ->
  `test_host_load_failure_is_audited_and_skipped`
- [x] 宿主崩溃/超时映射 `plugin_crashed`，未知工具映射 `unknown_tool` ->
  `test_host_crash_maps_to_plugin_crashed`
- [x] `--plugin-allow` 或 `--plugin-in-process` 缺 `--plugins` 时退出 1；两者同用退出 1 ->
  `test_plugin_flags_require_plugins`
- [x] 隐藏开关 `--plugin-in-process` 保留旧路径（既有 `tests/test_plugins.py` 断言不变）->
  `test_plugin_in_process_keeps_the_legacy_loader`
- [x] 网关关闭时回收所有宿主进程 ->
  `test_hosts_are_closed_with_the_gateway`
- [x] 跨宿主重复 `tool_id` 拒绝启动并映射 `invalid tool set` ->
  `test_duplicate_tool_ids_exit_with_invalid_tool_set`（真实子进程重复由
  `test_duplicate_tool_ids_raise_invalid_tool_set` 覆盖）
- [x] 启动期非受控异常也回收已启动宿主 ->
  `test_start_hosts_closes_hosts_on_unexpected_start_error`
- [x] 网关侧把低于 L3 的宿主工具抬到 L3 并强制审批 ->
  `test_tool_spec_floors_risk_at_l3`
- [x] `--full` 门禁通过

## 反例

实现前 CLI 没有 `--plugin-allow`/`--plugin-in-process`，`--plugins` 直接同进程加载；
新增用例先红。既有 `tests/test_plugins.py` 对 `_plugin_tool_specs` 的断言不改。
其中两条 CLI 用例只把 argv 加上 `--plugin-in-process`（断言未改）：`--plugins` 现在默认
不放行任何插件，旧同进程加载变成显式兼容开关。`tests/test_audit_sink_wiring.py` 的
`_load_tools` stub 换成 `FunctionRegistry([])`（断言未改），因为分支按契约读取 `.specs()`。

## 契约（如涉及对外接口）

- 先改 `docs/contracts/plugins.md`：CLI 放行语义、隐藏兼容开关、宿主工具到网关的
  错误码映射、审计事件（`plugin.load_failed` / 工具审计的 `plugin_crashed`）。
- 更新 `docs/contracts/tool_gateway.md` 的错误码表（若缺 `plugin_crashed`）。

## 5 问威胁建模

1. **数据**：插件工具元数据、调用参数与结果。密钥仍由网关解析，宿主不接触。
2. **调用方**：工具网关的 HTTP 调用方；放行名单由运维在启动时给出。
3. **信任边界**：插件代码只在宿主子进程执行；网关进程不 import。未放行的插件不启动。
4. **恶意输入最坏结果**：插件崩溃/超时只让该次工具调用失败（`plugin_crashed`），
   不影响网关；非法结果与未知工具返回固定错误码；工具名冲突拒绝启动。
5. **失败是否泄露信息**：审计只记固定原因码与异常类型名；stderr 只保留有界片段用于
   启动错误提示。

## 证据

- `docs/evidence/SLICE-345-plugin-gateway.txt`
