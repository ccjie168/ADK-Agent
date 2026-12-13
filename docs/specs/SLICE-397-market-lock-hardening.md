# SLICE-397 市场安装锁硬化（SLICE-392 验证发现的非阻断项）

状态: in_progress
风险级别: medium（并发锁获取语义与 fail-closed 错误映射；不动鉴权、密钥、出网、租户隔离）
档位: full
依据: SLICE-392 验证代理的非阻断发现（PR #499）；PROGRESS P2 第 1 条
（ADR-0062 Accepted，锁本体已由 SLICE-392 交付）

## 意图

在不改变 ADR-0062 语义、错误码与控制台 409/503 映射的前提下，收紧
`<target-dir>/.market/install.lock` 的获取实现，修掉 SLICE-392 验证时列出的
非阻断缺陷：

1. **单一截止时间**：进程内线程锁等待与 OS 锁等待共享同一个 30 秒单调预算，
   不是各 30 秒（现状最坏可接近 60 秒）。在 `_install_lock` 计算一次
   `deadline = time.monotonic() + timeout`，透传给 `_acquire_all` 与
   `_acquire_os_lock`；超时仍返回 `market_lock_timeout`。
2. **取消安全**：`asyncio` 协程在 `run_in_executor` 获取锁期间被取消时，worker
   线程还会继续跑。用 `asyncio.shield` + 补偿：取消路径等待 worker 结束，并把
   它已经拿到的线程锁与 OS 锁全部释放，不遗留锁；后续安装仍能成功。
3. **Windows 错误分类**：只在 `msvcrt.locking(LK_NBLCK)` 调用处把 `EACCES`
   （errno 13，实测跨进程争用）当成 busy 继续等待；`open`/`write` 的
   `EACCES`/`EPERM` 与 `EPERM`/`ENOLCK`/`ENOTSUP` 等权限/不支持错误一律映射
   `market_lock_unavailable`，不再退化成超时。POSIX 上 `flock` 的争用是
   `EAGAIN`/`EWOULDBLOCK`，`EACCES` 不再算 busy。为避免“写锁字节”与另一进程
   持有的强制字节锁冲突，改为**先取锁、再在持锁状态下补写字节**。
4. **文档纠错**：契约改掉“锁文件固定写一个字节”的说法——POSIX 锁文件是
   0 字节，Windows 才写 1 字节（`msvcrt.locking` 需要锁一个字节范围）。
5. **测试补齐**：共享截止时间、取消恢复、权限/不支持映射、锁文件字节行为。

不新增依赖、不新增 CLI flag、不新增 schema 字段、不改错误码集合、不改控制台
状态码映射。

## 完成判据（可执行）

- [ ] 线程锁等待与 OS 锁等待共享同一个预算：进程内等待消耗 0.8s 后，OS 等待
  只用剩余 0.2s 就超时，而不是再等一个完整 1.0s
  -> `tests/test_market_install_lock.py::test_process_and_os_lock_wait_share_one_deadline`
- [ ] 在获取锁的 worker 运行期间取消协程，已获取的线程锁与 OS 锁被释放，随后
  同一目标目录的安装成功
  -> `tests/test_market_install_lock.py::test_cancelled_acquisition_releases_locks_and_allows_reinstall`
- [ ] `EPERM`/`ENOLCK`/`ENOTSUP` 等权限或不支持错误映射
  `market_lock_unavailable` 且不写资产与状态
  -> `tests/test_market_install_lock.py::test_permission_and_unsupported_lock_errors_map_to_unavailable`
- [ ] busy 判定按平台区分：`EACCES` 只在 Windows 上算 busy；`EAGAIN` 在 POSIX
  上算 busy；`EPERM`/`ENOLCK`/`ENOTSUP` 永不算 busy
  -> `tests/test_market_install_lock.py::test_lock_error_classification_is_platform_specific`
- [ ] POSIX 上 `flock` 返回 `EACCES` 时映射 `market_lock_unavailable`，不退化成
  超时（Windows 跳过）
  -> `tests/test_market_install_lock.py::test_posix_flock_permission_error_maps_to_unavailable`
- [ ] 安装后的锁文件字节数符合平台：Windows 1 字节，POSIX 0 字节
  -> `tests/test_market_install_lock.py::test_lock_file_byte_matches_documented_platform_behavior`
- [ ] `docs/contracts/market.md` 修正锁文件字节与单一预算、取消补偿、错误分类；
  `docs/contracts/cli.md`、`docs/contracts/console.md` 同步“同一预算”和
  权限/不支持→`market_lock_unavailable` 的措辞。
- [ ] `docs/evidence/SLICE-397-market-lock-hardening.txt` 记录红/绿与门禁数字。
- [ ] `docs/PROGRESS.md` P2 第 1 条追加 SLICE-397 已交付、未合并并引用证据。
- [ ] `python scripts/check.py --fast` 与 `--full` 全绿。

## 反例（必须在实现前跑红）

- [ ] 进程锁等待 0.8s 后再等 OS 锁：现状会再开一个 1.0s 截止时间，总耗时
  ≈1.8s -> 期望总耗时不超过 1.3s（共享预算） ->
  `test_process_and_os_lock_wait_share_one_deadline`
- [ ] 协程在 `run_in_executor(process_lock.acquire)` 期间被取消：worker 线程仍会
  拿到锁，但基线不释放 -> 期望取消后锁未泄漏、后续安装成功 ->
  `test_cancelled_acquisition_releases_locks_and_allows_reinstall`
- [ ] 基线 helper 名为 `_lock_is_busy`，没有平台分类契约 -> 期望存在
  `_is_lock_busy_error` 且按平台返回 -> `test_lock_error_classification_is_platform_specific`
  （基线以 AttributeError 跑红）
- [ ] 基线把 POSIX `flock` 的 `EACCES` 当 busy，30 秒后报 `market_lock_timeout`
  -> 期望 `market_lock_unavailable` ->
  `test_posix_flock_permission_error_maps_to_unavailable`（POSIX 上跑红）

以下两条是**行为/文档守护用例**，基线即为绿，用于锁定已存在的行为，不作为红态：
- `test_permission_and_unsupported_lock_errors_map_to_unavailable`：基线已把
  `EPERM`/`ENOLCK`/`ENOTSUP` 归为 unavailable，本切片保证重构后不回归。
- `test_lock_file_byte_matches_documented_platform_behavior`：基线 Windows 已写
  1 字节、POSIX 已 0 字节；本切片只纠正契约措辞并固定该行为。

## 契约（如涉及对外接口）

- `docs/contracts/market.md`：锁文件字节（POSIX 0 / Windows 1）、单一 30 秒预算、
  取消补偿、按操作区分的 busy/unavailable 判定。
- `docs/contracts/cli.md`：`market install` 的超时文案改为“同一预算”。
- `docs/contracts/console.md`：权限/不支持一律 503 `market_lock_unavailable`，
  争用超时 409 `market_lock_timeout`（映射不变，只补分类说明）。
- 不新增依赖、不新增 flag、不新增错误码、不改 schema。

## 5 问威胁建模（10 分钟）

1. **数据**：`<target-dir>/.market/install.lock`、`installed.json`、
   `state.meta.json` 与资产文件。
2. **调用方**：本机运维 CLI 安装/离线包导入、单一管理副本上的控制台安装。
3. **信任边界**：仍是本机 advisory lock（ADR-0061 本地写信任），只防并发写者
   的意外交错，不防恶意本地写者，不跨网络文件系统提供保证。
4. **恶意/异常输入最坏结果**：取消导致锁泄漏 → 后续安装被永久阻塞；错误分类
   错误导致权限问题被当成忙等 → 30 秒后以误导性的超时失败；共享预算缺失导致
   最坏 60 秒。控制为：取消补偿释放、按操作分类、单 deadline。都不改变
   fail-closed 方向与“不写任何内容”。
5. **失败是否泄露信息**：错误只含固定码与锁路径/目标目录提示，不含包内容、
   信任键或状态全文。

## 证据

- `docs/evidence/SLICE-397-market-lock-hardening.txt`
- 用例：`tests/test_market_install_lock.py`（追加，保留 SLICE-392 原断言）
