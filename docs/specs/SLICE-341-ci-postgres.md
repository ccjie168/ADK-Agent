# SLICE-341 CI 跑真实 Postgres

状态: in_progress
风险级别: medium（CI 门禁与数据库用例覆盖；不涉鉴权、密钥、出网与租户隔离）
档位: full
依据: 用户 2026-11-30 要求把 RLS/claim/配额/审计库用例真正放进 CI 门禁

## 意图

CI 的 `gate` 任务目前没有数据库，所有需要 `TEST_POSTGRES_URL` 的用例被 skip，连
Postgres 审计读路径的缺陷都没被发现。给 `gate` 加一个 `pgvector/pgvector:pg15`
服务容器（trust 认证、只绑本机），把 `TEST_POSTGRES_URL` 指向它，让 RLS、审批 claim、
配额、审计库与 pgvector 用例在 CI 真跑。

启用后暴露并修复三处问题：

- `query_audit_records` 不接受服务端传入的 `before` 游标，`serve-audit --audit-db`
  的读路径每次 502；补参数并转发到已支持游标的 `_select_events`。
- 审计服务测试的 console 主体缺 `admin` 角色，能力检查返回 403；补角色（断言不变）。
- pgvector 两个测试文件分别用 3 维和 4 维，共享 `adk_rag_chunks` 表时后者 DataError；
  统一为 3 维（测试输入调整，断言不变）。

## 完成判据

- [x] CI gate 有 pgvector 服务并导出 `TEST_POSTGRES_URL`（无内嵌密码）->
  `test_gate_runs_a_pgvector_service`、`test_gate_exports_the_database_url`
- [x] 审计服务游标分页走 Postgres 查询可翻页 ->
  `test_service_db_cursor_pagination`
- [x] 审计服务 Postgres 读写与租户绑定通过 ->
  `test_service_db_roundtrip`、`test_service_db_tenant_binding`
- [x] console 读 Postgres 审计通过 -> `test_console_db_roundtrip`
- [x] pgvector 替换与检索在共享表上通过 ->
  `test_replace_removes_stale_chunks`、`test_upsert_and_search_roundtrip`
- [x] `--full` 门禁通过（本地带 `TEST_POSTGRES_URL` 跑全量）
- [x] CI 的真实 gate 在补上驱动后通过（首轮 13 failed：dev.lock 缺 asyncpg/sqlalchemy）

## 实现要点

- `ci.yml` 的 `gate` 增加 `pgvector/pgvector:pg15@sha256:e0b617…` 服务，trust 认证，
  端口只绑 `127.0.0.1:5432`；job 级 `TEST_POSTGRES_URL=postgresql://adk@127.0.0.1:5432/adk`
  不含密码；`timeout-minutes` 25 → 30。
- `pyproject.toml` 新增 `postgres` extra（`asyncpg>=0.29,<1`、`sqlalchemy[asyncio]>=2,<3`），
  用固定 digest 的 Python 3.13 镜像重编译 `requirements/dev.lock`，只新增 asyncpg、
  greenlet、sqlalchemy 三条与对应哈希；CI 的 `--require-hashes` 安装因此带上驱动。

## 反例

实现前没有 CI 服务；带 `TEST_POSTGRES_URL` 跑全量得到 8 failed：3 个审计服务用例
（`query_audit_records` 不认 `before`，502）、4 个 pgvector 用例（普通 Postgres 缺
`vector` 扩展）、1 个 RAG 替换用例（维度冲突）。补齐后全绿。

## 契约（如涉及对外接口）

- `query_audit_records` 新增可选 `before: tuple[datetime, str] | None`，与
  `PostgresAuditQuery.events` 和 `_select_events` 的既有语义一致；`serve-audit` 的
  `query=lambda **kwargs: query_audit_records(...)` 因此可用于游标分页。
- CI 服务只绑定 `127.0.0.1`，trust 认证只存在于一次性 runner 内。

## 5 问威胁建模

1. **数据**：测试生成的随机租户数据，无真实凭据；CI 数据库生命周期等于 job。
2. **调用方**：GitHub Actions 的 gate job。
3. **信任边界**：runner 内的 localhost；服务端口不暴露到外部。
4. **恶意输入最坏结果**：测试数据随机生成；trust 认证只在隔离 runner 内，无法从公网
   访问；无密码进入仓库或日志。
5. **失败是否泄露信息**：连接串不含密码；失败只打印用例名与异常类型。

## 证据

- `docs/evidence/SLICE-341-ci-postgres.txt`
