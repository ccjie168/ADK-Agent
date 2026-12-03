# ADR-0058 运行时服务的 release 钉（Proposed）

状态: Proposed
日期: 2026-12-04
依赖: ADR-0044（工件信任）、ADR-0057（配置发布记录与控制台 v1）

## 背景

ADR-0057 的 v1 只覆盖控制台治理面：`ConfigRelease` 记录、`releases` 命令与控制台
`--release-ref` 已经交付（SLICE-365 到 368）。当时明确把运行时服务的钉留给后续
ADR，理由是：

- `serve*` 与工具网关不拥有控制台的策略/工具目录来源；要求单个 release 约束它们
  实际服务的全部 agent 会产生假安全。
- `serve-tool-gateway` 按调用方的 `agent_ref` 动态解析 manifest，单条 release 只钉
  一个 agent 版本，覆盖不了网关的整个工具面。

现在需要界定“运行时服务能不能、以及在什么范围内按 release 启动”。本 ADR 只定义
v1 的范围与校验顺序，不改变 ADR-0057 已交付的控制台行为。

## 决策

### 1. 单 agent 运行时入口按 release 启动

`serve`（MCP）与 `serve-a2a` 在只服务一个 agent 时接受：

```
--release-ref TENANT/RELEASE_ID@VERSION
[--releases-dir DIR | --release-db URL]
--artifact-keys FILE | $ADK_ARTIFACT_KEYS
--builder-keys FILE | $ADK_BUILDER_KEYS
[--model-config-dir DIR | --model-config-db URL]
```

- 只能给一个 `--release-ref`（这两个命令本来就服务单个 agent；重复给退出 1
  `release_invalid`）。
- 必须同时给 `--agent-ref`，且它的 tenant/id/version 与
  `release.agent_ref` 完全一致；`digest`/`artifact_digest` 由 release 记录提供，
  启动时比较。`--agent` 文件与 `--release-ref` 互斥（退出 1 `release_invalid`）。
- 租户规则：release 的 tenant 必须等于 `--agent-ref` 的租户段。运行时服务只
  服务显式给出的一个 agent，不需要控制台 v1 的 `local` 限制（那条限制来自控制台
  的单租户 RBAC 面）；多租户 OIDC `serve` 也只用同一条进程级 release。
- 启动顺序：
  1. 读 release store，校验租户段与 `--agent-ref` 一致、重算 `release_digest`、
     用 `--artifact-keys` 按 `key_id` 验签；失败
     `release_store_unavailable`/`release_not_found`/`release_invalid`/
     `release_untrusted`。
  2. 模型 store（若给出）读取并 `set_default_model`，比较
     `effective_default_model()` 与 `release.model`；不同
     `release_model_mismatch`，读取失败 `release_model_unavailable`。这一步必须在
     任何 agent 工件导入或沙箱构建之前。
  3. 按 `tenant/id/version` 取注册表记录（文件后端 `list` 匹配，HTTP 后端路径
     `get`），比较 `record.digest`/`artifact.digest` 与 release；缺失
     `release_not_found`，不同 `release_mismatch`。
  4. 按 ADR-0044 验证工件发布签名与 `in_process` 构建签名，再加载；信任或字节
     失败 `release_untrusted`。
- 成功后进程持有 `ReleaseBinding`（模型钉、agent 引用），服务运行期间不再改变
  agent 版本与默认模型。没有运行时热更新入口，因此不需要锁。
- 审计：启动成功写 `release.load`（`target` 为 `<tenant>/<release_id>@<version>`，
  `args_hash` 覆盖整份记录）；失败不启动、不写 ok 事件。
- `--require-release` 与 `console` 同义：没有 `--release-ref` 或与其他 agent
  来源同给退出 1 `release_invalid`。

### 2. 不支持的服务明确拒绝

`serve-many`、`serve-triggers` 与 `serve-tool-gateway` 在 v1 不接受
`--release-ref`/`--require-release`，给了退出 1 `release_invalid`，并在错误里说明
“this service does not support release pinning in v1”。原因：

- `serve-many` 服务一组 agent，单条 release 覆盖不了全部；需要 per-agent 的
  release 映射，留后续 ADR。
- `serve-triggers` 的 agent 由触发器记录固定，且一个进程服务多个触发器；单条
  release 与触发器集合没有一一对应。
- `serve-tool-gateway` 的工具面来自 `--tools`/连接器/MCP/插件，单条 agent release
  不能约束它；把 release 的工具钉当作网关校验会制造假安全。网关的 release 钉需要
  单独定义“网关级 release 集合”，另开 ADR。
- `serve-model-gateway`、`serve-registry`、`serve-audit` 同样不接受 release 参数：
  前两者分别按请求/注册表解析模型策略与提供工件，不加载 agent；`serve-audit` 是
  审计查询面。它们与 `serve-many`/`serve-triggers`/`serve-tool-gateway` 一样在
  v1 明确拒绝 `--release-ref` 并用 `release_invalid` 说明。

### 3. 明确不钉的边界

- 运行时服务不会因为 release 而额外执行控制台的策略或工具授权；RBAC 仍在控制台，
  工具执行仍在工具网关。
- release 的 `policy`/`tools`/`connectors` 快照只用于控制台；`serve*` 不读取也不
  比对它们。
- 模型钉是“默认模型”钉：agent 代码显式声明模型时不会被覆盖；启动比较的是
  `effective_default_model()`，与 ADR-0057 §3 一致。（这是已知的弱保证，记录在
  证据与手册里。）
- 函数工具实现字节、模型提供方记录与插件不在钉内（沿用 ADR-0057）。

### 4. 错误码

复用 `release_not_found`、`release_invalid`、`release_untrusted`、
`release_mismatch`、`release_model_unavailable`、`release_model_mismatch`、
`release_store_unavailable`。不新增错误码；不支持的服务用
`release_invalid` + 固定说明。

## 后果

- 单 agent 运行时可以从同一条已签名记录启动，模型默认与 agent/工件版本被固定。
- 多 agent 服务与工具网关仍不受 release 保护；部署方需要知道这个边界，迁移手册
  必须写明。
- 控制台与单 agent 服务共用 release store、签名密钥与信任键，运维面一致。

## 备选方案

1. **所有服务一起钉**：被否，单条 release 无法约束多 agent/网关，属于假安全。
2. **只钉工具网关**：被否，网关的工具面与 agent 的 `tool_grants` 是多对多关系，
   需要新的“网关 release 集合”模型。
3. **只做文档不实现**：被否，用户要求运行时也具备可验证的钉。

## 切片

1. SLICE-369：`serve`/`serve-a2a` 的 `--release-ref`/`--require-release`、启动
   校验与模型钉、`release.load` 审计、错误码与测试；`serve-many`/
   `serve-triggers`/`serve-tool-gateway` 显式拒绝。
2. SLICE-370：更新 `docs/guides/release-migration.md` 与 `cli.md`，补运行时一节
   与回滚说明（可与 369 合并为一个切片，视改动量而定）。

## 待用户确认

- 接受 v1 仅覆盖 `serve`/`serve-a2a`，明确拒绝多 agent 服务与工具网关。
- 接受模型钉只钉默认模型、不覆盖 agent 显式声明的模型。
- 接受 release 的 policy/tools 快照不进入运行时服务。
