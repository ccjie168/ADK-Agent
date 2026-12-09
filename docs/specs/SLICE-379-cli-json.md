# SLICE-379 平台 CLI `--json` 与退出码（ADR-0060 切片 1）

状态: in_progress
风险级别: low（只改 CLI 输出与错误封装；不新增执行面）
档位: standard
依据: ADR-0060（用户 2026-12-09 确认）

## 意图

把 `adk-agent` 自身变成可自动化调用的客户端：每个叶子命令接受 `--json`，
成功输出单个 JSON 文档，失败输出固定错误封装，退出码固定为 0/1/2。已有机器
输出的命令（market list/show、connectors、releases 等）保持字段不变；文本命令
在 `--json` 下切换为 JSON。

## 完成判据（可执行）

- [x] 递归枚举所有叶子子命令，每个都接受 `--json`；新增命令漏加时用例失败 ->
  `test_every_cli_leaf_accepts_json`
- [x] 用法错误（缺必填参数）在 `--json` 下输出
  `{"error":{"code":"cli_usage","detail":"..."}}` 并以 2 退出，不混入人读文本 ->
  `test_json_usage_error_is_an_envelope`
- [x] 业务失败在 `--json` 下输出错误封装并以 1 退出；能识别既有错误码
  （如 `market_invalid`）时用它，否则用 `cli_failed` ->
  `test_json_business_failure_uses_the_existing_code`
- [x] `--json` 下成功输出可解析的单个 JSON 文档，stderr 不出现人读进度 ->
  `test_json_success_outputs_one_document`
- [x] `market verify/install/bundle/import-bundle`、`verify-audit`、
  `approvals prune`、`compose`、`publish`、`lifecycle set`、
  `sessions enable-rls`、`validate`、`backup`、`restore`、`new` 在
  `--json` 下输出下表字段
- [x] 非 `--json` 路径输出与退出码不变（既有测试全绿）
- [x] `docs/contracts/cli.md` 增加「机器可读输出与退出码」一节，列出 envelope、
  退出码与各命令字段
- [x] `python scripts/check.py --full` 全绿

## 反例

- [x] 若只给少数命令加 `--json`：生态自动化仍需抓取人读文本；递归枚举用例
  强迫每个叶子命令声明该参数。
- [x] 若 `--json` 只改成功输出：脚本在失败时收到空 stdout 或人读 stderr；
  wrapper 把非零退出的 stderr 收束成错误封装。
- [x] 若错误封装混入成功 JSON：消费者无法判断成功与否；成功与失败分别只写
  stdout / 错误封装一条。
- [x] 若在 `--json` 下仍打印进度到 stderr：自动化日志混入非结构化文本；
  wrapper 在 JSON 模式捕获并只在失败时转成 `detail`。
- [x] 若未预料异常（如文件被占用）逃逸：消费者收到 traceback；wrapper 捕获并
  输出 `cli_failed` 封装，退出 1。
- [x] 若进程用 3 之类的内部退出码：违反 0/1/2 契约；wrapper 归一为 1。

## 契约（如涉及对外接口）

`docs/contracts/cli.md` 增加：

- 每个叶子命令接受 `--json`。
- 退出码 0 成功、1 业务失败、2 用法错误。
- 失败 JSON：`{"error": {"code": "...", "detail": "..."}}`，写 stderr。
- 已机器化命令保持原字段；本次新增 JSON 的命令字段表。

## 5 问威胁建模

1. 数据：命令结果、错误信息、路径与摘要。
2. 调用方：目录 CI、离线导入脚本与客户自动化。
3. 信任边界：命令参数来自调用方；输出可能被日志系统采集。
4. 恶意输入最坏结果：错误信息回显密钥或业务数据。沿用既有错误文本，不新增
   敏感字段；`--json` 不改变密钥来源。
5. 失败是否泄露信息：envelope 只含原有 stderr 文本；不回显未打印的数据。

## 证据

- `docs/evidence/SLICE-379-cli-json.txt`
