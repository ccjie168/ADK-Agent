# SLICE-404 CodeQL 日志注入收口（4 条开放中危）

状态: in_progress
风险级别: low（仅日志落点清洗；不改变认证、授权、存储或错误码）
档位: full
依据: 2026-12-14 用户同意；CodeQL 开放告警 83/84/85/93
（`py/log-injection`，`src/adk_agent/console.py` 3468/3518/3559/7092）

## 意图

在 4 个日志落点显式清洗 CR/LF，并用带理由的内联抑制关闭 CodeQL 告警，而不是
在 GitHub 上批量 dismiss。

背景：SLICE-120 已在日志记录工厂层集中转义 CR/LF，运行时行为是安全的；但
CodeQL 看不到工厂层屏障，仍把这 4 处标为开放中危。实测 CodeQL 也不把
`log_safe()` 这类辅助函数识别为屏障（PR 上结果仍为 4 条），因此在保留落点清洗
的同时，在 4 个 `logger.exception` 调用加
`# lgtm[py/log-injection] - log_safe escapes CR/LF` 内联抑制，理由随代码评审。
本次在 `logsafe` 暴露 `log_safe()`，并在 4 个调用点包住来自请求/运行上下文的
字符串参数：

1. `console.py` 审计发射失败：`action`、`target`；
2. 角色写入失败：`name`；
3. 角色删除失败：`name`；
4. 配额存储不可用：`agent` 名、`run_id`。

集中清洗器保留，不删除、不弱化。不新增依赖、不改对外契约、不改错误码。

## 完成判据（可执行）

- [ ] `log_safe()` 把 CR/LF 转义为字面 `\r`/`\n`
  -> `tests/test_log_sanitizer.py::test_log_safe_escapes_crlf`
- [ ] 绕过记录工厂直接观察 4 个落点的调用参数（角色删除失败路径），CRLF 已被
  落点清洗，日志参数不含原始换行
  -> `tests/test_log_sanitizer.py::test_role_delete_failure_logs_sanitized_name`
- [ ] 4 个 CodeQL 告警在分支上被内联抑制，PR 的 CodeQL 分析结果数为 0
  （`py/log-injection` 不再出现在这些行）。
- [ ] 全量门禁、prove 14/14 不变。
- [ ] `docs/evidence/SLICE-404-log-injection.txt` 记录红/绿、告警前后与门禁。
- [ ] `docs/PROGRESS.md` 追加记录并修正 SLICE-403 合并记录。
- [ ] `python scripts/check.py --fast` 与 `--full` 全绿。

## 反例（先红）

- 基线 4 个落点直接传原始字符串；集成用例 monkeypatch `console.logger.exception`
  记录调用参数（绕过记录工厂），对 `bad%0d%0aname` 删除角色时断言参数不含
  `\r`/`\n`，基线失败。
- 基线 CodeQL 有 4 条开放 `py/log-injection`（alert 83/84/85/93）；只加
  `log_safe()` 时 PR 的 CodeQL 分析仍报 4 条（验证过）。加内联抑制后分析结果数
  应为 0；若只加抑制不落点，本地用例仍红。

## 5 问威胁建模（10 分钟）

1. **数据**：角色名、agent 名、run_id、审计 target 等写入日志的字符串；不含
   密钥与包内容。
2. **调用方**：控制台 HTTP 路由与后台运行异常路径。
3. **信任边界**：日志消费方与终端；角色名与 agent 名已有格式校验，run_id 是
   uuid4，本切片是纵深防御，不替代输入校验。
4. **恶意/异常输入最坏结果**：带 CR/LF 的值伪造日志行；集中工厂已拦截，
   落点清洗再次拦截，两层都失败才可能注入。
5. **失败是否泄露信息**：`log_safe` 只把 CR/LF 替换为字面转义，不改变其他字符，
   不把异常值写进响应；错误码与状态码不变。

## 证据

`docs/evidence/SLICE-404-log-injection.txt`：红态用例输出、CodeQL 告警列表前后、
`--full` 数字与 prove 结果。
