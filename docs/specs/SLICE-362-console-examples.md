# SLICE-362 控制台示例目录与 OpenAPI 导入向导（FR-006 生态）

状态: in_progress
风险级别: medium（新增一个写路由与 UI；能力门控，示例为固定文件）
档位: full
依据: 用户 2026-12-02 要求示例在 UI 可见并用于引导配置

## 意图

让 `examples/connectors/` 的内置示例在控制台可见、可引导导入：

- `GET /api/connector-examples` 返回示例元数据：类型、连接器 id、工具、风险、数据分级、
  是否示意、是否可导入。
- `POST /api/connectors/import-openapi` 对 OpenAPI 示例做 dry-run 预览（工具、风险、
  数据分级、审批）与正式导入；示例名按目录精确匹配，不接受任意上传。
- 连接器页新增「内置示例」区：OpenAPI 卡片可预览并导入，MCP 卡片只展示 CLI 登记
  提示（stdio 需要 `--mcp-allow-command`）。
- 示例随 wheel 分发（`adk_agent/connector_examples`），安装版控制台也能读到。

MCP 的 UI 表单（transport/command/args）不在本切片：stdio 等于本地代码执行，需要先
写 ADR 确认白名单与权限模型。

## 完成判据

- [ ] 示例目录列出六份 OpenAPI 与两份 MCP 记录，含工具与示意标记 ->
  `test_connector_examples_lists_builtin`
- [ ] 目录需要 `connectors.read` -> `test_connector_examples_requires_connectors_read`
- [ ] 未配置连接器存储时目录仍可读 ->
  `test_examples_are_listed_without_a_connector_store`
- [ ] 导入需要 `connectors.manage` -> `test_import_requires_connectors_manage`
- [ ] dry-run 不写存储 -> `test_connector_example_preview_does_not_store`
- [ ] 正式导入写连接器与审计 -> `test_import_connector_example_adds_it`
- [ ] 未知、路径式、MCP 示例与非布尔 `dry_run` 被拒 ->
  `test_import_rejects_unknown_and_mcp_examples`
- [ ] 同 id 不同定义返回 409 -> `test_import_conflict_is_reported`
- [ ] 重新导入返回存储中的记录（含启用状态） ->
  `test_reimport_reports_the_stored_record`
- [ ] `base_url` 覆盖生效 -> `test_import_base_url_override_is_used`
- [ ] 连接器页接入示例目录与导入接口 -> `test_connectors_view_lists_builtin_examples`
- [ ] 连接器页对 MCP 示例只展示提示 ->
  `test_connectors_view_keeps_mcp_examples_read_only`
- [ ] 示例随 wheel 分发 -> `test_connector_examples_are_packaged`
- [ ] 示例目录缺失时报错 -> `test_missing_example_directory_is_an_error`
- [ ] `--full` 门禁通过

## 反例

实现前没有两个路由、Vue 页面没有示例区、`pyproject.toml` 没有示例打包规则：目录与
导入用例在基线上 404 / 403，Vue 与打包用例红。实现后全部转绿。

## 契约（如涉及对外接口）

- `docs/contracts/console.md`：新增 `GET /api/connector-examples` 与
  `POST /api/connectors/import-openapi` 的字段、能力、错误码与 dry-run 语义。
- OpenAPI 文档新增根级 `x-connector-id`，供目录推导连接器 id；导入器忽略未知根键。

## 5 问威胁建模

1. **数据**：仓库内置的示例 JSON；MCP 记录只含 `secret://` 引用，不含令牌。
2. **调用方**：目录读取需要 `connectors.read`；导入需要 `connectors.manage`。
3. **信任边界**：示例是固定文件，导入接口只接受内置文件名，不接受上传或路径；
   dry-run 不写存储、不写审计。导入会写一条连接器记录与 `connector.register` 审计，
   与现有注册路径一致。MCP 的 stdio 执行不在 UI 开放。
4. **恶意输入最坏结果**：路径式示例名按精确匹配被拒；错误示例由导入器校验。SAP、
   Manhattan、MES 与 MCP 示例指向占位地址，GitHub/Jira/Slack 指向公开 API；导入本身
   不出站，只有后续工具调用才会发起请求。非 admin 不能把导入写进其他租户。
5. **失败是否泄露信息**：错误码固定；目录不含密钥；导入响应不含凭据。

## 证据

- `docs/evidence/SLICE-362-console-examples.txt`
