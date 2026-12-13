# SLICE-393 Windows Job 限制文档与 POSIX 终止修复（P2 生产硬化）

状态: in_progress
风险级别: medium（修正 POSIX 进程树终止；无鉴权、密钥、出网或租户隔离变化）
档位: micro
依据: ADR-0060 第 3 节执行模型与「残余风险」；PROGRESS P2 第 2 项
      「Windows Job 回退/限制文档」；PR #500 的 Linux CI 失败

## 意图

把 ADR-0060 已要求的 Windows Job Object 执行模型写成可执行的锁定与可引用的
运维约定，并修正 Linux CI 在 PR #500 上暴露的 POSIX 终止缺陷：

- `serve-tool-gateway` 在 Windows 上为每个 CLI 子进程创建 Job Object 并立即
  分配，用于超时/输出超限时终止整棵进程树。
- 若网关进程自身已在一个不允许 breakaway 的 Job 中（IDE 终端、CI runner 等
  进程清理 Job），`AssignProcessToJobObject` 会失败。此时网关终止已启动的
  子进程、等待其退出，并以 `cli_unavailable` 失败关闭（fail-closed）。
  这是预期的拒绝，不是崩溃，网关继续服务，只是该 CLI 工具不可用。
- 支持部署：作为 Windows 服务或独立进程运行，不放在会限制子进程的 IDE/CI
  Job 沙箱里。
- 诊断：错误码与文案固定；用 `IsProcessInJob` 自查网关是否在 Job 中。
- `taskkill /T` 不是 v1 回退路径：v1 宁可失败关闭也不静默降级进程树终止。
- **缺陷修复**：POSIX `_terminate` 旧实现用
  `getattr(signal, "killpg", None)`。CPython 的 `killpg` 在 `os` 上，`signal`
  没有该属性，查找恒为 `None`，于是 POSIX 终止是空操作：超时后子进程存活，
  runner 在 `except` 与 `finally` 里各等一次 5 秒才放弃，测试的解包也随之失败。
  修复为 `os.killpg(process.pid, signal.SIGKILL)`（Windows 分支不变）。

本切片不新增回退路径、不请求 breakaway；除上述 POSIX 终止修复外不改执行
语义。

## 完成判据（可执行）

- [ ] POSIX 分支调用 `os.killpg`，不再查找不存在的 `signal.killpg` ->
  `test_posix_terminate_uses_os_killpg`
- [ ] 30 秒命令在 `timeout=1` 下被真正杀死并回收：耗时明显低于 5 秒且捕获的
  子进程 `returncode` 已置，而不只是抛出 `cli_timeout` ->
  `test_timeout_kills_the_child_and_reaps_it`
- [ ] Windows Job 分配失败时，`_run` 先终止已启动的子进程并等待其退出，再把
  失败映射为 `cli_unavailable` 抛出；至少一次 termination、job 为 `None`、
  子进程已回收，不崩溃、不留孤儿 ->
  `test_job_assignment_failure_maps_to_cli_unavailable_and_cleans_child`
- [ ] `docs/contracts/cli.md` 的声明式 CLI 工具一节写明：Job Object 是 Windows
  执行与进程树终止的强制要求；分配失败终止子进程并 `cli_unavailable`；
  支持部署；`IsProcessInJob` 诊断；`taskkill /T` 不是 v1 回退；残余风险；
  POSIX 用 `os.killpg`。
- [ ] `docs/guides/operations.md` 新增「Windows Job Object 与 CLI 执行」小节：
  失败模式、支持部署、诊断命令、非回退路径与残余风险，并在故障模式表登记
  `cli_unavailable`。
- [ ] `docs/PROGRESS.md` P2 第 2 项把 SLICE-393 记为已交付、未合并并引用证据。
- [ ] `python scripts/check.py --fast` 与 `--full` 全绿。

红态说明：

- POSIX 终止缺陷是真实红态。修复前在本机运行
  `test_posix_terminate_uses_os_killpg` 得到 `assert [] == [(4321, 9)]`
  （`os.killpg` 从未被调用）；修复后通过。`test_timeout_kills_the_child_and_reaps_it`
  在 Windows 本地走 Windows 分支、不受该缺陷影响，但同样的用例在 Linux CI 上
  走 POSIX 分支，正是 PR #500 红态的根因。
- Windows Job 行为由 SLICE-381 已修复并交付，对应锁定用例在基线即为绿；按
  `docs/guides/slice-checklist.md` 在证据中记录，并用下方「反例」补充错误行为。

## 反例

- [ ] 若 POSIX 继续用 `getattr(signal, "killpg", None)`：查找恒为 `None`，
  终止变空操作，超时/输出超限后子进程存活，runner 白等两次 5 秒；锁定用例
  要求 `os.killpg` 被调用。
- [ ] 若把 Job 分配失败当成未捕获异常或 500：运维会把宿主的 Job 限制误判为
  平台崩溃；锁定用例要求固定 `cli_unavailable`，且异常在清理子进程后才抛出。
- [ ] 若分配失败时只抛错、不终止已启动的子进程：失败的调用会留下运行中的
  子进程与管道；锁定用例断言 termination 发生且子进程已回收。
- [ ] 若用 `taskkill /T` 作为回退：它按 PID 树竞态终止，PID 可被复用，无法
  覆盖 Job 语义，且会掩盖宿主的沙箱限制；文档必须写明 v1 不提供该回退。
- [ ] 若为绕过宿主 Job 而请求 `CREATE_BREAKAWAY_FROM_JOB` 或设置
  `JOB_OBJECT_LIMIT_BREAKAWAY_OK`：这会主动削弱 IDE/CI 宿主的进程清理边界；
  v1 不请求 breakaway，由部署方选择支持的环境。
- [ ] 若文档把“CLI 工具不可用”写成需要重试或切换 provider 的瞬时错误：这是
  环境不满足导致的稳定拒绝，重试无益；文档必须给出换成服务/独立进程的处置。

## 5 问威胁建模

1. 数据：CLI 子进程、其进程树、超时/输出上限终止动作；本切片不接触密钥或
   输出正文。
2. 调用方：部署与运维方（选择网关运行环境）、经工具网关授权的 agent。
3. 信任边界：网关在宿主 Windows Job 约束下执行；v1 不请求 breakaway，宿主
   策略优先于平台想要独立 Job 的意图。POSIX 终止依赖 `os.killpg` 与
   `start_new_session=True` 建立的新进程组。
4. 恶意输入最坏结果：若分配失败时继续运行子进程、或 POSIX 终止为空操作，会
   留下孤儿/失控进程树（资源耗尽、超时契约失效）；控制为失败关闭、先清理
   再报 `cli_unavailable`、POSIX 使用真实的 `os.killpg`、不提供 `taskkill /T`
   静默降级。
5. 失败是否泄露信息：错误只给固定码 `cli_unavailable` 与固定文案，不回显
   PID、句柄或宿主进程信息；诊断由运维用 `IsProcessInJob` 自查。

## 契约（如涉及对外接口）

- `docs/contracts/cli.md`：声明式 CLI 工具一节补充 Windows Job Object 强制
  要求、失败关闭语义、支持部署、诊断与非回退说明、残余风险；POSIX 终止写明
  `os.killpg`。
- `docs/guides/operations.md`：新增「Windows Job Object 与 CLI 执行」小节，
  并在故障模式表登记 `cli_unavailable` 的处置。
- `src/adk_agent/tools/cli_tools.py`：POSIX `_terminate` 改用
  `os.killpg(process.pid, signal.SIGKILL)`。

## 证据

- `docs/evidence/SLICE-393-windows-job-limit.txt`
- 锁定/回归用例：`tests/test_cli_job_limit.py`
  - `test_posix_terminate_uses_os_killpg`
  - `test_timeout_kills_the_child_and_reaps_it`
  - `test_job_assignment_failure_maps_to_cli_unavailable_and_cleans_child`
