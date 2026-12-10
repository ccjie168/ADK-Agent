# SLICE-381 工具网关 CLI 执行器（ADR-0060 切片 3）

状态: in_progress
风险级别: high（新增子进程执行面）
档位: standard
依据: ADR-0060（用户 2026-12-09 确认）

## 意图

`serve-tool-gateway` 按 `--cli-tools-dir` 加载已安装的 `kind: cli` 工具，只在
`--cli-enable ID` 列出的包上注册工具；每次调用用 argv 列表、无 shell、固定
环境、超时与输出上限执行声明的子命令，并把 `tool_kind`、退出码与截断标志写进
既有 `tool.call` 审计。

## 完成判据（可执行）

- [x] 只加载目录中存在且被 `--cli-enable` 列出的 `<id>.json`；未列出的包不注册，
  未知 enable id 启动退出 1 ->
  `test_cli_tools_load_only_enabled_packages`
- [x] 工具 id 为 `<id>.<subcommand>`，按 manifest 的 `read_only` 注册为只读；
  同 id 子命令重复启动退出 1 ->
  `test_cli_tools_register_one_tool_per_subcommand`
- [x] 裸命令只在 `--cli-path` 目录中解析；Windows 只接受 `.exe`；找不到或不可
  执行时启动退出 1 `cli_unavailable` ->
  `test_cli_tools_resolve_bare_names_from_cli_path`
- [x] 调用必须命中声明的子命令与参数；未知参数、缺少必填参数、值不符
  `enum`/`pattern`/`type` 时拒绝 `cli_not_allowed` ->
  `test_cli_invoke_enforces_the_argument_schema`
- [x] argv 不含 shell；参数里出现 NUL/换行或超长时拒绝 ->
  `test_cli_invoke_rejects_unsafe_argv`
- [x] 环境不继承父进程；只含基础变量与 `PATH=--cli-path` 与 manifest 的
  `secret://` 变量；密钥值不进 argv/审计 ->
  `test_cli_invoke_uses_a_fixed_environment`
- [x] 超时终止整棵进程树并返回 `cli_timeout`；输出超过上限返回
  `cli_output_limit` ->
  `test_cli_invoke_enforces_timeout_and_output_cap`
- [x] 退出码 0 成功；非 0 返回 `cli_failed` 并带退出码；`output: json` 解析失败
  返回 `cli_output_invalid` ->
  `test_cli_invoke_maps_exit_codes_and_json_output`
- [x] `tool.call` 审计增加 `tool_kind=cli`、`exit_code`、`truncated` 与原有耗时/
  输出哈希；不记录原始输出或密钥 ->
  `test_cli_invoke_audits_tool_kind_and_exit_code`
- [x] 启动时执行一次 `<command> --version`（5 秒、64 KiB），失败拒绝启用并审计
  `cli.version_check`；`--no-cli-version-check` 跳过 ->
  `test_cli_enable_runs_the_version_check`
- [x] `docs/contracts/cli.md` 增加两个参数与限制；`docs/contracts/audit_event
  .schema.json` 增加三个可选字段
- [x] `python scripts/check.py --full` 全绿

## 反例

- [x] 若用 `shell=True` 或把参数拼成一个字符串：参数可注入命令；执行器只用
  `create_subprocess_exec(*argv)`。
- [x] 若继承父进程环境：`LD_PRELOAD`/`PATH` 可劫持命令；环境从空白重建。
- [x] 若只杀直接子进程：孙进程会残留；POSIX 用 `killpg`，Windows 用 Job Object。
- [x] 若把 stdout 全读进内存再截断：输出炸弹可耗尽内存；边读边截断并终止。
- [x] 若把退出码或 stderr 原文写进审计：可能泄露数据；审计只记退出码与哈希。
- [x] 若未列出的 CLI 包也被注册：安装不等于启用；必须显式 `--cli-enable`。

## 契约（如涉及对外接口）

- `docs/contracts/cli.md`：`--cli-tools-dir`、`--cli-enable`、
  `--cli-path`、`--no-cli-version-check`；工具 id、执行与错误码。
- `docs/contracts/audit_event.schema.json`：`tool_kind`、`exit_code`、
  `truncated` 可选字段。

## 5 问威胁建模

1. 数据：已安装的 CLI 包、调用参数、`secret://` 环境变量、命令输出。
2. 调用方：经工具网关授权并过策略的 agent/服务。
3. 信任边界：CLI 包已签名但仍是发布者声明；部署方提供二进制与 `--cli-path`。
4. 恶意输入最坏结果：命令注入、PATH 劫持、进程残留、输出炸弹、密钥外泄。
   控制为 argv 无 shell、固定环境、Job Object/killpg、流式截断、密钥只进环境。
5. 失败是否泄露信息：错误只给固定码与退出码，不回显 stdout/stderr 或密钥。

## 证据

- `docs/evidence/SLICE-381-cli-executor.txt`
