# SLICE-375 生态市场目录、安装与离线包（ADR-0059）

状态: in_progress
风险级别: high（新增目录信任、安装落盘与降级控制）
档位: standard
依据: ADR-0059（用户 2026-12-07 确认）

## 意图

在 SLICE-374 的包校验之上，增加签名目录、目录浏览与安装：

- `index.json` 模型：`catalog_id`、条目（id/kind/version/owner/summary/platform/
  read_only/data_classes/risk_level/package_digest/package_path）、签名与 key_id。
- `catalog_digest` 覆盖除 `signature` 与 `generated_at` 外的全部字段；签名是
  Ed25519 对裸十六进制摘要字符串的签名。
- 信任键按 `catalog_id` 取 `catalogs` 组；索引的 `catalog_id` 必须已配置，
  未知 id 直接拒绝，不回退。
- 目录来源是本地目录（`index.json`）或 URL；只接受 https 与回环 http，
  不跟随重定向、不读代理环境变量、超时 10 秒、索引不超过 1 MiB。
- `market list`/`show` 只读；`install` 从目录解析包并复用 SLICE-374 的校验，
  安装后默认不启用；`bundle`/`import-bundle` 处理离线包。
- 降级保护：目标目录记录每个 id 已安装的最高 semver，默认拒绝降级；显式
  `--allow-downgrade` 才允许。同名文件已存在且未给 `--force` 时拒绝覆盖。
- 安装目标：`connectors` 进现有 connector store（默认 disabled）、`templates`/
  `policies`/`evals` 写入对应目录的文件；所有写入先写临时文件再原子替换。

## 完成判据（可执行）

- [x] `MarketIndex`/`MarketIndexEntry` 模型与 `catalog_digest`，`extra="forbid"`；
  目录签名验证通过 -> `test_market_index_accepts_a_signed_catalog`
- [x] `signature`/`generated_at` 不入摘要，改动任一条目或 `key_id` 即改变摘要 ->
  `test_catalog_digest_excludes_signature_and_generated_at`、
  `test_market_index_rejects_a_tampered_entry`
- [x] 目录只接受 `catalogs` 组里对应 `catalog_id` 的键；未知 `catalog_id` 拒绝 ->
  `test_catalog_trust_requires_the_named_catalog_group`、
  `test_catalog_rejects_an_unknown_catalog_id`
- [x] http 目录只允许回环地址，其他明文地址拒绝 ->
  `test_catalog_rejects_http_non_loopback`；`package_path` 走路径规则 ->
  `test_catalog_entry_paths_must_be_safe`
- [x] 篡改签名 `market_untrusted` -> `test_catalog_rejects_a_bad_signature`
- [x] `market list` 输出已认证条目 JSON；`show` 按 id/version 选择 ->
  `test_market_list_prints_verified_entries`、
  `test_market_show_selects_the_requested_version`
- [x] 未认证目录的 list 退出 1 `market_untrusted` ->
  `test_market_list_rejects_an_untrusted_catalog`
- [x] 安装模板写文件；策略与评估集写文件 ->
  `test_market_install_template_copies_the_asset`、
  `test_market_install_policy_and_eval`
- [x] 连接器安装进 store 且默认 disabled ->
  `test_market_install_connector_is_disabled`
- [x] 包内 id/kind/version 与目录条目不一致拒绝 ->
  `test_market_install_rejects_identity_mismatch`
- [x] 安装记录 `<target-dir>/.market/installed.json`，且不破坏连接器/模板的
  `*.json` 扫描 -> `test_market_install_records_the_installed_version`、
  `test_market_install_keeps_the_connector_store_readable`；状态文件损坏时
  拒绝 -> `test_market_install_rejects_a_malformed_state_file`、
  `test_market_install_rejects_a_non_utf8_state_file`、
  `test_market_install_rejects_an_oversized_state_version`；Unicode 数字段不
  抛异常 -> `test_market_state_version_with_unicode_digit_does_not_crash`
- [x] 条目摘要与包不符时拒绝 -> `test_market_install_rejects_a_digest_mismatch`
- [x] URL 目录的包路径相对索引目录解析（含裸主机） ->
  `test_catalog_url_resolves_packages_under_the_index_directory`、
  `test_catalog_url_accepts_a_bare_host`
- [x] 预发布版本按 semver 排序（`rc.10 > rc.2`，正式版高于同号预发布，build
  元数据不影响排序） -> `test_market_select_prefers_the_highest_prerelease`、
  `test_market_version_key_ignores_build_metadata`
- [x] 降级默认拒绝，显式 `--allow-downgrade` 允许 ->
  `test_market_install_refuses_a_downgrade`（同一用例覆盖两种分支）
- [x] 同名目标已存在且未给 `--force` 时拒绝 ->
  `test_market_install_refuses_to_overwrite_without_force`
- [x] 离线包只含 `index.json` 与条目引用的包 ->
  `test_market_bundle_contains_index_and_referenced_packages_only`
- [x] `import-bundle` 校验后安装；未引用/重复成员、被篡改包拒绝 ->
  `test_market_import_bundle_verifies_and_installs`、
  `test_market_import_bundle_rejects_unreferenced_members`、
  `test_market_import_bundle_rejects_duplicate_members`、
  `test_market_import_bundle_rejects_a_tampered_package`
- [x] 契约更新 `docs/contracts/market.md` 与 `docs/contracts/cli.md`
- [x] `python scripts/check.py --full` 全绿

## 反例

- [x] 若目录签名不覆盖条目：攻击者把 `package_digest` 换成自己的包，目录签名
  仍通过；`catalog_digest` 必须覆盖每个条目。
- [x] 若安装按目录条目身份而不重算包：包内 `id`/`version` 可与条目不符，降级
  记录与命名空间失真；安装前要求身份相等。
- [x] 若降级只靠目录：目录签名不提供抗回滚，旧目录可重放；客户端记录最高版本。
- [x] 若离线包接受未引用成员或直接解压到目标：未验证文件可落盘；成员集合精确
  匹配，先解压到临时目录再原子替换。
- [x] 若 http 目录允许任意主机：中间人可替换签名目录来源；只允许回环 http。

## 契约（如涉及对外接口）

`docs/contracts/market.md` 增加 `index.json`、`catalog_digest`、目录来源规则、
安装目标与降级记录、离线包格式；`docs/contracts/cli.md` 增加
`market list/show/install/bundle/import-bundle`。

## 5 问威胁建模

1. 数据：目录条目与声明式包文件；不含真实密钥。
2. 调用方：部署方在 CLI 浏览与安装；控制台后续复用同一服务。
3. 信任边界：目录与包来自不可信来源；信任锚是部署方配置的 `catalogs` 公钥；
   安装目标目录由部署方指定。
4. 恶意输入最坏结果：伪造目录替换包、包路径逃逸、离线包夹带文件、静默降级、
   覆盖既有资产。控制为目录签名、包重校验、路径与成员集合、最高版本记录与
   `--force`。
5. 失败是否泄露信息：错误只给固定码与字段/路径名，不打印密钥或文件内容。

## 证据

- `docs/evidence/SLICE-375-market-catalog.txt`
