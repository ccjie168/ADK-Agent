# 连接器示例

六份可直接导入的 OpenAPI 3.0 文档，覆盖常见的工单、协作、代码托管与企业系统。它们只
描述接口形状与治理元数据，不含任何密钥。操作上的 `x-risk-level` / `x-data-classes` 会
变成工具的风险等级与数据分级；连接器自身的风险是**下限**，导入器把连接器定为 L2，
所以标记 L1 的读操作在工具目录里也是 L2，L3 的写操作需要审批与幂等键。

前三份是公开 API 的可用子集；`sap-purchase-orders`、`manhattan-inventory` 与
`mes-work-orders` 是**示意规格**，不是厂商认证的接口定义。SAP S/4HANA 的部分 API
有公开的 OpenAPI/OData 元数据，Manhattan 与 MES 的完整文档在客户门户或按厂商而定，
生产接入前请用官方文档替换或核对。

| 文件 | 连接器 id | 工具（导入后的实际风险） |
| --- | --- | --- |
| `github-issues.json` | `github` | `github.listIssues`（L2）、`github.createIssue`（L3，审批）、`github.createIssueComment`（L2，写） |
| `jira-issues.json` | `jira` | `jira.searchIssues`（L2）、`jira.createIssue`（L3，审批）、`jira.transitionIssue`（L3，审批） |
| `slack-messages.json` | `slack` | `slack.listChannels`（L2）、`slack.postMessage`（L3，审批）、`slack.inviteToChannel`（L2，写） |
| `sap-purchase-orders.json`（示意） | `sap` | `sap.listPurchaseOrders`（L2）、`sap.getPurchaseOrder`（L2）、`sap.createPurchaseOrder`（L3，审批，含 `confidential`）、`sap.updatePurchaseOrder`（L3，审批，含 `confidential`） |
| `manhattan-inventory.json`（示意） | `manhattan` | `manhattan.listInventory`（L2）、`manhattan.getShipment`（L2）、`manhattan.confirmShipment`（L3，审批） |
| `mes-work-orders.json`（示意） | `mes` | `mes.listWorkOrders`（L2）、`mes.getWorkOrder`（L2）、`mes.reportProduction`（L3，审批） |

L2 写操作（`github.createIssueComment`、`slack.inviteToChannel`）不要求人工审批，但
因为它们标记了 `write`，调用方仍需带幂等键。审批只由 L3/L4 或显式
`requires_approval` 触发。

## MCP 连接器示例

MCP 走自己的开放标准，不使用 OpenAPI 文档。`mcp-http.json` 与 `mcp-stdio.json` 是
两份 `ConnectorSpec` 记录参考，不能直接 import；用 `connectors register` 登记同样
的字段：

```bash
# HTTP MCP：base_url 是服务器地址，auth_ref 作为 Bearer 头发送
adk-agent connectors register --kind mcp --id mcp-support \
  --tenant local \
  --base-url https://mcp.example.internal/mcp \
  --mcp-transport http --data-classes internal --risk-level L2 \
  --auth-ref secret://local/mcp-support-token \
  --connectors-dir data/connectors

# stdio MCP：本地子进程，等同本地代码执行；网关必须显式放行命令
adk-agent connectors register --kind mcp --id mcp-files \
  --base-url stdio://files --mcp-transport stdio \
  --mcp-command npx \
  --mcp-args='-y,@modelcontextprotocol/server-filesystem,/srv/adk-data' \
  --data-classes confidential --risk-level L3 --connectors-dir data/connectors
```

- 工具在网关启动（`serve-tool-gateway`）时通过 `list_tools` 发现，名字是
  `<connector-id>.<tool>`；工具目录在此之前看不到它们。
- MCP 工具一律按写操作处理，调用需要幂等键；连接器风险为 L3/L4 时还需要审批。
- stdio 连接器只有在网关启动参数里显式给了 `--mcp-allow-command npx` 时才会启动；
  缺省白名单为空，任何 stdio 服务器都不会运行。
- `mcp-http.json` 里的 `auth_ref` 只是引用，不含密钥；真实令牌由部署环境注入。

控制台的连接器页会列出这些示例（`GET /api/connector-examples`）：OpenAPI 示例可以
先预览工具、风险与数据分级，再一键导入；MCP 示例可以把字段填入登记表单（ADR-0056）。
控制台登记 stdio 需要启动参数双重放行，且表单固定 L3 并要求显式确认：

```bash
adk-agent console --agents examples/minimal/agent.py \
  --connectors-dir data/connectors \
  --allow-mcp-stdio --mcp-allow-command npx
```

`--mcp-allow-command` 只放行登记；真正启动 stdio 服务器仍由
`serve-tool-gateway --mcp-allow-command npx` 决定。HTTP MCP 不需要这两个参数。

## 导入并绑定凭据

`connectors import-openapi` 只导入文档，**不会**设置 `auth_ref`；导入的连接器默认
启用但没有令牌引用。要让它真正带上 `Authorization`，需要先登记引用，再先停用、后
用 `--auth-ref` 重新启用（对已启用的连接器执行 `enable` 会原样返回，不改写引用）：

```bash
adk-agent credentials register --tenant local --id github-token \
  --secret-ref secret://local/github-token \
  --credentials-dir data/credentials --secret-stdin

adk-agent connectors import-openapi \
  --spec examples/connectors/github-issues.json \
  --connector-id github \
  --connectors-dir data/connectors \
  --tool-catalog data/tool-catalog.json

adk-agent connectors disable --connectors-dir data/connectors --id github
adk-agent connectors enable --connectors-dir data/connectors --id github \
  --auth-ref secret://local/github-token
```

Jira 的域名因租户而异，用 `--base-url` 覆盖 `servers[0].url`；搜索走
`GET /rest/api/3/search/jql`（`/rest/api/3/search` 已被 Atlassian 下线，返回 410）：

```bash
adk-agent credentials register --tenant local --id jira-token \
  --secret-ref secret://local/jira-token \
  --credentials-dir data/credentials --secret-stdin

adk-agent connectors import-openapi \
  --spec examples/connectors/jira-issues.json \
  --connector-id jira \
  --base-url https://acme.atlassian.net \
  --connectors-dir data/connectors

adk-agent connectors disable --connectors-dir data/connectors --id jira
adk-agent connectors enable --connectors-dir data/connectors --id jira \
  --auth-ref secret://local/jira-token
```

工具网关启动时带上同一个目录与凭据目录：

```bash
adk-agent serve-tool-gateway \
  --connectors-dir data/connectors \
  --credentials-dir data/credentials \
  --connector-tenant local
```

## 注意

- 这些文档只覆盖示例用到的路径；真实系统还有分页、限流与错误码，生产接入前请按官方
  API 文档核对并补充 `x-risk-level` / `x-data-classes`。
- 三份企业系统示例是示意规格，路径、字段与服务器地址都不是厂商认证值；导入后先按
  真实域名用 `--base-url` 覆盖，再按官方文档核对风险等级与数据分级。
- SAP ECC 的 BAPI/IDoc/RFC、MES 常见的 OPC UA/B2MML 都不是 OpenAPI；接入这些接口
  需要适配层，属于新的连接器适配器，不在 OpenAPI 导入的范围内。
- 写操作的风险以表里的实际等级为准；L3 调用方必须带审批结果与幂等键，L2 写操作仍需
  幂等键。
- 仓库里的文档只用于演示与测试；不要把真实令牌写进这些文件。
