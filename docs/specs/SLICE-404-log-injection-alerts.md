# SLICE-404 CodeQL 日志注入收口（4 条开放中危）

状态: in_progress
风险级别: low（仅日志落点调整；不改变认证、授权、存储或错误码）
档位: full
依据: 2026-12-14 用户同意；CodeQL 开放告警 83/84/85/93
（`py/log-injection`，`src/adk_agent/console.py` 3468/3518/3559/7092）

## 意图

让 4 个 CodeQL 日志注入告警从查询结果中消失，而不是继续在 GitHub 上批量
dismiss。

背景：SLICE-120 已在日志记录工厂层集中转义 CR/LF，运行时行为是安全的；但
CodeQL 看不到工厂层屏障，仍把这 4 处标为开放中危。实测 CodeQL 也不把
`log_safe()` 这类辅助函数识别为屏障，GitHub Code Scanning 也不识别
`# lgtm[py/log-injection]` 内联抑制（两者在 PR 上仍报 4 条）。因此这 4 条
`logger.exception` 不再插值用户可控参数，只保留固定消息与异常栈，从数据流上
断开污点；集中记录工厂清洗器保留。涉及的 4 处：

1. `console.py` 审计发射失败：`action`、`target`；
2. 角色写入失败：`name`；
3. 角色删除失败：`name`；
4. 配额存储不可用：`agent` 名、`run_id`。

集中清洗器保留，不删除、不弱化。不新增依赖、不改对外契约、不改错误码。

## 完成判据（可执行）

- [ ] 绕过记录工厂直接观察落点的调用参数（角色删除失败路径），日志参数不含
  原始换行（这 4 条日志不再插值用户可控参数）
  -> `tests/test_log_sanitizer.py::test_role_delete_failure_logs_sanitized_name`
- [ ] 4 个 CodeQL 告警从 PR 的 CodeQL 分析结果中消失（结果数为 0，
  `py/log-injection` 不再指向这些行）。
- [ ] 全量门禁、prove 14/14 不变。
- [ ] `docs/evidence/SLICE-404-log-injection.txt` 记录红/绿、告警前后与门禁。
- [ ] `docs/PROGRESS.md` 追加记录并修正 SLICE-403 合并记录。
- [ ] `python scripts/check.py --fast` 与 `--full` 全绿。

## 反例（先红）

- 基线 4 个落点直接传原始字符串；集成用例 monkeypatch `console.logger.exception`
  记录调用参数（绕过记录工厂），对 `bad%0d%0aname` 删除角色时断言参数不含
  `\r`/`\n`，基线因参数是原始 `bad\r\nname` 而失败。
- 基线 CodeQL 有 4 条开放 `py/log-injection`（alert 83/84/85/93）；只加
  `log_safe()`（辅助函数）或 `# lgtm[...]` 内联抑制时，PR 的 CodeQL 分析仍报
  4 条（两次实测）。移除插值后分析结果数应为 0。

## 5 问威胁建模（10 分钟）

1. **数据**：角色名、agent 名、run_id、审计 target 等写入日志的字符串；不含
   密钥与包内容。
2. **调用方**：控制台 HTTP 路由与后台运行异常路径。
3. **信任边界**：日志消费方与终端；角色名与 agent 名已有格式校验，run_id 是
   uuid4，本切片是纵深防御，不替代输入校验。
4. **恶意/异常输入最坏结果**：带 CR/LF 的值伪造日志行；集中工厂已拦截，这 4
   条日志不再插值用户可控值，两层防线都在。
5. **失败是否泄露信息**：异常消息与状态码不变；日志只保留固定文案与异常栈，
   不把异常值写进响应。

## 证据

`docs/evidence/SLICE-404-log-injection.txt`：红态用例输出、CodeQL 告警列表前后、
`--full` 数字与 prove 结果。
