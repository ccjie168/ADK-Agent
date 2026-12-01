# Kill Switch 契约（SLICE-352）

运营在紧急情况下停用控制台的 agent 运行：新的运行被拒绝，本进程内已知的在途运行被取消。
状态只在本进程内，控制台重启后恢复为运行态（跨进程停用需要共享存储，留到后续切片）。

## 鉴权

- 沿用控制台的 bearer/OIDC 中间件。
- `GET` 需要 `ops.read`；`POST` 需要 `ops.status`。缺少能力返回 `403 forbidden`。

## GET /api/ops/killswitch

响应 `200`：

```json
{"active": false, "reason": "", "in_flight": 0}
```

## POST /api/ops/killswitch

请求体：

```json
{"active": true, "reason": "drill"}
```

| 字段 | 必需 | 说明 |
| --- | --- | --- |
| `active` | 是 | 布尔；`true` 停用并取消在途运行，`false` 恢复 |
| `reason` | 否 | 字符串，最长 200 字符，仅进响应与当前进程状态，不写入审计正文 |

响应 `200`：

```json
{"active": true, "reason": "drill", "in_flight": 2, "cancelled": 2}
```

- `cancelled` 是本次停用取消的在途运行数；恢复时为 `0`。
- `in_flight` 是响应生成瞬间仍登记着的运行数：被取消的运行要等下一轮事件循环才从
  登记中移除，所以刚停用时可能仍大于 0，随后降为 0。
- 请求体不是对象、`active` 不是布尔、`reason` 超长或非字符串：`400 invalid_request`。
- 重复停用或重复恢复幂等，返回当前状态。

## 运行影响

- 停用后 `POST /api/chat` 返回 `503 kill_switch_active`；`POST /api/chat/stream`
  以 SSE `error` 事件返回 `kill_switch_active`。
- 停用会取消当前控制台进程内已知的在途运行；被取消的运行写 `agent.run`
  审计（`status=denied`，`error_code=kill_switch`）。
- 只覆盖控制台进程；Task API、MCP/A2A、触发器各自进程内不共享该开关。

## 审计

- `ops.kill_switch`：`target` 为 `tripped` 或 `reset`，`status=ok`；停用时
  `args_hash` 是 reason 的哈希，不写正文。

## 守护用例

- `tests/test_kill_switch.py::test_kill_switch_blocks_new_runs`
- `tests/test_kill_switch.py::test_kill_switch_cancels_tracked_tasks`
- `tests/test_console_kill_switch.py::test_trip_and_reset_the_kill_switch`
- `tests/test_console_kill_switch.py::test_chat_is_refused_while_tripped`
