# SLICE-328 导航业务/管理分区与只读 business 角色（ADR-0050 切片 3）

状态: in_progress
依据: ADR-0050 已确认（2026-11-29）；0050-1（SLICE-326）、0050-2（SLICE-327）已合并

## 意图

业务用户打开控制台只看得到自己要做的事：场景、对话、审批与记录；注册表、工具、连接器、
策略等管理入口收进「管理」区，并按能力隐藏。新增内置只读角色 `business`，让管理员
可以只授予这些业务入口，不再借用 `operator`。无权限的面板不再只写「无访问权限」，
而是告诉用户缺哪个能力、找谁申请。

## 契约（先改）

- `docs/contracts/console.md`：内置角色表新增 `business` 及其能力集；导航分「业务」与
  「管理」两区，业务区固定为场景/对话/审批/记录（总览等 ADR-0051 的业务视图），管理区
  按能力出现；权限提示统一为「无访问权限：需要 <能力> 能力，向管理员申请。」
- `docs/guides/scenarios.md`：补「业务用户看到什么」，列出业务区入口与 `business`
  角色的能力边界。

## 完成判据

- [x] `business` 角色恰好只有只读能力 `chat.run`、`runs.read`、`sessions.read`、
  `approvals.read`、`audit.read`，不含任何写/管理能力 -> `test_business_role_is_read_only`
- [x] 已有角色 store 的 console 启动会幂等补种 `business`，不改动已有角色 ->
  `test_business_role_is_seeded_additively`
- [x] 导航源码分成业务区与管理区，业务区条目的能力都在 `business` 能力集内 ->
  `test_nav_has_business_and_management_areas`
- [x] 侧栏每个分组的显示条件都能被组内某个入口满足，不出现空分组 ->
  `test_sidebar_groups_have_no_orphan_conditions`
- [x] 所有视图的无权限占位都带所需能力与申请指引 -> `test_views_explain_required_capability`
- [x] 重建后的 `web/dist` 含两区文案 -> `test_business_nav_dist_built`
- [x] `--full` 门禁通过

已获用户确认：`tests/test_core_roles.py:69` 的内置角色集合断言加入 `business`
（2026-11-29 会话确认）。

## 反例

实现前 `BUILTIN_ROLES` 只有 7 个角色，导航只有概览/运行/治理/开发/设置五组，视图占位
只有「无访问权限」；四个新用例失败。

## 5 问威胁建模

1. **数据**：角色定义只含能力名；视图只显示固定文案与能力名，不读取业务数据。
2. **调用方**：管理员通过角色/用户管理接口授予 `business`；业务用户只读。
3. **信任边界**：前端导航隐藏不是授权，服务端仍逐接口检查能力；本切片不放宽任何
   服务端检查，也不新增路由。
4. **恶意输入**：无新输入面；能力名来自固定常量，导航条目是静态清单。
5. **失败是否泄露信息**：权限提示只显示能力名，不显示服务端错误或存储内容。

## 范围外

- ADR-0051 的总览待办、我的任务、审批四行摘要与移动端底部导航。
- 新能力或新接口。

## 证据

- `docs/evidence/SLICE-328-business-nav.txt`
