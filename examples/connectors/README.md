# 连接器示例

三份可直接导入的 OpenAPI 3.0 文档，覆盖常见的工单、协作与代码托管系统。它们只描述
接口形状与治理元数据，不含任何密钥。操作上的 `x-risk-level` / `x-data-classes` 会
变成工具的风险等级与数据分级；连接器自身的风险是**下限**，导入器把连接器定为 L2，
所以标记 L1 的读操作在工具目录里也是 L2，L3 的写操作需要审批与幂等键。

| 文件 | 连接器 id | 工具（导入后的实际风险） |
| --- | --- | --- |
| `github-issues.json` | `github` | `github.listIssues`（L2）、`github.createIssue`（L3，审批）、`github.createIssueComment`（L2，写） |
| `jira-issues.json` | `jira` | `jira.searchIssues`（L2）、`jira.createIssue`（L3，审批）、`jira.transitionIssue`（L3，审批） |
| `slack-messages.json` | `slack` | `slack.listChannels`（L2）、`slack.postMessage`（L3，审批）、`slack.inviteToChannel`（L2，写） |

L2 写操作（`github.createIssueComment`、`slack.inviteToChannel`）不要求人工审批，但
因为它们标记了 `write`，调用方仍需带幂等键。审批只由 L3/L4 或显式
`requires_approval` 触发。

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
- 写操作的风险以表里的实际等级为准；L3 调用方必须带审批结果与幂等键，L2 写操作仍需
  幂等键。
- 仓库里的文档只用于演示与测试；不要把真实令牌写进这些文件。
