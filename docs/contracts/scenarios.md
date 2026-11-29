# 场景模板契约

场景模板是一个 JSON 声明，随仓库发布在 `templates/scenarios/`。它只描述装配：
用现有 compose 发布路径产出 agent，用现有连接器与术语存储登记占位，不新增运行时
逻辑。模板里不出现任何真实密钥。

## 模板字段

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `id` | string，`^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$` | 场景 id |
| `version` | 同上 | 模板版本；同一 id 的新版本是新模板 |
| `title` / `description` / `audience` | 非空字符串 | 业务语言展示 |
| `agents` | 列表，1 到 8 项 | 见下 |
| `plan` | 对象 | `plan_id` 与 `steps`（1 到 16 步） |
| `connectors` | 列表，0 到 8 项 | 连接器占位，见下 |
| `terminology` | 对象或 null | `scheme_id`、`concepts`、`mappings`，形状同语义层 `ConceptScheme` |
| `examples` | 非空字符串列表，1 到 10 项 | 试运行的示例输入 |
| `requires` | 对象 | `min_platform_version`（可空）与 `capabilities` |

### agents

| 字段 | 说明 |
| --- | --- |
| `name` | agent id，ADK 安全名，模板内唯一 |
| `instruction` | 系统指令，非空，最多 4000 字符 |
| `description` | 可空 |
| `tools` | 必须能被 compose 授予（当前只有 `ping`）；连接器工具由网关按连接器启用情况提供，不在 agent 清单里声明 |
| `data_classes` | compose 的数据分级 |

### plan

- `plan_id` 为安全名字；`steps[].id` 唯一，`depends_on` 只能引用同计划步骤且不得
  成环。
- `steps[].agent` 必须是模板声明的 agent。
- `approval: true` 的步骤是审批点；实例化记录里列在 `approvals`。

### connectors

连接器占位字段与 `docs/contracts/connectors.md` 的 `ConnectorSpec` 一致
（`connector_id`、`kind`、`base_url`、`auth_ref`、`methods`、`path_prefixes`、
`data_classes`、`risk_level`、`timeout_seconds`、`max_response_bytes`）。

- `auth_ref` 只允许 `secret://...` 引用；出现其它值即模板非法。模板不含密钥值。
- 实例化登记占位时一律 `enabled=false`、`tenant=null`（连接器 id 与工具名在平台里
  本来就是全局命名空间，单租户化的占位会让同一模板无法在第二个租户实例化）；连接器
  不生成工具，直到运维在密钥存储里填好该引用并启用。占位不含密钥值，只有一个
  `secret://` 引用名。
- `auth_ref` 是**平台级**引用：`secret://` 的租户段必须等于凭据绑定登记的租户，也要
  等于工具网关的 `--connector-tenant`（默认 `local`）。内置模板用 `secret://local/...`。
- 占位与同 id 的已有连接器定义不同即实例化失败（`ConnectorConflict`）；定义相同则
  复用已有记录。

### connectors 的 OpenAPI 来源（SLICE-325）

`connectors` 的每一项可以带 `openapi_spec`（模板目录内的相对路径，如
`openapi/contract-review.json`）。设置时：

- `kind` 必须是 `openapi`。
- 实例化读取该文档并调用 `import_openapi` 生成连接器：逐 `operationId` 一个工具、
  方法/路径/风险/分级来自文档（模板里的 `risk_level`/`data_classes` 不覆盖文档，
  只有写了 `x-risk-level`/`x-data-classes` 的操作才有非默认值）；模板里的
  `base_url` 可覆盖文档的 `servers[0].url`。
- 占位仍以 `enabled=false`、`tenant=null` 登记；`auth_ref` 取模板里的 `secret://`
  引用。
- `openapi_spec` 必须是相对路径，`..`、绝对路径或解析后越出模板目录都会被拒绝。
- 不带 `openapi_spec` 时按字段直接生成单条连接器（见上）。

### requires

- `min_platform_version` 必须是纯数字点分版本；高于平台 `adk_agent.__version__`
  时模板不可用（`platform_too_old`）。
- `capabilities` 只能取已知能力：`compose.signing`、`connectors.openapi`、
  `connectors.mcp`、`terminology`、`plugins`；未知能力即模板非法。

## 实例化记录

`registry.scenarios.FileScenarioStore` 按租户存一条记录，键是 `(tenant, id,
version)`：

```json
{
  "template_id": "support-ticket",
  "template_version": "1.0.0",
  "tenant": "acme",
  "instantiated_at": "2026-11-29T00:00:00+00:00",
  "agents": ["support_triage"],
  "connectors": ["ticket-system"],
  "plan_id": "support-ticket",
  "approvals": ["reply"],
  "terminology": "support-ticket-terms"
}
```

- 同一 `(tenant, id, version)` 已存在记录时，实例化是幂等的：直接返回已有记录，
  不重新发布、不重复写审计。
- 记录按租户隔离；同模板在另一租户实例化是另一条记录。

## 实例化顺序与回滚

1. 校验模板；对每个 agent 用 compose 构建工件并计算 digest。
2. 预检注册表：目标版本已存在且 **artifact digest** 不同即失败（不写任何东西）；
   digest 相同视为已就绪，继续。
3. 登记连接器占位（禁用的 `ConnectorSpec`）；冲突即失败，此时还没有 agent。
4. 导入术语表。
5. 用 `compose_and_publish` 逐个发布 agent。
6. 写实例化记录并发 `scenario.instantiated` 审计。

失败时补偿分两种情形，取决于失败后注册表里这个模板的 agent 是否齐全：

- **齐全**（例如 artifact 写入、记录写入、审计失败，此时 registry 记录都已写出）：
  只撤回已写出的记录，不退役 agent。重试会复读这些版本（artifact digest 相同即
  复用）、补齐工件与记录并补发审计，瞬时故障因此可恢复。
- **不齐**（例如第二个 agent 发布失败）：把本次新发布的 agent 置为 `retired`，不
  留半活 agent。`retired` 是终态，重试会在预检处 fail-closed 报
  `... is retired; publish a new template version or clear its lifecycle state`；
  恢复办法是提升模板版本，由运维
  手工清理该版本的生命周期状态文件。

预检在给出 lifecycle 存储时还会检查已存在同 artifact digest 版本的 lifecycle：
`retired` 一律拒绝，不会写出"已安装"的记录；不给出 lifecycle 时不检查（CLI 总是
给出）。已写出的记录在补偿时用 `FileScenarioStore.remove` 删除（只供
实例化回滚使用）。

已登记的连接器占位与术语表不回收：它们按定义幂等，重跑即可复用。

## 控制台接口（SLICE-324）

`console --scenarios-dir DIR [--scenarios-templates-dir DIR]` 开启两个接口；模板目录
缺省 `templates/scenarios`。两个接口都先解析主体、再做能力检查。

### GET /api/scenarios

- 能力：`runs.read`（基础能力）。
- 查询参数 `tenant`：缺省为调用方租户；管理员可指定；跨租户 403 `tenant_forbidden`。
- 返回 `{"scenarios": [...]}`，每项含 `id`、`version`、`title`、`description`、
  `audience`、`agents`（名字与描述）、`steps`（`id`/`agent`/`approval`）、
  `connectors`（`connector_id`/`kind`/`state`）、`examples`、`instantiated_at`
  （未实例化为 null）、`approvals`。
- 连接器 `state`：`ready`（同名连接器已启用）、`pending`（占位存在但未启用）、
  `missing`（未登记）。就绪信息取自 `connectors.list(target)`，文件、Postgres 与
  HTTP（`--registry-url`）连接器存储一致。
- 非法 `tenant`（不符合安全名字）返回 400 `unsafe_tenant`，与 `/api/registry` 一致。
- 未配置 404 `scenarios_not_configured`；模板目录坏 400 `scenario_invalid`；
  记录不可读 503 `scenario_store_unavailable`。

### POST /api/scenarios/{id}/instantiate

- 能力：`registry.compose`（publisher 与 admin）。
- 请求体可带 `{"tenant": "..."}`；缺省为调用方租户，跨租户需 admin，非法租户名
  400 `unsafe_tenant`。空体按 `{}` 处理；非空但不是合法 JSON 返回 400
  `invalid_request`。
- 使用控制台的 `--compose-key`/`--compose-key-id` 与构建密钥；浏览器不接触私钥。
- 成功返回实例化记录 JSON，并写一条 `scenario.instantiated` 审计。
- 错误码：`scenarios_not_configured`/`registry_not_configured`/`compose_not_configured`/
  `connectors_not_configured`/`terminology_not_configured`（404）、
  `scenario_not_found`（404）、`invalid_request`/`scenario_invalid`（400）、
  `tenant_forbidden`（403）、`scenario_conflict`/`connector_conflict`/
  `registry_conflict`（409）、`scenario_store_unavailable`/`artifact_store_unavailable`/
  `scenario_instantiate_failed`（503）。

### POST /api/scenarios/{id}/connectors/{connector_id}/provision

业务用户「填密钥」的唯一入口（ADR-0050）。前端只提交明文密钥，服务端完成凭据写入与
连接器启用。

- 能力：`registry.compose`。
- 请求体：`{"secret": "..."}`，非空、单行、最多 4096 字符；空体或字段缺失 400
  `invalid_request`。
- 模板里该连接器必须声明 `secret://` 的 `auth_ref` 且不含 `{tenant}`；引用租户段
  就是凭据绑定租户，引用名就是凭据 id，用户不填写。模板没有该连接器或它没有
  `secret://` 引用时 400 `invalid_connector`；模板里找不到场景 404
  `scenario_not_found`。
- 服务端用控制台的密钥后端（`ADK_SECRET_KEKS`/Vault）加密写入绑定（AAD 与
  `credentials register --secret-stdin` 相同），再调连接器存储的 `enable`：
  - 已有同引用绑定：替换密文（轮换）；绑定指向别的引用：409 `credential_conflict`；
    绑定已被运维停用：409 `credential_disabled`（不静默重新启用，重新启用是运维动作）。
  - 模板引用的租户段不安全（`safe_join` 拒绝）时 400 `invalid_connector`。
  - 连接器已启用：`enable` 原样返回。
  - 密钥后端缺失或非法：503 `secret_backend_unavailable`；凭据存储不可读：
    503 `credential_store_unavailable`。**绑定写失败时不启用连接器**，重试只补缺的那步。
- 成功返回 `{"connector_id": "...", "state": "ready"}`，并写审计
  `connector.provision`（`target=<绑定租户>/<connector_id>`，`secret_ref` 只记引用名）。
- 密钥值与密文都不进入响应、日志或审计。

### 错误文案（SLICE-327）

控制台把场景与连接器相关的固定错误码映射为可操作文案，界面上不直接显示英文码：

| 错误码 | 文案 |
| --- | --- |
| `scenarios_not_configured` | 控制台没有开启场景功能，请用 --scenarios-dir 启动 |
| `scenario_not_found` | 找不到这个场景，刷新后再试 |
| `scenario_invalid` | 场景模板有误，请联系管理员 |
| `scenario_conflict` | 这个版本之前安装失败被退役，请升级场景版本 |
| `connector_conflict` | 已有同名但定义不同的连接器，请管理员检查 |
| `scenario_store_unavailable` | 场景记录暂时不可读，请稍后重试 |
| `scenario_instantiate_failed` | 安装失败，请查看控制台日志后重试 |
| `invalid_connector` | 场景里的外部系统配置不完整，请联系管理员 |
| `credential_conflict` | 该密钥名称已被别的引用占用，请联系管理员 |
| `credential_disabled` | 这把密钥被管理员停用了，请联系管理员重新启用 |
| `secret_backend_unavailable` | 控制台没有配置密钥后端，无法保存密钥 |
| `credential_store_unavailable` | 密钥库暂时不可用，请稍后重试 |
| `connector_not_found` | 场景还没有安装，先点「一键安装」 |
| `unsafe_tenant` | 租户名不合法，请联系管理员 |
| `invalid_request` | 请求不合法（密钥为空、含换行或过长） |

未知错误码显示「操作失败（错误码）」并保留错误码，便于反馈。

### 前端

- `/scenarios`（`runs.read` 可见）：业务语言列表、连接器就绪徽标、需审批步骤；
  「实例化」按钮仅 `registry.compose` 显示（服务端仍检查）。
- 「试运行」跳 `/chat?agent=<agent>&text=<示例输入>`，对话页预填；「查看记录」跳
  `/audit?template=<id>`，审计页只显示该模板的事件。

## 审计

- `action="scenario.instantiated"`，`template_id` 为模板 id，`target` 为
  `<tenant>/<id>@<version>`，主体是服务账号（`subject="scenario_installer"`）。

## CLI

```
adk-agent scenario list [--templates-dir DIR]
adk-agent scenario instantiate ID --tenant T --templates-dir DIR \
    --registry DIR --artifact-dir DIR --key PEM --key-id K \
    --builder-key PEM --builder-key-id K --connectors-dir DIR \
    --terminology-dir DIR --scenarios-dir DIR [--lifecycle-dir DIR] \
    [--audit-file FILE]
```

- `list` 输出 `{"scenarios": [...]}`，每项含 `id`、`version`、`title`、`audience`、
  `agents`、`connectors`、`approvals`。
- `instantiate` 输出实例化记录 JSON；失败退出 1，stderr 前缀固定为
  `scenario failed:`。原因包括模板目录不可读、模板非法、模板不存在、平台版本过低、
  记录冲突、连接器冲突（`connector ... already has a different definition` /
  `tool id ... is already owned`）、记录存储不可读与发布冲突。
- 补偿退役用的 lifecycle 存储默认为 `--registry` 目录；`--lifecycle-dir` 可另指。
  调用方不传 lifecycle 时只撤回记录，不退役 agent。
- 不传任何 `--audit-*` 时不写 `scenario.instantiated`（与 `compose` 一致）；审计是
  服务的责任，CLI 不静默伪造事件。

## 守护用例

- `tests/test_scenarios.py::test_template_rejects_real_credentials`
- `tests/test_console_scenarios.py::test_console_scenarios_reject_unsafe_tenant`
