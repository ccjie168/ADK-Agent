# SLICE-387 市场撤销列表核心（ADR-0061 切片 1）

状态: in_progress
风险级别: high（新增签名制品与安装拒绝判据；安全面变化）
档位: full
依据: ADR-0061（用户 2026-12-12 逐条确认全部 8 项）

## 意图

为生态市场增加按 `(id, version)` 的签名撤销列表。目录维护者用目录键签
`revocations.json`；客户端在 `market verify`、`list`、`show`、`install`、
`bundle`、`import-bundle` 上验证并执行撤销。撤销是安装侧控制：已安装的包不
自动停用或删除，只拒绝新的安装、升级与重装。

本切片不做控制台目录过滤/409 映射、运行时撤销检查、安装文件加载时复核与兼容
矩阵；这些留给 388–390。

## 完成判据（可执行）

- [ ] 合法的 `revocations.json` 通过模型、摘要与目录键验签 ->
  `test_market_revocations_accept_a_signed_list`
- [ ] 签名被篡改时拒绝为 `market_untrusted` ->
  `test_market_revocations_reject_a_tampered_signature`
- [ ] 撤销文件的 `catalog_id` 与目录索引不一致时拒绝为 `market_mismatch` ->
  `test_market_revocations_reject_a_catalog_mismatch`
- [ ] 非法 `id`、非 semver `version`、重复条目与含换行的 `reason` 被拒绝 ->
  `test_market_revocations_reject_invalid_ids_and_versions`
- [ ] 目录没有 `revocations.json` 时按“没有撤销数据”继续，离线包也不写该成员 ->
  `test_market_revocations_missing_file_is_not_an_error`
- [ ] `market verify --market-revocations FILE` 命中撤销时退出 1 `market_revoked` ->
  `test_market_verify_rejects_a_revoked_package`
- [ ] `market install` 命中撤销时拒绝且不落盘 ->
  `test_market_install_rejects_a_revoked_package`
- [ ] 未指定版本且最高版本被撤销时拒绝，不静默安装较旧版本 ->
  `test_market_install_refuses_a_revoked_highest_version`
- [ ] `--force` 与 `--allow-downgrade` 不能绕过撤销，已安装文件不被自动删除 ->
  `test_market_install_force_and_downgrade_do_not_bypass_revocation`
- [ ] `market list` 过滤已撤销条目 ->
  `test_market_list_filters_revoked_entries`
- [ ] `market show` 未指定版本时跳过已撤销版本，指定版本命中时拒绝 ->
  `test_market_show_skips_revoked_versions`
- [ ] 离线包在目录有撤销文件时携带该成员并可被重新读取验证 ->
  `test_market_bundle_round_trips_revocations`
- [ ] `market import-bundle` 命中撤销时拒绝安装 ->
  `test_market_import_bundle_rejects_a_revoked_package`
- [ ] 撤销条目 `package_digest` 与实际包摘要不一致时拒绝为 `market_mismatch` ->
  `test_market_revocations_reject_a_digest_mismatch`
- [ ] 撤销条目超过 4096 项时拒绝为 `market_limit` ->
  `test_market_revocations_reject_an_oversized_list`
- [ ] 契约、schema 与 PROGRESS 更新；ADR-0061 标记 Accepted ->
  `test_contracts_in_sync`
- [ ] `python scripts/check.py --full` 全绿

## 反例

- [ ] 若撤销列表不验签：任何能改目录文件的人都能伪造“未撤销”或恶意撤销。
  目录键验签失败必须 `market_untrusted`，不能回退到发布者键。
- [ ] 若撤销文件缺失被当成“无撤销”之外的状态：没有该文件的旧目录必须可用；
  但显式 `--market-revocations` 指向不存在的文件必须 `market_unavailable`，不能
  静默当作没有撤销。
- [ ] 若 `--force`/`--allow-downgrade` 能覆盖撤销：重装会把已撤销版本写回，
  撤销失去意义；撤销检查在落盘前且优先于覆盖判断。
- [ ] 若 `list`/`show` 不过滤撤销：用户会看到并选择已撤销版本；过滤与拒绝必须
  在读取目录时发生。
- [ ] 若离线包允许未引用的 `revocations.json` 或静默丢弃：旧客户端的
  “未引用成员即拒绝”会失效；成员集合必须精确允许 `index.json`、可选
  `revocations.json` 与条目包。
- [ ] 若同一 `(id, version)` 的撤销摘要与目录/实际包摘要不同仍放行：同号重打包
  可以绕过撤销；按 `market_mismatch` fail-closed。

## 契约（如涉及对外接口）

- `docs/contracts/market.md`：新增 `revocations.json` 模型、签名范围、发现规则、
  检查点、离线包成员、错误码与撤销的安装侧语义。
- `docs/contracts/market_revocations.schema.json`：从 `MarketRevocations` 导出。
- `docs/contracts/cli.md`：`market verify` 增加可选 `--market-revocations FILE`，
  补充 `market_revoked` 文本与退出码。
- `docs/contracts/console.md` 本切片不改；控制台接入在 388。

## 5 问威胁建模

1. 数据：目录维护者签名的撤销条目集合，含 `id`、`version`、可选
   `package_digest`、`reason` 与 `revoked_at`。
2. 调用方：CLI 用户、目录 CI 与（后续）控制台；发布者不签撤销列表。
3. 信任边界：撤销文件与目录索引同级，来自不可信文件/HTTP 输入，必须用
   `catalogs[catalog_id]` 组内的目录键验签；失败 fail-closed。
4. 恶意输入最坏结果：伪造未撤销、恶意撤销合法包、用超大文件耗尽内存、用重复
   条目掩盖目标版本、用同号不同摘要绕过。控制为目录键验签、1 MiB/4096 项上限、
   唯一 `(id, version)`、摘要不匹配即拒绝、无通配符。
5. 失败是否泄露信息：错误只带包 `id@version` 与 `reason`，不回显包内容、信任
   键或目录其他条目。

## 证据

- `docs/evidence/SLICE-387-market-revocation.txt`
