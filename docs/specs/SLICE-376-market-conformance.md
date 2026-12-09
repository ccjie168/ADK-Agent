# SLICE-376 生态市场一致性认证与目录 CI（ADR-0059）

状态: in_progress
风险级别: high（新增包内容语义校验，影响 verify/install 的接受面）
档位: standard
依据: ADR-0059（用户 2026-12-07 确认）；ADR-0060 五点已于 2026-12-09 确认，
      其实现切片 379 到 382 排在本切片之后

## 意图

把 ADR-0059 §5 的一致性认证落成可执行规则，并让 `market verify`、`install`
与目录 CI 共用同一套判断：

- 连接器：OpenAPI 3.x；`servers` 为 https 或回环 http；只读；不声明写方法。
- 场景模板：可解析；引用的 `openapi_spec` 必须在包内；`auth_ref` 只允许
  `secret://`；不内嵌凭据。
- 策略包：`AccessPolicy` 合法；不允许 admin 通配授权。
- 评估集：`EvalSuiteSpec` 合法。
- 所有资产文本扫描常见真实密钥形态；只允许 `secret://` 引用。

新增 `scripts/check_market.py`，对目录索引与每个包跑同一套校验，供目录 CI 使用。

内置连接器/模板的包化迁移与签名构建脚本不在本切片；由后续 376b 处理，避免把
私钥或生成物带进仓库。

## 完成判据（可执行）

- [x] `validate_market_conformance(loaded)` 在包验签/平台检查后运行，连接器、
  模板、策略、评估集分别校验 ->
  `test_connector_conformance_accepts_a_read_only_spec`、
  `test_market_verify_runs_conformance`
- [x] 连接器写方法拒绝 ->
  `test_connector_conformance_rejects_a_write_method`
- [x] 连接器明文 http（非回环）拒绝 ->
  `test_connector_conformance_rejects_plain_http`；`$ref` 路径项与 webhooks
  拒绝 -> `test_connector_conformance_rejects_a_ref_path_item`
- [x] 模板引用的 OpenAPI 不在包内时拒绝 ->
  `test_template_conformance_rejects_a_missing_openapi_asset`
- [x] 模板 `auth_ref` 不是 `secret://` 时拒绝（模型层） ->
  `test_template_conformance_rejects_a_plain_auth_ref`
- [x] 策略 admin 通配拒绝（含 `connectors.read:*` 形式） ->
  `test_policy_conformance_rejects_a_wildcard_admin`、
  `test_policy_conformance_rejects_an_action_wildcard`
- [x] 安装写入与目标 kind 匹配的资产，不能被 `assets[0]` 掉包 ->
  `test_market_install_writes_only_the_conforming_asset`
- [x] 评估集非法拒绝 -> `test_eval_conformance_requires_a_valid_suite`
- [x] 资产文本含真实密钥形态时拒绝（含带连字符的 `sk-` token） ->
  `test_package_conformance_rejects_literal_secrets`、
  `test_package_conformance_rejects_hyphenated_sk_token`、
  `test_package_conformance_rejects_a_utf16_secret`、
  `test_package_conformance_rejects_a_utf16_be_secret`、
  `test_package_conformance_rejects_a_utf8_nul_secret`、
  `test_package_conformance_rejects_a_utf16le_bom_nul_secret`
- [x] 非 UTF-8 的 `--market-keys` 文件给码而不是 traceback ->
  `test_market_cli_reports_a_non_utf8_key_file`
- [x] `scripts/check_market.py` 对索引与所有包返回 0；任一包失败返回 1 ->
  `test_market_check_script_verifies_a_catalog`、
  `test_market_check_script_reports_a_bad_package`
- [x] 契约 `docs/contracts/market.md` 增加一致性认证规则
- [x] `python scripts/check.py --full` 全绿

## 反例

- [x] 若只验签不验内容：发布者可以签一个声明 `read_only` 但 OpenAPI 含 POST 的
  连接器；`test_connector_conformance_rejects_a_write_method` 必须失败。
- [x] 若模板只查自身 JSON：可以引用包外路径读取宿主文件；引用的
  `openapi_spec` 必须在资产集合内。
- [x] 若策略包允许 `admin` + `*`：市场安装等于提权；必须拒绝。
- [x] 若密钥扫描只查 `secret://` 前缀：真实 token 放在普通字段仍会进仓库；
  扫描常见形态并拒绝。
- [x] 若目录 CI 只验索引签名：单个包被替换但目录摘要未变时不会被发现；CI 逐包
  重算摘要并跑同一套认证。

## 契约（如涉及对外接口）

`docs/contracts/market.md` 增加 `## 一致性认证`：每条规则的判定与错误码
（统一 `market_invalid`），以及 `scripts/check_market.py` 的用法与输出。
`docs/contracts/cli.md` 记录脚本入口（非 `adk-agent` 子命令）。

## 5 问威胁建模

1. 数据：包内 OpenAPI、模板、策略、评估集与文本资产。
2. 调用方：`market verify`、`market install`、目录 CI。
3. 信任边界：内容来自发布者，签名只证明来源，不证明语义安全。
4. 恶意输入最坏结果：声称只读但可写、模板读宿主文件、策略提权、密钥入库。
   控制为语义校验、资产集合限定、admin 通配拒绝与密钥形态扫描。
5. 失败是否泄露信息：错误只给规则名与资产路径，不回显文件内容。

## 证据

- `docs/evidence/SLICE-376-market-conformance.txt`
