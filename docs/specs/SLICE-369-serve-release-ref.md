# SLICE-369 单 agent 运行时按 release 启动（ADR-0058）

状态: in_progress
风险级别: medium（新增启动校验与参数；只在显式给出 `--release-ref` 时收紧，不改既有默认；涉及启动顺序重排与租户语义）
档位: full
依据: ADR-0058（用户 2026-12-04 Accepted）；ADR-0057 v1（SLICE-365 到 368）

## 意图

让 `serve` 与 `serve-a2a` 接受 `--release-ref TENANT/RELEASE_ID@VERSION`，按同一条
已签名 `ConfigRelease` 校验并加载单个 agent：

- 恰好一个 `--release-ref`，且必须同时给 `--agent-ref`；`--agent` 与 `serve` 的
  `--config` 与 release 互斥（退出 1 `release_invalid`）。
- `release.tenant` 必须等于 `--agent-ref` 的租户段；`release.agent_ref` 的
  id/version 必须等于 `--agent-ref` 的 id/version。
- 启动顺序（硬要求）：release store 读取 + 摘要重算 + 验签 → 模型 store 读取并
  `set_default_model` + 模型比对 → `_install_agent_sandbox` → 注册表摘要/生命周期
  比对 → ADR-0044 工件信任与加载 → `release.load` 审计。
- 模型钉只钉默认模型：`release.model` 为 null 时跳过比对；非空时比较
  `release.model.default_model` 与 `effective_default_model()`。
- 退役版本按 `release_not_found` 拒绝；注册表记录缺失同码；digest/artifact_digest
  不同 `release_mismatch`。
- `--require-release`（运行时版）：没有 `--release-ref`、没有 `--agent-ref`、或给了
  `--agent`/`--config` 时退出 1；不拒绝 OIDC。
- 其余服务（`serve-many`、`serve-triggers`、`serve-tasks`、`serve-tool-gateway`、
  `serve-model-gateway`、`serve-registry`、`serve-audit`）接受这两个参数名只为明确
  拒绝：给了任一个退出 1 `release_invalid`。
- 审计：记录读入后，成功写 `release.load` `status=ok`；校验失败写
  `status=error` 与固定 `error_code`。记录读入前失败（如未配置 store）不写。

## 完成判据（可执行）

- [ ] `serve` 用 release 启动并加载被钉住的 agent ->
  `test_serve_release_starts_from_a_signed_release`
- [ ] release 必须配 `--agent-ref` -> `test_serve_release_requires_agent_ref`
- [ ] `--agent` 与 `serve` 的 `--config` 与 release 互斥 ->
  `test_serve_release_rejects_agent_and_config`
- [ ] 重复给 `--release-ref` 退出 1 -> `test_serve_release_rejects_multiple_refs`
- [ ] release 租户段必须等于 `--agent-ref` 租户段 ->
  `test_serve_release_tenant_must_match_agent_ref`
- [ ] `--agent-ref` 的 id/version 必须等于记录 -> `test_serve_release_agent_ref_must_match`
- [ ] 模型钉在 `_install_agent_sandbox` 之前生效 ->
  `test_serve_release_applies_the_model_before_the_sandbox`
- [ ] 默认模型不同 -> `release_model_mismatch` ->
  `test_serve_release_model_mismatch`
- [ ] 记录无模型钉时跳过比对 -> `test_serve_release_null_model_skips_the_compare`
- [ ] 退役版本 -> `release_not_found` -> `test_serve_release_rejects_retired_version`
- [ ] agent 摘要漂移 -> `release_mismatch` ->
  `test_serve_release_rejects_agent_digest_drift`
- [ ] 工件摘要漂移 -> `release_mismatch` ->
  `test_serve_release_rejects_artifact_digest_drift`
- [ ] 记录读入后失败写 error 审计 -> `test_serve_release_emits_error_audit_after_load`
- [ ] 成功写 `release.load` ok 审计 -> `test_serve_release_emits_load_audit`
- [ ] 摘要/签名被篡改 -> `release_untrusted` ->
  `test_serve_release_rejects_tampered_release`
- [ ] `--require-release` 缺 ref -> `test_serve_require_release_needs_a_ref`
- [ ] `--require-release` 拒绝 `--agent`/`--config` ->
  `test_serve_require_release_rejects_agent_sources`
- [ ] `--require-release` 允许 OIDC -> `test_serve_require_release_allows_oidc`
- [ ] `serve-a2a` 用 release 启动 -> `test_serve_a2a_starts_from_a_signed_release`
- [ ] 其余服务给 release 参数退出 1 `release_invalid` ->
  `test_unsupported_services_reject_release_flags`
- [ ] HTTP 注册表返回的记录 digest 与 release 不同（服务端不校验）也按
  `release_mismatch` 拒绝 -> `test_serve_release_rejects_http_registry_digest_drift`
- [ ] 模型 store 构造失败 -> `release_model_unavailable` 且写 error 审计 ->
  `test_serve_release_model_store_failure`
- [ ] `--full` 门禁通过

## 反例（必须在实现前跑红）

- [ ] `serve --release-ref` 在参数解析阶段退出 2（flag 未定义）。
- [ ] `serve-many --release-ref` 同样解析失败，而不是固定的 `release_invalid`。
- [ ] 在 `_install_agent_sandbox` 前没有应用模型 store 的默认模型时，
  `test_serve_release_applies_the_model_before_the_sandbox` 观测到旧模型。

## 契约（如涉及对外接口）

- `docs/contracts/cli.md`：`serve`/`serve-a2a` 的 release 参数、启动顺序、错误码与
  被排除服务；`serve-a2a` 签名。
- `docs/contracts/release.md`：消费方从“只控制台”改为“控制台 + 单 agent 运行时”。

## 5 问威胁建模

1. 数据：release 记录、已钉摘要、默认模型；无新增持久数据。
2. 调用方：平台运维显式给出 release 参数；租户绑定仍由既有鉴权决定。
3. 信任边界：release 记录与注册表记录都经摘要与签名校验；加载的字节仍走
   ADR-0044。新增信任面只有 `--releases-dir`/`--release-db` 的读权限。
4. 恶意输入最坏结果：伪造记录被摘要/签名校验拒绝（`release_untrusted`）；注册表
   与记录不一致被拒（`release_mismatch`），不会加载未钉版本。
5. 失败是否泄露信息：只输出固定错误码与短说明，不含工件内容、密钥或策略。

## 证据

- `docs/evidence/SLICE-369-serve-release-ref.txt`
