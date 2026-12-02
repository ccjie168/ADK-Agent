# 任务 API 契约

供渠道适配器、Teams 与第三方调用方使用的异步任务接口。任务是「一次 agent 运行」的
持久记录：提交后立即返回任务 id，执行在服务进程内异步完成，状态与结果可轮询。

状态: Proposed（实现随 SLICE-350 落地；契约先于实现编写）

## 传输与鉴权

- 仅 HTTP，JSON 请求/响应；服务默认只绑回环，生产由 OIDC 保护。
- 鉴权沿用平台既有方式：`Authorization: Bearer <token>`（共享 token 或 OIDC JWT）。
- 租户来自已认证 principal；调用方只能读写自己租户的任务。跨租户访问返回
  `404 task_not_found`，不泄露任务是否存在。
- `GET /healthz` 与 `GET /metrics` 按既有服务约定开放/受保护。

## 状态机

    CREATED -> RUNNING -> COMPLETED
                       \-> FAILED_FINAL
    CREATED/RUNNING -> CANCELLED

- `CREATED`：已受理，尚未开始执行。
- `RUNNING`：执行中。
- `COMPLETED`：执行成功；`result` 有值。
- `FAILED_FINAL`：执行失败且不重试；`error_code` 是固定原因码。
- `CANCELLED`：调用方取消或服务关闭时取消；终态。

终态不可再取消（`409 task_terminal`）。

## POST /v1/tasks

请求体：

| 字段 | 必需 | 说明 |
| --- | --- | --- |
| `agent` | 是 | 已加载 agent 的名称 |
| `input` | 是 | 用户输入，1..8000 字符 |
| `idempotency_key` | 否 | 1..128 字符；同一租户内相同 key 返回既有任务 |
| `channel` | 否 | 渠道标记，默认 `api`，1..32 字符 |
| `deadline` | 否 | 带时区的 ISO 时间；过期后不再开始执行 |
| `validation` | 否 | 结果校验策略，见下；缺省不校验 |

`validation` 对象（字段均可选、`extra` 拒绝）：

| 字段 | 说明 |
| --- | --- |
| `require_citations` | 为真时结果必须至少有一条引用 |
| `min_citations` | 0..50；结果引用数量下限，隐含需要引用 |
| `max_chars` | 1..100000；结果文本长度上限 |

校验在任务转 `COMPLETED` 之前执行；给出 `validation` 即启用校验（空对象 `{}` 也会
拒绝空结果），省略或 `null` 表示不校验。不通过时任务转 `FAILED_FINAL`，
`error_code=validation_failed`，`result` 保持为空，并写 `task.failed` 审计；已取消或
已终态的任务不会被校验失败覆盖。策略随任务记录持久化；同一幂等键但策略不同返回
`409 idempotency_conflict`。

响应 `202`：

```json
{
  "task_id": "…",
  "status": "CREATED",
  "created_at": "2026-12-01T10:00:00Z"
}
```

- 相同租户、相同 `idempotency_key`、相同请求体（含 `deadline`）：返回 `200` 与既有
  任务；请求体不同：`409 idempotency_conflict`。
- 未知 agent：`400 unknown_agent`。输入非法：`400 invalid_request`。

## GET /v1/tasks/{task_id}

响应 `200`：

```json
{
  "task_id": "…",
  "tenant": "local",
  "agent": "support_triage",
  "channel": "api",
  "status": "COMPLETED",
  "created_at": "…",
  "updated_at": "…",
  "started_at": "…",
  "finished_at": "…",
  "result": {"text": "…", "citations": []},
  "error_code": null
}
```

- 任务不存在或属于其它租户：`404 task_not_found`。
- `result` 只在 `COMPLETED` 时非空；`error_code` 只在 `FAILED_FINAL` 时非空。

## POST /v1/tasks/{task_id}/cancel

响应 `200` 返回更新后的任务。`CREATED` 立即转 `CANCELLED`；`RUNNING` 请求取消，
执行器在下一个检查点停止并转 `CANCELLED`。终态返回 `409 task_terminal`。

## POST /v1/tasks/{task_id}/feedback

请求体：

| 字段 | 必需 | 说明 |
| --- | --- | --- |
| `score` | 是 | JSON 整数 1..5；1 最差、5 最好。`true`、`"3"` 与 `3.0` 都被拒绝 |
| `comment` | 否 | 0..2000 字符，默认空串 |

- 反馈存储由 `serve-tasks --feedback-dir DIR` 提供；未配置时本端点与导出端点都返回
  404 `feedback_not_configured`。
- 任务不存在或属于其它租户：404 `task_not_found`（不泄露任务是否存在）。
- 任务不是 `COMPLETED`：409 `task_not_completed`。
- 成功 201 返回反馈记录；同一个任务可以提交多条反馈。
- 写一条 `feedback.recorded` 审计：`target` 是任务 id，`agent_ref` 是任务使用的版本，
  `principal` 是提交反馈的调用方；`args_hash` 是分数与评论一起派生的哈希，不记评论
  原文。

响应 `201`：

```json
{
  "feedback_id": "…",
  "task_id": "…",
  "agent": "support_triage",
  "channel": "api",
  "score": 5,
  "comment": "…",
  "created_at": "…"
}
```

## GET /v1/feedback?agent=<name>&limit=<n>

- 需要反馈存储；返回调用方租户内按 `created_at` 倒序（同刻按 `feedback_id` 倒序）的
  反馈数组。
- `agent` 可选，按 agent 名称过滤；缺省返回本租户全部。
- `limit` 1..1000，默认 100；非整数或越界返回 400 `invalid_request`。
- 只返回调用方租户的记录；跨租户不可见。
- 存储不可读返回 503 `feedback_store_unavailable`。
- 导出的记录可交给评测集/评测报告消费；自动写入评测套件不在本契约范围。

## 审计

- `task.created`、`task.completed`、`task.failed`、`task.cancelled` 四条审计，`target`
  是任务 id，`agent_ref` 是任务使用的版本。
- `feedback.recorded` 审计：`target` 是任务 id，`agent_ref` 是任务使用的版本，
  `principal` 是提交反馈的调用方；只记分数与评论一起派生的哈希，不记评论原文。
- agent 内部仍写既有的 `agent.run` 审计；工具调用与审批沿用工具网关。

## 错误码

| HTTP | `error` | 场景 |
| --- | --- | --- |
| 400 | `invalid_request` | 请求体字段缺失、类型不对、超长 |
| 400 | `unknown_agent` | agent 名称未加载 |
| 401 | `unauthorized` | 缺 token 或 token 非法 |
| 404 | `task_not_found` | 任务不存在或跨租户 |
| 404 | `feedback_not_configured` | 未配置 `--feedback-dir` |
| 409 | `idempotency_conflict` | 同 key 不同请求体 |
| 409 | `task_terminal` | 终态任务不可取消 |
| 409 | `task_not_completed` | 未完成任务的反馈 |
| 503 | `task_store_unavailable` | 任务存储不可读/不可写 |
| 503 | `feedback_store_unavailable` | 反馈存储不可读/不可写 |

任务记录内的 `error_code` 还可能是 `validation_failed`（结果校验不通过）、
`deadline_exceeded` 或 `execution_failed`。

## 守护用例

- `tests/test_task_store.py::test_file_task_store_round_trips_and_scopes_tenants`
- `tests/test_tasks_service.py::test_create_task_runs_to_completion`
- `tests/test_tasks_service.py::test_idempotency_key_returns_the_same_task`
- `tests/test_tasks_service.py::test_cancel_moves_a_running_task_to_cancelled`
- `tests/test_tasks_service.py::test_tenant_cannot_read_another_tenants_task`
- `tests/test_tasks_service.py::test_task_fails_when_validation_rejects_the_result`
- `tests/test_result_validation.py::test_result_validation_requires_citations`
- `tests/test_feedback_loop.py::test_feedback_requires_an_associated_task`
- `tests/test_feedback_loop.py::test_feedback_is_stored_and_listed_for_the_agent`
