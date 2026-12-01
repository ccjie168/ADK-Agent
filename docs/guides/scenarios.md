# 场景手册：从模板到试运行

本手册把一个场景从仓库模板装进租户，直到在控制台里试运行并查到审计记录。仓库内置
五个模板，模板在 `templates/scenarios/`，不含任何密钥：

| 模板 id | 场景 | 需要审批的步骤 |
| --- | --- | --- |
| `support-ticket` | 客服工单处理 | `reply` |
| `contract-review` | 合同审阅 | `publish` |
| `expense-approval` | 费用报销审核 | `payout` |
| `employee-onboarding` | 员工入职办理 | `provision` |
| `procurement-quote` | 采购询价与定标 | `award` |

`examples/connectors/` 另有 GitHub、Jira 与 Slack 的 OpenAPI 示例，见
`examples/connectors/README.md`。

## 0. 准备

一次性的准备项：

- 发布密钥与构建密钥（Ed25519 PEM）。生成办法见
  `docs/guides/compose-signing.md`；`in_process` 工件必须带构建签名。
- 五个目录：注册表、工件、连接器、术语、场景记录（下面用 `data/` 下的子目录），
  以及供网关读取的凭据目录 `data/credentials`。
- 审计文件（可选）：`--audit-file data/audit.jsonl`，控制台的审计页也读它。

## 1. 看有哪些场景

```bash
adk-agent scenario list --templates-dir templates/scenarios
```

输出 `{"scenarios": [...]}`，每项有 `id`、`version`、`title`、`audience`、`agents`、
`connectors`、`approvals`。业务用户也可以直接看控制台的「场景」页（见第 4 步）。

## 2. 实例化

```bash
adk-agent scenario instantiate support-ticket \
  --tenant acme \
  --templates-dir templates/scenarios \
  --registry data/registry \
  --artifact-dir data/artifacts \
  --key keys/publisher.pem --key-id publisher-1 \
  --builder-key keys/builder.pem --builder-key-id builder-1 \
  --connectors-dir data/connectors \
  --terminology-dir data/terminology \
  --scenarios-dir data/scenarios \
  --audit-file data/audit.jsonl
```

它依次：登记连接器占位（`enabled=false`、全局 `tenant=null`、只留 `secret://` 引用）、
导入术语表、用 compose 发布模板里的 agent、写一条租户级实例化记录、发一条
`scenario.instantiated` 审计（`template_id` 是模板 id）。重复执行是幂等的：已有记录
直接返回，不重复发布或审计。

合同审阅模板的连接器来自仓库里的 OpenAPI 文档
（`templates/scenarios/openapi/contract-review.json`）：实例化时按 `operationId` 展开成
`contract-store.list` / `contract-store.create` / `contract-store.get` 三个工具，
风险与分级取文档里的 `x-risk-level` / `x-data-classes`。

## 3. 连接器未就绪怎么办

占位登记后，控制台的「场景」页会把依赖的外部系统标成：

- **待填密钥**（`pending`）：占位已登记但未启用；
- **未登记**（`missing`）：还没有这个连接器；
- **已就绪**（`ready`）：连接器已启用。

填密钥并启用的顺序：

1. 在凭据存储里登记引用（值只进密钥后端，不进仓库）。连接器是平台级对象，
   `secret://` 的**租户段**必须等于登记的 `--tenant`，也要等于工具网关的
   `--connector-tenant`（默认 `local`）。模板里的引用就是 `secret://local/...`：

   ```bash
   adk-agent credentials register --tenant local --id ticket-system-token \
     --secret-ref secret://local/ticket-system-token \
     --credentials-dir data/credentials --secret-stdin
   ```

   引用名必须与模板的 `auth_ref` 完全一致。`--secret-stdin` 需要配置好密钥后端
   （`ADK_SECRET_KEKS` 或 Vault，见 `docs/guides/operations.md`）。

2. 启用占位：

   ```bash
   adk-agent connectors enable \
     --connectors-dir data/connectors \
     --id ticket-system \
     --auth-ref secret://local/ticket-system-token
   ```

   `--auth-ref` 必须是 `secret://` 引用，否则退出 1。已经启用的连接器再执行会原样
   返回，不会改写引用（轮换凭据另走 `credentials` 流程）。`--registry-url` 的注册表
   服务没有启用端点，命令会提示改用 `--connectors-dir`。

3. 让工具网关加载新工具（启用后重启或重新加载网关）：

   ```bash
   adk-agent serve-tool-gateway --connectors-dir data/connectors \
     --connector-tenant local --credentials-dir data/credentials ...
   ```

   `--connector-tenant` 要与 `secret://` 的租户段一致，否则密钥解析会报
   「belongs to another tenant」。

没有启用连接器时场景仍能安装与试运行：agent 与计划照常工作，只是相关工具不可用；
就绪状态会一直显示「待填密钥」。

## 4. 控制台：试运行与查看记录

```bash
adk-agent console --agents examples/minimal/agent.py --ui vue \
  --scenarios-dir data/scenarios --scenarios-templates-dir templates/scenarios \
  --connectors-dir data/connectors --terminology-dir data/terminology \
  --registry data/registry --artifact-dir data/artifacts \
  --compose-key keys/publisher.pem --compose-key-id publisher-1 \
  --compose-builder-key keys/builder.pem --compose-builder-key-id builder-1 \
  --audit-file data/audit.jsonl
```

控制台与网关都要过 HTTP 鉴权：loopback 演示加 `--allow-unauthenticated`，正式环境
用 `--auth-token-env` 指向保存 bearer token 的环境变量（默认 `ADK_MCP_AUTH_TOKEN`）。

打开 `http://127.0.0.1:8000/#/scenarios`：

- 每张卡写着这个场景解决什么问题、谁会收到、哪些步骤需要审批、依赖的外部系统是否
  就绪。
- 「一键安装」只对有 `registry.compose` 的角色显示；服务端同样检查。
- 「试运行」跳到 `/chat?agent=<agent>&text=<示例输入>`，输入框预填示例；审批照常
  走对话页的审批流程，不绕过。
- 「查看记录」跳到 `/audit?template=<场景 id>`，只显示该模板的审计事件。

控制台需要 `--scenarios-dir`；模板目录缺省是 `templates/scenarios`。只读角色能看
场景文案与就绪状态，但看不到安装与记录按钮。

## 5. 五分钟演示

不想配注册表、密钥与外部系统时，一条命令起一个只监听回环地址的演示控制台：

```bash
adk-agent demo
```

它在临时目录里生成注册表、工件、连接器、术语、场景记录与审计，起一个 mock 外部
系统，装好「客服工单处理」与「合同审阅」两个场景并写好演示凭据，然后打印：

- 地址 `http://127.0.0.1:8000/` 与登录令牌 `demo-token`；
- 三个步骤：登录，场景页点「开始使用」，点「开始对话」。

常用参数：

| 参数 | 说明 |
| --- | --- |
| `--dir` | 演示数据目录；缺省用临时目录 |
| `--port` | 控制台端口，缺省 8000 |
| `--host` | 绑定地址，只接受 `127.0.0.1`、`localhost`、`::1` |
| `--no-serve` | 只准备数据并打印地址与步骤，用于自动化验证 |

`Ctrl+C` 停止。演示数据不会自动删除：用 `--dir` 指定目录时可以复用或手工删除；
目录里的 `kek.json` 是演示用密钥，不要放真实密钥。演示对话由进程内的模拟模型回复，
不调用任何外部模型或外部系统。演示只在本机回环地址监听，不要通过隧道或反向代理
暴露出去。

## 6. 排错

| 现象 | 原因与处理 |
| --- | --- |
| `scenario failed: template ... is invalid` | 模板不符合契约（缺字段、`auth_ref` 不是 `secret://`、工具不是 compose 能授予的）。对照 `docs/contracts/scenarios.md`。 |
| `scenario failed: connector ... already has a different definition` | 同 id 连接器已存在且定义不同。改模板 id 或清理已有连接器。 |
| `scenario failed: ... is retired` | 该版本在之前一次部分失败后被退役（终态）。提升模板版本，或手工清掉该版本的生命周期状态文件。 |
| 控制台「未登记」 | 还没登记连接器；先实例化一次，或按第 3 步启用。 |
| 控制台「待填密钥」 | 占位未启用：按第 3 步登记凭据并 `connectors enable`。 |
| `/api/scenarios` 404 `scenarios_not_configured` | 控制台没带 `--scenarios-dir`。 |
| 实例化 409 `scenario_conflict` | 同版本已退役；见上。 |
| 实例化 503 `scenario_instantiate_failed` | 补偿也失败了，检查日志与存储权限。 |

## 7. 业务用户看到什么

侧栏分「业务」与「管理」两区。业务区固定为场景、对话、审批、记录（审计）；管理区
才出现注册表、运行、工具、连接器、凭据、策略、角色等入口，并且每个入口仍按能力隐藏。
总览目前还是管理区的运维视图，ADR-0051 会把它改成业务视图后移入业务区。

只想给业务同事这些入口时，授予内置只读角色 `business`：

```
adk-agent console ... --role-store-dir data/roles
```

启动时 console 会把 `business` 幂等写进角色 store（能力为 `chat.run`、`runs.read`、
`sessions.read`、`approvals.read`、`audit.read`，没有写能力），再用角色/用户管理接口
把它绑到对应用户。业务用户看不到安装、填密钥与管理面板；需要时由管理员操作。

无权访问的页面会显示「无访问权限：需要 <能力> 能力，向管理员申请。」，不会再出现
只说「无访问权限」的空白页。

## 8. 限制

- 实例化只用文件后端；远程注册表服务的实例化不在当前范围。
- 连接器占位是全局的（连接器 id 与工具名本来就是全局命名空间），一次启用对引用它的
  所有租户生效。
- 部分发布失败后退役的版本不能自动恢复，只能提升模板版本。
- 查看记录按审计页当前拉取的窗口过滤（默认 100 条），更早的记录用审计服务查询。
