# SLICE-329 总览待办与我的任务（ADR-0051 切片 1）

状态: in_progress
依据: ADR-0051 已确认（2026-11-29）；ADR-0050 已全部交付

## 意图

业务用户打开 `/` 不再看到运维指标，而是一张「现在要做什么」的待办：待我审批、未就绪
场景、最近失败。新增「我的任务」页，把运行记录按业务语言展示为等待审批/进行中/
已完成/失败，技术细节折叠起来。两个页面都只读现有接口，不新增后端 API。

## 契约（先改）

- `docs/contracts/console.md`：`/` 对没有 `ops.read` 但有 `runs.read` 的主体改为业务
  待办（数据来自 `GET /api/approvals`、`GET /api/scenarios`、`GET /api/runs`，各自
  失败时显示固定提示，不阻断其他区块）；`/tasks` 用 `/api/runs` 与 `/api/approvals`，
  状态词固定为「等待审批 / 进行中 / 已完成 / 失败」，技术字段放在折叠区。无新接口、
  无新能力。

## 完成判据

- [x] 业务总览只调用现有三个接口，并把审批、未就绪场景、失败任务作为待办 ->
  `test_business_overview_builds_todo_from_existing_apis`
- [x] 单个接口失败时其余区块仍渲染，不把服务端错误串显示出来 ->
  `test_business_overview_survives_partial_failure`
- [x] `/api/runs` 的摘要带 `subject`，任务页只列当前主体的运行 ->
  `test_run_summary_includes_subject`、`test_tasks_view_maps_status_words`
- [x] 任务页把运行状态映射为四种业务词，未知状态归入「进行中」 ->
  `test_tasks_view_maps_status_words`
- [x] 任务页技术字段（run id / trace）在折叠区，默认不展开 ->
  `test_tasks_view_folds_technical_details`
- [x] 业务区导航含总览与我的任务，二者都只需 `runs.read` ->
  `test_business_area_has_overview_and_tasks`
- [x] 重建后的 `web/dist` 含「我的任务」「等待审批」 ->
  `test_tasks_dist_built`
- [x] `--full` 门禁通过

已获用户确认（2026-11-29）：`tests/test_console_vue_nav_capabilities.py` 中 `/` 的
侧栏门控期望从 `ops.read` 改为 `runs.read`（运维总览的 `/api/overview` 服务端仍要求
`ops.read`）。

## 反例

实现前 `/` 对业务角色只显示「无访问权限」，没有 `/tasks` 路由与状态词映射；
六个用例失败。

## 5 问威胁建模

1. **数据**：只读审批元数据、场景就绪状态与运行摘要；不读取密钥、指令或外部系统数据。
2. **调用方**：拥有 `runs.read`、`approvals.read` 的本租户业务用户。
3. **信任边界**：浏览器到控制台 HTTP；沿用既有接口与能力检查，不新增端点。
4. **恶意输入**：无新输入面；渲染字段用 Vue 文本插值，不使用 `v-html`。
5. **失败是否泄露信息**：各区块失败只显示固定文案，不回显服务端错误。

## 范围外

- 0051-2 审批四行摘要与拒绝原因必填。
- 0051-3 移动端底部导航与截图。
- 新的任务详情路由或后端聚合服务。

## 证据

- `docs/evidence/SLICE-329-tasks.txt`
