# SLICE-354 连接器 OAuth 运行时刷新（ADR-0055 第 2 刀）

状态: in_progress
风险级别: medium（运行期出站 token 交换；沿用 SLICE-353 的回环开关与密钥存储）
档位: full
依据: ADR-0055（Accepted）；SLICE-353（声明与令牌束）

## 意图

把 SLICE-353 落地的 `oauth` 声明与令牌束接到运行时：连接器处理器按需取 access
token、过期前 60 秒单飞刷新、刷新结果写回令牌束、GET/HEAD 遇 401 强制刷新重试一次、
刷新写 `connector.token_refreshed` 审计与 `adk_connector_token_refresh_total` 指标。

## 完成判据

- [x] 新鲜令牌缓存复用 -> `test_oauth_refresh_caches_a_fresh_token`
- [x] 过期后强制刷新并取新令牌 -> `test_oauth_refresh_forces_on_expiry`
- [x] 刷新失败保留旧束、对外 `secret_unavailable` ->
  `test_oauth_refresh_failure_maps_to_secret_unavailable`
- [x] token 交换网络失败转 `secret_unavailable` ->
  `test_token_exchange_translates_http_failure`
- [x] 刷新写审计与指标 -> `test_oauth_refresh_audits_and_metrics`
- [x] 连接器 GET 遇 401 刷新后重试一次 ->
  `test_oauth_handler_retries_a_get_401_once`
- [x] 写调用 401 不重试 -> `test_oauth_write_401_is_not_retried`
- [x] 未接线 token 存储的 OAuth 连接器仍失败关闭 ->
  `test_oauth_connectors_fail_closed_without_a_store`
- [x] 运行期 token 交换重查回环开关 ->
  `test_oauth_exchange_rechecks_the_loopback_switch`
- [x] 令牌束写回失败映射 `secret_unavailable` ->
  `test_oauth_writeback_failure_maps_to_secret_unavailable`
- [x] `--full` 门禁通过

## 反例

实现前 `tools/oauth_provider.py` 不存在，8 条用例因导入失败而红；验证轮补的 2 条
（回环开关重查、写回失败归一）在修复前也红。`build_connector_tools` 不接受
`oauth_store`，OAuth 连接器只有 `oauth_not_wired` 一个行为。契约先于实现更新。

## 契约（如涉及对外接口）

- 更新 `docs/contracts/connectors.md`：运行时刷新语义（单飞、写回、401 仅 GET/HEAD）、
  审计 `connector.token_refreshed` 与指标名。
- 更新 `docs/contracts/cli.md`：`serve-tool-gateway` 在配置了凭据库与 keyring 时
  自动接线 OAuth 运行时。

## 5 问威胁建模

1. **数据**：access/refresh token、client_id/client_secret。只经 `secret://` 引用解析；
   token 值不进日志、审计与响应。
2. **调用方**：工具网关内的连接器调用；刷新只在该连接器租户内发生。
3. **信任边界**：token 交换只发往 `spec.oauth.token_url`（https 或受开关约束的回环），
   `follow_redirects=False`、`trust_env=False`；写回走 AAD 绑定的凭证存储。
4. **恶意输入最坏结果**：非法 token 响应 JSON 拒绝并 `secret_unavailable`；刷新失败
   保留旧束，不产生半成品。
5. **失败是否泄露信息**：刷新失败只给固定错误码；`connector.token_refreshed` 只记
   scope 哈希，不记令牌。

## 证据

- `docs/evidence/SLICE-354-oauth-runtime.txt`
