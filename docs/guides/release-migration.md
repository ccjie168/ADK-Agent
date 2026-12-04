# 把控制台与单 agent 运行时迁移到按 release 启动（ADR-0057、ADR-0058）

本手册先讲控制台（ADR-0057），再讲单 agent 运行时 `serve`/`serve-a2a`
（ADR-0058）。v1 覆盖控制台治理面与单 agent 入口；`serve-many`、触发器、
任务服务、工具/模型网关、注册表与审计服务不在 release 钉内，模型提供方记录
也不在钉内。

## 前置条件

- 注册表（`--registry`/`--registry-url`）、工件存储（`--artifact-dir`/
  `ARTIFACT_URL`）与工件/构建信任键（`--artifact-keys`/`--builder-keys` 或
  `ADK_ARTIFACT_KEYS`/`ADK_BUILDER_KEYS`）。
- release store：`--releases-dir DIR` 或 `--release-db URL`
  （`RELEASE_DATABASE_URL`）。
- 控制台当前使用的策略文件（如启用 RBAC）与工具/连接器来源
  （`--tool-catalog`、`--connectors-dir`/`--registry-url`）。
- 若钉默认模型：模型 store（`--model-config-dir`/`--model-config-db`）或设置
  `ADK_AGENT_MODEL`。

## 1. 发布 release

先发布 agent（带工件），再发布 release：

```bash
adk-agent releases publish \
  --tenant local --id billing --version 1 \
  --agent-ref local/billing-bot@1.0.0 \
  --policy ./policy.json \
  --tool-catalog ./tools.json \
  --connectors-dir ./connectors \
  --model-config-dir ./model-config \
  --registry ./registry \
  --artifact-dir ./artifacts \
  --artifact-keys ./artifact-keys.json \
  --builder-keys ./builder-keys.json \
  --releases-dir ./releases \
  --key ./release.pem --key-id release-1
```

不带策略时用 `--no-policy`；不钉模型时用 `--no-model-pin`。发布成功输出
`published local/billing@1 <digest>`。

## 2. 校验

```bash
adk-agent releases verify \
  --tenant local --id billing --version 1 \
  --agent-ref local/billing-bot@1.0.0 \
  --policy ./policy.json \
  --tool-catalog ./tools.json \
  --connectors-dir ./connectors \
  --model-config-dir ./model-config \
  --registry ./registry \
  --artifact-dir ./artifacts \
  --artifact-keys ./artifact-keys.json \
  --builder-keys ./builder-keys.json \
  --releases-dir ./releases
```

无漂移时输出 `release verified local/billing@1` 并退出 0；否则逐行打印
`release_mismatch`/`release_model_mismatch`/`release_policy_mismatch`/
`release_tools_mismatch` 等并退出 1。

## 3. 用 release 启动控制台（观察期）

```bash
adk-agent console \
  --release-ref local/billing@1 \
  --releases-dir ./releases \
  --policy ./policy.json \
  --registry ./registry \
  --artifact-dir ./artifacts \
  --artifact-keys ./artifact-keys.json \
  --builder-keys ./builder-keys.json \
  --tool-catalog ./tools.json \
  --connectors-dir ./connectors \
  --model-config-dir ./model-config
```

- 不要同时给 `--agents`/`--agent-ref`。
- 启动成功后：
  - `PUT /api/model-config` 只接受与所有已钉模型相同的值（否则 409
    `release_model_locked`）；
  - `PUT /api/policy` 只接受与已钉 `policy_digest` 相同的策略（否则 409
    `release_policy_locked`）；
  - 市场/按需加载只接受已被钉住的 `tenant/id@version`（否则 403
    `release_pinned`；digest 不符 409 `release_mismatch`）。
- 启动失败不会注册任何 agent，也不会开放聊天。常见错误码：
  `release_store_unavailable`/`release_not_found`/`release_invalid`/
  `release_untrusted`/`release_model_conflict`/`release_policy_conflict`/
  `release_duplicate_agent`/`release_mismatch`/`release_model_unavailable`/
  `release_model_mismatch`/`release_policy_mismatch`/
  `release_tools_unavailable`/`release_tools_mismatch`。

## 4. 打开强制模式

观察期确认聊天、审批与审计都正常后，加 `--require-release`：

```bash
adk-agent console --require-release --release-ref local/billing@1 ...
```

没有 `--release-ref`，或同时给了 `--agents`/`--agent-ref`/`--oidc-config`，控制台
退出 1 `release_invalid`。OIDC 多租户控制台不支持 release ref。

## 5. 用 release 启动单 agent 运行时

单 agent 入口 `serve`（MCP）与 `serve-a2a` 可以用同一条已签名记录启动。
观察期同样建议先不带 `--require-release`。

```bash
adk-agent serve \
  --release-ref local/billing@1 \
  --agent-ref local/billing-bot@1.0.0 \
  --releases-dir ./releases \
  --registry ./registry \
  --artifact-dir ./artifacts \
  --artifact-keys ./artifact-keys.json \
  --builder-keys ./builder-keys.json \
  --model-config-dir ./model-config \
  --transport streamable-http
```

`serve-a2a` 把 `--transport` 换成 A2A 的既有参数（`--rpc-path`、`--host`、
`--port` 等），其余 release 参数相同：

```bash
adk-agent serve-a2a \
  --release-ref local/billing@1 \
  --agent-ref local/billing-bot@1.0.0 \
  --releases-dir ./releases \
  --registry ./registry \
  --artifact-dir ./artifacts \
  --artifact-keys ./artifact-keys.json \
  --builder-keys ./builder-keys.json \
  --model-config-dir ./model-config
```

规则：

- 恰好一个 `--release-ref`，且必须同时给 `--agent-ref`；`--agent` 与 `serve` 的
  `--config` 与 release 互斥，同时给退出 1 `release_invalid`。
- `release.tenant` 必须等于 `--agent-ref` 的租户段，记录的 `agent_ref.id`/
  `version` 必须等于 `--agent-ref` 的 id/version；不一致退出 1
  `release_invalid`。
- 启动顺序固定：读记录、重算摘要、按 `record.key_id` 验签 → 若给出模型 store，
  读取并 `set_default_model`，再比对默认模型 → `--agent-sandbox` 安装 →
  生命周期与注册表摘要/工件摘要比对 → 工件与构建信任 → 加载。
- 模型钉只钉默认模型。agent 代码显式声明模型时不会被覆盖；这是已知的弱保证。
  `release.model` 为 null 时跳过比对。
- OIDC `serve` 可以使用 release：每个进程只服务这一条记录。release 的租户只表示
  记录出处，调用方授权仍由 token 的租户 claim 决定；v1 不做按调用方切换 release。
- 启动失败退出 1，不加载 agent。常见错误码：
  `release_store_unavailable`/`release_not_found`/`release_invalid`/
  `release_untrusted`/`release_mismatch`/`release_model_unavailable`/
  `release_model_mismatch`。退役版本按 `release_not_found` 处理。
- 成功启动与记录读入后的失败都会写 `release.load` 审计；记录读入前失败（例如
  未配置 store）不写。
- release 的 `policy`/`tools`/`connectors` 快照只由控制台消费，运行时不读取；
  工具守卫仍按 manifest 的 `tool_grants` 执行。

启动成功后要强制“必须按 release 启动”，加 `--require-release`：

```bash
adk-agent serve --require-release --release-ref local/billing@1 \
  --agent-ref local/billing-bot@1.0.0 ...
```

没有 `--release-ref` 或 `--agent-ref`，或给了 `--agent`/`--config`，退出 1
`release_invalid`。与控制台不同，运行时的 `--require-release` 允许 OIDC。

以下服务明确不接受 release 参数，给了任一个退出 1 `release_invalid`：
`serve-many`、`serve-triggers`、`serve-tasks`、`serve-tool-gateway`、
`serve-model-gateway`、`serve-registry`、`serve-audit`。它们的工具面或 agent 集合
与单条记录不是一一对应，按 release 校验会制造假安全。`serve-tasks` 的
`--agent`/`--tasks-dir` 是 argparse 必需参数，会先于拒绝检查报错。

## 回滚

控制台：去掉 `--require-release` 与 `--release-ref`，恢复原来的
`--agents`/`--agent-ref` 启动方式即可；release store 与已发布记录不需要回滚。
已写入的策略/模型在观察期内受锁保护，回滚后恢复原有可编辑行为。

运行时：去掉 `--release-ref`/`--require-release`，恢复 `--agent`、`--config` 或
`--agent-ref` 启动方式。进程重启即可生效，没有热更新入口。

## 多副本

所有副本必须使用相同的 `--release-ref`、store、注册表、工件与信任键；控制台还要
使用相同的策略文件与工具/连接器来源，运行时还要使用相同的模型 store。release
store 用共享 Postgres，文件目录不跨主机共享。

## v1 已知边界

- 函数/静态工具的实现代码字节不在钉内，改代码不改目录元数据不会被检测。
- 模型提供方记录（地址与密钥引用）不在钉内；只钉默认模型字符串。agent 显式
  声明的模型优先于默认模型钉。
- `serve` 与 `serve-a2a` 只钉一个 agent；`serve-many`、`serve-triggers`、
  `serve-tasks`、`serve-tool-gateway`、`serve-model-gateway`、`serve-registry`
  与 `serve-audit` 不在钉内。
- 运行时只在启动时校验，没有热更新入口；更换 release 需要重启进程。
- OIDC 控制台、多租户控制台、release 面板与自动发布不在 v1。
