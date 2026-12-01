# ADR-0055 连接器 OAuth 令牌生命周期

状态: Accepted   日期: 2026-12-02   签字: 用户（会话确认，2026-12-02）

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
   `audience`。`token_url` 必须是 https，回环地址仅在
   `ADK_ALLOW_LOOPBACK_TOKEN_URL=1` 时允许（演示与测试）；**OAuth 连接器必须显式
   声明非空 `tenant`**（`ConnectorSpec.tenant` 为 `None` 的全局连接器不允许 OAuth）。
2. **`token_url` 没有现成 allowlist，本 ADR 要求新增约束。** 现有连接器的出站限制
   只有“请求目标与 `base_url` 同 scheme/host”，仓库里不存在连接器级 egress
   allowlist（只有沙箱 HTTP 工具源有）。因此 `oauth.token_url` 必须按连接器钉死：
   主机与 `base_url` 不同时，要在 spec 中单独声明并通过管理员注册/变更审计
   （`connector.register` 记录旧值与新值的哈希）。token 交换只发往该 URL，不跟随
   重定向（`follow_redirects=False`），并显式 `trust_env=False`（现有
   `HttpxAdapter` 默认 `trust_env=True`，不能“沿用”）。
3. **令牌束加密存放在既有凭证存储。** 一个连接器一个 `CredentialBinding`，
   `wrapped_secret` 是 KEK/Vault 包裹的 JSON：
   `access_token`、`refresh_token`（可选）、`token_type`、`scope`、`expires_at`。
   凭证 id 固定为 `oauth.<connector_id>`，租户取连接器的非空 `tenant`，AAD 为
   `adk-connector-oauth:<connector_id>`。令牌值不写日志、不写审计、不进任何 API
   响应；列表与详情只返回 `expires_at` 与 scope。
4. **`OAuthTokenProvider` 同时持有凭证存储与密钥后端，不只读 `SecretProvider`。**
   `SecretProvider` 只有只读 `resolve`，刷新结果必须经 `CredentialStore` 的
   `replace_wrapped`（或等价的新读写端口）写回，否则轮换型 refresh token 的新值
   会丢。取 token 时：未过期直接用；距过期不足 60 秒先刷新。刷新在
   `(tenant, connector_id)` 上单飞：每个连接器一个 provider 与一把 asyncio 锁，
   所有 operation 共享（handler 按 operation 各建一份，锁不能建在 handler 里）。
   刷新失败抛 `ConnectorDenied("secret_unavailable")`，保留旧令牌束以便重试。
5. **令牌束与刷新细节。** token 端点缺 `expires_in` 时按“立即过期”处理（每次调用
   都刷新，不做缓存）；`token_type` 缺省按 `Bearer`；`client_credentials` 的“刷新”
   就是重新请求 token，不要求 refresh_token。
6. **401 只对 GET/HEAD 重试一次。** 连接器返回 401 时强制刷新并重试一次，仅限
   GET/HEAD；写调用不自动重试。工具网关的幂等键只去重整次工具调用，不会转发给
   上游，不能作为上游写重试的依据（若未来要支持，必须先把幂等键作为上游幂等头
   转发并逐连接器确认语义）。
7. **v1 不做浏览器授权码流程，也不做按用户令牌。** refresh token 由运维通过新增的
   `connectors oauth seed --connector <id> --bundle-file <json>` 命令导入完整令牌束；
   控制台 `POST /api/credentials` 拒绝 `wrapped_secret`，注册表
   `POST /v1/credentials` 只存原始字符串，都不能代替该命令。浏览器 consent、按用户
   委托令牌、token broker 留到后续 ADR。
8. **审计与指标。** 刷新写 `connector.token_refreshed`：连接器 id、结果、scope 的
   哈希；不写令牌与过期时间精确值。指标新增
   `adk_connector_token_refresh_total{outcome}`。刷新失败对外仍是
   `secret_unavailable`，不新增错误码。
9. **回滚。** 没有 `oauth` 块的连接器保持现状（静态 bearer）；关闭 OAuth 只需把
   连接器改回 `auth_ref`，已存令牌束可删除，不影响审计链。

## 安全风险（需要用户确认）

- 平台将首次持有 refresh token（长期凭据）。它沿用现有 KEK/Vault 包裹与
  `secretstore` 读取禁区，但一旦泄露可长期换取 access token；这是新的风险等级。
- 多副本网关各自刷新，会与轮换型 refresh token 冲突（后刷新的实例让先刷新的实例
  令牌失效）。v1 明确要求 OAuth 连接器先单副本部署；共享令牌存储或 broker 留给
  后续切片。
- `token_url` 是新的出站目的地，且现有连接器没有 egress allowlist 兜底：管理员若把
  它指向恶意主机，token 交换会把 `client_id`、`client_secret` 与 refresh token
  POST 出去。本 ADR 要求按连接器钉死主机、变更走管理员审计、https（回环例外受环境
  变量控制）、不跟随重定向、`trust_env=False`；这是新增的安全风险，确认本 ADR 即
  接受“OAuth 连接器管理员可决定 token 交换目的地”的残余风险。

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
