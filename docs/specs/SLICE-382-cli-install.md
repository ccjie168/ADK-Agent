# SLICE-382 CLI 安装目标、目录 CI 与示例资产（ADR-0060 切片 4）

状态: in_progress
风险级别: medium（新增安装目标与加载路径校验；不执行命令）
档位: full
依据: ADR-0060（用户 2026-12-09 确认）

## 意图

收口 ADR-0060 的安装侧：`market install --target cli` 把已验证的 `kind: cli`
包写成工具网关可读的 `<DIR>/<id>.json`，默认不启用、不注册工具；可选的
`--cli-path` 只做 OS 与二进制存在性检查，不执行命令。目录 CI
`scripts/check_market.py` 覆盖 cli 包；市场源新增一个 L2 只读示例；工具网关
加载 `--cli-enable` 时校验 id 形态与解析后的文件仍在工具目录内。

## 完成判据（可执行）

- [x] `market install --target cli --target-dir DIR` 恰好写
  `<DIR>/<id>.json`，形状为
  `{"id","version","risk_level","data_classes","network_hosts","spec"}`，
  其中 `spec` 是包内 `cli.json`；写入 `.market/installed.json` 但不注册网关
  工具 ->
  `test_market_install_cli_writes_the_gateway_file`
- [x] 目标与包 kind 不匹配时双向拒绝：cli 包进非 cli 目标、非 cli 包进 cli
  目标都 `market_invalid` ->
  `test_market_install_cli_rejects_a_wrong_target`
- [x] cli 安装复用 force/降级/状态规则：高版本已装时默认拒绝降级，
  `--allow-downgrade` 放行；固定文件名已存在时仍需 `--force` ->
  `test_market_install_cli_honors_force_and_downgrade`
- [x] 给 `--cli-path` 时检查 `requires.os` 匹配宿主 OS、每个
  `requires.binaries` 在目录中可解析（Windows 只认 `.exe`，POSIX 要求可执行
  位），不执行命令；任一不符 `market_invalid` ->
  `test_market_install_cli_checks_os_and_binaries`
- [x] 同名文件存在但不是可执行文件（POSIX 缺执行位；Windows 文件名无
  `.exe`）时拒绝 ->
  `test_market_install_cli_rejects_a_non_executable_binary`
- [x] 不给 `--cli-path` 时整段 OS/二进制检查跳过，安装成功（残余风险写进
  契约） ->
  `test_market_install_cli_skips_the_binary_check_without_cli_path`
- [x] 安装对非一致 cli 包（如 `read_only` 非 true）拒绝 `market_invalid`，
  证明安装复用一致性认证 ->
  `test_market_install_cli_rejects_a_non_conforming_package`
- [x] `scripts/check_market.py` 验证包含 cli 包的目录并通过 ->
  `test_market_check_script_verifies_a_cli_package`
- [x] `scripts/check_market.py` 对非法 cli 资产（非只读子命令、shell 命令等）
  退出 1 并报 `market_invalid` ->
  `test_market_check_script_rejects_an_invalid_cli_package`
- [x] `market/sources` 新增一个 L2 只读 cli 示例，`build_market.py` 构建后
  索引与包都能验证；内置资产计数改为按源目录数动态计算 ->
  `test_builtin_market_sources_build_and_verify`、
  `test_builtin_market_sources_include_a_cli_package`
- [x] `load_cli_tools` 拒绝不安全 id：低于三段、含 `..`、路径分隔符、盘符、
  绝对路径或尾随换行时 `cli_unavailable`，错误文案指明 id 非法 ->
  `test_cli_tools_reject_unsafe_package_ids`
- [x] `<id>.json` 解析后必须仍在 `--cli-tools-dir` 内；符号链接指向目录外时
  拒绝 ->
  `test_cli_tools_reject_an_escaped_tool_file`
- [x] `docs/contracts/market.md` 的安装节记录 `--target cli`、
  `<DIR>/<id>.json` 形状与可选 `--cli-path`；`docs/contracts/cli.md` 记录
  目标、安装形状与 id/路径校验；ADR-0060 标记 Accepted 并注明 379–382 交付；
  `docs/PROGRESS.md` 更新 P0 条目
- [x] `python scripts/check.py --full` 全绿

## 反例

- [x] 若 cli 安装沿用 `<id>-<version>.json`：网关按 `<id>.json` 加载时找不到
  文件；安装必须写固定文件名。
- [x] 若安装直接把 `cli.json` 原样落盘：缺少 `risk_level`/`data_classes`/
  `network_hosts`，`InstalledCliTool` 解析失败；安装必须包装六个字段。
- [x] 若安装后自动启用或注册工具：`market install` 变成隐式开启代码执行面；
  本切片保持默认不启用，只写文件。
- [x] 若只在存在旧文件时做 force/降级判断：不同目标会绕过状态；cli 走同一套
  `install_market_package` 与 `.market/installed.json`。
- [x] 若 `--cli-path` 检查执行 `<command> --version`：安装变成代码执行；本
  切片只做存在性与 OS 检查，版本检查仍留给网关启用。
- [x] 若 `--cli-enable` 接受 `../` 或绝对路径：可读取工具目录外的
  `<id>.json` 并注册工具；加载前按 id 正则与解析路径双重拒绝。
- [x] 若 id 正则用 `$` 而不是 `fullmatch`：尾随换行可通过并进入工具 id；
  用 `fullmatch` 拒绝。
- [x] 若 `check_market` 只验证非 cli 包：非法 cli 资产会随目录发布；用例让
  目录 CI 覆盖 cli 一致性认证。
- [x] 若内置资产计数写死：新增示例后测试反而失败；改为按源目录数动态断言。

## 5 问威胁建模

1. 数据：已签名 cli 包、安装后的 `<id>.json`、`--cli-enable` 列出的 id、
   `--cli-path` 目录中的二进制名。
2. 调用方：运维/目录 CI 与部署方；本切片不执行任何命令。
3. 信任边界：包已签名但内容按不可信输入静态认证；`--cli-path` 与工具目录由
   部署方控制，但 id 与路径仍来自命令行。
4. 恶意输入最坏结果：路径穿越读取目录外文件并注册工具、把写操作或 shell
   命令包装成只读工具、安装后自动启用。控制为固定 `<id>.json`、id 形态与
   解析路径校验、复用一致性认证、默认不启用。
5. 失败是否泄露信息：错误只给固定码与规则名/字段名，不回显包内容、路径外
   文件内容或命令输出（没有执行）。

## 契约（如涉及对外接口）

- `docs/contracts/market.md`：安装目标、`<DIR>/<id>.json` 形状、可选
  `--cli-path` 语义与跳过条件。
- `docs/contracts/cli.md`：`market install --target cli`、`--cli-path`、
  工具网关加载的 id/路径校验。
- ADR-0060：状态 Accepted 与 379–382 交付记录。

## 证据

- `docs/evidence/SLICE-382-cli-install.txt`
