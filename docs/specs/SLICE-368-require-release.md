# SLICE-368 控制台 `--require-release` 与迁移手册（FR-014）

状态: in_progress
风险级别: low（新增开关与文档；只在显式给出时收紧启动条件，不改既有默认）
档位: micro
依据: ADR-0057 §11（用户 2026-12-03 Accepted）；SLICE-367 已交付 `--release-ref`

## 意图

给控制台一个显式开关 `--require-release`：部署方声明“本控制台必须按 release
启动”。不给开关时行为完全不变；给了开关但没有任何 `--release-ref`、或同时给了
`--agents`/`--agent-ref`/`--oidc-config`，退出 1 `release_invalid`。开关与
`--release-ref`、`--releases-dir`/`--release-db` 一起使用时沿用 SLICE-367 的
启动校验与锁。

同时新增迁移手册 `docs/guides/release-migration.md`：从不钉 release 的控制台迁移
到 `--release-ref`，再打开 `--require-release`，包括回滚、多副本注意事项与 v1
已知边界（函数实现字节、模型提供方记录、`serve*`/工具网关不在钉内）。

## 完成判据（可执行）

- [ ] `--require-release` 没有任何 `--release-ref` -> 退出 1 `release_invalid` ->
  `test_console_require_release_needs_a_ref`
- [ ] `--require-release` 与 `--agents`/`--agent-ref`/`--oidc-config` 同给 ->
  `release_invalid` -> `test_console_require_release_rejects_other_sources`
- [ ] `--require-release` + `--release-ref` 正常启动并把 release 绑定传给控制台 ->
  `test_console_require_release_starts_from_a_release`
- [ ] 迁移手册存在且覆盖发布、启动、回滚与 v1 边界 ->
  `test_release_migration_guide`
- [ ] `--full` 门禁通过

## 反例（必须在实现前跑红）

- [ ] `--require-release` 未定义时，新增 CLI 用例在解析阶段失败（argparse 退出 2）。
- [ ] 只给开关不给 ref 时不得启动 uvicorn。

## 契约（如涉及对外接口）

- `docs/contracts/cli.md`：`console` 增加 `--require-release` 及其错误码。
- `docs/guides/release-migration.md`：新运维手册。

## 5 问威胁建模

1. 数据：release 记录与已钉摘要；无新增数据。
2. 调用方：平台运维显式打开开关。
3. 信任边界：无新增；开关只收紧本地启动条件。
4. 恶意输入最坏结果：误配置导致控制台拒绝启动（fail-closed），不会放宽安全边界。
5. 失败是否泄露信息：错误只给固定码与说明，不含策略或密钥。

## 证据

- `docs/evidence/SLICE-368-require-release.txt`
