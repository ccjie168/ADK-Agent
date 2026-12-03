# 把控制台迁移到按 release 启动（ADR-0057）

本手册适用于静态 token 或未鉴权的单租户控制台。v1 只覆盖控制台治理面：
`serve*`、`serve-tool-gateway` 与模型提供方记录不在 release 钉内。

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

## 回滚

去掉 `--require-release` 与 `--release-ref`，恢复原来的 `--agents`/`--agent-ref`
启动方式即可；release store 与已发布记录不需要回滚。已写入的策略/模型在观察期内
受锁保护，回滚后恢复原有可编辑行为。

## 多副本

所有副本必须使用相同的 `--release-ref`、store、注册表、工件与信任键、策略文件与
工具/连接器来源；release store 用共享 Postgres，文件目录不跨主机共享。

## v1 已知边界

- 函数/静态工具的实现代码字节不在钉内，改代码不改目录元数据不会被检测。
- 模型提供方记录（地址与密钥引用）不在钉内；只钉默认模型字符串。
- `serve*` 与工具网关不校验 release；运行时服务的 release 钉另开 ADR。
- OIDC 控制台、多租户、release 面板与自动发布不在 v1。
