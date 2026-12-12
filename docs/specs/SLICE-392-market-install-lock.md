# SLICE-392 市场安装文件锁与多写者提示（ADR-0062 v1）

状态: in_progress
风险级别: high（并发写入、安装状态与失败方向；安全面按本地写信任模型评估）
档位: full
依据: ADR-0062（2026-12-13 用户确认，本切片标记 Accepted）；PROGRESS P2 第 1 条

## 意图

给 `<target-dir>` 上的市场安装加一把**跨进程排他文件锁**，把
“读状态 → 降级/存在性检查 → 写资产 → 写状态”包进同一个临界区，修复同机
并发安装的丢更新与检查/写入之间的 TOCTOU；同时用 `state.meta.json` 做
**只记录不阻断**的多写者提示。v1 不实现 Postgres/Redis 共享后端，只保留内部
状态端口的最小接缝（文件后端即现有 `_read_state`/`_write_state` 加锁）。

明确语义：

- 锁文件固定为 `<target-dir>/.market/install.lock`，只用标准库：
  POSIX `fcntl.flock(LOCK_EX | LOCK_NB)`，Windows `msvcrt.locking(LK_NBLCK, 1)`。
- 默认获取超时 30 秒，常量写入契约，**不新增 CLI flag**。
- 拿不到锁时 fail closed：超时返回 `market_lock_timeout`，平台/文件系统不支持
  或锁文件无法创建返回 `market_lock_unavailable`，两者都在资产与状态写入之前
  失败，不留下任何安装内容。
- 同一进程内再加一个按目标目录键控的线程锁，避免控制台事件循环的并发请求在
  advisory lock 语义不一致时交错；等待放在 worker 线程，不阻塞事件循环。
- CLI `market install`、`market import-bundle`（逐包）与控制台
  `POST /api/market/install` 都经过 `install_market_package`，因此共用同一把锁。
- `import-bundle` 仍逐包、非原子，但输出成功/失败汇总（JSON 与人读），失败项
  可重试。
- `state.meta.json` 记录 writer 与状态摘要；检测到不同 host 写者或摘要不一致时
  只写日志 `market.state_multi_writer` / `market.state_meta_mismatch`，不改变
  安装结果，也不作为安全边界。
- Postgres/Redis 状态后端本切片**不实现**，契约里明确为 deferred。

单写者约束（写进契约）：禁止多副本共享可写 `<target-dir>`；文件锁只保证同一
目标目录同一时刻一个写者完成 read-modify-write，不解决共享网络文件系统语义；
控制台安装只应在一个管理副本或发布流水线执行，网关只读挂载安装目录。

## 完成判据（可执行）

- [ ] 两个并发安装写同一目标目录时串行化、状态不丢；强制交错用例
  -> `tests/test_market_install_lock.py::test_concurrent_installs_serialize_without_lost_update`
- [ ] 持锁时安装超时返回 `market_lock_timeout`，且不写资产与状态
  -> `tests/test_market_install_lock.py::test_lock_timeout_fails_closed_without_writes`
- [ ] 平台/文件系统不支持 advisory lock 时返回 `market_lock_unavailable`，不写资产与状态
  -> `tests/test_market_install_lock.py::test_unsupported_lock_backend_fails_closed`
- [ ] POSIX 上另一个进程持锁时，跨进程安装按同一边界超时失败（Windows 跳过）
  -> `tests/test_market_install_lock.py::test_posix_lock_timeout_across_processes`
- [ ] POSIX 上多个并发 CLI 安装不同包到同一目录后，`installed.json` 不丢条目
  （Windows 跳过）
  -> `tests/test_market_install_lock.py::test_posix_concurrent_cli_installs_keep_every_entry`
- [ ] 安装成功后写 `.market/state.meta.json`，字段为
  `{schema_version, writer:{host,pid,tool}, written_at, state_digest}`，且摘要与
  `installed.json` 内容一致
  -> `tests/test_market_install_lock.py::test_state_meta_records_the_writer`
- [ ] 已有 meta 的 `writer.host` 与当前主机不同时只记录
  `market.state_multi_writer` 日志，安装仍成功
  -> `tests/test_market_install_lock.py::test_state_meta_multi_writer_only_logs`
- [ ] 已有 meta 的 `state_digest` 与实际状态不一致时只记录
  `market.state_meta_mismatch` 日志，安装仍成功
  -> `tests/test_market_install_lock.py::test_state_meta_digest_mismatch_only_logs`
- [ ] `import-bundle` 中途失败时继续处理其余包，输出成功/失败汇总（JSON 与人读）
  且退出 1
  -> `tests/test_market_install_lock.py::test_import_bundle_summary_reports_partial_failure`
- [ ] 控制台把 `market_lock_timeout` 映射为 409、`market_lock_unavailable`
  映射为 503
  -> `tests/test_market_install_lock.py::test_console_market_lock_timeout_maps_to_409`
  -> `tests/test_market_install_lock.py::test_console_market_lock_unavailable_maps_to_503`
- [ ] `docs/contracts/market.md`、`cli.md`、`console.md` 新增锁、超时、错误码、
  单写者约束、meta 提示与 bundle 汇总字段；Postgres/Redis 状态后端记为 deferred。
- [ ] ADR-0062 状态改为 Accepted，并记录 2026-12-13 确认与产品补充。
- [ ] `docs/PROGRESS.md` P2 第 1 条记录 SLICE-392 已交付、未合并并引用证据。
- [ ] `python scripts/check.py --fast` 与 `--full` 全绿。

## 反例（必须在实现前跑红）

- [ ] 无锁时两个协程在 `_install_connector` 的 await 处交错，都基于旧状态写回：
  后写者覆盖先写者 -> 期望两个 id 都在 `installed.json` ->
  `test_concurrent_installs_serialize_without_lost_update`
- [ ] 另一个进程（或线程）已持锁时仍继续安装：会写入半安装或覆盖状态 ->
  期望 `market_lock_timeout` 且目标目录没有资产、没有状态 ->
  `test_lock_timeout_fails_closed_without_writes`
- [ ] 锁后端抛出不支持错误时“拿不到锁就无锁继续”：共享/网络目录上锁失效却静默
  安装 -> 期望 `market_lock_unavailable` 且无写入 ->
  `test_unsupported_lock_backend_fails_closed`
- [ ] 导入 bundle 在第一个失败处直接退出：已经成功的包没有汇总，运维无法判断
  哪些可重试 -> 期望后续包继续安装并输出 succeeded/failed 汇总 -> 
  `test_import_bundle_summary_reports_partial_failure`
- [ ] 锁错误码未映射控制台状态码：409/503 退化成 400，客户端无法区分“稍后重试”
  与“平台不支持” -> 期望 409/503 ->
  `test_console_market_lock_timeout_maps_to_409` /
  `test_console_market_lock_unavailable_maps_to_503`
- [ ] meta 里 host 或摘要不一致时拒绝安装：把运维告警变成阻断，且本地写信任允许
  运维手工修复状态 -> 期望只记日志、安装成功 ->
  `test_state_meta_multi_writer_only_logs` /
  `test_state_meta_digest_mismatch_only_logs`

## 契约（如涉及对外接口）

- `docs/contracts/market.md`：新增“安装状态与并发（ADR-0062）”小节，写清锁文件、
  临界区、30 秒超时、新错误码与失败方向、单写者/多副本约束、
  `state.meta.json` 提示、bundle 非原子与汇总字段；Postgres/Redis 记为 deferred。
- `docs/contracts/cli.md`：`market install`/`import-bundle` 的
  `market_lock_timeout`/`market_lock_unavailable` 文本与退出码，bundle 汇总字段。
- `docs/contracts/console.md`：`POST /api/market/install` 的 409/503 映射与
  `market.state_multi_writer`/`market.state_meta_mismatch` 日志提示。
- 不新增 schema 字段、不新增依赖、不新增 flag。

## 5 问威胁建模

1. **数据**：`<target-dir>/<asset>` 资产、`.market/installed.json` 状态、
   `.market/install.lock` 锁文件、`.market/state.meta.json` 写者提示。
2. **调用方**：本机运维的 CLI 安装/离线包导入、单一管理副本上的控制台安装；
   网关只读加载已安装资产，不参与写。
3. **信任边界**：锁是**本机 advisory lock**，只防并发写者的意外交错，不防恶意
   本地写者；能写目标目录的主体仍可忽略锁或篡改状态（ADR-0061 本地写信任）。
   锁不跨网络文件系统提供保证，v1 禁止共享可写目标目录。
4. **恶意/异常输入最坏结果**：并发安装导致丢状态或被绕过降级保护；锁不可用时
   无锁继续导致状态被覆盖；meta 被伪造触发误导性告警。控制为：临界区覆盖
   read-check-write；超时/不支持一律 fail closed 且不写；meta 只记日志、不阻断、
   不当作一致性证明。
5. **失败是否泄露信息**：锁错误只返回固定错误码与目标目录提示，不回显包内容、
   信任键或状态文件全文；meta 日志只含 host/pid/tool 与摘要，不含资产内容。

## 证据

- `docs/evidence/SLICE-392-market-install-lock.txt`
- 用例：`tests/test_market_install_lock.py`
