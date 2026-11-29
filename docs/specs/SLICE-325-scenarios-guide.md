# SLICE-325 场景手册与 OpenAPI 连接器（ADR-0048 切片 3）

状态: active
依据: ADR-0048 已确认；0048-1（SLICE-323）与 0048-2（SLICE-324）已合并

## 意图

运维需要一条能照做的手册：从 `scenario list` 看到场景，`scenario instantiate` 装进
租户，看到「外部系统未就绪」时知道要创建 `secret://` 凭据并**启用**连接器占位，
然后从控制台「试运行」走到审批与审计记录。合同审阅模板的连接器不再靠手写全量
`ConnectorSpec`，而是由仓库里的 OpenAPI 文档在实例化时自动展开成逐操作工具。

## 契约（先改）

- `docs/contracts/connectors.md`：新增 `ConnectorStore.enable` 语义——只对已存在的
  禁用连接器生效，`auth_ref` 必须是 `secret://` 引用，其余定义不变；启用后按定义
  生成工具。CLI `connectors enable --id --auth-ref`（文件后端；注册表服务没有该
  端点）。
- `docs/contracts/scenarios.md`：`ScenarioConnector` 新增可选的 `openapi_spec`
  （模板目录内的相对路径），设置时实例化用 `import_openapi` 展开文档生成连接器
  （操作、方法、路径、风险与分级来自文档，占位仍 `enabled=false`、`tenant=null`）；
  路径不得越出模板目录。手册章节指向 `docs/guides/scenarios.md`。
- `docs/guides/scenarios.md`（新）：从模板到试运行的完整演练，含「连接器未就绪」
  时的行为与启用步骤。

## 完成判据

- [ ] 模板里的 `openapi_spec` 在实例化时展开成逐操作连接器 -> `test_template_openapi_spec_is_imported`
- [ ] `openapi_spec` 不能越出模板目录 -> `test_template_openapi_spec_cannot_escape_the_directory`
- [ ] 合同审阅模板使用随仓库的 OpenAPI 文档 -> `test_contract_review_uses_the_openapi_document`
- [ ] 控制台实例化 OpenAPI 模板 -> `test_console_instantiate_openapi_scenario`
- [ ] CLI 启用占位连接器 -> `test_cli_connector_enable`
- [ ] 启用必须给 `secret://` 引用 -> `test_connector_enable_requires_secret_reference`
- [ ] 已启用的连接器再启用不改写引用 -> `test_connector_enable_keeps_an_enabled_connector`
- [ ] 带 `openapi_spec` 的模板必须声明 `kind=openapi` -> `test_template_openapi_spec_needs_openapi_kind`
- [ ] 手册覆盖完整演练与未就绪行为 -> `test_guide_covers_the_full_walkthrough`
- [ ] `--full` 门禁通过

## 反例

实现前 `ScenarioConnector` 没有 `openapi_spec`，连接器存储没有 `enable`，CLI 没有
`connectors enable`，`docs/guides/scenarios.md` 不存在。

## 5 问威胁建模

1. **数据**：OpenAPI 文档随仓库发布，不含密钥；`auth_ref` 仍只允许 `secret://`。
2. **调用方**：运维 CLI 与控制台 compose 角色。
3. **信任边界**：文档只影响连接器的方法/路径/风险声明；执行仍走网关的路径与审批。
4. **恶意输入**：`openapi_spec` 校验为模板目录内的相对路径，`..`/绝对路径/越界都
   拒绝；文档本身由 `import_openapi` 校验（路径以 `/` 开头、operationId 唯一、上限）。
5. **失败是否泄露信息**：错误只报文件名与原因码。

## 范围外

- 可视化编排画布与在线模板市场（ADR 已否决）。
- 注册表服务端的连接器启用端点（CLI 用文件后端）。

## 证据

- `docs/evidence/SLICE-325-scenarios-guide.txt`
