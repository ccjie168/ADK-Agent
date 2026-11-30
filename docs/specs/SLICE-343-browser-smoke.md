# SLICE-343 浏览器端到端冒烟（ADR-0053）

状态: in_progress
风险级别: medium（新增测试依赖与 CI job；不涉鉴权、密钥、出网与租户隔离）
档位: full
依据: ADR-0053 已确认（2026-12-01）

## 意图

控制台的前端用例是源码检查，抓不到浏览器里的白屏、路由渲染失败与移动端溢出。
新增 Playwright Chromium 冒烟：CI 起 `adk-agent demo`，登录演示环境，跑五条主路径
（登录、总览、审批、场景、设置）与 390×844 手机宽度。只打回环演示环境，不出网。

## 完成判据

- [x] Playwright 配置指向回环演示环境的 8080 ->
  `test_playwright_config_points_at_the_demo`
- [x] CI 有 browser-smoke job：装 Chromium、起 demo、等 `/healthz`、跑测试、失败传 trace ->
  `test_ci_runs_browser_smoke_against_the_demo`
- [x] e2e 覆盖登录/总览/审批/场景/设置/手机宽度 ->
  `test_e2e_covers_the_main_paths`
- [x] 用 demo-token 登录演示环境 ->
  `test_e2e_logs_in_with_the_demo_token`
- [x] 开发依赖固定了 `@playwright/test` ->
  `test_playwright_dependency_is_declared`
- [x] 本地实跑五条路径通过（`npx playwright test`）
- [x] `--full` 门禁通过

## 反例

实现前没有 `web/e2e`、`playwright.config.ts`、CI job 与依赖；四条静态用例红。补上后
本地起演示环境实跑 Playwright，五条路径转绿。

## 契约（如涉及对外接口）

- 无产品接口变化；`web/package.json` 新增 devDependency `@playwright/test`，
  `package-lock.json` 锁定版本。
- CI 新增 job `browser-smoke`；不改变现有 gate 与 frontend-audit 的行为。

## 5 问威胁建模

1. **数据**：演示环境种子数据与假凭据；登录用公开的 `demo-token`。
2. **调用方**：GitHub Actions 的 `browser-smoke` job 与本地开发者。
3. **信任边界**：浏览器只访问回环 8080；不接真实 OIDC、不发外部请求。
4. **恶意输入最坏结果**：测试输入只来自仓库；页面选择器失败只会让 job 红，不影响产品。
5. **失败是否泄露信息**：失败只上传本地演示页面的 trace/screenshot artifact，不含真实
   凭据；`demo-token` 本就是演示环境的公开口令。

## 证据

- `docs/evidence/SLICE-343-browser-smoke.txt`
