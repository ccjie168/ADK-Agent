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
- 占位与同 id 的已有连接器定义不同即实例化失败（`ConnectorConflict`）；定义相同则
  复用已有记录。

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
2. 预检注册表：目标版本已存在且 digest 不同即失败（不写任何东西）。
3. 登记连接器占位（禁用的 `ConnectorSpec`）；冲突即失败，此时还没有 agent。
4. 导入术语表。
5. 用 `compose_and_publish` 逐个发布 agent。
6. 写实例化记录并发 `scenario.instantiated` 审计。

第 5 步中途失败时，调用方给出 lifecycle 存储的话，本次已发布的 agent 被置为
`retired`（不计入记录）；没有给出时只保留"先校验后写"的顺序保证。已登记的连接器
占位与术语表不回收：它们按定义幂等，重跑即可复用。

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
- 补偿退役用的 lifecycle 存储默认落在 `--registry` 目录，与注册表同根；调用方不传
  lifecycle 时不做补偿。
