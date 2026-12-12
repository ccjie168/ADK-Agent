# SLICE-393 Windows Job 限制文档与锁定（P2 生产硬化）

状态: in_progress
风险级别: low（文档与锁定用例；不改 `src/`、不改变执行行为）
档位: micro
依据: ADR-0060 第 3 节执行模型与「残余风险」；PROGRESS P2 第 2 项
      「Windows Job 回退/限制文档」

## 意图

把 ADR-0060 已要求的 Windows Job Object 执行模型写成可执行的锁定与可引用的
运维约定，避免部署方把「CLI 工具不可用」误判为崩溃或配置错误：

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

本切片不新增回退路径、不请求 breakaway、不改 `src/`；只补契约、运维手册、
锁定用例与证据。

## 完成判据（可执行）

- [ ] Windows Job 分配失败时，`_run` 先终止已启动的子进程并等待其退出，再把
  失败映射为 `cli_unavailable` 抛出；不崩溃、不留孤儿进程 ->
  `test_job_assignment_failure_maps_to_cli_unavailable_and_cleans_child`
- [ ] `docs/contracts/cli.md` 的声明式 CLI 工具一节写明：Job Object 是 Windows
  执行与进程树终止的强制要求；分配失败终止子进程并 `cli_unavailable`；
  支持部署；`IsProcessInJob` 诊断；`taskkill /T` 不是 v1 回退；残余风险。
- [ ] `docs/guides/operations.md` 新增「Windows Job Object 与 CLI 执行」小节：
  失败模式、支持部署、诊断命令、非回退路径与残余风险，并在故障模式表登记
  `cli_unavailable`。
- [ ] `docs/PROGRESS.md` P2 第 2 项把 SLICE-393 记为已交付、未合并并引用证据。
- [ ] `python scripts/check.py --fast` 与 `--full` 全绿。

红态说明：本切片锁定的是 SLICE-381 已修复并交付的行为（Job 分配失败先清理
子进程再 `cli_unavailable`），新增用例在基线即为绿，无法先写红态。按
`docs/guides/slice-checklist.md` 的“写不出红态时在 spec 里说明”处理；下方
「反例」列出把该行为改坏会引入的错误，作为锁定用例的等价反例。

## 反例

- [ ] 若把 Job 分配失败当成未捕获异常或 500：运维会把宿主的 Job 限制误判为
  平台崩溃；锁定用例要求固定 `cli_unavailable`，且异常在清理子进程后才抛出。
- [ ] 若分配失败时只抛错、不终止已启动的子进程：失败的调用会留下运行中的
  子进程与管道；锁定用例断言 `_terminate` 在错误传播前被调用且子进程已退出。
- [ ] 若用 `taskkill /T` 作为回退：它按 PID 树竞态终止，PID 可被复用，无法
  覆盖 Job 语义，且会掩盖宿主的沙箱限制；文档必须写明 v1 不提供该回退。
- [ ] 若为绕过宿主 Job 而请求 `CREATE_BREAKAWAY_FROM_JOB` 或设置
  `JOB_OBJECT_LIMIT_BREAKAWAY_OK`：这会主动削弱 IDE/CI 宿主的进程清理边界；
  v1 不请求 breakaway，由部署方选择支持的环境。
- [ ] 若文档把“CLI 工具不可用”写成需要重试或切换 provider 的瞬时错误：这是
  环境不满足导致的稳定拒绝，重试无益；文档必须给出换成服务/独立进程的处置。

## 5 问威胁建模

1. 数据：CLI 子进程、其进程树、超时/输出上限终止动作；本切片只涉及运行时
   进程管理文档，不接触密钥或输出正文。
2. 调用方：部署与运维方（选择网关运行环境）、经工具网关授权的 agent。
3. 信任边界：网关在宿主 Windows Job 约束下执行；v1 不请求 breakaway，宿主
   策略优先于平台想要独立 Job 的意图。
4. 恶意输入最坏结果：若在分配失败时继续运行子进程或回退到不完整终止，可能
   留下孤儿或留下未受 Job 约束的进程树；控制为失败关闭、先清理再报
   `cli_unavailable`、不提供 `taskkill /T` 静默降级。
5. 失败是否泄露信息：错误只给固定码 `cli_unavailable` 与固定文案，不回显
   PID、句柄或宿主进程信息；诊断由运维用 `IsProcessInJob` 自查。

## 契约（如涉及对外接口）

- `docs/contracts/cli.md`：声明式 CLI 工具一节补充 Windows Job Object 强制
  要求、失败关闭语义、支持部署、诊断与非回退说明、残余风险。
- `docs/guides/operations.md`：新增「Windows Job Object 与 CLI 执行」小节，
  并在故障模式表登记 `cli_unavailable` 的处置。

## 证据

- `docs/evidence/SLICE-393-windows-job-limit.txt`
- 锁定用例：`tests/test_cli_job_limit.py::test_job_assignment_failure_maps_to_cli_unavailable_and_cleans_child`
