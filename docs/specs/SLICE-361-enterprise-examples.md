# SLICE-361 企业系统连接器示例（FR-006 生态）

状态: in_progress
风险级别: low（增加示例数据、测试与一个可选 CLI 参数）
档位: full
依据: 用户 2026-12-02 要求补充 SAP、Manhattan WMS、MES 类 API 规格

## 意图

为 FR-008 与连接器演示补三份示意 OpenAPI 文档：SAP 采购订单（OData 风格）、
Manhattan WMS 库存与发货（REST 风格）、MES 工单与报工（ISA-95 风格）。它们走既有
`connectors import-openapi`，带 `x-risk-level`/`x-data-classes`，导入后即可在工具
目录、授权、审批、幂等与数据边界里跑通。文档明确标注「非厂商认证」，真实接入时用
官方 spec 替换或用 `--base-url` 覆盖域名。

同时补两份 MCP 连接器记录参考：HTTP MCP（`auth_ref` 作为 Bearer）与 stdio MCP
（本地子进程、L3、必须显式放行命令）。MCP 工具在网关启动时发现，按写操作处理。
`connectors register` 增加可选 `--risk-level`，否则 CLI 登记无法复现 stdio 示例的
L3 风险。

## 完成判据

- [ ] 三份示例都能导入，风险与写标记符合预期 ->
  `test_connector_example_imports`
- [ ] 示例不含任何密钥形态 -> `test_connector_examples_carry_no_secrets`
- [ ] SAP 创建采购订单在工具层带 `internal` 与 `confidential` 两级 ->
  `test_sap_example_marks_purchase_orders_confidential`
- [ ] 三份示意文档都在描述里标注「not a vendor-certified」->
  `test_illustrative_examples_are_labeled`
- [ ] 两份 MCP 记录能通过 `ConnectorSpec` 校验，传输、风险与工具面正确 ->
  `test_mcp_example_records_validate`
- [ ] stdio 示例写明受白名单控制的命令、L3 与 confidential 分级 ->
  `test_mcp_stdio_example_names_the_allowlisted_command`
- [ ] MCP 示例不含真实密钥形态 -> `test_mcp_examples_carry_no_real_secrets`
- [ ] `connectors register --risk-level L3` 登记 MCP 记录并输出该等级 ->
  `test_register_mcp_connector_with_risk_level`
- [ ] `--full` 门禁通过

## 反例

实现前新增的五份 JSON 不存在，示例用例在切片前基线上红 14 条（3 条导入、3 条密钥
扫描、3 条标注、1 条 SAP 分级、2 条 MCP 记录、1 条 MCP stdio、1 条 MCP 密钥）；
`connectors register` 在基线上不认识 `--risk-level`，CLI 用例另红 1 条。补齐后示例
22 条与 CLI 1 条全部转绿。

## 契约

- `docs/contracts/cli.md` 的 `connectors register` 增加可选 `--risk-level`（`L1`–`L4`，
  缺省沿用治理下限 L2）。
- 示例本身沿用 `docs/contracts/connectors.md` 的 OpenAPI 与 MCP 连接器规则，不新增
  执行路径。

## 5 问威胁建模

示例文档只含路径与治理元数据，不含凭据与真实地址（全部 `*.example.internal`）；
导入器既有的风险下限与数据分级规则照常执行，不新增执行路径。详见 PR 的验证输出。

## 证据

- `docs/evidence/SLICE-361-enterprise-examples.txt`
