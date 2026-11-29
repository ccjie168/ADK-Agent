# SLICE-323 场景模板与实例化（ADR-0048 切片 1）

状态: active
依据: ADR-0048 已确认（2026-11-28）；ADR-0047 已全部交付

## 意图

业务用户不再从"配一个 agent"开始，而是选一个场景：模板声明这个场景解决什么问题、
有哪些 agent、计划与审批点、依赖哪些外部系统、业务术语怎么说、示例输入是什么。
`adk-agent scenario instantiate` 用现有 compose 发布路径把模板装上：登记禁用的连接器
占位（等运维填 `secret://`）、导入术语表、发布 agent、写一条 `scenario.instantiated`
审计并留下一条实例化记录。模板随仓库发布，不含任何真实密钥；实例化先做完全部校验与
可失败步骤，连接器冲突等中途失败都不留半成品 agent。

## 契约（先改）

- `docs/contracts/scenarios.md`（新）：模板字段（`id`、`version`、`title`、
  `description`、`audience`、`agents`、`plan`、`connectors`、`terminology`、
  `examples`、`requires`）、占位语义（连接器 `enabled=false`，`auth_ref` 只允许
  `secret://`）、实例化记录形状、幂等与冲突语义、实例化顺序与回滚、错误码、审计
  `scenario.instantiated`（`template_id`）。
- `docs/contracts/connectors.md`：补一句连接器占位由场景实例化登记为
  `enabled=false`。
- `core.scenarios`：模板子模型与实例化记录（`ScenarioAgent`、`ScenarioPlan`/
  `ScenarioStep`、`ScenarioConnector`、`ScenarioRequires`、`InstantiatedScenario`）。
- `scenarios`（新，顶层）：`ScenarioTemplate`（复用语义层 `ConceptScheme`，因此不能
  放 core）、模板加载与 `instantiate`。
- `registry.scenarios`：`FileScenarioStore`（按租户、模板 id 与版本落盘）。
- CLI：`adk-agent scenario list`（JSON）、`adk-agent scenario instantiate <id>`
  （租户、模板目录、注册表/工件/签名密钥、连接器目录、术语目录、场景记录目录、
  lifecycle 补偿路径、审计参数）。

## 完成判据

- [ ] 模板里 `auth_ref` 不是 `secret://` 即拒绝 -> `test_template_rejects_real_credentials`
- [ ] 计划步骤引用未知 agent 即拒绝 -> `test_template_rejects_unknown_agent_in_plan`
- [ ] 未知能力要求即拒绝 -> `test_template_rejects_unknown_capability`
- [ ] 计划依赖成环即拒绝 -> `test_plan_cycle_is_rejected`
- [ ] 重复 agent 名即拒绝 -> `test_duplicate_agent_names_are_rejected`
- [ ] 两个内置模板都能加载 -> `test_builtin_templates_are_valid`
- [ ] 连接器占位登记为禁用且保留 `secret://` 引用 -> `test_placeholder_connectors_are_registered_disabled`
- [ ] agent 经 compose 发布进注册表 -> `test_instantiate_publishes_agents`
- [ ] 术语表导入到术语存储 -> `test_instantiate_imports_terminology`
- [ ] 实例化写记录并发 `scenario.instantiated` 审计 -> `test_instantiate_records_scenario_and_audits`
- [ ] 连接器冲突时不留 agent -> `test_instantiate_rolls_back_when_connector_conflicts`
- [ ] 重复实例化幂等 -> `test_instantiate_is_idempotent`
- [ ] 记录按租户隔离 -> `test_instantiate_is_tenant_scoped`
- [ ] 第二个 agent 发布失败时把已发布的退役 -> `test_instantiate_retires_agents_when_publish_fails`
- [ ] 同键不同内容的记录冲突 -> `test_scenario_store_conflict_on_new_definition`
- [ ] `scenario list` 输出两个内置模板 -> `test_cli_scenario_list`
- [ ] `scenario instantiate` 端到端 -> `test_cli_scenario_instantiate`
- [ ] 未知模板报找不到 -> `test_unknown_template_is_reported`
- [ ] 模板要求更高平台版本即拒绝 -> `test_template_requiring_a_newer_platform_is_rejected`
- [ ] 已发布同版本且 artifact digest 相同即复用，不误报冲突 -> `test_instantiate_reuses_an_identical_existing_version`
- [ ] artifact 写入失败后重试能补完，agent 仍可用 -> `test_instantiate_retry_completes_after_an_artifact_failure`
- [ ] 记录写入失败后重试能补完 -> `test_instantiate_retry_completes_after_a_record_failure`
- [ ] 审计失败撤回记录，重试重新安装并补审计 -> `test_instantiate_retracts_record_when_audit_fails`
- [ ] 部分发布失败退役后，重试明确报告 retired -> `test_instantiate_retry_after_a_partial_failure_reports_the_retired_version`
- [ ] 已退役版本 fail-closed -> `test_instantiate_fails_closed_on_a_retired_version`
- [ ] 记录存储 `list` 拒绝不安全租户 -> `test_scenario_store_list_rejects_unsafe_tenant`
- [ ] 非 ADK 安全的 agent 名在加载期即拒绝 -> `test_template_rejects_non_adk_agent_name`
- [ ] 模板声明 compose 不能授予的工具即拒绝 -> `test_template_rejects_tools_compose_cannot_grant`
- [ ] CLI 存储错误退出 1 且无 traceback -> `test_cli_scenario_instantiate_reports_store_errors`
- [ ] CLI 接受 `--lifecycle-dir` -> `test_cli_scenario_instantiate_accepts_lifecycle_dir`
- [ ] CLI 真的读取 `--lifecycle-dir` -> `test_cli_scenario_instantiate_reads_lifecycle_dir`
- [ ] `--full` 门禁通过

## 反例

实现前没有 `core/scenarios.py`、`registry/scenarios.py` 与 `scenario` 子命令，
用例 ImportError 或断言失败。

## 5 问威胁建模

1. **数据**：模板是仓库里的 JSON，不含密钥；`auth_ref` 只允许 `secret://` 引用。
2. **调用方**：运维 CLI。
3. **信任边界**：模板内容进入 compose 与连接器存储；agent 指令长度与名字按 compose
   规则校验，连接器占位按 `ConnectorSpec` 校验。
4. **恶意输入**：模板 id、agent 名、连接器 id 都按安全名字模式校验；计划依赖成环、
   悬空 agent、重复 id、未知能力都拒绝。
5. **失败是否泄露信息**：失败信息只报模板 id、字段名与原因码，不回显内容。

## 限制

- 实例化只用文件后端（注册表、连接器、术语、场景记录）；`--registry-url` 的远程
  实例化不在本切片。
- 补偿退役依赖调用方给出 lifecycle 存储；不提供时只靠"先校验后写"的顺序保证，发布
  过程本身的并发窗口仍在。
- 连接器占位的"启用"路径（运维填好 `secret://` 后激活）不在本切片。

## 范围外

- 0048-2 业务视图与控制台接口。
- 0048-3 手册、合同审阅模板接入 OpenAPI 导入。

## 证据

- `docs/evidence/SLICE-323-scenarios.txt`
