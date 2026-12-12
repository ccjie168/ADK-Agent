# SLICE-390 兼容边界锁定（ADR-0061 切片 4）

状态: in_progress
风险级别: low（锁定既有行为；不改 schema、安装与执行代码）
档位: micro
依据: ADR-0061 第 2 节与用户 2026-12-12 确认第 4 项；PROGRESS P1「市场运维硬化」

## 意图

把 ADR-0061 第 2 节已经确认的 v1 兼容边界变成可执行、可引用的约定，防止后续
切片把“目录可见”误当成“本机可安装”，或在没有验证器时新增依赖/工具版本字段：

- `market list`/`show` 与控制台目录**只展示**，不按 `platform.min/max` 过滤；
  用户能看到完整目录并自行判断。
- `market verify`、`market install`/`import-bundle` 与控制台安装**强制检查**
  `platform.min/max`（闭区间，按 `platform_supports` 判断），失败固定
  `market_invalid`。
- `kind: cli` 的 `requires.os` 与 `requires.binaries` 名称解析只在安装时给了
  `--cli-path` 才检查；不给时安装成功，工具网关启用时自己做命令路径解析与
  `<command> --version` 检查。
- `requires.binaries[].version` 仍是发布者声明，属 advisory；验包、目录 CI 与
  安装都不执行外部命令，也不比较版本。
- `market.json` 不新增兼容字段；`MarketPlatform` 仍只有 `min`/`max`，
  `MarketPackage` 仍是 `extra="forbid"`。

本切片不改变上述行为；只补锁定用例与契约文字，不改 `src/`。

## 完成判据（可执行）

- [x] 平台范围外的条目仍出现在 `market list` 与 `market show` 输出里，且输出
  保留原始 `platform`；同一平台在 `platform_supports` 下明确为不支持 ->
  `test_market_list_and_show_display_out_of_range_platforms`
- [x] `market verify` 通过 `platform_supports` 检查平台范围，范围外固定
  `market_invalid`；用例记录调用参数确认为当前平台版本 ->
  `test_market_verify_enforces_platform_bounds_with_market_invalid`
- [x] `market install` 对平台范围外的包退出 1 `market_invalid`，且不写目标
  目录 ->
  `test_market_install_enforces_platform_bounds_with_market_invalid`
- [x] 控制台目录仍展示平台范围外的条目，但 `POST /api/market/install` 返回
  400 `market_invalid`，且不写连接器文件 ->
  `test_console_market_install_enforces_platform_bounds`
- [x] 不给 `--cli-path` 时，`requires.os` 不含宿主 OS、`requires.binaries`
  有多个缺失名称也不阻止安装 ->
  `test_market_install_without_cli_path_skips_os_and_binary_checks`
- [x] `requires.binaries[].version` 声明不可能满足的范围（`>=999.0.0`）时
  安装仍成功；把 `subprocess.run`/`Popen` 与 `asyncio.create_subprocess_exec`
  替换成失败桩后仍成功，证明未执行外部命令 ->
  `test_requires_binary_version_is_advisory_and_never_executed`
- [x] 安装时跳过依赖检查后，工具网关启用仍解析 `command` 并执行一次
  `<command> --version`；命令缺失按 `cli_unavailable` 拒绝，且
  `requires.os`/二进制版本声明仍是 advisory ->
  `test_market_gateway_enable_resolves_the_command_and_runs_version_check`
- [x] 兼容字段集合仍是 `MarketPlatform{min,max}`；`MarketPackage` 拒绝
  `requires`/`compatibility` 等未知字段 ->
  `test_market_schema_rejects_new_compatibility_fields`
- [x] `docs/contracts/market.md` 增加“兼容检查边界”与检查点表，写清
  list/show 不过滤、verify/install/控制台安装强制平台、`--cli-path` 才检查
  OS/二进制、二进制版本 advisory、不新增字段。
- [x] `docs/contracts/cli.md` 在 `market` 命令与声明式 CLI 工具两节写明同一
  边界，并修正“网关启用做 OS 匹配”的模糊表述：网关只做命令路径解析与
  `<command> --version`。
- [x] `docs/PROGRESS.md` 的 P1 条目把 SLICE-390 记为已交付、未合并并引用证据。
- [x] `python scripts/check.py --fast` 与 `--full` 全绿。

红态说明：本切片锁定的是 SLICE-374/380/381/382 已实现的行为，新增 8 个用例
在基线即为绿，无法先写红态。按 `docs/guides/slice-checklist.md` 的“写不出红态
时在 spec 里说明”处理；下方“反例”代替假红，列出破坏该边界会引入的错误行为。

## 反例

- [ ] 若 `market list`/`show` 按平台过滤：用户看不到目录全貌，无法判断包为何
  不可安装；目录可见与本机可安装必须分开表达。锁定用例要求范围外条目仍出现。
- [ ] 若 `install` 跳过平台检查、只在启用时才发现：包会先落盘再失败，留下
  不可用状态；安装必须在写入前固定 `market_invalid`。
- [ ] 若控制台目录过滤平台或安装跳过平台：网页与 CLI 语义分叉，用户会以为
  “能看到就能装”；目录展示与安装拒绝必须在同一目录上同时成立。
- [ ] 若在没有 `--cli-path` 时仍做 OS/二进制检查：安装会因部署机路径不同而
  失败，而该信息本应留给网关启用时的解析；安装成功不代表本机可运行。
- [ ] 若为检查 `requires.binaries[].version` 执行 `<binary> --version`：验包/
  安装就变成代码执行面，冒名二进制可执行任意命令；版本必须保持 advisory。
- [ ] 若网关启用时信任已安装文件里的 `requires.os` 或二进制版本而不做自己的
  命令解析/版本检查：实际执行能力与声明脱节；网关必须自己解析 `command` 并
  执行 `<command> --version`。
- [ ] 若现在新增依赖/工具兼容字段而不加验证器：用户会误以为平台已检查；
  兼容矩阵留到 P3，新增语义需新 ADR。

## 5 问威胁建模

1. 数据：已签名市场包、目录条目、`platform` 范围、CLI 的 `requires` 声明、
   安装后的 `<id>.json` 与网关的 `--cli-path`。
2. 调用方：浏览目录的用户、执行安装的运维/控制台、启用工具的网关。
3. 信任边界：平台范围是唯一强制的兼容判断；`requires` 是发布者声明，安装
   只在显式 `--cli-path` 下做存在性检查，网关只信任自己解析到的命令。
4. 恶意输入最坏结果：声明宽泛的 `requires` 让用户误以为兼容，或触发外部命令
   执行。控制为不执行版本探测、不新增未被验证的字段、安装前固定拒绝范围外。
5. 失败是否泄露信息：错误只给固定 `market_invalid`/`cli_unavailable` 与
   规则名，不回显包内容、命令输出或路径外数据。

## 契约（如涉及对外接口）

- `docs/contracts/market.md`：新增“兼容检查边界（ADR-0061）”小节与检查点表；
  平台范围、`--cli-path` 与 advisory 版本语义；schema 不新增字段。
- `docs/contracts/cli.md`：`market list|show|verify|install|import-bundle` 与
  声明式 CLI 工具加载的同一边界；修正网关“OS 匹配”的模糊表述。

## 证据

- `docs/evidence/SLICE-390-market-compat-boundary.txt`
- 锁定用例：`tests/test_market_compat_boundary.py`（8 个用例）
