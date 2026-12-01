# SLICE-352 运行时 Kill Switch（FR-013）

状态: in_progress
风险级别: medium（新增运营控制面；只影响控制台进程内的运行，不改变鉴权边界）
档位: full
依据: 产品与架构规格 FR-013；架构复查缺口 3

## 意图

运营需要在不重启服务的情况下紧急停用 agent 运行：新运行被拒绝，在途运行被取消。
本切片在控制台进程内实现一个可停用/恢复的 `KillSwitch`，接入 `AgentRuntime`，
并暴露 `GET/POST /api/ops/killswitch`。状态只在本进程内；跨进程共享与 Console UI
按钮留到后续切片。

## 完成判据

- [x] 停用后新运行抛 `RunBlocked`，恢复后可继续 -> `test_kill_switch_blocks_new_runs`
- [x] 停用取消已登记的在途 asyncio 任务 -> `test_kill_switch_cancels_tracked_tasks`
- [x] 被停用拦下的运行写 `agent.run`/`denied`/`kill_switch` 审计 ->
  `test_runtime_audits_a_kill_switch_denial`
- [x] 在途运行被取消后写 `kill_switch` 审计 ->
  `test_runtime_cancels_and_audits_in_flight_runs`
- [x] trip 后立刻 reset，被取消任务仍写 `kill_switch` 审计 ->
  `test_runtime_audits_a_cancellation_after_an_immediate_reset`
- [x] `POST /api/ops/killswitch` 停用/恢复可幂等往返并写 `ops.kill_switch` 审计，
  `GET` 返回状态 -> `test_trip_and_reset_the_kill_switch`
- [x] 停用期间 `POST /api/chat` 返回 `503 kill_switch_active` ->
  `test_chat_is_refused_while_tripped`
- [x] 缺 `ops.read`/`ops.status` 返回 403 ->
  `test_kill_switch_requires_capabilities`；非法请求体 400 ->
  `test_trip_and_reset_the_kill_switch`
- [x] `--full` 门禁通过

## 反例

实现前没有 `runtime/kill_switch.py`，也没有 `/api/ops/killswitch` 路由：
`test_kill_switch.py` 因导入失败而红，控制台用例得到 404。先红后绿。

## 契约（如涉及对外接口）

- 新增 `docs/contracts/kill_switch.md`：两个端点、能力要求、运行影响、审计。
- 只改控制台；`serve-tasks`、MCP/A2A 与触发器不在本切片范围。

## 5 问威胁建模

1. **数据**：开关状态（布尔）、原因文本（≤200，仅内存与响应）、在途任务集合。
2. **调用方**：控制台运营；`GET` 需 `ops.read`，`POST` 需 `ops.status`（当前仅
   `admin` 拥有）。
3. **信任边界**：开关只影响本进程；非法租户无作用。停用不改变工具/审批/模型治理。
4. **恶意输入最坏结果**：非法体 400；未授权 403；把系统停用只是拒绝运行，不会扩大
   权限，也不会删除数据或审计。
5. **失败是否泄露信息**：错误码固定；原因文本不回显到审计；被拒运行只给
   `kill_switch_active`。

## 证据

- `docs/evidence/SLICE-352-kill-switch.txt`
