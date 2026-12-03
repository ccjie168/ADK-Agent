# SLICE-366 releases 发布与校验 CLI（FR-014）

状态: in_progress
风险级别: high（发布签名记录、读取注册表/连接器/模型配置、写审计；涉及密钥文件与租户边界）
档位: full
依据: ADR-0057 §7（用户 2026-12-03 Accepted）；SLICE-365 已提供模型与 store

## 意图

实现 `adk-agent releases publish|list|show|verify`，把某租户下某个带工件的 agent
版本与默认模型、工具/连接器钉、策略快照绑定成一条已签名 `ConfigRelease`：

- `publish` 解析 `--agent-ref`（租户段必须等于 `--tenant`），按 ADR-0044 验证工件
  签名（`in_process` 还验证构建签名），收集快照，重算摘要，用 `--key`/`--key-id`
  签名，写入文件或 Postgres release store，写 `release.publish` 审计。
- `list`/`show` 只读 store；`verify` 用与 publish 相同的来源重新收集并逐项报告
  不匹配，任一不符退出 1。
- 本切片不改控制台、不加 `--release-ref`（SLICE-367）。

### 快照规则（来自 ADR-0057 §2/§3）

- 工具钉只覆盖 `manifest.tool_grants`，逐条解析，任何一条解析不到即
  `release_tools_unavailable`，不跳过。
- 静态目录精确匹配 `tool_id`，只接受 `tenant is None or tenant == release_tenant`；
  `source="function"` 用 `entry_digest = canonical_digest(tool_entry.model_dump(
  mode="json"))`。
- 连接器只从 `store.list(release_tenant)`（全局 + 该租户）取，且只接受
  `enabled=True`。普通 HTTP/OpenAPI 连接器只暴露 `connector_id`；有 `operations`
  的连接器只暴露各操作的 `tool_id`；MCP 连接器只暴露 `<connector_id>.<tool>`，
  需要非空 `mcp_transport`，按**最长**前缀匹配。
- 静态条目 `source in {"openapi","connector","mcp"}` 必须解析到连接器且来源兼容
  （`openapi`→`openapi`/`http`，`connector`→非 MCP，`mcp`→MCP），否则
  `release_tools_unavailable`。
- 连接器/ MCP 钉的 `config_digest = canonical_digest(projection)`；投影含
  `connector_id`、`kind`、`enabled`、`mcp_transport`、`mcp_command`、`mcp_args`、
  `methods`、`path_prefixes`、`data_classes`、`risk_level`、`delegation`、
  `timeout_seconds`、`max_response_bytes`，以及每个 operation 的 `tool_id`、
  `path`、`method`、`risk_level`、`data_classes`、`write`；**排除** `base_url`、
  `auth_ref`、`oauth`。
- `connectors` 记录本次解析涉及的每个连接器一次，`mcp_transport` 非 MCP 为 null。
- 模型钉：`--model-config-dir`/`--model-config-db` 给出时取该 store 的默认模型；
  未配置时取环境里的有效默认模型；`--no-model-pin` 写 null。`--model-config-*`
  与 `--no-model-pin` 互斥（退出 1 `release_invalid`）。
- `model_policy_digest` 来自 manifest；`policy` 来自 `--policy FILE`，
  `--no-policy` 写 null；两者必须恰好给一个。

## 完成判据（可执行）

- [ ] 发布写出带摘要与签名的记录，字段满足 `ConfigRelease` ->
  `test_releases_publish_writes_signed_record`
- [ ] `--agent-ref` 租户段不等于 `--tenant` -> `release_invalid` ->
  `test_releases_publish_rejects_tenant_mismatch`
- [ ] 未配置 store -> `release_store_unavailable` ->
  `test_releases_publish_requires_a_store`
- [ ] agent 不存在 -> `release_not_found`；agent 无工件 -> `release_invalid` ->
  `test_releases_publish_missing_agent`、`test_releases_publish_requires_artifact`
- [ ] 工件签名/构建签名不可信 -> `release_untrusted`，不写记录 ->
  `test_releases_publish_rejects_untrusted_artifact`
- [ ] 工具授予不可解析 -> `release_tools_unavailable` ->
  `test_releases_publish_requires_resolvable_tools`
- [ ] 同内容重复发布幂等，不同内容 -> `release_conflict` 退出 1 ->
  `test_releases_publish_is_idempotent`、`test_releases_publish_conflicts`
- [ ] 工具/连接器钉按暴露面派生，连接器投影不含 `base_url`/`auth_ref`/`oauth` ->
  `test_releases_publish_pins_tools_and_connectors`
- [ ] MCP 工具钉按最长前缀匹配，`risk_level` 取生效值（缺省 L2） ->
  `test_releases_publish_pins_mcp_tools`
- [ ] 默认模型钉与 `--no-model-pin`；两者与 `--model-config-dir` 互斥 ->
  `test_releases_publish_pins_default_model`
- [ ] `--policy`/`--no-policy` 必须恰好给一个 ->
  `test_releases_publish_requires_policy_choice`
- [ ] `list`/`show` 读取 store；缺少记录 -> `release_not_found` ->
  `test_releases_list_and_show`、`test_releases_show_missing`
- [ ] `verify` 无漂移退出 0；模型、策略、工具或连接器漂移逐项报告并退出 1；
  release 策略为空时必须显式 `--no-policy` ->
  `test_releases_verify_reports_drift`、`test_releases_verify_requires_policy_flag`
- [ ] 发布写 `release.publish` 审计（`args_hash` 覆盖整份记录，不记策略/密钥） ->
  `test_releases_publish_audits`
- [ ] `--full` 门禁通过

## 反例（必须在实现前跑红）

- [ ] `releases` 子命令与 `src/adk_agent/releases.py` 不存在时，新增用例在收集/
      解析阶段失败。
- [ ] 租户不符、缺 store、缺 agent、无工件、不可信工件、不可解析工具授予、
      冲突内容、缺策略选择都退出 1 且错误码固定，不写记录。
- [ ] 调用方给 `--policy` 而 release 策略为空（或反之）时 `verify` 退出 1。

## 契约（如涉及对外接口）

- `docs/contracts/cli.md`：新增 `adk-agent releases publish|list|show|verify`
  的命令、flag、输出与错误码。
- `docs/contracts/release.md`：补 CLI 错误映射（`release_not_found`、
  `release_conflict`、`release_tools_unavailable`、`release_untrusted` 等）。
- 记录 schema 不变（SLICE-365 的 `release.schema.json`）。

## 5 问威胁建模

1. 数据：agent 引用与工件摘要、默认模型名、工具/连接器治理摘要、策略快照、
   审计；不含 `base_url`、`auth_ref`、`oauth`、模型密钥。
2. 调用方：平台管理员在受信工作站执行 CLI；读取本机文件与受信 registry/连接器
   存储。
3. 信任边界：私有签名密钥文件（只读）、注册表与连接器 store（可能远端）、策略
   文件、审计 sink。
4. 恶意输入最坏结果：被篡改的工件/连接器记录进入 release；错误租户的 agent 被
   钉住；策略内容或密钥回显到 stdout/审计。缓解：先验证工件信任与摘要，租户段
   强校验，投影排除地址/凭据，审计只记摘要/计数/结果，错误只给固定码。
5. 失败是否泄露信息：错误消息只含固定错误码与目标标识，不含策略 bindings、
   工具参数或密钥。

## 证据

- `docs/evidence/SLICE-366-releases-cli.txt`
