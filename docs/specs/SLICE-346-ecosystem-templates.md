# SLICE-346 场景模板与连接器示例（生态补厚）

状态: in_progress
风险级别: low（只新增模板与示例文档，不改运行时；含一处既有测试集合断言的批准更新）
档位: full（改 `tests/` 与随包模板，需要独立证据）
依据: 用户 2026-12-01 的生态要求；用户同日批准扩展场景集合断言

## 意图

把内置场景从 2 个扩到 5 个，并给出 3 个可直接导入的真实系统连接器示例，让新用户
不用从零写模板与 OpenAPI 文档。模板只含占位与 `secret://local/...` 引用，示例文档
不含任何密钥。

## 完成判据

- [x] 五个内置模板都能加载、id 唯一、标题正确 ->
  `test_every_template_loads_with_a_unique_id`
- [x] 每个模板都有受众、描述、agent、含审批的步骤、示例与平台要求 ->
  `test_template_is_ready_for_the_console`
- [x] 模板连接器只用 https 与 `secret://local/...` ->
  `test_template_connectors_reference_secrets_only`
- [x] 模板文件不含密钥值 ->
  `test_template_does_not_carry_secret_values`
- [x] 三个连接器示例都能被 `import_openapi` 导入，工具 id、风险与写标记符合预期 ->
  `test_connector_example_imports`
- [x] 连接器示例不含密钥 ->
  `test_connector_examples_carry_no_secrets`
- [x] Jira 示例使用现行搜索端点 `/rest/api/3/search/jql` ->
  `test_jira_example_uses_the_live_search_endpoint`
- [x] 导入的连接器先 disable 再 enable 才能绑定 `auth_ref`（README 流程） ->
  `test_imported_connector_binds_auth_ref_after_disable_enable`
- [x] 控制台场景列表断言扩展到五个模板（用户 2026-12-01 批准只改集合） ->
  `test_console_lists_scenarios_with_readiness`
- [x] `--full` 门禁通过

## 反例

实现前 `templates/scenarios/` 只有两个模板、`examples/connectors/` 不存在；新用例先红。
`tests/test_console_scenarios.py` 的两处与 `tests/test_scenarios.py` 的两处集合断言
原本写死两个模板，扩展它们属于测试判据变更，已按 CLAUDE.md 停下并取得用户同意；只
改集合，不改其它断言。

## 契约（如涉及对外接口）

无产品接口变化。新增数据文件：

- `templates/scenarios/{expense-approval,employee-onboarding,procurement-quote}.json`
- `examples/connectors/{github-issues,jira-issues,slack-messages}.json` 与 README

`docs/guides/scenarios.md` 的内置模板说明同步为五个。

## 5 问威胁建模

1. **数据**：模板与 OpenAPI 文档；只有占位与 `secret://` 引用，无密钥值。
2. **调用方**：`scenario instantiate`、控制台场景页与 `connectors import-openapi`。
3. **信任边界**：示例文档来自仓库；真实调用仍需运维登记凭据，风险由 `x-risk-level`
   与连接器下限决定。
4. **恶意输入最坏结果**：模板校验失败只拒绝该模板；示例文档导入失败只影响该次导入。
5. **失败是否泄露信息**：文件不含密钥；错误沿用既有固定原因码。

## 证据

- `docs/evidence/SLICE-346-ecosystem-templates.txt`
