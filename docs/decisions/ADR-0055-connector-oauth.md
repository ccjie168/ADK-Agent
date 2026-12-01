# ADR-0055 连接器 OAuth 令牌生命周期

状态: Proposed   日期: 2026-12-02   签字: 待用户确认

## 背景

连接器目前只有静态 bearer：`ConnectorSpec.auth_ref` 指向
`secret://<tenant>/<name>`，工具网关每次调用都从 `SecretProvider` 取同一个字符串
（`tools/connectors.py` 的 `_handler`）。凭证绑定只存引用与可选 KEK 包裹的密文
（ADR-0022、ADR-0045），没有过期、刷新或轮换语义。

真实的 SaaS 连接器（Google、Microsoft Graph、GitHub App、Jira OAuth 2.0）签发的是
短生命周期 access token，并配 refresh token 或 client credentials。继续用静态 token
意味着运维手工轮换、token 过期后整条连接器链路失败，也无法为接入方提供到期即失效的
最小权限。

## 决定

1. **连接器可选 `oauth` 块，与 `auth_ref` 互斥。** `ConnectorSpec` 增加
   `oauth`：`token_url`、`client_id_ref`、`client_secret_ref`（都是
   `secret://` 引用，不接受明文）、`grant` 取 `client_credentials` 或
   `refresh_token`、`scopes`（字符串列表，最多 20 项，每项 ≤200 字符），可选
   `audience`。`token_url` 必须是 https；回环地址仅在
   `ADK_ALLOW_LOOPBACK_TOKEN_URL=1` 时允许（演示与测试）。
2. **令牌束加密存放在既有凭证存储。** 一个连接器一个 `CredentialBinding`，
   `wrapped_secret` 是 KEK/Vault 包裹的 JSON：
   `access_token`、`refresh_token`（可选）、`token_type`、`scope`、`expires_at`。
   凭证 id 固定为 `oauth.<connector_id>`，租户与连接器一致。令牌值不写日志、
   不写审计、不进任何 API 响应；列表与详情只返回 `expires_at` 与 scope。
3. **`OAuthTokenProvider` 包在 `SecretProvider` 外面。** 连接器处理器取 token 时：
   未过期直接用；距过期不足 60 秒先刷新。刷新在
   `(tenant, connector_id)` 上单飞（进程内 asyncio 锁），同一时刻最多一个刷新请求。
   刷新失败抛 `ConnectorDenied("secret_unavailable")`，保留旧令牌束以便下一次重试。
4. **401 只重试一次，且仅限安全语义。** 连接器返回 401 时强制刷新并重试一次；
   仅当方法是 GET/HEAD，或工具网关带幂等键时重试。无幂等键的写调用不自动重试。
   token 交换请求只发往声明的 `token_url`，不跟随重定向，不吃机器代理（沿用工具
   网关 `trust_env=False`）。
5. **v1 不做浏览器授权码流程，也不做按用户令牌。** refresh token 由运维通过
   CLI（`connectors oauth seed --connector --refresh-token-file`）或凭证接口导入；
   浏览器 consent、按用户委托令牌、token broker 留到后续 ADR。
6. **审计与指标。** 刷新写 `connector.token_refreshed`：连接器 id、结果、scope 的
   哈希；不写令牌与过期时间精确值。指标新增
   `adk_connector_token_refresh_total{outcome}`。刷新失败对外仍是
   `secret_unavailable`，不新增错误码。
7. **回滚。** 没有 `oauth` 块的连接器保持现状（静态 bearer）；关闭 OAuth 只需把
   连接器改回 `auth_ref`，已存令牌束可删除，不影响审计链。

## 安全风险（需要用户确认）

- 平台将首次持有 refresh token（长期凭据）。它沿用现有 KEK/Vault 包裹与
  `secretstore` 读取禁区，但一旦泄露可长期换取 access token；这是新的风险等级。
- 多副本网关各自刷新，会与轮换型 refresh token 冲突（后刷新的实例让先刷新的实例
  令牌失效）。v1 明确要求 OAuth 连接器先单副本部署；共享令牌存储或 broker 留给
  后续切片。
- `token_url` 是新的出站目的地；只允许 https（回环例外受环境变量控制），并沿用
  连接器出站 allowlist 的审计。

## 后果

- access token 自动续期，连接器不再因短令牌过期而中断；运维不再手工粘贴短令牌。
- 需要新增令牌束读写路径与单飞刷新，工具网关的 401 处理变复杂一点。
- 凭证存储多一类高敏记录；备份、轮换与删除流程要在运维手册中补充。
- 浏览器授权与按用户令牌不覆盖，Teams/邮件等需要用户委托的渠道仍需后续 ADR。

## 备选与否决

- **只支持静态 bearer（现状）**：最简单，但短令牌过期与手工轮换不可接受。否决。
- **外部 token broker（Vault/Keycloak/云 IAM）**：边界更清晰，但引入部署依赖与
  新服务；作为后续演进，不阻塞 v1。
- **每个连接器一个独立小服务换 token**：隔离更强，运维成本过高。否决。
- **v1 直接做浏览器授权码流程**：需要回调、会话与用户同意界面，且与按用户令牌
  绑定，范围过大。延后。
