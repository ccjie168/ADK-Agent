# SLICE-324 场景业务视图（ADR-0048 切片 2）

状态: active
依据: ADR-0048 已确认；0048-1（SLICE-323）已合并

## 意图

业务用户不读 agent、plan、连接器这些工程概念，而是看到一个场景在业务语言里的样子：
这个场景解决什么问题、谁会收到什么、哪些步骤需要谁审批、依赖哪些外部系统以及它们
是否已就绪。有权限的人可以一键实例化；没有权限的人看不到按钮、深链也被拒。「试运行」
跳到对话页并预填示例输入，「查看记录」跳到审计页并按模板过滤。

## 契约（先改）

- `docs/contracts/scenarios.md`：新增「控制台接口」一节：
  - `GET /api/scenarios?tenant=`（能力 `runs.read`）：模板 + 本租户实例化记录 +
    连接器就绪状态（`ready` 已启用、`pending` 占位未启用、`missing` 未登记）；
    未配置 404 `scenarios_not_configured`，跨租户 403 `tenant_forbidden`，
    记录不可读 503 `scenario_store_unavailable`，模板目录坏 400 `scenario_invalid`。
  - `POST /api/scenarios/{id}/instantiate`（能力 `registry.compose`）：调用 0048-1 的
    `instantiate`，用控制台的 compose 密钥；错误码 `scenario_not_found`(404)、
    `compose_not_configured`(404)、`scenario_invalid`(400)、`scenario_conflict`/
    `connector_conflict`/`registry_conflict`(409)、`scenario_store_unavailable`/
    `artifact_store_unavailable`/`scenario_instantiate_failed`(503)。
  - `console --scenarios-dir DIR [--scenarios-templates-dir DIR]`：开启两个接口；
    模板目录缺省 `templates/scenarios`。
- 前端路由与导航：`/scenarios`（`runs.read` 可见）；列表按钮 `registry.compose`；
  「试运行」跳 `/chat?agent=&text=`；「查看记录」跳 `/audit?template=`。

## 完成判据

- [ ] 列表返回模板、记录与连接器就绪状态 -> `test_console_lists_scenarios_with_readiness`
- [ ] 未配置返回 404 -> `test_console_scenarios_not_configured`
- [ ] 非 compose 角色实例化被拒 -> `test_console_instantiate_requires_compose`
- [ ] 管理员一键实例化并落审计 -> `test_console_instantiate_publishes`
- [ ] 连接器冲突映射 409 -> `test_console_instantiate_conflict`
- [ ] 未知模板 404 -> `test_console_instantiate_unknown_scenario`
- [ ] 跨租户实例化需管理员 -> `test_console_instantiate_tenant_check`
- [ ] 已启用连接器显示 `ready` -> `test_console_lists_ready_connectors`
- [ ] 非法租户 400 而不是 500 -> `test_console_scenarios_reject_unsafe_tenant`
- [ ] 管理员可按租户查看 -> `test_console_scenarios_admin_tenant_scope`
- [ ] 超长不安全租户 400 -> `test_console_scenarios_reject_long_tenant`
- [ ] 实例化请求体里的非法租户 400 -> `test_console_instantiate_rejects_unsafe_tenant`
- [ ] 非法 JSON 请求体 400 -> `test_console_instantiate_rejects_invalid_json`
- [ ] Vue 视图拉取 `/api/scenarios` 并按能力显示按钮 -> `test_scenarios_view_fetches_and_gates`
- [ ] 路由与导航包含 `/scenarios` -> `test_scenarios_route_and_nav`
- [ ] 试运行跳转带 agent 与示例输入 -> `test_scenarios_view_run_links_to_chat`
- [ ] 查看记录按模板过滤审计 -> `test_scenarios_view_records_link_and_audit_filter`
- [ ] 对话页读取 query 预填 -> `test_chat_view_reads_query_prefill`
- [ ] `web/dist` 重新构建且包含场景视图 -> `test_scenarios_dist_built`
- [ ] `--full` 门禁通过

## 反例

实现前控制台没有两个接口、Vue 没有 `/scenarios` 路由，用例 404/断言失败；`web/dist`
里没有 `ScenariosView` 的构建产物。

## 5 问威胁建模

1. **数据**：视图展示的是模板文案与就绪状态，不含密钥；记录只有模板 id/版本与时间。
2. **调用方**：控制台登录用户；实例化按钮只对有 `registry.compose` 的角色显示，服务端
   同样检查。
3. **信任边界**：模板目录由运维配置；控制台用自己的 compose 密钥签名，浏览器不接触私钥。
4. **恶意输入**：`scenario_id` 经过 `load_template` 的白名单匹配；`tenant` 走管理员
   判定与存储层的 `safe_join`；请求体非法 400。
5. **失败是否泄露信息**：错误只返回固定错误码；模板解析细节进日志不进响应。

## 范围外

- 可视化编排画布（ADR 已否决）。
- 0048-3 手册与合同审阅模板的 OpenAPI 接入。

## 证据

- `docs/evidence/SLICE-324-scenarios-view.txt`
