# 连接器示例

三份可直接导入的 OpenAPI 3.0 文档，覆盖常见的工单、协作与代码托管系统。它们只描述
接口形状与治理元数据，不含任何密钥；真实调用需要你在自己的租户里登记

    secret://local/<name>

引用并配好对应令牌。操作上的 `x-risk-level` / `x-data-classes` 会变成工具的风险等级
与数据分级：L3/L4 走审批与幂等键，连接器自身的风险是下限。

| 文件 | 连接器 id | 工具 | 说明 |
| --- | --- | --- | --- |
| `github-issues.json` | `github` | `github.listIssues`（L1）、`github.createIssue`（L3）、`github.createIssueComment`（L2） | GitHub Issues 子集 |
| `jira-issues.json` | `jira` | `jira.searchIssues`（L1）、`jira.createIssue`（L3）、`jira.transitionIssue`（L3） | Jira Cloud 搜索、建单与流转 |
| `slack-messages.json` | `slack` | `slack.listChannels`（L1）、`slack.postMessage`（L3）、`slack.inviteToChannel`（L2） | Slack Web API 子集 |

## 导入

先登记凭据引用（值从 stdin 进密钥后端，不落仓库），再导入文档：

```bash
adk-agent credentials register --tenant local --id github-token \
  --secret-ref secret://local/github-token \
  --credentials-dir data/credentials --secret-stdin

adk-agent connectors import-openapi \
  --spec examples/connectors/github-issues.json \
  --connector-id github \
  --connectors-dir data/connectors \
  --tool-catalog data/tool-catalog.json
```

Jira 的域名因租户而异，用 `--base-url` 覆盖 `servers[0].url`：

```bash
adk-agent connectors import-openapi \
  --spec examples/connectors/jira-issues.json \
  --connector-id jira \
  --base-url https://acme.atlassian.net \
  --connectors-dir data/connectors
```

导入的连接器默认启用。工具网关启动时带上同一个目录与凭据目录：

```bash
adk-agent serve-tool-gateway \
  --connectors-dir data/connectors \
  --credentials-dir data/credentials \
  --connector-tenant local
```

## 注意

- 这些文档只覆盖示例用到的路径；真实系统还有分页、限流与错误码，生产接入前请按官方
  API 文档核对并补充 `x-risk-level` / `x-data-classes`。
- `github.createIssue`、`jira.createIssue`、`jira.transitionIssue`、`slack.postMessage`
  是写操作，风险 L3，调用方必须带审批结果与幂等键。
- 仓库里的文档只用于演示与测试；不要把真实令牌写进这些文件。
