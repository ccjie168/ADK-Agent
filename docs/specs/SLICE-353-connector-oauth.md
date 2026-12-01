# SLICE-353 连接器 OAuth 声明与令牌束（ADR-0055 第 1 刀）

状态: in_progress
风险级别: medium（新增高敏凭据的存储路径；运行时不刷新，工具调用行为不变）
档位: full
依据: ADR-0055（Accepted）；FR-002 生态连接器

## 意图

让连接器可以声明 OAuth 而不是静态 bearer，并提供一个加密、可写回的令牌束存储与
运维导入命令。本切片只做声明、令牌束模型、存储与 `connectors oauth seed`；运行时
刷新、401 重试与审计指标留到 SLICE-354。

## 完成判据

- [x] `oauth` 与 `auth_ref` 互斥，OAuth 连接器必须有非空 `tenant` ->
  `test_oauth_block_requires_tenant_and_excludes_auth_ref`
- [x] `token_url` 只接受 https（回环 http），scopes 数量/长度有上限 ->
  `test_oauth_token_url_and_scopes_are_validated`
- [x] `mcp` 连接器不能声明 `oauth` -> `test_mcp_connectors_cannot_declare_oauth`
- [x] 令牌束经凭证存储 + KEK 往返，`expires_at` 缺失视为立即过期 ->
  `test_oauth_token_bundle_round_trips_through_the_credential_store`
- [x] 再次保存替换既有令牌束（`replace_wrapped`） ->
  `test_oauth_token_store_replaces_a_bundle`
- [x] `expires_at` 缺失视为已过期 ->
  `test_oauth_token_bundle_treats_missing_expiry_as_expired`
- [x] 用其它连接器的 AAD 解不开令牌束 ->
  `test_oauth_token_store_rejects_a_foreign_aad`
- [x] `connectors oauth seed` 写入令牌束 ->
  `test_oauth_seed_cli_stores_a_bundle`
- [x] `connectors oauth seed` 拒绝非法令牌束 ->
  `test_oauth_seed_cli_rejects_an_invalid_bundle`，缺少 OAuth 声明 ->
  `test_oauth_seed_cli_requires_an_oauth_connector`
- [x] 回环 `token_url` 需要 `ADK_ALLOW_LOOPBACK_TOKEN_URL=1` ->
  `test_oauth_seed_cli_requires_the_loopback_switch`
- [x] 不安全连接器 id 派生哈希凭证 id，OAuth 租户必须是安全段 ->
  `test_oauth_tenant_and_credential_id_are_safe_segments`
- [x] 禁用的令牌束不可读 -> `test_oauth_token_store_refuses_a_disabled_bundle`
- [x] 解析失败不把密文/明文带进异常链 ->
  `test_oauth_token_store_error_hides_the_ciphertext`
- [x] 运行时接线前 OAuth 连接器工具失败关闭 ->
  `test_oauth_connectors_fail_closed_until_wired`
- [x] `--full` 门禁通过

## 反例

实现前 `ConnectorSpec` 没有 `oauth` 字段（传入即被 `extra="forbid"` 拒绝），
`core/oauth_tokens.py`、`registry/oauth_tokens.py` 与 `connectors oauth` 子命令都不
存在：9 条用例因导入/参数错误而红。契约先于实现更新。

## 契约（如涉及对外接口）

- 更新 `docs/contracts/connectors.md`：`oauth` 字段块与 `connectors oauth seed` 的
  输入输出、令牌束形态、AAD 与错误码。
- CLI 新增 `connectors oauth seed --connector <id> --bundle-file <json>`，沿用
  `--connectors-dir`/`--registry-url` 与 `--credentials-dir`/`--credential-db`。

## 5 问威胁建模

1. **数据**：access/refresh token、scope、过期时间。令牌束只在 KEK/Vault 包裹后落
   凭证存储；命令输出与 API 不返回令牌值。
2. **调用方**：管理员通过 CLI 导入令牌；运行时不读取明文以外的任何外部输入。
3. **信任边界**：AAD 绑定连接器 id，换连接器/租户解不开；tenant 必须与连接器一致。
4. **恶意输入最坏结果**：非法 bundle JSON、超长 token、错误 grant/scopes 均拒绝；
   写入失败不产生半成品绑定。
5. **失败是否泄露信息**：错误只给固定文案；令牌值不进异常文本。

## 证据

- `docs/evidence/SLICE-353-connector-oauth.txt`
