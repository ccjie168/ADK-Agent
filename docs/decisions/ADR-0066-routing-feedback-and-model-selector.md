# ADR-0066 意图路由反馈闭环与封闭候选集模型选择器（ADR-0065 第二阶段）

状态: Accepted   日期: 2026-12-22   签字: 用户（会话确认，2026-12-22）

## 背景

ADR-0065 第一阶段（SLICE-406 至 409）已交付闭环：

- 术语表与能力绑定（`agent_ref`、`data_classes`、`required_capability`）及文件 / Postgres 绑定存储；
- 五场景 60 条种子评估集、五项指标门槛与 `route-eval` 命令；
- 确定性 `route_decision`（归一化、中英文否定、打分、治理过滤前置、`single / clarify / none / fallback`）；
- 控制台 `/api/chat`、`/api/chat/stream`、`/api/semantics/decide`、`/api/import/bindings`、`/api/ask-ai`
  接入与 `routing.decision` 审计。

第一阶段刻意留了两个缺口，留待本 ADR 单独确认：

1. **没有反馈闭环**：澄清里用户选了什么、用户纠正、人工升级、低成功率等信号没有采集入口，
   术语表、绑定表和评估集只能靠人工发现与修改，会随使用漂移。
2. **确定性规则有上限**：规则写不完同义改写、口语表达与未命中标签的请求。模型可以补这一层，
   但必须被限制在"已声明、已授权"的封闭候选集内，不能成为绕过治理的自由路由。

## 定位

- **模型是选择器，不是路由器**：只在平台已经声明且通过治理过滤的候选集中做选择，不能新增候选、
  不能发明 Agent、不能调用工具。
- **确定性优先**：默认关闭模型选择器；只有确定性结果为 `clarify` 或 `none` 时才可调用；
  模型失败、超时、输出越界一律回退到确定性结果（或保留 `none/fallback`）。
- **反馈靠人审核落地**：反馈信号只生成建议；术语、绑定与评估集的任何变更都要经有权限的人
  审核后写回，不自动改生产配置。
- **继续沿用确定性审计与门禁**：每次决策仍是 `RouteDecision` 并写 `routing.decision`，
  仍受评估集指标与五项门槛约束。

## 决定

### 1. 反馈信号采集与存储

新增 `RoutingFeedbackSignal`（租户级，Pydantic 模型、文件 / Postgres 双后端 store）：

- 字段：`signal_id`、`tenant`、`utterance`、`decision_snapshot`（当时的 `RouteDecision` 或摘要）、
  `chosen_agent`（用户实际选择/继续使用的 Agent，可空）、`expected_agent`（用户指出的正确 Agent，可空）、
  `kind`（`clarify_choice` / `user_correction` / `manual_escalation` / `low_success_rate` /
  `negative_feedback`）、`source`（`console_chat` / `ask_ai` / `api` / `eval`）、
  `created_at`、`review_status`（`pending` / `accepted` / `rejected`）。
- 存储：延续 `CapabilityBindingStore` 模式，`RoutingFeedbackStore` 端口加文件与 Postgres 后端，
  按 `tenant` 隔离；`utterance` 带 `DataClass` 标注与可配置保留期（默认 90 天，到期清理）；
  不存密钥、工具参数或模型原始 prompt。
- 接口与权限：
  - `POST /api/routing/feedback`：需要 `chat.run`，只允许写调用方租户；
  - `GET /api/routing/feedback` 与审核接口：需要 `semantics.write`；
  - `GET /api/bindings`：需要 `ops.read`，返回当前租户能力绑定列表供控制台检查；
  - 写入与审核分别写 `routing.feedback`、`routing.feedback.review` 审计；
  - 反馈写入不阻塞对话主流程，失败只记日志与固定错误码。

### 2. 建议队列与人工审核（不自动应用）

- 从反馈信号聚合生成 `RoutingSuggestion`：`kind`（`add_label` / `add_binding` /
  `update_binding` / `add_eval_case`）、`payload`、`evidence_signal_ids`、
  `status`（`pending` / `accepted` / `rejected`）、`reviewer`、`created_at`、`reviewed_at`。
- 聚合可以按需触发（CLI 或控制台按钮），MVP 不引入常驻后台任务；同一租户同一种子去重。
- 采纳建议时只能通过既有语义层写入路径落库（`FileCapabilityBindingStore.replace`、术语表 store、
  评估集版本文件），每次采纳写 `routing.suggestion.review` 审计；**任何建议不经人工采纳不会改变
  生产术语表、绑定或评估集**，评估集变更必须带新 `version` 并可回滚。
- 拒绝建议保留记录与理由，不删除原始反馈（保留期到期清理）。

### 3. 封闭候选集模型选择器

- 新增内部端口 `RouteSelector` 与模型实现 `ModelRouteSelector`：
  - 输入只有：用户 `utterance`（按不可信数据处理）、确定性结果，以及**已通过第一阶段治理过滤**
    （`required_capability`、`data_classes`、`DataDomain`、`agent_ref` 非空）的候选列表；
  - 候选列表：确定性为 `clarify` 时取澄清候选；确定性为 `none` 时取该租户全部通过治理过滤的
    绑定（按 Agent 去重，超过上限如 50 个时跳过模型并保留 `none`）；
  - 输出必须能校验为 `RouteDecision`，且 `selected` 只能是候选列表中的某项；`clarify` 候选必须
    来自候选列表；模型返回 `none` 允许。输出越界、非法 JSON、超时或调用失败时一律回退到
    确定性结果并记录 `fallback_count`，不得重试改写候选集。
- 开关：租户配置 `selector: off | clarify_only`，**默认 `off`**；`clarify_only` 只在确定性结果为
  `clarify` 或 `none` 时调用。`always` 不在本轮范围。租户配置新增 `RoutingConfig` 与
  文件 / Postgres 双后端 store，提供 `GET /api/routing/config`（`ops.read`）与
  `PUT /api/routing/config`（`semantics.write`，写 `routing.config.update` 审计）供控制台检查与更新。
- 模型通道：**复用既有模型网关、租户模型配置、provider allowlist、预算与出网策略（L1–L4）**，
  不新增依赖或模型通道；若需要新通道或新供应商，另行 ADR 与用户确认。模型调用仍写既有
  `model.call` 类审计；`RouteDecision` 新增可选字段 `selector`（`deterministic` / `model`，默认
  `deterministic`）与 `model_alias`（可空），`routing.decision` 复用审计的 `model_alias` /
  `fallback_count` 字段，`result_hash` 覆盖含 `selector` 的完整决策 JSON。
- 数据与注入防护：用户文本只作为数据字段，不拼接进系统指令；候选以结构化 JSON 给出且只含
  `capability_id`、概念首选标签与 Agent id，不含工具密钥、凭据或 `restricted/confidential` 内容
  （除非模型出网策略明确允许）；输出按白名单校验，解析失败或出现候选外 id 直接拒绝并回退；
  单次调用有超时（默认 3 秒）与租户预算上限，超限按失败处理。
- 入口：`/api/chat`、`/api/chat/stream`、`/api/semantics/decide`、`/api/ask-ai` 共用同一路由入口
  `route_decision` + 可选选择器；移动入口（ADR-0064）后续复用。

### 4. 评估与门禁（扩展评估集即规格）

- 新增模型选择器评估集（版本化，覆盖同义改写、歧义澄清、无命中、否定、治理拒绝），与既有
  60 条种子集一起跑：
  - 确定性基线五项指标不得回退（同 ADR-0065 默认门槛：top-1 ≥ 85%、top-k ≥ 95%、误路由 ≤ 2%、
    澄清 ≤ 20%、空命中/兜底 ≤ 10%）；
  - 模型选择器在同一套门槛下通过，且**候选外选择次数必须为 0**（硬约束）；
  - 模型超时/失败回退到确定性结果不计误路由，但回退率单独报告（建议 ≤ 30%，可按评估结果在
    实现切片前调整）；模型调用延迟与成本记录在评估报告中。
- `route-eval` 增加 `--selector deterministic|model`，默认 `deterministic`；模型模式需显式指定
  模型配置，评估失败退出 1；任何术语/绑定/选择器改动使指标回退即拦。
- 所有门禁数字进入证据文件；CI 默认只跑确定性模式，模型模式在提供模型通道的受控环境/手动
  任务运行并留证。

### 5. 控制台接入（检查与更新入口，最小面）

控制台 Vue 必须提供可操作入口，而不只是 API：

- `/semantics` 语义层页（`ops.read` 可见，写操作按 `semantics.write` 门控）：
  - 术语表：保留现有只读列表；
  - 能力绑定：通过 `GET /api/bindings` 查看当前租户绑定（capability_id、concept_id、tool_id、
    agent_ref、data_classes、required_capability），并可粘贴/导入 JSON 调用
    `POST /api/import/bindings` 原子替换；
  - 路由试算：输入文本与 scheme_id，调用 `POST /api/semantics/decide` 显示 `decision`、候选、
    分数与原因；
  - 反馈与建议：查看反馈列表与建议队列，对建议执行接受 / 拒绝（调用审核接口，写审计）；
  - 路由设置：查看并切换本租户 `selector`（off / clarify_only）。
- `/import` 导入页新增「能力绑定」类型，复用 `POST /api/import/bindings`；`/chat` 与 `/ask-ai`
  在澄清或未路由结果处提供反馈入口（选择正确 Agent 或提交负反馈），收到回复后可标记
  `clarify_choice` / `user_correction` / `negative_feedback`。
- Ask AI 结果展示 `selector` 与回退标记；反馈/建议审核视图按 `semantics.write` 与 `ops.read`
  门控。
- 不改变既有接口授权判定；新增路由按 authz 矩阵登记，`web/dist` 随源码一起重新构建提交。

## 备选与否决

- **模型直接做意图路由（自由选择 Agent/工具）**：不可审计、不可治理、可能越权与幻觉；否决。
- **模型输出自动落库成绑定或术语变更**：反馈数据可被投毒且无人复核会导致语义层漂移；否决，
  只允许生成待审核建议。
- **模型选择器默认开启或 always 模式**：成本、延迟与非确定性收益未证明；MVP 只做 `off` 默认与
  `clarify_only`。
- **为本 ADR 直接接入新的模型供应商/通道**：复用既有模型网关与出网策略即可；新通道单独决策。
- **无限期保存用户原文**：隐私与合规成本高；采用带 `DataClass` 的有限保留期与到期清理。

## 后果

- **正面**：澄清结果不再浪费，误路由可回流为术语/绑定/评估集改进；确定性规则覆盖不到的
  改写请求可以在封闭候选集内被安全接住；每一步仍可审计、可度量、可回退。
- **代价与风险**：新增反馈存储与审核界面、扩展评估集与模型评估成本；模型调用带来延迟、成本、
  提示注入与出网合规风险。缓解手段：默认关闭、仅 `clarify_only`、候选封闭与输出白名单、
  超时/预算/回退、审计哈希与人工审核。

## 与既有 ADR 的关系

- 延续 ADR-0065 的定位与切片顺序，兑现其"第二阶段（反馈闭环 + 模型化封闭选择器）单独确认"。
- 复用 ADR-0028 模型网关策略、ADR-0034 L1–L4 数据分级与出网规则、ADR-0064 移动入口方向；
  不修改上述 ADR 的既有决定。
- 生产术语/绑定/评估集的写入继续走既有 store 与审计链，不新增旁路写通道。

## 切片（进入 PROGRESS 缺口清单时分配编号）

1. **反馈模型、存储与检查接口**：`RoutingFeedbackSignal`、`RoutingFeedbackStore` 文件/Postgres、
   `POST/GET /api/routing/feedback`、`GET /api/bindings`、保留期清理与审计、契约与 schema 导出。
2. **建议聚合与人工审核**：`RoutingSuggestion` 聚合、`GET /api/routing/suggestions`、
   `POST /api/routing/suggestions/{id}/decide`（接受/拒绝）、采纳写回既有术语/绑定/评估集版本并写审计，
   拒绝留痕；不自动应用。
3. **模型选择器与门禁**：`RouteSelector` 端口与 `ModelRouteSelector`、`RouteDecision.selector/model_alias`、
   租户 `RoutingConfig` 与 `GET/PUT /api/routing/config`（默认 off）、超时/预算/回退/输出白名单/审计、
   `route-eval --selector model`、扩展模型评估集与证据。
4. **控制台与 Vue 检查/更新入口**：语义层页的能力绑定查看/导入、路由试算、反馈与建议审核、
   路由设置（selector）切换；导入页能力绑定类型；对话/Ask AI 反馈入口与 selector/回退展示；
   authz 矩阵登记、`web/dist` 重建、文档更新与端到端证据。

## 确认记录（2026-12-22 会话确认）

1. 接受反馈信号字段、文件 + Postgres 存储、默认 90 天保留期与 `chat.run` / `semantics.write` 权限划分，
   以及 `GET /api/bindings`（`ops.read`）作为控制台检查入口。
2. 接受建议只进人工审核队列（不自动应用）；采纳只能走既有语义层写入路径，评估集带版本可回滚。
3. 接受模型选择器默认 `off`，只支持 `off` / `clarify_only`；候选封闭且仅来自治理过滤后的绑定
   （`clarify` 用澄清候选，`none` 用租户全部治理通过绑定，上限 50）。
4. 接受复用既有模型网关/配置/预算/出网策略，不新增依赖或模型通道；新通道另行 ADR 与确认。
5. 接受五项评估门槛与"候选外选择为 0"硬约束、回退率观测口径、切片顺序与新增评估集范围。
6. 接受控制台 UI 必须提供检查与更新入口：语义层页展示/导入能力绑定、路由试算、反馈与建议审核、
   `selector` 配置切换；导入页增加能力绑定类型；对话与 Ask AI 提供反馈入口与 selector/回退展示。
