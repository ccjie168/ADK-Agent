# SLICE-330 审批人话卡片与拒绝原因（ADR-0051 切片 2）

状态: in_progress
依据: ADR-0051 已确认（2026-11-29）；0051-1（SLICE-329）已合并

## 意图

审批默认展示四行业务信息：谁发起、要做什么、为什么需要审批、批准后会发生什么。
同意与拒绝在首屏；拒绝必须填一句原因，前端与服务端都拦。原始参数、run id 与 trace id
收进「技术信息」折叠区。审批判据与既有能力检查不变。

## 契约（先改）

- `docs/contracts/console.md`：`POST /api/approvals/{request_id}` 在 `approved=false`
  且 `reason` 为空（或仅空白）时返回 400 `reason_required`，请求保持待决；前端审批
  卡片默认显示四行摘要，技术字段折叠，拒绝原因必填。

## 完成判据

- [x] 审批卡片显示「谁发起 / 要做什么 / 为什么需要审批 / 批准后会发生什么」四行 ->
  `test_approvals_view_has_four_line_summary`
- [x] 拒绝时原因为空或仅空白在前端拦截，不发送请求 ->
  `test_approvals_view_requires_deny_reason`
- [x] 服务端对无原因的拒绝返回 400 `reason_required`，审批仍待决 ->
  `test_deny_without_reason_is_rejected`
- [x] run id、trace id 与原始参数在「技术信息」折叠区 ->
  `test_approvals_details_fold_technical_info`
- [x] 重建后的 `web/dist` 含四行摘要与拒绝原因文案 -> `test_approvals_cards_dist_built`
- [x] `--full` 门禁通过

## 反例

实现前审批是表格、拒绝无原因也能提交、技术字段平铺；五个用例失败。

## 5 问威胁建模

1. **数据**：审批主体、步骤、输入、理由与请求/追踪 id；不读取密钥。
2. **调用方**：有 `approvals.read` 的业务用户；决定需要 `approvals.decide`。
3. **信任边界**：浏览器到控制台；服务端继续先能力、后租户与策略检查。
4. **恶意输入**：原因长度沿用现有字段上限；空原因拒绝由服务端兜底。前端不做 HTML
   插值，不使用 `v-html`。
5. **失败是否泄露信息**：原因校验只回固定错误码与文案，不回显请求内容。

## 范围外

- 审批的批量决定、历史归档改动。
- 0051-3 移动端底部导航与截图。
- 新的审批存储或通知通道。

## 证据

- `docs/evidence/SLICE-330-approvals.txt`
