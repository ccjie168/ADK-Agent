# SLICE-380 `kind: cli` 模型与市场静态认证（ADR-0060 切片 2）

状态: in_progress
风险级别: medium（新增市场资产类型与静态认证；不执行任何命令）
档位: standard
依据: ADR-0060（用户 2026-12-09 确认）

## 意图

市场新增声明式 CLI 工具包。包结构与 ADR-0059 相同，`kind: cli`，恰好一个
`cli.json` 资产。本切片只做模型、静态认证、schema 与契约；执行器在 381，
安装与目录 CI 在 382。

## 完成判据（可执行）

- [x] `MarketPackage`/`MarketIndexEntry` 接受 `kind: cli`，资产类型接受 `cli`；
  其他 kind 仍拒绝 ->
  `test_market_cli_package_round_trips`
- [x] 合法的 `cli.json` 通过 `market verify` 的一致性认证 ->
  `test_cli_conformance_accepts_a_read_only_command`
- [x] `command` 含 shell 元字符、`~`、非绝对路径或裸名以外的形式时拒绝 ->
  `test_cli_conformance_rejects_shell_metacharacters`
- [x] shell/解释器/安装器命令和 `.cmd`/`.bat`/`.ps1`/`.com` 后缀拒绝 ->
  `test_cli_conformance_rejects_shells_and_shims`
- [x] 子命令名称非法/重复、`read_only` 非 true、无子命令时拒绝 ->
  `test_cli_conformance_requires_read_only_subcommands`
- [x] 值规格三者全空、`enum` 与 `type` 不一致、`flag` 名称非法或重复时拒绝 ->
  `test_cli_conformance_rejects_loose_arguments`
- [x] `env` 非 `secret://` 或使用敏感名（`PATH`、`LD_*`、`PYTHON*`、
  `NODE_*`、`COMSPEC`、`SYSTEMROOT`、`TEMP`、`TMP` 等）时拒绝 ->
  `test_cli_conformance_rejects_unsafe_environment`
- [x] 风险等级 L1 的 cli 包拒绝；`cli` 包含其他资产或没有 cli 资产时拒绝 ->
  `test_cli_conformance_enforces_risk_and_asset_shape`
- [x] `docs/contracts/market.md` 增加 `kind: cli` 与 `cli.json` 规则；
  `docs/contracts/market.schema.json`/`market_index.schema.json` 的 kind 与资产
  类型枚举加入 `cli`，并通过契约同步测试 ->
  `test_contracts_in_sync`
- [x] `python scripts/check.py --full` 全绿

## 反例

- [x] 若 `command` 允许 `kubectl get; rm -rf /`：包可在无 shell 执行器之外被
  误用；模型拒绝 shell 元字符。
- [x] 若允许 `bash` 或 `python -c`：等于任意脚本包；命令白名单拒绝解释器。
- [x] 若允许 `.cmd`：Windows 会经系统 shell 解释 shim，`shell=False` 不能阻止
  参数被二次解析；静态拒绝该后缀。
- [x] 若 `env` 可覆盖 `PATH`/`LD_PRELOAD`：可劫持命令或注入代码；敏感名拒绝。
- [x] 若只看 `read_only: true` 字段而不限制子命令与参数：发布者可用自由字符串
  透传任意参数；值规格必须有 `type`/`enum`/`pattern` 之一。
- [x] 若 `cli` 包可附带其他资产：安装与审计的资产集合不可预测；只允许一个
  `cli` 资产。

## 契约（如涉及对外接口）

- `docs/contracts/market.md`：`kind: cli`、`cli.json` 字段与限制、一致性规则。
- `docs/contracts/market.schema.json`、`market_index.schema.json`：kind/asset
  type 枚举加入 `cli`。`cli.json` 的字段由 `market.md` 与模型定义，不额外导出
  独立 schema（其 `enum` 字段名会与契约导出测试的保留键冲突）。

## 5 问威胁建模

1. 数据：声明式命令、子命令、参数/flag 值规格、只读命令要求的二进制与 OS。
2. 调用方：发布者与目录 CI；本切片不执行命令。
3. 信任边界：包内容经签名，但仍按不可信输入做静态校验。
4. 恶意输入最坏结果：发布任意 shell/解释器命令、注入环境变量、在参数里夹带
   管道或重定向、用 L1 降低审阅。控制为静态白名单、值规格必填、敏感环境名
   拒绝、风险下限 L2。
5. 失败是否泄露信息：错误只给资产路径与字段位置，不回显命令输出（没有执行）。

## 证据

- `docs/evidence/SLICE-380-market-cli.txt`
