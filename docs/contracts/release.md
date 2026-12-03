# 配置发布记录契约（ADR-0057）

`ConfigRelease` 把某个 agent 版本与当时的默认模型、工具集合、连接器配置和策略快照
钉在一起。v1 由控制台与单 agent 运行时（`serve`/`serve-a2a`，ADR-0058）消费；记录
与存储本身不启动任何进程。运行时不读取 `tools`/`connectors`/`policy` 快照，只钉
agent 版本与默认模型。

## `ConfigRelease`

```json
{
  "tenant": "local",
  "release_id": "billing",
  "version": "1",
  "agent_ref": {
    "id": "billing-bot",
    "version": "1.0.0",
    "digest": "<64 hex>",
    "artifact_digest": "sha256:<64 hex>"
  },
  "model": {"default_model": "litellm:deepseek/deepseek-v4-pro"},
  "model_policy_digest": "<64 hex>",
  "tools": [
    {
      "tool_id": "crm.read",
      "version": "1",
      "source": "function",
      "risk_level": "L2",
      "data_classes": ["internal"],
      "entry_digest": "<64 hex>",
      "config_digest": null
    }
  ],
  "connectors": [],
  "policy": null,
  "policy_digest": null,
  "digest": "<64 hex>",
  "signature": "<128 hex>",
  "key_id": "publisher-1",
  "created_at": "2026-12-03T10:00:00Z",
  "created_by": "alice"
}
```

- `tenant`、`release_id`、`version`：`^[A-Za-z0-9][A-Za-z0-9._+-]*$`。
- `agent_ref.artifact_digest`：必填；release 只接受带工件的 agent。
- `model`：`{"default_model": "<provider>:<name>"}` 或 `null`；只由发布命令写入。
- `model_policy_digest`：manifest 内 `model_policy` 的规范摘要，展示用；可为 `null`。
- `tools`：最多 200，`tool_id` 唯一。每条钉：
  - `source` 取 `function`、`openapi`、`connector`、`mcp`。
  - `source="function"`：`entry_digest` 必填、`config_digest` 必须为 `null`。
  - 其他 source：`config_digest` 必填、`entry_digest` 必须为 `null`。
  - `risk_level` 可选，`L1`–`L4`；`data_classes` 取 `public`/`internal`/
    `confidential`/`restricted`。
- `connectors`：最多 200，`connector_id` 唯一。字段 `connector_id`、
  `mcp_transport`（`http`/`stdio`/`null`）与 `config_digest`。
- `policy`：完整 `AccessPolicy` 或 `null`；`policy_digest` 必须同时存在或同时为空，
  存在时必须等于 `canonical_digest(policy.model_dump(mode="json"))`。
- `created_at` 必须带时区；`created_by` 为 1–200 字符。
- `extra="forbid"`，未知字段拒绝。

## 摘要与签名

- `canonical_digest(payload)`：`json.dumps(payload, sort_keys=True,
  separators=(",", ":"), ensure_ascii=False)` 的 sha256，返回裸小写十六进制。
- `release_payload(record)`：记录 JSON 去掉 `digest`、`signature`、`created_at`、
  `created_by`。
- `release_digest(record) = canonical_digest(release_payload(record))`；写入前必须
  等于 `record.digest`。
- `signature` 是 Ed25519 对裸十六进制 `digest` 字符串的签名；`key_id` 指向可信公钥。
  验签在 registry/CLI 层用 `registry/signing.py` 的 `verify_digest`，core 不导入
  registry。

## 文件存储

- 布局 `<root>/<tenant>/<release_id>/<version>.json`；路径段走 `safe_join`。
- 写入用临时文件加 `os.link` 的 create-if-absent，不覆盖已有文件。
- 已存在时读取并比较内容 `digest`：相同幂等返回已有记录，不同抛
  `ReleaseConflict`（CLI/HTTP 映射为 `release_conflict`）。
- 读取时重算 `release_digest`；与 `digest` 不符抛 `ReleaseIntegrityError`
  （CLI/HTTP 映射为 `release_untrusted`）。
- `list(tenant)` 只列该租户，按 `(release_id, version)` 排序；非文件忽略。

## Postgres 存储

```sql
CREATE TABLE IF NOT EXISTS adk_releases (
    tenant text NOT NULL,
    release_id text NOT NULL,
    version text NOT NULL,
    definition jsonb NOT NULL,
    digest text NOT NULL,
    signature text NOT NULL,
    created_at timestamptz NOT NULL,
    PRIMARY KEY (tenant, release_id, version)
)
```

- 回滚语句：`DROP TABLE IF EXISTS adk_releases;`。迁移已由用户 2026-12-03 确认，
  只新增表，不改也不删既有表。
- `definition` 存整份记录（含 `key_id`/`created_by`/`created_at`）。
- 写入 `INSERT ... ON CONFLICT (tenant, release_id, version) DO NOTHING` 后重读；
  内容 `digest` 相同幂等，不同抛 `ReleaseConflict`。
- 读取同样重算摘要，不符抛 `ReleaseIntegrityError`。
- 连接串接受 `postgresql://` 与 `postgresql+asyncpg://`；驱动缺失或不可达抛
  `ReleaseStoreUnavailable`（映射 `release_store_unavailable`）。

## 错误类型

- `ReleaseError`：基类。
- `ReleaseConflict`：同 id/version 不同内容，映射 `release_conflict`。
- `ReleaseIntegrityError`：存储记录与摘要不符，映射 `release_untrusted`。
- `ReleaseStoreError`：记录不可解析；CLI/控制台按 `release_store_unavailable`
  处理。
- `ReleaseTenantError`：`ReleaseStoreError` 的子类；记录租户与存储位置/查询租户
  不符，映射 `release_invalid`。
- `ReleaseStoreUnavailable`：`ReleaseStoreError` 的子类；驱动缺失、连接失败或
  schema 初始化失败，映射 `release_store_unavailable`。

CLI/控制台读取时先捕获 `ReleaseTenantError` 映射为 `release_invalid`，再捕获
`ReleaseStoreError` 映射为 `release_store_unavailable`，捕获
`ReleaseIntegrityError` 映射为 `release_untrusted`；都不回显策略内容。

`releases` 命令（`cli.md`）另用固定码：`release_not_found`（agent 或记录不存在）、
`release_tools_unavailable`（publish 时工具/连接器来源缺失、授予无法解析，或
来源本身不可读）、`release_tools_mismatch`/`release_policy_mismatch`/
`release_model_mismatch`（`verify` 漂移；verify 中已钉连接器被停用或删除、授予
无法解析也归为 `release_tools_mismatch`），全部退出 1。

## 守护用例

- `tests/test_config_release.py::test_release_digest_ignores_volatile_fields`
- `tests/test_config_release.py::test_policy_digest_must_match_the_snapshot`
- `tests/test_release_store.py::test_file_release_store_conflicts_on_different_content`
- `tests/test_release_store.py::test_file_release_store_rejects_tampered_digest`
- `tests/test_release_store.py::test_postgres_release_store_round_trips`
