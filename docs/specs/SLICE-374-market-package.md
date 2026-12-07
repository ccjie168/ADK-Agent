# SLICE-374 生态市场包模型与校验（ADR-0059）

状态: in_progress
风险级别: high（新增供应链验签与归档解压路径）
档位: standard
依据: ADR-0059（用户 2026-12-07 确认五点）

## 意图

把 ADR-0059 的包格式落成可执行契约：`market.json` 模型、覆盖成员集合与文件字节的
`package_digest`、Ed25519 发布者签名、按角色与 `catalog_id` 分组的信任键、路径与
归档安全，以及 `adk-agent market verify PATH`。本切片不做目录索引与安装（SLICE-375），
不做一致性认证里的连接器/模板语义检查（SLICE-376）。

关键决定：

- `package_digest` 不是只对 `market.json` 求摘要。它按相对路径排序，把每个成员
  记为 `path + NUL + 文件 sha256 + 换行`；`market.json` 先去掉 `signature` 与
  `created_at` 再按 `canonical_digest` 序列化，用该序列化的 sha256 作为成员摘要。
  对整串求 sha256，输出裸小写十六进制。这样未声明、重复或仅大小写不同的成员都
  会改变摘要，安装端不可能放入未验证文件。
- 发布者签名必填；签名原像是裸十六进制 `package_digest` 字符串。
- 信任键文件是 `{"catalogs": {"<catalog_id>": {"<key_id>": "<64 hex>"}},
  "publishers": {"<key_id>": "<64 hex>"}}`；`market verify` 只使用 `publishers`。
- 路径规则一次写死，目录包、zip、后续离线包共用：相对 POSIX、拒绝绝对路径、
  盘符、反斜杠、空段、`.`、`..`、符号链接、Windows 保留名/ADS/控制字符/结尾点或
  空格；条目不超过 256，单文件 8 MiB，整包 64 MiB，压缩比不超过 100:1。
- 错误码固定：`market_invalid`、`market_untrusted`、`market_mismatch`、
  `market_unsafe`、`market_limit`、`market_unavailable`。

## 完成判据（可执行）

- [x] `MarketPackage`/`MarketAsset`/`MarketPlatform`/`MarketPermissions` 模型，
  `extra="forbid"`，kind 只允许 connector/template/policy/eval，`read_only` 必为
  true -> `test_market_package_accepts_a_valid_directory`
- [x] `package_tree_digest` 是唯一的包摘要算法（`market.json` 规范化后参与）；
  目录与 zip 的摘要一致，改动任一字节即改变摘要 ->
  `test_package_tree_digest_is_stable_across_dir_and_zip`
- [x] zip 允许单个顶层目录包裹 ->
  `test_market_package_accepts_a_zip_with_a_wrapper_directory`
- [x] 成员集合必须精确等于 `market.json` 加 `assets[].path`；未声明成员、重复成员、
  仅大小写不同成员一律拒绝 -> `test_market_verify_rejects_an_undeclared_member`、
  `test_market_verify_rejects_duplicate_and_case_colliding_members`
- [x] 资产字节被篡改时摘要不匹配 -> `test_market_verify_rejects_a_tampered_asset`
- [x] 路径规则：`..`/绝对路径/盘符/反斜杠/`.`/空段/空路径；Windows `:`、控制
  字符、保留设备名（大小写不敏感）、结尾点或空格 ->
  `test_market_path_rejects_parent_and_absolute`、
  `test_market_path_rejects_windows_hazards`
- [x] zip 符号链接条目拒绝 -> `test_market_loader_rejects_a_zip_symlink`
- [x] 目录成员的解析路径必须仍在包根内；Windows 目录联接（junction）不能把
  包外文件读成成员 -> `test_market_loader_rejects_a_directory_junction`
- [x] 加密成员、非存储/Deflate 压缩、损坏的 Deflate 流都拒绝 ->
  `test_market_loader_rejects_an_encrypted_member`、
  `test_market_loader_rejects_unsupported_compression`、
  `test_market_loader_rejects_a_corrupt_deflate_stream`
- [x] 条目数、单文件大小、整包大小、压缩比边界 ->
  `test_market_loader_rejects_too_many_entries`、
  `test_market_loader_rejects_oversize_members`、
  `test_market_loader_rejects_the_total_size_cap`、
  `test_market_loader_rejects_a_suspicious_compression_ratio`
- [x] 信任键角色分组：缺 `publishers`、发布者键只出现在 `catalogs` 都拒绝 ->
  `test_market_trust_requires_role_groups`
- [x] 未知 key_id 与无效签名 -> `test_market_verify_rejects_an_untrusted_key`、
  `test_market_verify_rejects_a_tampered_signature`
- [x] `read_only=false`、插件 kind、平台范围外都拒绝 ->
  `test_market_package_requires_read_only`、
  `test_market_verify_rejects_a_plugin_package`、
  `test_market_verify_rejects_an_unsupported_platform`
- [x] CLI `adk-agent market verify PATH --market-keys FILE` 成功打印
  `verified <kind> <id>@<version> package_digest=<hex> key=<key_id>` ->
  `test_market_verify_cli_prints_identity`
- [x] CLI 缺少信任键或 `ADK_MARKET_KEYS` 时拒绝 ->
  `test_market_verify_cli_requires_keys`；环境变量回退可用 ->
  `test_market_verify_cli_uses_environment_keys`
- [x] CLI 失败输出固定错误码并退出 1 ->
  `test_market_verify_cli_reports_codes`
- [x] `docs/contracts/market.md` 与 `docs/contracts/market.schema.json` 入库，契约
  `## 守护用例` 引用真实用例；ADR-0059 在本切片标 Accepted
- [x] `python scripts/check.py --full` 全绿

## 反例

- [x] 在 master 上运行 `pytest tests/test_market_package.py`，因
  `ModuleNotFoundError: adk_agent.core.market` 与 CLI 缺 `market` 命令而失败；红态
  来自模块缺失，不是环境跳过
- [x] 只签 `market.json`、追加未声明成员后仍能通过：本切片的成员集合校验必须让该
  用例失败（`test_market_verify_rejects_an_undeclared_member`）
- [x] zip 成员 `a.txt:hidden` 在 Windows 上会写成备用数据流；路径规则必须拒绝
  （`test_market_path_rejects_windows_hazards`）
- [x] 用一个 1 MiB 全零文件压缩到几百字节的 zip 构造 100:1 以上压缩比，加载器必须
  在解压前拒绝（`test_market_loader_rejects_a_suspicious_compression_ratio`）
- [x] 信任键文件把发布者键放到 `catalogs` 组，`market verify` 必须拒绝
  （`test_market_trust_requires_role_groups`）
- [x] 在包目录里用 `mklink /J` 把外部目录挂成子目录，`rglob` 会把包外文件读成
  成员；`resolve()` 包含检查必须拒绝
  （`test_market_loader_rejects_a_directory_junction`）

## 契约（如涉及对外接口）

新增 `docs/contracts/market.md` 与生成文件 `docs/contracts/market.schema.json`：
`MarketPackage` 字段、摘要算法、签名原像、信任键角色格式、错误码与 CLI 输出。
`docs/contracts/cli.md` 增加 `market verify` 一行。`scripts/export_contracts.py` 增加
`market.schema.json`。

## 5 问威胁建模

1. 数据：第三方包内的声明式资产与 `market.json`；不含真实密钥，凭据只允许
   `secret://` 引用。
2. 调用方：部署方在 CLI 执行 `market verify`；后续目录安装复用同一校验。
3. 信任边界：包目录/zip 来自不可信来源；信任锚只来自部署方带外配置的公钥。
4. 恶意输入最坏结果：路径逃逸或符号链接导致任意文件写入；追加成员绕过签名；
   压缩炸弹耗尽磁盘；伪造 `key_id` 冒充发布者。对应控制为路径规则、成员集合
   精确校验、大小与压缩比上限、角色分组信任键。
5. 失败是否泄露信息：错误只给固定码与路径/字段名，不打印密钥、凭据或文件内容。

## 证据

- `docs/evidence/SLICE-374-market-package.txt`
