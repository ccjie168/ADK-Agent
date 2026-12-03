# SLICE-365 配置发布记录与 release store（FR-014）

状态: in_progress
风险级别: medium（新增数据模型与文件/Postgres 存储；只新增表，不改既有表）
档位: full
依据: ADR-0057 已由用户 2026-12-03 接受；`adk_releases` 表迁移已单独确认

## 意图

实现 ADR-0057 的数据层，不接入 CLI 或控制台：

- `ConfigRelease`、`ModelPin`、`ToolPin`、`ConnectorPin` 模型，字段与约束见
  `docs/contracts/release.md`。
- `canonical_digest(payload)`、`release_payload(record)`、`release_digest(record)`：
  摘要排除 `digest`/`signature`/`created_at`/`created_by`，返回裸十六进制。
- `FileReleaseStore`：`<root>/<tenant>/<release_id>/<version>.json`，
  create-if-absent，同内容幂等，不同内容冲突，读取时重算摘要。
- `PostgresReleaseStore`：`adk_releases` 表，`ON CONFLICT DO NOTHING` 后重读比较。
- `docs/contracts/release.md` 与 `release.schema.json`；ADR-0057 状态改为 Accepted。

## 完成判据

- [ ] 规范摘要稳定且为 64 位十六进制 -> `test_canonical_digest_is_stable_and_hex`
- [ ] 摘要忽略 `created_at`/`created_by`/`signature`，`key_id` 参与摘要 ->
  `test_release_digest_ignores_volatile_fields`、
  `test_release_digest_includes_key_id`
- [ ] release 必须有非空 `artifact_digest` -> `test_release_requires_an_artifact_digest`
- [ ] `source="function"` 的钉必须有 `entry_digest` ->
  `test_function_tool_pin_uses_entry_digest`
- [ ] 连接器/MCP 钉必须有 `config_digest` ->
  `test_connector_tool_pin_uses_config_digest`
- [ ] 工具钉 `tool_id` 唯一 -> `test_tool_pins_must_be_unique`
- [ ] `policy_digest` 必须等于策略快照摘要 ->
  `test_policy_digest_must_match_the_snapshot`
- [ ] 策略与摘要同时存在或同时为空 ->
  `test_policy_and_digest_are_both_present_or_absent`
- [ ] 租户/release/版本安全名 -> `test_release_rejects_unsafe_names`
- [ ] 模型与策略可同时为空 -> `test_release_accepts_null_model_and_policy`
- [ ] 文件 store 往返 -> `test_file_release_store_round_trips`
- [ ] 文件 store 同内容幂等 -> `test_file_release_store_is_idempotent`
- [ ] 文件 store 不同内容冲突 -> `test_file_release_store_conflicts_on_different_content`
- [ ] 篡改文件内容后读取报完整性错误 ->
  `test_file_release_store_rejects_tampered_digest`
- [ ] 文件 store 按租户列出 -> `test_file_release_store_lists_by_tenant`
- [ ] 文件 store 拒绝不安全路径 -> `test_file_release_store_rejects_unsafe_paths`
- [ ] Postgres store 往返、幂等与冲突（需要 `TEST_POSTGRES_URL`）->
  `test_postgres_release_store_round_trips`、
  `test_postgres_release_store_is_idempotent`、
  `test_postgres_release_store_conflicts`
- [ ] 契约 schema 与模型同步 -> `test_contracts_in_sync`
- [ ] 导出的 schema 对 `enum` 数组排序，结果不依赖 pydantic 的运行环境 ->
  `test_contracts_export_sorted_enum_values`
- [ ] `--full` 门禁通过

## 反例（必须在实现前跑红）

- [ ] 模型与 store 模块不存在：新增用例在基线上全部收集失败或导入失败。
- [ ] 缺 `artifact_digest`、缺钉摘要、重复 `tool_id`、策略摘要不匹配都抛
      `ValidationError`。
- [ ] 篡改文件后 `get` 抛 `ReleaseIntegrityError`；同 id/version 不同内容抛
      `ReleaseConflict`。
- [ ] 去掉导出排序时，`test_contracts_export_sorted_enum_values` 在 14 个 schema
      上失败；加回排序后通过。

## 契约（如涉及对外接口）

- `docs/contracts/release.md`：记录字段、摘要口径、钉规则、文件布局、Postgres DDL、
  错误类型与幂等/冲突语义。
- `release.schema.json` 由 `scripts/export_contracts.py` 生成。导出时对 `enum`
  数组排序：nullable `Literal` 的枚举顺序随运行环境变化，曾让 CI 与本机生成不同
  的 schema。

## 5 问威胁建模

记录只含 agent 引用、默认模型名、工具/连接器治理摘要与策略快照，不含密钥；
`base_url`、`auth_ref`、`oauth` 与模型提供方密钥不在脱敏投影里。文件 store 用
`safe_join` 与 create-if-absent，路径穿越与并发覆盖被拒；Postgres 按租户列隔离。
读取时重算摘要，篡改内容不会通过完整性检查。错误消息只给固定类型，不回显策略
内容或钉明文。

## 证据

- `docs/evidence/SLICE-365-config-release-store.txt`
