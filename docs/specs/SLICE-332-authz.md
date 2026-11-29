# SLICE-332 鉴权矩阵与前端扫描（ADR-0052 切片 1）

状态: in_progress
依据: ADR-0052 已确认（2026-11-29）；ADR-0051 已全部交付

## 意图

在真实 HTTP 入口上补一层鉴权矩阵：匿名、低权限、跨租户、管理员四种主体对每个
`/api/*` 路由的期望结果写进用例，新增路由漏登记时用例失败。同时把 CodeQL 扩到
`javascript-typescript`，并在 CI 对前端依赖跑 `npm audit --audit-level=high`。

## 契约（先改）

- 无对外接口变化；这是测试与 CI 的补齐。
- CI 增加 `javascript-typescript` 的 CodeQL 分析与前端依赖审计；审计只拦
  high/critical。

## 完成判据

- [x] 每个 `/api/*` 路由都登记在矩阵规则里，未登记即失败 ->
  `test_every_api_route_is_classified`
- [x] 匿名请求对每个 `/api/*` 路由返回 401 ->
  `test_anonymous_is_rejected`
- [x] 基础角色读不到管理面板（角色、凭据、审计、连接器、注册表、工具） ->
  `test_low_privilege_cannot_read_admin_panels`
- [x] 非管理员带其他租户参数读注册表返回 403 `tenant_forbidden` ->
  `test_cross_tenant_reads_are_forbidden`
- [x] CodeQL 工作流分析 JS/TS 并覆盖 `web/` ->
  `test_codeql_scans_typescript`
- [x] CI 运行前端 `npm audit --audit-level=high` ->
  `test_ci_runs_npm_audit`
- [x] `--full` 门禁通过

## 反例

实现前没有鉴权矩阵用例，CodeQL 只分析 Python，CI 没有前端依赖审计；六个用例失败。

## 5 问威胁建模

1. **数据**：矩阵只发空请求，不读取业务数据；主体系用固定测试 token。
2. **调用方**：测试进程内的 TestClient，与真实 HTTP 同一路由与中间件。
3. **信任边界**：验证的是控制台 HTTP 入口的认证与能力检查，不改服务端逻辑。
4. **恶意输入**：无新输入面；路径参数用固定占位值。
5. **失败是否泄露信息**：断言状态码与固定错误码，不打印响应体中的业务数据。

## 范围外

- 0052-2 Agent 对抗性回归。
- 0052-3 平台扫描与依赖更新。
- 0052-4 被动 DAST baseline。

## 证据

- `docs/evidence/SLICE-332-authz.txt`
