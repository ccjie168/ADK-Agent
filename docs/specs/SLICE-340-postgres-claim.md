# SLICE-340 Postgres 多副本审批恢复 claim

状态: in_progress
风险级别: medium（多副本恢复的单赢家语义；不涉鉴权、密钥、出网与租户隔离）
档位: full
依据: ADR-0049 记录的已知缺口：`ApprovalResumer` 只有文件锁 `claim_dir`，
      Postgres 多副本没有跨主机 claim

## 意图

延迟审批的恢复器在多个副本同时轮询时，必须只有一个副本把同一条决定交给 handler。
现在只有本机文件锁；换成 Postgres 审批库后，不同主机各持自己的文件锁，会双重恢复。
给 `PostgresApprovalInbox` 增加 `claim_resume(request_id)`：在
`adk_approval_resumes` 表里 `INSERT ... ON CONFLICT DO NOTHING`，返回是否抢到。
`ApprovalResumer` 在没有显式 `claim` 时自动使用 inbox 的 `claim_resume`；仍保留
`claim_dir` 文件锁作为无数据库场景的默认。

## 完成判据

- [x] 显式 claim 回调只允许一个恢复器处理同一决定 ->
  `test_claim_callable_allows_one_winner`
- [x] inbox 自带 `claim_resume` 时恢复器自动使用它 ->
  `test_inbox_claim_resume_is_used_automatically`
- [x] 异步 claim 会被 await，而不是当作真值 ->
  `test_async_claim_is_awaited`
- [x] Postgres 两个 inbox 实例抢同一 request id 只有一个成功 ->
  `test_postgres_claim_resume_has_one_winner`
- [x] 文件锁 `claim_dir` 的既有单赢家与非法 id 行为不变 ->
  `test_claim_dir_allows_one_winner`、`test_claim_rejects_unsafe_request_ids`
- [x] `prune` 归档时保留 claim（新副本不重跑已恢复的归档决定），硬删除时清理 ->
  `test_prune_keeps_claims_for_archived_requests`、
  `test_prune_delete_removes_resume_claims`
- [x] claim 抛非 ValueError 异常时不消费条目，下一轮重试 ->
  `test_claim_error_does_not_consume_the_entry`
- [x] claim 失败时本轮中止，更新的条目不得把 watermark 推过它 ->
  `test_claim_error_does_not_advance_past_later_entries`
- [x] `--full` 门禁通过

## 反例

实现前 `ApprovalResumer` 没有 `claim` 参数，Postgres inbox 没有 `claim_resume`：
两个恢复器各用内存 seen 集合，都会调用 handler，`test_claim_callable_allows_one_winner`
与 `test_inbox_claim_resume_is_used_automatically` 直接报错；Postgres 用例也没有方法可调。

## 契约（如涉及对外接口）

- `ApprovalResumer(inbox, handler, claim=...)` 新增可选参数；`claim_dir` 保留。
- `PostgresApprovalInbox.claim_resume(request_id) -> bool` 为新增方法；`claim_resume`
  为跨副本单赢家。表 `adk_approval_resumes(request_id text PRIMARY KEY, claimed_at
  timestamptz)` 由既有 schema 初始化创建。
- `prune` 归档时保留 claim 行（归档决定仍在 history 中，新副本不得重跑）；硬删除时
  同步删除 claim。

## 5 问威胁建模

1. **数据**：审批 request id 与 claim 时间；不含审批内容或主体敏感信息。
2. **调用方**：`ApprovalResumer` 轮询循环，可能来自多个副本。
3. **信任边界**：审批 Postgres 库；claim 的原子性由主键约束保证。
4. **恶意输入最坏结果**：伪造/超长 request id 由 `_checked_id` 拒绝；重复 claim 只返回
   false，不会执行 handler；库不可达时 claim 抛 `ApprovalInboxUnavailable`，轮询循环记录
   日志并在下一轮重试（fail-closed，不会绕过 claim 直接恢复）。
5. **失败是否泄露信息**：错误只含异常类型与 request id，不含审批内容。

## 证据

- `docs/evidence/SLICE-340-postgres-claim.txt`
