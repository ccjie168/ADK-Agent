# ADR-0060 CLI 集成面：声明式 CLI 工具资产与受控执行（Accepted）

状态: Accepted
日期: 2026-12-09
确认: 2026-12-09（用户确认五点）；交付: SLICE-379–382（379 平台 `--json`、
      380 模型与静态认证、381 工具网关执行器、382 安装与目录 CI）
依赖: ADR-0008（工件与信任）、ADR-0013（连接器）、ADR-0029（风险分级）、
      ADR-0054（插件隔离）、ADR-0059（生态市场 v1）

## 背景

制造与 AIOps 现场有大量系统只暴露 CLI：`kubectl`、`docker`、`psql`、`ssh`、
`rsync`、`az`/`aws`、厂商运维工具。要求每个系统先提供 OpenAPI 或 MCP 服务，
集成成本高、周期长；把只读的 `get`/`describe`/`logs` 包成工具，往往当天就能
验证价值。

平台已有两处相关能力：

- `serve-tool-gateway` 执行工具，带策略、审批、幂等、审计与配额。
- MCP stdio 连接器可以启动命令（`mcp_command`/`mcp_args`，受
  `--mcp-allow-command` 约束）；控制台注册路径另有 L3 风险下限，CLI 注册与
  网关默认没有该下限，不能把它当作全局保证。

但市场 v1 只有声明式 HTTP/OpenAPI/MCP 资产，没有 CLI 资产；MCP stdio 要求
写一个 MCP 服务器，仍然偏重。另一方面，`adk-agent` 自身是控制面的脚本入口，
但输出与退出码尚未全部机器化，生态自动化只能人读输出。

结论：CLI 应该进入生态，但必须分成**平台 CLI 作为客户端**与**外部 CLI 作为
工具**两种能力，后者是代码执行面，必须按新的信任与执行模型设计。

## 决策

### 1. 两种 CLI 能力分开

- **客户端契约**：`adk-agent` 的所有命令提供机器可读输出与稳定退出码，供目录
  CI、离线导入与客户自动化使用。不需要新的信任模型。
- **工具资产**：市场新增 `kind: cli`，把受限命令模板装进工具网关执行。属于
  代码执行面，需要本 ADR 与后续切片实现。

v1 只支持**只读** CLI 工具；写操作、交互式 TUI、远程 shell 不做。

### 2. `kind: cli` 的包格式

CLI 包与现有市场包同构：`market.json` + 一个 `cli.json` 资产，签名、摘要、
路径与大小规则全部复用 ADR-0059。`market.json` 的 `kind` 增加 `cli`，`id`
仍为 `cli.<publisher>.<name>`。

`cli.json`：

```json
{
  "schema_version": 1,
  "command": "kubectl",
  "requires": {
    "binaries": [{"name": "kubectl", "version": ">=1.28,<2"}],
    "os": ["linux", "darwin", "windows"]
  },
  "subcommands": [
    {
      "name": "get",
      "args": {
        "resource": {"enum": ["pods", "deployments", "events"]},
        "name": {"type": "string", "pattern": "^[a-z0-9][a-z0-9.-]{0,62}$"}
      },
      "flags": [
        {"name": "--namespace", "value": {"pattern": "^[a-z0-9][a-z0-9-]{0,62}$"}}
      ],
      "read_only": true
    }
  ],
  "output": "json",
  "timeout_seconds": 20,
  "max_output_bytes": 1048576,
  "env": {"KUBE_TOKEN": "secret://local/kube-token"}
}
```

规则：

- `command` 只能是裸命令名或部署方允许的绝对路径；不解析 shell、不展开变量、
  不接受 `~`。
- `subcommands` 1–32 项，名称安全字符且唯一；每项必须 `read_only: true`。
- `args`/`flags` 使用受限 JSON Schema 子集：`enum`、`pattern`、`type`
  （`string`/`integer`/`boolean`），长度与字符集受限；不做自由格式字符串透传。
- `output` 取 `json` 或 `text`；`json` 时网关要求 stdout 可解析，解析失败按
  `cli_output_invalid`。
- `timeout_seconds` 1–120；`max_output_bytes` 64 KiB–4 MiB。
- `env` 只允许 `secret://` 引用，注入的是字符串值；变量名固定白名单，值不进
  argv、不进日志。需要文件形态的配置（如 kubeconfig）由部署方提供，不作为
  市场资产分发。
- `requires.binaries` 只声明，不分发二进制；安装只检查命令可解析与 OS 匹配；
  版本范围在网关启用工具时执行一次 `<command> --version` 检查（审计
  `cli.version_check`），失败即拒绝，可用 `--no-cli-version-check` 跳过。
- 不支持 shell 脚本、`sh -c`、管道、重定向、命令替换、`sudo`、安装器。

### 3. 执行模型

CLI 工具只在 `serve-tool-gateway` 中执行，控制台与 `serve` 不启动子进程。

- 工具 id：`<cli_id>.<subcommand>`；按 manifest 的 `tool_grants` 授权。
- 调用必须命中已声明子命令与参数 schema；未声明的一律拒绝
  （`cli_not_allowed`），不存在“透传模式”。
- 命令解析：启动时把 `command` 解析为绝对路径并固定；裸名只在部署方
  `--cli-path` 给出的目录里查找，不使用环境 `PATH`。Windows **只接受
  `.exe`**；`.cmd`/`.bat`/`.ps1`/`.com` 一律拒绝，因为操作系统会经系统 shell
  解释这些 shim，`shell=False` 不能阻止参数被 shell 重新解释。POSIX 允许内核
  直接 exec 的可执行文件。
- 用 `asyncio.create_subprocess_exec(*argv, shell=False)` 启动；`stdin` 关闭；
  工作目录固定在沙箱目录。argv 的项数与单项长度设上限，拒绝 NUL 与换行；
  flag 只由声明的 schema 生成，不支持透传。
- 环境不继承父进程：只提供 `SYSTEMROOT`/`TEMP`/`TMP`（Windows）与
  `--cli-path` 组成的 `PATH`，加 manifest 声明的 `secret://` 变量。manifest
  不得声明 `PATH`、`LD_*`、`LD_PRELOAD`、`PYTHON*`、`NODE_OPTIONS`、
  `COMSPEC`、`SYSTEMROOT`、`TEMP`、`TMP` 等安全敏感名。
- 超时/取消：POSIX 用 `start_new_session=True` 加 `killpg`；Windows 必须用
  Job Object 绑定整棵子进程树并终止整个 Job，仅 `proc.kill()` 不够。stdout/
  stderr 边读边截断，超限即终止，错误码 `cli_output_limit`。
- 退出码 0 视为成功；非 0 映射 `cli_failed` 并带退出码；超时 `cli_timeout`；
  二进制缺失 `cli_unavailable`。
- 每次调用写既有 `tool.call` 审计（不新增 action），带 `tool_kind="cli"`、
  工具、参数摘要、耗时、退出码、输出哈希与截断标志；不记录原始输出与密钥。
- 网络：`network_hosts` 是声明，不保证由平台强制；需要强隔离时由部署方的
  网络策略或沙箱负责。ADR 与手册必须写明这一限制。

### 4. 市场与安装

- `market install --target cli --target-dir DIR` 写入
  `<DIR>/<id>.json` 与包内 `cli.json`，默认不启用；启用需要
  `connectors` 风格的显式操作或网关的 `--cli-enable <id>`。
- `serve-tool-gateway` 新增 `--cli-tools-dir DIR` 与 `--cli-enable ID`
  （可重复）；未列出的 CLI 工具不加载。
- 安装只检查 `requires.binaries` 的命令可在 `--cli-path` 解析且 OS 匹配，
  不执行命令。网关启用工具时执行一次 `<command> --version`：与工具调用使用
  同一沙箱、环境、5 秒超时与 64 KiB 输出上限，审计 `cli.version_check`；缺失/
  不符时拒绝并给 `cli_unavailable`；不自动安装、不下载二进制。
- 目录 CI 对 `cli` 资产运行静态认证：路径规则、子命令只读、参数 schema、
  环境变量只允许 `secret://`、禁止 shell 元字符与 `sudo`/安装器。认证**不执行**
  命令。
- 风险等级不低于 L2；涉及生产环境写权限的 CLI 在 v1 直接拒绝。
- `read_only: true` 是发布者声明，不是平台证明；平台只做静态白名单与审计。

### 5. 平台 CLI 客户端契约

- 所有命令支持 `--json`；输出字段与 `docs/contracts/` 一致；成功与失败都不混入
  人读文本。
- 退出码固定：0 成功，1 业务失败（带 `code`），2 用法错误。错误 JSON：
  `{"error": {"code": "...", "detail": "..."}}`。
- 不读 TTY、不交互；密钥只来自环境或 `secret://`；`--json` 下禁止彩色与进度条。
- 先用一个守护用例枚举子命令，防止后续新增命令漏掉 `--json`；再逐命令补齐。

### 6. 明确不做

- 任意 shell 脚本包、`entry_point` 代码包、二进制分发。
- Windows 的 `.cmd`/`.bat`/`.ps1` shim（会被系统 shell 解释，无法保证
  argv 不被二次解析）。
- 交互式 TUI、远程 shell、`sudo`、包管理器/安装器命令。
- 写操作 CLI 工具（后续 ADR 再评估）。
- 由控制台或 `serve` 直接执行 CLI。
- 依赖平台强制的网络白名单；v1 只做声明与部署侧控制。

### 7. 安全模型（摘要）

| 风险 | 控制 |
| --- | --- |
| 命令注入 | argv 列表、无 shell、Windows 仅 `.exe`、固定命令与子命令、参数 schema |
| 环境投毒 | 不继承父进程、固定基础变量、`secret://` 注入、manifest 禁设敏感名 |
| PATH 劫持 | 只用 `--cli-path` 解析并固定绝对路径，不读环境 `PATH` |
| 输出炸弹 | 流式截断、字节上限、超时终止整棵进程树 |
| 密钥泄露 | 不进 argv、不写审计正文、错误信息脱敏 |
| 破坏性命令 | v1 只读子命令、`sudo`/安装器静态拒绝；`read_only` 只是发布者声明 |
| 僵尸进程 | POSIX `killpg`；Windows Job Object 终止整个 Job |
| 二进制替换 | 部署方包管理与路径固定；平台不校验厂商二进制签名 |

### 残余风险（接受前必须知情）

- **声明的只读不是证明**：发布者可以把破坏性命令标成 `read_only`；平台只能
  做白名单、静态检查与审计。部署方应使用低权限账号与 OS 文件权限兜底。
- **网络不强制**：`network_hosts` 只是声明；注入的 `secret://` 环境变量可被
  被执行的二进制读取，若该二进制被替换或本身有恶意，并且出口未受部署方网络
  策略限制，就可能外泄。CLI 工具应只拿低价值、可轮换的凭据。
- **二进制来源未签名**：平台不校验厂商二进制签名；供应链责任在部署方的包管理。
- **Windows 进程树**：Job Object 是强制要求；只杀直接子进程会留下孙进程。
- **退出码与输出语义**：非 0 退出码与 JSON 输出由发布者声明，平台不做业务语义
  校验。

## 后果

- 现场集成从“先写服务”变成“先声明只读命令”，试点周期明显缩短。
- 新增代码执行面，必须按切片逐步落地：模型与静态认证先于执行器，执行器先于
  目录资产。
- 目录需要新增 `cli` 一致性规则与 CI 覆盖；`market.schema.json` 与
  `docs/contracts/market.md` 需要加 `cli` 分支。
- 平台 CLI 的 `--json` 与退出码成为新的对外契约，需要守护用例。

## 备选方案

1. **只支持 MCP stdio**：被否，要求每个集成都写 MCP 服务器，成本高。
2. **允许任意 shell 脚本包**：被否，注入面与审计无法收口。
3. **把 CLI 包装成 OpenAPI 适配层**：被否，仍需服务与部署，失去轻量优势。
4. **平台内直接执行 CLI**：被否，绕过工具网关的策略、审批与审计。
5. **v1 同时支持写操作 CLI**：被否，风险与审批模型未验证。

## 切片（ADR 确认后，全部已交付）

1. SLICE-379：平台 CLI `--json` 与退出码契约、守护用例、文档。
2. SLICE-380：`kind: cli` 模型、`cli.json` 校验、市场静态认证与契约。
3. SLICE-381：`serve-tool-gateway` CLI 执行器、沙箱、超时/截断/审计、错误码。
4. SLICE-382：`market install --target cli`、`--cli-tools-dir`/`--cli-enable`、
   目录 CI 与示例资产。

SLICE-376/377（市场一致性认证与控制台）先按 ADR-0059 完成，再进入本 ADR 的
切片。

## 用户确认（2026-12-09）

用户已确认以下五点：

- 接受 CLI 作为一等生态资产，但只支持声明式只读命令模板，不支持任意脚本。
- 接受新增 `kind: cli` 与工具网关执行面，作为新的安全风险接受。
- 接受二进制不分发、由部署方提供并在安装/启动时检查。
- 接受平台 CLI 的 `--json` 与固定退出码作为对外契约。
- 接受 v1 不做写操作 CLI、不做交互式 TUI、不做远程 shell。
