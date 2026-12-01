# SLICE-350 异步任务 API（FR-002 地基）

状态: in_progress
风险级别: medium（新对外 HTTP 面；鉴权沿用既有中间件，单租户作用域）
档位: full
依据: 产品与架构规格 17.1 的 Agent API；架构复查缺口 1

## 意图

渠道适配器（Teams、第三方调用方）需要与渠道无关的异步任务接口。本切片落
`POST /v1/tasks`、`GET /v1/tasks/{id}`、`POST /v1/tasks/{id}/cancel`：提交后立即
返回任务 id，执行在服务进程内异步完成，状态与结果可轮询。契约先写
`docs/contracts/task_api.md`；v1 用文件任务存储与单个文件 agent，Postgres 后端与
`/v1/tasks` 的审批/反馈子资源留到后续切片。

## 完成判据

- [x] 文件任务存储按租户隔离、重启后可读、重复 id 拒绝 ->
  `test_file_task_store_round_trips_and_scopes_tenants`、
  `test_file_task_store_survives_a_restart`、`test_file_task_store_rejects_duplicate_ids`
- [x] 幂等键查找只在租户内命中 ->
  `test_file_task_store_finds_by_idempotency_key`
- [x] `POST /v1/tasks` 异步执行并以 `COMPLETED` 返回结果与引用 ->
  `test_create_task_runs_to_completion`
- [x] 同一幂等键同请求体返回既有任务，不同请求体 409 ->
  `test_idempotency_key_returns_the_same_task`
- [x] 幂等比较含 deadline，同一 key 不同 deadline 409 ->
  `test_idempotency_conflicts_on_a_different_deadline`
- [x] `serve-tasks --oidc-config` 接到 OIDC 提供方 ->
  `test_serve_tasks_exposes_oidc_config`
- [x] 取消运行中的任务转 `CANCELLED`，终态再取消 409 ->
  `test_cancel_moves_a_running_task_to_cancelled`
- [x] 跨租户读取返回 404 ->
  `test_tenant_cannot_read_another_tenants_task`
- [x] 缺 token 401、非法请求体 400、未知 agent 400、未知任务 404 ->
  `test_validation_and_auth_errors`
- [x] 过期 deadline 不执行，转 `FAILED_FINAL`/`deadline_exceeded` ->
  `test_expired_deadline_fails_without_running`
- [x] `--full` 门禁通过

## 反例

实现前没有 `core/tasks.py`、`registry/tasks.py`、`tasks_service.py` 与 `serve-tasks`；
初次 10 条用例全部因模块不存在而红，验证轮新增的 2 条在修复前也红（deadline 幂等返回
200、`--oidc-config` 未接线）。契约 `docs/contracts/task_api.md` 先于实现编写。

## 契约（如涉及对外接口）

- 新增 `docs/contracts/task_api.md`：状态机、三个端点、请求/响应字段、错误码、审计
  事件、租户规则。
- 新增 CLI `adk-agent serve-tasks --agent <file> --tasks-dir <dir>`，鉴权沿用
  `--auth-token-env`/`--allow-unauthenticated`/OIDC。

## 5 问威胁建模

1. **数据**：任务输入、结果文本与引用、principal（租户/主体/角色）。任务文件按租户
   落在 `<tasks-dir>/<tenant>/`，路径经 `safe_join`。
2. **调用方**：渠道适配器与第三方；HTTP bearer/OIDC 与既有服务一致。
3. **信任边界**：租户来自已认证 principal；读取与取消只对同租户可见，跨租户 404。
   后台执行走既有 `AgentRuntime`，工具与模型治理不变。
4. **恶意输入最坏结果**：超长/非法请求体 400；未知 agent 400；任务存储故障 503；
   取消终态 409；后台异常只把该任务置 `FAILED_FINAL`，不影响服务。
5. **失败是否泄露信息**：错误码固定；异常文本只进日志；跨租户不泄露任务存在性。

## 证据

- `docs/evidence/SLICE-350-task-api.txt`
