# ADR-0058 运行时服务的 release 钉

状态: Accepted（2026-12-04 用户确认）
日期: 2026-12-04
依赖: ADR-0044（工件信任）、ADR-0057（配置发布记录与控制台 v1）

## 背景

ADR-0057 的 v1 只覆盖控制台治理面；其 §12 明确把 `serve*` 与工具网关排除在 v1
之外，要求另开 ADR。SLICE-365 到 368 已交付记录、store、CLI 与控制台
`--release-ref`。现在需要界定“运行时服务能不能、以及在什么范围内按 release
启动”。

关键约束：单条 `ConfigRelease` 只钉一个 agent 版本。任何服务如果实际服务多个
agent 或一个独立于 agent 的工具面，用单条记录去“钉”它都会产生假安全。

## 决策

本 ADR 只覆盖单 agent 运行时入口；对多 agent 与网关类服务明确拒绝 release 参数。
ADR-0058 在 `serve`/`serve-a2a` 范围内取代 ADR-0057 §12 的“v1 不钉 serve*”。

### 1. 单 agent 运行时入口按 release 启动

`serve`（MCP）与 `serve-a2a` 接受：

```
--release-ref TENANT/RELEASE_ID@VERSION
[--releases-dir DIR | --release-db URL]
--agent-ref TENANT/ID@VERSION
--registry DIR | --registry-url URL
--artifact-dir DIR | $ARTIFACT_URL
--artifact-keys FILE | $ADK_ARTIFACT_KEYS
--builder-keys FILE | $ADK_BUILDER_KEYS
[--model-config-dir DIR | --model-config-db URL]
```

- 只能给一个 `--release-ref`；重复给退出 1 `release_invalid`。
- 必须给 `--agent-ref`；`--config` 与 `--agent` 都和 `--release-ref` 互斥
  （退出 1 `release_invalid`）。原因是 `serve` 的 `--config` 优先级最高，不显式
  拒绝会静默服务配置里的 agent，绕过 release。
- 匹配规则（`AgentRef` 没有 tenant 字段，租户在 `ConfigRelease.tenant`）：
  - `release.tenant` 必须等于 `--agent-ref` 的租户段；
  - `release.agent_ref.id`/`version` 必须等于 `--agent-ref` 的 id/version；
  - `digest`/`artifact_digest` 由 release 记录提供，启动时与注册表记录比较，
    不接受调用方另行给出。
- **租户语义**：release 的租户是记录出处，不是调用方授权。静态 token 的 `serve`
  把调用方绑定到 `local`；OIDC `serve` 由 token 的租户 claim 授权。两者都只服务
  这一个显式 agent，进程级只有一条 release；v1 不做按调用方切换 release。
- 启动顺序：
  1. 读 release store，校验租户段与 `--agent-ref` 一致、重算
     `release_digest`、用 `--artifact-keys` 按 `record.key_id` 验签；失败
     `release_store_unavailable`/`release_not_found`/`release_invalid`/
     `release_untrusted`。
  2. 模型 store（若给出）读取并 `set_default_model`。`release.model` 为 null 时
     **跳过模型比对**（与 ADR-0057 §3 一致）；非空时比较
     `release.model.default_model` 与 `effective_default_model()`，不同
     `release_model_mismatch`，读取失败 `release_model_unavailable`。
  3. 按 `tenant/id/version` 取注册表记录并比较 `record.digest`/`artifact.digest`
     与 release；缺失 `release_not_found`、不同 `release_mismatch`、注册表读取
     失败 `release_store_unavailable`。保留既有生命周期检查：退役版本
     `release_not_found`，不启动。
  4. 按 ADR-0044 验证工件发布签名与 `in_process` 构建签名，再加载；信任、工件或
     字节失败 `release_untrusted`。
- **顺序硬要求**：模型 store 的读取与 `set_default_model` 必须在
  `_install_agent_sandbox`、任何 agent 工件导入与注册表加载之前完成。`serve`
  当前在源分派之前调用 `_install_agent_sandbox`，实现切片必须先重排这一调用。
- 成功后进程持有运行时 `ReleaseBinding`（模型钉与已钉 agent 引用）；v1 没有运行时
  热更新入口，因此不需要锁。
- `--require-release`（运行时版）：要求给出 `--release-ref` 与 `--agent-ref`；
  拒绝 `--agent`/`--config` 以及未来新增的文件型 agent 来源（退出 1
  `release_invalid`）。它**不**拒绝 `--agent-ref`（这与控制台版本不同，控制台的
  `--agent-ref` 是另一种 agent 来源），也不限制 OIDC。
- 审计：成功启动写 `release.load`（`target` 为
  `<tenant>/<release_id>@<version>`，`args_hash` 覆盖整份记录，`status="ok"`）。
  记录已加载后的校验失败写 `status="error"` 与固定 `error_code`；在读到记录之前
  就失败（例如 store 未配置）没有 `agent_ref`，不写 `release.load`，只退出 1。
- 模型钉是“默认模型”钉：agent 代码显式声明模型时不会被覆盖；启动比较的是
  `effective_default_model()`。这是已知的弱保证，写进边界与手册。

### 2. 不支持的服务明确拒绝

以下服务在 v1 不接受 `--release-ref`/`--require-release`，给了退出 1
`release_invalid`，错误里说明该服务在 v1 不支持 release 钉：

- `serve-many`：服务一组 agent，单条 release 覆盖不了全部；需要 per-agent 的
  release 映射（后续 ADR）。
- `serve-triggers`：一个进程服务多个触发器，每个触发器各自钉
  `agent_id`/`version`/`digest`，与单条 release 没有一一对应。
- `serve-tasks`：只接受 `--agent` 文件，不接受注册表 `--agent-ref`；v1 不为它
  增加 registry ref 与 release 组合。
- `serve-tool-gateway`：工具面来自 `--tools`/连接器/MCP/插件，并由调用方的
  `agent_ref` 逐请求解析；单条 agent release 不覆盖该集合，按 release 校验会制造
  假安全。网关级 release 集合另开 ADR。
- `serve-model-gateway`：按请求与注册表中的 agent 解析模型策略，不加载 agent。
- `serve-registry`：工件/注册表控制面，不加载 agent。
- `serve-audit`：审计写入与查询面（写入、链式校验与查询），不加载 agent。

### 3. 明确不钉的边界

- 运行时服务不因 release 而执行控制台的策略或按 release 的工具授权；RBAC 仍在
  控制台，工具网关仍按调用方 `agent_ref` 与 manifest grants 执行（`serve` 的
  进程内函数工具也仍按 manifest grants 守卫）。
- release 的 `policy`/`tools`/`connectors` 快照只用于控制台；`serve*` 不读取也不
  比对它们。
- 函数工具实现字节、模型提供方记录与插件不在钉内（沿用 ADR-0057）。

### 4. 错误码

复用 `release_not_found`、`release_invalid`、`release_untrusted`、
`release_mismatch`、`release_model_unavailable`、`release_model_mismatch`、
`release_store_unavailable`。不新增错误码；不支持的服务用 `release_invalid` +
固定说明。

## 后果

- 单 agent 运行时可以从同一条已签名记录启动，agent/工件版本与默认模型被固定。
- 多 agent 服务与网关类服务仍不受 release 保护；部署方必须知道这个边界，迁移
  手册要写明。
- 控制台与单 agent 服务共用 release store、签名密钥与信任键，运维面一致。
- 需要把现有控制台 release 辅助函数里硬编码的 `local` 租户参数化，并在
  `serve` 中把 `_install_agent_sandbox` 移到模型钉之后。

## 备选方案

1. **所有服务一起钉**：被否，单条 release 无法约束多 agent/网关，属于假安全。
2. **只钉工具网关**：被否，网关工具面与 agent grants 是多对多，需要网关级
   release 集合模型。
3. **只做文档不实现**：被否，用户要求运行时也具备可验证的钉。

## 切片

1. SLICE-369：`serve`/`serve-a2a` 的 `--release-ref`/`--require-release`、新增
   `--releases-dir`/`--release-db` 与模型 store 参数、重排
   `_install_agent_sandbox`、参数化控制台 release 辅助函数的租户、启动校验/
   模型钉/生命周期检查、`release.load` 审计与错误码；其余服务显式拒绝并测试。
   契约先改 `docs/contracts/cli.md`（`serve`/`serve-a2a` 签名与错误码）与
   `docs/contracts/release.md`（“v1 只由控制台消费”改为控制台 + 单 agent 运行时）。
2. SLICE-370：更新 `docs/guides/release-migration.md` 的运行时一节（含 OIDC
   租户语义、模型钉弱保证、被排除的服务与回滚），并在 `console.md`/`cli.md`
   交叉引用；如 369 的改动量允许，两者合并为一个切片。

## 用户确认（2026-12-04，全部接受）

- 接受 v1 只覆盖 `serve`/`serve-a2a`，其余服务明确拒绝。
- 接受 release 的 policy/tools 快照不进入运行时，模型钉只钉默认模型。
- 接受 OIDC `serve` 使用进程级单条 release，release 租户只表示记录出处。
- 接受本 ADR 在 `serve`/`serve-a2a` 范围内取代 ADR-0057 §12 的“v1 不钉 serve*”。
