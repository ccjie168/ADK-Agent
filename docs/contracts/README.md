# 契约

本目录是对外接口的机器可读契约。文件由 `scripts/export_contracts.py` 从 `src/adk_agent/core/` 和身份适配器的 Pydantic 模型生成，不手改。

## 规则

- 改接口先改模型，再重跑导出脚本，再改调用方。
- `tests/core/test_contracts.py::test_contracts_in_sync` 会拒绝模型与 schema 不一致。
- 每个 schema 文件对应 ADR-0002 列出的一个领域类型。
- 导出脚本对 `enum` 数组排序，schema 不随 pydantic 的运行环境变化（nullable
  `Literal` 的顺序在 CI 与本机会不同）。
- 生产只认 `AgentRef` 的 digest，不认 latest。
- 契约文件随版本提交，是审计和兼容性检查的锚点。
- 每个 `.md` 契约（本 README 除外）末尾要有 `## 守护用例`，列出 `tests/...::test_*`；
  `scripts/check_specs.py` 在门禁的 specs 步校验缺失、空引用与用例名是否存在（路径前缀
  只作说明，不单独校验）。

## 文件

- `manifest.schema.json`：`AgentManifest`，agent 的注册单元。`execution_tier` 取 `in_process` 或 `sandboxed`，`adk-agent publish` 缺省按 `sandboxed`（HTTP 注册表服务要求显式声明）；`in_process` 工件需要平台构建签名；没有该字段的历史记录按 `in_process` 读取，digest 不含该键（ADR-0024）。
- `agent_ref.schema.json`：`AgentRef`，运行的版本锚点；`artifact_digest` 是可选的工作工件锚点。
- `agent_artifact.schema.json`：`AgentArtifact`，ADR-0008 的工件元数据（摘要、大小、入口、签名）。
- `agent_lifecycle.schema.json`：`AgentLifecycle`，ADR-0010 的版本生命周期状态。
- `release.schema.json` / `release.md`：`ConfigRelease`，ADR-0057 的签名配置发布
  记录；摘要排除 `digest`/`signature`/`created_at`/`created_by`，文件与 Postgres
  release store 的幂等/冲突语义见 `release.md`。
- `principal.schema.json`：`Principal`，每次调用的主体。
- `invocation.schema.json`：`Invocation`，数据面的调用形状。
- `audit_event.schema.json`：`AuditEvent`，追加审计事件。
- `framework_config.schema.json`：`FrameworkConfig`，当前配置接口。M1 由 `AgentManifest` 取代，过渡期保留。
- `cli.md`：`adk-agent validate`、`adk-agent publish`、`adk-agent new` 的命令契约。
- `console.md`：控制台 `/api/agents`、`/api/chat`、`/api/audit` 的 HTTP 契约。
- `registry_service.md`：`serve-registry` 控制面端点、错误码与 HTTP 客户端语义。
- `oidc_config.schema.json`：`OidcConfig`，OIDC 身份适配器的配置。它是唯一从 `identity` 适配器导出的契约。
- `quota_config.schema.json`：`QuotaConfig`，按租户配置配额策略。
- `orchestration_plan.schema.json`：`OrchestrationPlan`，编排计划与步骤；`orchestration_plan.md`
  说明步骤成功条件、执行期校验与计划摘要兼容规则。
- `approval_request.schema.json`：`ApprovalRequest`，待人工审批的计划步骤。
- `approval_decision.schema.json`：`ApprovalDecision`，审批人的决定。
- `credentials.md`：租户凭据引用，只存元数据；密文用本地 KEK 信封加密，没有密文时引用映射到环境变量。
- `connector_requests.md`：连接器自助申请与管理员审批。
- `compose.md`：声明式模板组合，参数规则与 CLI。
- `triggers.md`：定时与 webhook 触发定义，令牌只存哈希。
- `trigger_service.md`：`serve-triggers` 的 webhook 执行端点、幂等与错误码。
- `tracing.md`：入站 trace 头和出站 `X-Trace-Id` 的传播规则。
- `metrics.md`：各服务的 `/metrics` 端点、指标名和聚合边界。
- `sandbox.md`：agent 沙箱 worker 的进程、帧协议、资源上限与错误映射（ADR-0024）。

`PublishedAgent` 不是独立契约，它是注册表对 `AgentManifest` 加 digest、签名和发布时间的包装，可选携带 `AgentArtifact`。
