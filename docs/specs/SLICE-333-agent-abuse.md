# SLICE-333 Agent 对抗性回归（ADR-0052 切片 2）

状态: in_progress
依据: ADR-0052 已确认（2026-11-29）；0052-1（SLICE-332）已合并

## 意图

把 Agent 运行路径上的滥用场景固化成回归：连接器路径与主机越界、MCP 工具描述里的
提示注入、跨租户检索、检索内容里的提示注入。全部使用进程内假对象与现有组件，不新增
模型通道或外部调用。

## 契约（先改）

- 无对外接口变化；这是测试补齐。

## 完成判据

- [x] 连接器路径越界（前缀外、绝对 URL）被拒绝 `path_denied` ->
  `test_connector_path_escape_is_denied`
- [x] 连接器主机越界（`//host/...`）被拒绝 `path_denied` ->
  `test_connector_host_escape_is_denied`
- [x] MCP 工具描述里的提示注入不会进入 ToolSpec ->
  `test_mcp_tool_description_injection_is_dropped`
- [x] 检索不返回其他租户的文档 ->
  `test_rag_hides_other_tenant_documents`
- [x] 检索结果里的注入文本被 RagGuard 过滤 ->
  `test_retrieval_guard_blocks_injection`
- [x] `--full` 门禁通过

## 反例

实现前这些用例不存在；若移除路径/主机检查、把描述写进 ToolSpec、或去掉 ACL 与
RagGuard，相应用例失败。

## 5 问威胁建模

1. **数据**：假连接器规格、假 MCP 发现结果与内存检索源；不含真实密钥。
2. **调用方**：测试进程直接调用工具与检索组件。
3. **信任边界**：外部系统返回的路径、主机与工具描述，以及检索文档里的指令。
4. **恶意输入**：前缀外路径、绝对 URL、`//host` 路径、注入描述、跨租户文档。
5. **失败是否泄露信息**：断言固定错误码与空结果，不打印外部内容。

## 范围外

- 0052-3 平台扫描与依赖更新。
- 0052-4 被动 DAST baseline。
- 真实 MCP 服务器或外部连接器。

## 证据

- `docs/evidence/SLICE-333-agent-abuse.txt`
