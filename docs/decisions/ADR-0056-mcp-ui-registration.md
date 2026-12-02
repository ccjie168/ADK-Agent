# ADR-0056 控制台登记 MCP 连接器（含 stdio 白名单）

状态: Accepted   日期: 2026-12-02（用户 2026-12-03 确认）

## 背景

SLICE-361 增加了 HTTP 与 stdio 两份 MCP 连接器记录示例，SLICE-362 让连接器页展示
所有内置示例：OpenAPI 示例可以预览并一键导入，MCP 卡片只读并提示用 CLI 登记。用户
希望 MCP 也能在控制台引导配置。

MCP 与 OpenAPI 不同：

- HTTP MCP 只是普通出站连接，`auth_ref` 解析后作为 Bearer 头发送，与现有连接器
  同级。
- stdio MCP 由网关启动本地子进程（`mcp_command` + `mcp_args`），等同本地代码执行；
  当前只有 `serve-tool-gateway --mcp-allow-command` 显式放行的命令才会启动，控制台
  从不放行，因此控制台里的 stdio 连接器只是惰性记录。
- 工具在网关启动时通过 `list_tools` 发现；控制台的登记路径不执行 MCP 调用，但现有的
  连接器健康检查（`POST /api/connectors/{id}/check`）会对 HTTP MCP 发起 `list_tools`，
  stdio 因控制台白名单为空返回 `unconfigured`。

在 UI 里开放 stdio 登记，等于把“决定哪些本地命令可以执行”的权限从启动参数挪到了
管理员的表单，属于新的安全面，先在 ADR 里定下来。

## 决定

1. **控制台新增 MCP 登记表单。** 连接器页在 `connectors.manage` 下提供 MCP 表单：
   `connector_id`、`tenant`、`mcp_transport`（`http`/`stdio`）、`base_url`
   （http 为服务器地址，stdio 为 `stdio://<name>` 占位）、`data_classes`、
   `risk_level`、可选 `auth_ref`；stdio 另需 `mcp_command` 与 `mcp_args`（逗号分隔）。
2. **HTTP MCP 与现有连接器同级。** 管理员可直接登记；`auth_ref` 只接受引用，表单不
   收集任何令牌值。引用规则沿用 `docs/contracts/credentials.md`：
   - 两段引用 `secret://<tenant>/<name>` 要求连接器 `tenant` 显式、非空且等于引用
     租户；配置了凭据存储时，没有同租户启用绑定会被 `credential_unbound` 拒绝。
   - 全局连接器（`tenant` 为空）不得使用两段引用；单段 `secret://<name>`（环境变量
     映射）不受影响。

   现有 `mcp-http.json` 与 README 的 HTTP 命令是“全局 + 两段引用”，配置凭据存储时
   会被拒；实现切片必须同步改成 `tenant=local` 或改用单段全局引用。登记只写连接器
   记录，不发起连接。
3. **stdio MCP 默认关闭，双重放行才可登记。** 控制台进程必须同时满足：
   - 启动参数 `--allow-mcp-stdio`（默认关闭）；
   - `mcp_command` 出现在控制台启动参数 `--mcp-allow-command`（可重复，默认空）。

   表单展示解析后的命令与参数；提交前必须勾选显式确认（“这会在工具网关启动时执行
   本地代码”）。不满足任一条件时表单只读并给出启动参数提示。
4. **stdio 的风险下限是 L3。** 表单固定写 `risk_level="L3"`（需要审批）并强制
   幂等；管理员不能在表单里把 stdio 降到 L1/L2。HTTP MCP 保持调用方选择，缺省 L2。
5. **审计与不回显。** 登记沿用现有 `connector.register` 审计：`target` 是
   `<tenant>/<id>`（全局连接器为 `global/<id>`），`args_hash` 覆盖整份 spec（含命令
   与参数），不单独记录明文命令、参数或密钥。若确认后需要明文命令审计，实现时再扩展
   审计字段。
6. **只登记，不执行。** 控制台的登记路径不启动 MCP 服务器、不调用 `list_tools`；
   现有健康检查仍会探测 HTTP MCP（见背景）。工具在 `serve-tool-gateway` 启动时出现。表单提交成功后的提示写明这一点。
7. **不开放 MCP 记录上传。** 导入接口仍只接受内置 OpenAPI 示例；MCP 只能通过表单
   或 CLI 登记，避免任意 JSON 直接变成连接器。
8. **示例卡片联动。** `GET /api/connector-examples` 的 MCP 条目保持只读；当控制台
   满足第 3 条的双重放行时，卡片可跳转到表单并预填示例字段，否则继续提示 CLI。

## 备选

- **保持 CLI-only（现状）**：安全面最小，但管理员需要命令行与文件权限，引导体验差。
- **只开放 HTTP MCP 表单，stdio 永远只走 CLI**：安全面更小，但 stdio 是常见的本地
  MCP 接入方式，用户明确要求引导配置。
- **表单接受任意命令，不做白名单**：拒绝，等同把 shell 执行权交给任何
  `connectors.manage` 持有者，且多副本行为不一致。
- **把 stdio 放进容器隔离**：更好，但属于新的执行后端，需要单独 ADR；本 ADR 先用
  启动参数白名单控制。

## 后果

- 管理员误配 stdio 会执行本地代码；缓解是默认关闭、双重放行、L3 审批下限、显式
  确认与审计。残余风险与现有 CLI 登记一致，但 UI 降低了操作门槛，需在运维手册写明
  这两个启动参数。
- 多副本控制台必须使用相同的 `--allow-mcp-stdio` 与 `--mcp-allow-command`，否则
  表单在不同副本上行为不同；这一点写进手册。
- 实现切片：控制台 CLI 两个参数、`POST /api/connectors` 或专用 MCP 端点、Vue 表单、
  authz 矩阵与测试。表单测试只验证生成的 `ConnectorSpec`，不启动子进程。
- 用户已于 2026-12-03 确认；实现由 SLICE-363 交付。
