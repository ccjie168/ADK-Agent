# SLICE-326 场景向导与连接器一键配置（ADR-0050 切片 1）

状态: active
依据: ADR-0050 已确认（2026-11-29）

## 意图

业务用户不再需要理解 `secret://`、凭据绑定与「启用连接器」：场景卡上的「开始使用」
展开三步（安装 → 填一个密钥 → 试运行）。填密钥时前端只提交明文密钥，控制台一个
服务端动作完成「加密写入凭据绑定 + 启用连接器」，并写审计。密钥值只在内存中过一遍，
不落日志、不回显。

## 契约（先改）

- `docs/contracts/scenarios.md`：新增
  `POST /api/scenarios/{id}/connectors/{connector_id}/provision`：
  - 能力 `registry.compose`；请求体 `{"secret": "..."}`，非空、单行、最多 4096 字符。
  - 模板里该连接器必须声明 `secret://` 的 `auth_ref`（不含 `{tenant}`）；引用租户段
    就是凭据绑定租户，引用名就是凭据 id，用户不填写。
  - 服务端用控制台的密钥后端（`ADK_SECRET_KEKS`/Vault）加密写入绑定，再调连接器存储
    的 `enable`；两步都幂等：已有同引用绑定则替换密文，已启用连接器原样返回。
  - 审计 `connector.provision`（`target=<tenant>/<connector_id>`，`secret_ref` 只记
    引用名）。
  - 错误码：404 `scenario_not_found`/`connector_not_found`；400 `invalid_request`/
    `invalid_connector`（模板没有 `secret://` 引用）；403 `forbidden`；
    409 `credential_conflict`（同 id 绑定指向别的引用）、`credential_disabled`
    （绑定被运维停用）；
    503 `secret_backend_unavailable`/`credential_store_unavailable`。
- `docs/contracts/connectors.md`：注明 `enable` 是 provision 的第二步，不单独暴露给
  业务用户。

## 完成判据

- [ ] provision 写绑定并启用连接器 -> `test_provision_writes_binding_and_enables`
- [ ] 重复 provision 替换密钥且保持启用 -> `test_provision_is_idempotent_and_rotates_secret`
- [ ] 未知连接器 404 -> `test_provision_unknown_connector`
- [ ] 模板连接器没有 `secret://` 引用 400 -> `test_provision_requires_a_secret_reference`
- [ ] 空密钥 400 -> `test_provision_rejects_empty_secret`
- [ ] 非 compose 角色 403 -> `test_provision_requires_compose`
- [ ] 没有密钥后端 503 -> `test_provision_without_key_backend`
- [ ] 凭据写失败时不启用连接器 -> `test_provision_does_not_enable_when_binding_fails`
- [ ] 密钥长度边界（4096 通过、4097 与缺字段拒绝） -> `test_provision_accepts_the_boundary_length`
- [ ] 被运维停用的绑定不会静默重新启用 -> `test_provision_does_not_reenable_a_disabled_binding`
- [ ] 模板引用的租户段不安全时 400 -> `test_provision_rejects_an_unsafe_reference`
- [ ] 场景页三步向导 -> `test_scenarios_view_has_three_step_wizard`
- [ ] 向导调用 provision 并刷新就绪 -> `test_scenarios_view_calls_provision`
- [ ] `web/dist` 重建包含向导 -> `test_scenarios_wizard_dist_built`
- [ ] `--full` 门禁通过

## 反例

实现前控制台没有 provision 端点、场景页没有「开始使用」向导，用例 404/断言失败；
`web/dist` 中没有向导文案。

## 5 问威胁建模

1. **数据**：密钥值只存在于请求体与加密后的绑定；不写日志、不返回。
2. **调用方**：具备 `registry.compose` 的用户；业务用户需要管理员授权才能看到按钮。
3. **信任边界**：前端不接触 `secret://`；绑定租户与连接器启用都由服务端从占位推导。
4. **恶意输入**：密钥长度与单行限制；`connector_id` 必须出现在模板里；模板引用必须是
   `secret://` 且不含 `{tenant}`；重复提交幂等。
5. **失败是否泄露信息**：错误只返回固定错误码；密钥后端异常只记类型。

## 范围外

- 演示模式（0050-2）与导航收敛（0050-3）。
- 控制面（serve-registry）的 provision 端点。

## 证据

- `docs/evidence/SLICE-326-scenario-provision.txt`
