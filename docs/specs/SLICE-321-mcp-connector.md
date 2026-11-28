# SLICE-321 MCP 服务器即连接器（ADR-0047 切片 2）

状态: active
依据: ADR-0047 已确认（2026-11-28）；0047-1 已合并

## 意图

`kind="mcp"` 的连接器不再只是标签：网关启动时对每个启用的 MCP 连接器 `list_tools`，
把服务器工具按 `<connector-id>.<tool>` 注册进工具网关，调用经同一套审批、幂等与审计。
`stdio` 与 `http` 两种传输都由连接器声明，密钥仍只用 `secret://`。

## 契约（先改）

- `ConnectorSpec` 新增 `mcp_transport`/`mcp_command`/`mcp_args`；`kind` 决定形状：
  `mcp` 的 transport 可省略（省略即惰性，兼容旧标签记录），`stdio` 还要 command；
  `mcp` 不得有 `operations`；`http`/`openapi`
  必须有 `methods`，`path_prefixes` 缺省 `["/"]`；非 `mcp` 连接器不得带 `mcp_*` 字段。
- `base_url` 允许 `stdio://<name>` 作为 stdio 连接器的占位。
- `docs/contracts/connectors.md` 增加「MCP 连接器」一节。

## 完成判据

- [ ] 服务器工具按连接器前缀注册 -> `test_build_mcp_tools_prefixes_and_carries_risk`
- [ ] 工具名重复即报错 -> `test_build_mcp_tools_rejects_duplicate_names`
- [ ] 调用参数原样传给服务器 -> `test_call_tool_passes_arguments`
- [ ] 连接失败映射为 `connector_unavailable` -> `test_call_tool_surfaces_errors`
- [ ] `isError` 结果映射为 `tool_error` -> `test_tool_error_result_is_denied`
- [ ] 连接器形状按 kind 校验 -> `test_mcp_connector_model_rules`
- [ ] HTTP 连接器不产出 MCP 工具 -> `test_http_connectors_do_not_build_mcp_tools`
- [ ] 发现工具 -> `test_discover_tools_lists_names`
- [ ] stdio 命令未列入白名单时不启动 -> `test_stdio_commands_need_an_allowlist`
- [ ] 健康检查不执行未列入白名单的 stdio 命令 -> `test_health_check_never_runs_a_stdio_command`
- [ ] 列入白名单时健康检查会探测 -> `test_health_check_probes_an_allowed_stdio_command`
- [ ] 没有 transport 的旧记录不连接、不产出工具 -> `test_transport_less_records_stay_inert`
- [ ] `--full` 门禁通过

## 反例

实现前没有 `tools/mcp_connectors.py`、`ConnectorSpec.mcp_transport`，也没有网关侧的
发现步骤；八条用例 ImportError 或断言失败。

## 5 问威胁建模

1. **数据**：MCP 工具参数由调用方给出；连接器记录不含密钥。
2. **调用方**：工具网关、agent 的工具调用。
3. **信任边界**：`stdio` 子进程只继承 SDK 默认环境变量；`http` 只连连接器声明的
   `base_url`，调用方不能改目标；`secret://` 引用解析后作 Bearer 头。
4. **恶意输入**：MCP 服务器返回任意结构；结果只做 `structuredContent`/文本投影，
   错误映射为固定码；超时 10/30 秒。
5. **失败是否泄露信息**：错误只含固定码与连接器 id。

## 范围外

- 插件入口（0047-3）。
- MCP 工具的静态目录条目（需要启动时发现，控制台目录仍是文件）。

## 证据

- `docs/evidence/SLICE-321-mcp-connector.txt`
