# SLICE-322 插件入口（ADR-0047 切片 3）

状态: active
依据: ADR-0047 已确认（2026-11-28）；0047-1、0047-2 已合并

## 意图

第三方可以在不改平台代码的前提下扩展工具源。插件通过 `adk_agent.plugins` entry point
注册，声明自己实现的 `api` 版本；平台默认不加载任何插件，只有显式 `--plugins`
时加载，加载失败只记审计、不阻断启动。插件产出的工具默认 L3（需要审批）且只能通过
`secret://` 引用取密钥。

## 契约（先改）

- `docs/contracts/plugins.md`（新）：entry point 组名、插件对象形状、`api` 版本、
  失败语义、工具风险下限。
- `core.plugins`：`PLUGINS_API = 1`、`PLUGIN_GROUP = "adk_agent.plugins"`、
  `PluginError`、`Plugin`（`name`、`api`、`tools()`；`version` 可选，仅展示）；插件用 `api` 属性声明版本。
- CLI：`adk-agent plugins list`（JSON，含失败项与原因）；`serve-tool-gateway --plugins`
  （默认关闭）。

## 完成判据

- [ ] 入口点按组加载并把 `tools()` 变成工具 -> `test_loader_reads_entry_points`
- [ ] `api` 不匹配即拒绝该插件 -> `test_api_mismatch_is_rejected`
- [ ] 加载失败不阻断其它插件 -> `test_failed_plugin_does_not_block_others`
- [ ] 插件工具风险被抬到 L3 且要求审批 -> `test_plugin_tools_are_raised_to_l3`
- [ ] 已声明 L4 的工具保持 L4 -> `test_high_risk_plugin_tools_are_kept`
- [ ] 元组形式与非法条目 -> `test_tuple_tools_and_duplicates`
- [ ] 插件工具与既有工具冲突即拒 -> `test_plugin_tool_conflicts_with_gateway_tools`
- [ ] 失败项记审计 -> `test_plugin_failure_is_audited`
- [ ] 缺 `tools()` 的插件合法但无工具 -> `test_plugin_without_tools_is_valid`
- [ ] `plugins list` 输出插件与失败项 -> `test_cli_plugins_list`
- [ ] 网关默认不加载插件 -> `test_gateway_does_not_load_plugins_by_default`
- [ ] `tools()` 阶段的失败也记审计 -> `test_tools_phase_failures_are_audited`
- [ ] 非法条目不让启动崩溃 -> `test_plugin_item_errors_never_escape`
- [ ] 插件之间同名记录并跳过 -> `test_cross_plugin_duplicate_is_skipped`
- [ ] `--tools` 与插件工具共存 -> `test_gateway_keeps_file_tools_when_plugins_are_loaded`
- [ ] 只有插件也能起网关 -> `test_gateway_runs_with_plugins_alone`
- [ ] `--full` 门禁通过

## 反例

实现前没有 `core/plugins.py` 与加载器，CLI 也没有 `plugins` 子命令；用例 ImportError
或断言失败。

## 5 问威胁建模

1. **数据**：插件是进程内代码，工具参数照常走网关审批与审计。
2. **调用方**：`serve-tool-gateway` 与运维 CLI。
3. **信任边界**：插件在进程内执行，只有运维 `--plugins` 时才加载；插件工具风险下限 L3。
4. **恶意输入**：插件返回的 `tools()` 结果必须校验为 `ToolSpec` 或可调用；非法项跳过并
   记为失败。
5. **失败是否泄露信息**：失败只记入口点名字与异常类型，不打印异常内容里的敏感值。

## 范围外

- 插件的热加载、隔离进程、插件市场的分发。
- 0048 场景模板。

## 证据

- `docs/evidence/SLICE-322-plugins.txt`
