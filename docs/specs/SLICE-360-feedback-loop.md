# SLICE-360 反馈闭环（FR-015）

状态: in_progress
风险级别: medium（新增写入路径与用户文本持久化；租户隔离沿用任务 API）
档位: full
依据: 产品规格 FR-015「反馈与评估」；任务 API 已能定位一次完成的结果

## 意图

FR-015 要求反馈落库并进入评估闭环。任务 API 已提供可定位的一次运行结果，但没有反馈
入口。本切片给任务加反馈子资源：`POST /v1/tasks/{task_id}/feedback` 对已完成任务记录
1–5 分（1 最差、5 最好）与可选评论；`GET /v1/feedback?agent=...` 按租户与 agent 导出
反馈，供评测集与评测报告消费。没有关联任务、跨租户任务、未完成任务的反馈一律拒绝。

「闭环」的边界：反馈可按 agent 导出并关联到任务使用的 agent，评测负责人可据此构建
评测集；自动把反馈写进评测套件不在本切片。

## 完成判据

- [ ] 无关联任务或跨租户任务的反馈被拒（404 `task_not_found`） ->
  `test_feedback_requires_an_associated_task`
- [ ] 未完成任务（CREATED/RUNNING/FAILED/CANCELLED）的反馈被拒（409
  `task_not_completed`）-> `test_feedback_rejects_a_task_without_a_result`
- [ ] 已完成任务反馈落库，按 agent 导出，跨租户不可见 ->
  `test_feedback_is_stored_and_listed_for_the_agent`
- [ ] 分数 1–5、评论 ≤2000 的精确边界被接受，越界被拒 ->
  `test_feedback_validates_score_and_comment`
- [ ] 未配置反馈存储时返回 404 `feedback_not_configured` ->
  `test_feedback_requires_a_configured_store`
- [ ] 列表 `limit` 1..1000，越界 400 ->
  `test_feedback_list_limit_is_bounded`
- [ ] 写入审计 `feedback.recorded`，不记录评论文本 ->
  `test_feedback_audit_does_not_record_the_comment`
- [ ] 文件存储按租户隔离并按时间倒序导出 ->
  `test_file_feedback_store_round_trips_and_scopes_tenants`
- [ ] `serve-tasks --feedback-dir` 把存储接入任务服务 ->
  `test_serve_tasks_wires_the_feedback_store`
- [ ] `--full` 门禁通过

## 反例

实现前没有反馈模型、存储与端点：新用例文件在切片前基线 `1fa2dac` 上整体收集失败
（`ImportError: cannot import name 'FeedbackRecord'`），HTTP 请求返回 404。实现后
9 条用例全部转绿。契约 `docs/contracts/task_api.md` 先于实现更新。

## 契约（如涉及对外接口）

- `docs/contracts/task_api.md`：新增反馈子资源、按 agent 导出端点、字段、错误码与
  边界；`serve-tasks` 的 `--feedback-dir` 配置。

## 5 问威胁建模

1. **数据**：反馈分数与可选评论文本；评论可能含业务内容或个人信息。
2. **调用方**：已认证主体；只能对同租户的已完成任务反馈，只能读取同租户的导出。
3. **信任边界**：反馈存储按租户目录隔离；评论原样存储，不做内容审计，也不校验与
   任务结果一致。未配置存储时两个端点都返回 404，不启用功能。评测消费是后续人工/
   自动流程，不改变授权。
4. **恶意输入最坏结果**：评论含敏感信息会被同租户有权限者读到；评论上限 2000 字符，
   不写日志与审计，存储目录由部署方保护。跨租户写入与读取都不可达；分数越界在请求
   校验阶段拒绝。
5. **失败是否泄露信息**：不存在与跨租户统一 404 `task_not_found`；校验失败只返回
   `invalid_request`；审计只记任务 id、分数与评论一起派生的哈希与
   `feedback.recorded`，不记评论原文。

## 证据

- `docs/evidence/SLICE-360-feedback-loop.txt`
