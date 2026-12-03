# SLICE-367 控制台按 release 启动（FR-014）

状态: in_progress
风险级别: high（启动期信任校验、模型/策略热更新锁、按需加载限制；涉及签名、租户与策略）
档位: full
依据: ADR-0057 §8/§9（用户 2026-12-03 Accepted）；SLICE-365 提供记录与 store，SLICE-366 提供 CLI 与派生逻辑

## 意图

让控制台用 `--release-ref TENANT/RELEASE_ID@VERSION`（可重复）按已签名的
`ConfigRelease` 启动，并在启动后继续拒绝偏离该 release 的模型、策略与按需加载：

- `--release-ref` 与 `--agents`/`--agent-ref` 互斥，冲突退出 1 `release_invalid`；
  v1 只支持静态 token/未鉴权控制台的租户 `local`，OIDC 控制台给 release ref
  同样 `release_invalid`。`--releases-dir`/`--release-db` 规则与 publish 相同。
- 启动校验顺序固定为 ADR-0057 §8 的 1–7 步：
  1. 租户必须为 `local`；store 必填；记录存在且租户一致；
  2. 重算 `release_digest` 并用 `--artifact-keys`（按 `key_id`）验签；
  3. 跨 release：模型钉相同（或全 null）、`policy_digest` 相同（或全 null）、
     解析出的 agent manifest id 唯一；
  4. 按 `tenant/id/version` 取 agent（文件后端 `list` 匹配，HTTP 后端按路径 `get`），
     按 ADR-0044 验工件，比较 `digest`/`artifact_digest`；
  5. 模型钉与当前有效默认模型一致；
  6. 策略：release 有策略则控制台必须 `--policy` 且 digest 相等，为空则不得给
     `--policy`；
  7. 工具/连接器钉用与 publish 相同的派生逻辑重算，来源缺失
     `release_tools_unavailable`、不同或停用 `release_tools_mismatch`。
  任一失败退出 1，不注册任何 agent、不提供聊天。
- 模型先于工件：release 模式下先读取模型 store（若有）并 `set_default_model`，
  再做任何 agent 工件导入/沙箱安装；读取失败 `release_model_unavailable`。
- 启动后锁：
  - `PUT /api/policy` 在 RBAC 之后、`policy_store.save`/`policy_engine.update`
    之前比较新策略 digest，不等于已钉 digest 返回 409 `release_policy_locked`，
    不落盘、不热替换；
  - `PUT /api/model-config` 先把请求值用无副作用函数规范成
    `effective_default_model()` 形式，再与所有已钉模型比较，不等返回 409
    `release_model_locked`，不写 store、不改全局 override。
- 按需加载：`POST /api/registry/load` 与市场入口在 release 模式下只接受被某个
  `--release-ref` 钉住的 `tenant/id@version`，其余 403 `release_pinned`；已钉 ref
  仍比较 `record.digest`/`artifact.digest`，不同 `release_mismatch`。
- 未使用 `--release-ref` 的控制台行为不变；`serve*` 与工具网关不受影响。

## 完成判据（可执行）

- [ ] 非 `local` 租户的 release ref -> 退出 1 `release_invalid` ->
  `test_console_release_ref_requires_local_tenant`
- [ ] `--release-ref` 与 `--agents`/`--agent-ref` 同时给 -> 退出 1
  `release_invalid` -> `test_console_release_ref_conflicts_with_agents`
- [ ] 未配置 release store -> `release_store_unavailable` ->
  `test_console_release_ref_requires_store`
- [ ] 记录摘要或签名不符 -> `release_untrusted` ->
  `test_console_release_ref_rejects_tampered_release`
- [ ] 跨 release 模型/策略不一致或 agent id 重复 -> `release_model_conflict`/
  `release_policy_conflict`/`release_duplicate_agent` ->
  `test_console_release_ref_rejects_cross_release_conflicts`
- [ ] agent 记录缺失 -> `release_not_found`；`digest`/`artifact_digest` 不符 ->
  `release_mismatch` -> `test_console_release_ref_rejects_agent_drift`
- [ ] 有效默认模型与钉不符 -> `release_model_mismatch` ->
  `test_console_release_ref_requires_model_match`
- [ ] 策略 flag 与快照不一致 -> `release_policy_mismatch` ->
  `test_console_release_ref_requires_matching_policy`
- [ ] 工具/连接器来源缺失 -> `release_tools_unavailable`；漂移或停用 ->
  `release_tools_mismatch` -> `test_console_release_ref_requires_resolvable_tools`
- [ ] 模型 store 先于工件导入生效，读取失败 `release_model_unavailable` ->
  `test_console_release_model_applies_before_artifact_load`
- [ ] `PUT /api/policy` 在 release 模式比较后再写；不符 409 且无副作用 ->
  `test_console_release_policy_lock`
- [ ] `PUT /api/model-config` 同理 409 `release_model_locked` 且无副作用 ->
  `test_console_release_model_lock`
- [ ] 按需加载未钉 ref 403 `release_pinned`；已钉但 digest 不同
  `release_mismatch` -> `test_console_release_on_demand_is_pinned`
- [ ] OIDC 控制台 + release ref -> `release_invalid` ->
  `test_console_release_ref_rejects_oidc`
- [ ] `--full` 门禁通过

## 反例（必须在实现前跑红）

- [ ] `--release-ref` 解析与 `local` 约束不存在时，新增用例在收集/解析阶段失败。
- [ ] 被篡改的 release/agent、缺失工具来源、停用连接器、跨 release 冲突都退出 1，
  且不启动 uvicorn。
- [ ] release 模式下的策略/模型 PUT 返回 409 且 store 与全局 override 不变。
- [ ] 未钉 ref 的按需加载返回 403，不注册 agent。

## 契约（如涉及对外接口）

- `docs/contracts/cli.md`：`console` 增加 `--release-ref`、`--releases-dir`/
  `--release-db`，写明互斥、校验顺序与错误码。
- `docs/contracts/console.md`：`PUT /api/policy`、`PUT /api/model-config` 的
  409 锁语义，`POST /api/registry/load` 的 403 `release_pinned`/`release_mismatch`。
- `docs/contracts/release.md`：补控制台读取映射。

## 5 问威胁建模

1. 数据：release 记录、agent/工件摘要、模型钉、策略快照、工具/连接器钉；控制台
   不输出策略 bindings、凭据或地址。
2. 调用方：平台运维以静态 token 或未鉴权模式启动控制台；终端用户按既有 RBAC 使用。
3. 信任边界：release store、注册表、工件存储、模型 store、策略文件、审计 sink。
4. 恶意输入最坏结果：篡改的 release 或 agent 被启动；把控制台策略/模型改成偏离
   release 的值；通过按需加载带入未钉 agent；策略内容或密钥泄漏到日志/响应。
   缓解：固定顺序验摘要与签名，跨 release 一致性，策略/模型锁在写之前比较，
   按需加载只认已钉 ref 并复验 digest，错误只给固定码。
5. 失败是否泄露信息：错误响应只含错误码与目标标识；审计记 digest/计数，不记策略
   内容与密钥。

## 证据

- `docs/evidence/SLICE-367-console-release-ref.txt`
