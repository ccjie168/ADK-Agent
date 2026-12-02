# SLICE-363 控制台登记 MCP 连接器（ADR-0056）

状态: in_progress
风险级别: high（UI 开放 stdio 本地命令登记，涉及执行面、出网与鉴权）
档位: full
依据: ADR-0056 已由用户 2026-12-03 确认 Accepted

## 意图

让连接器页能引导登记 MCP 连接器，而不是只提示 CLI：

- `GET /api/connectors/mcp-config` 告诉表单当前控制台是否放行 stdio、允许哪些命令、
  风险下限是多少。只有 `connectors.manage` 能读。
- `POST /api/connectors` 增加 MCP 登记语义。HTTP MCP 与现有连接器同级；stdio 必须在
  服务端同时满足 `--allow-mcp-stdio` 与命令出现在 `--mcp-allow-command`，风险固定
  L3/L4，且请求带布尔 `confirm_stdio=true`。表单不是安全边界，服务端自己检查。
- 连接器申请的批准路径执行同一套 stdio 检查，不能借“先申请再批准”绕过白名单。
- MCP 示例卡片可以一键把示例字段填进表单；stdio 命令未被放行时仍显示 CLI 提示。
- `mcp-http.json` 与 README 的 HTTP 示例改成 `tenant=local`，与两段 `secret://local/...`
  引用一致。

只登记，不启动 MCP 服务器，不调用 `list_tools`。工具仍在 `serve-tool-gateway` 启动时
发现；那里仍由自己的 `--mcp-allow-command` 决定是否执行。

## 完成判据（可执行）

- [ ] 默认配置下 `GET /api/connectors/mcp-config` 报告 stdio 关闭、命令列表为空、
      风险下限 L3 -> `test_mcp_config_reports_stdio_disabled_by_default`
- [ ] `mcp-config` 需要 `connectors.manage` -> `test_mcp_config_requires_connectors_manage`
- [ ] 打开开关并给出命令后 `mcp-config` 返回放行状态与命令列表 ->
      `test_mcp_config_reports_allowed_commands`
- [ ] HTTP MCP 可经 `POST /api/connectors` 登记并写审计 ->
      `test_register_http_mcp_from_console`
- [ ] 打开开关且命令在列表时 stdio MCP 登记成功，记录风险 L3 ->
      `test_register_stdio_mcp_with_flags`
- [ ] MCP 示例暴露表单字段，HTTP 示例租户与引用一致 ->
      `test_connector_examples_expose_mcp_form_fields`、
      `test_mcp_http_example_uses_matching_tenant`
- [ ] 连接器页有 MCP 表单、确认勾选与配置探测 ->
      `test_connectors_view_registers_mcp_with_confirmation`
- [ ] 示例卡片可填入 MCP 表单 -> `test_connectors_view_prefills_mcp_examples`
- [ ] `console --help` 列出两个 stdio 参数 -> `test_console_help_lists_mcp_stdio_flags`
- [ ] `--full` 门禁通过

## 反例（必须在实现前跑红）

- [ ] 没有 `--allow-mcp-stdio` 时登记 stdio -> 403 `mcp_stdio_disabled` ->
      `test_register_stdio_mcp_requires_the_flag`
- [ ] 打开了开关但命令不在 `--mcp-allow-command` -> 403 `mcp_command_not_allowed` ->
      `test_register_stdio_mcp_requires_an_allowed_command`
- [ ] stdio 风险为 L2 或缺省 -> 400 `mcp_stdio_risk_floor` ->
      `test_register_stdio_mcp_requires_l3`
- [ ] stdio 缺少 `confirm_stdio`、为 false 或不是布尔 -> 400 `confirmation_required` /
      `invalid_request` -> `test_register_stdio_mcp_requires_confirmation`
- [ ] 未放行时批准 stdio 连接器申请 -> 403，申请保持 pending ->
      `test_approving_stdio_request_requires_the_flag`

## 契约（如涉及对外接口）

- `docs/contracts/console.md`：新增 `GET /api/connectors/mcp-config`；`POST
  /api/connectors` 增加 `confirm_stdio` 信封字段与 stdio 错误码；示例响应增加
  `fields`；批准路径的白名单检查。
- `docs/contracts/cli.md`：`console` 增加 `--allow-mcp-stdio` 与 `--mcp-allow-command`。
- `docs/contracts/connectors.md`：MCP 一节补充控制台登记规则与“只登记不执行”。
- `docs/contracts/credentials.md` 不变；示例改为与其一致。

## 5 问威胁建模（STRIDE）

数据流：

```
admin browser --POST /api/connectors {mcp spec, confirm_stdio}--> console
  authz: connectors.manage
  -> stdio policy: flag AND command allowlist AND risk L3/L4 AND confirmation
  -> optional credential binding check (secret:// reference only)
  -> FileConnectorStore  --connector.register audit (whole-spec hash)--> audit sink
  (no MCP subprocess is started)

connector request --approve--> same stdio policy -> FileConnectorStore
serve-tool-gateway --mcp-allow-command--> starts stdio server at startup, separately
```

1. **Spoofing**：沿用控制台既有 Bearer/OIDC 鉴权；本切片不新增身份来源。缓解者是现有
   `BearerAuthMiddleware` / `OidcAuthMiddleware`。
2. **Tampering**：请求体先按 `ConnectorSpec` 校验，stdio 再叠加服务端策略；`confirm_stdio`
   必须布尔。审计 `args_hash` 覆盖整份已存记录，事后可核。缓解者是服务端策略与审计。
3. **Repudiation**：登记写 `connector.register`，`principal` 是调用主体，`target` 是
   `<tenant>/<id>` 或 `global/<id>`。批准写 `connector.register` 与
   `connector.request.decide`。缓解者是审计。
4. **Information disclosure**：`mcp-config` 只对 `connectors.manage` 开放；错误码固定；
   不返回密钥值，`auth_ref` 仍只是引用。示例 `fields` 只含示例文件里的占位引用。
   缓解者是能力门控与契约。
5. **Denial of service**：登记只写一条记录，不启动进程、不出站；没有新的循环或大对象
   分配。健康检查行为不变。缓解者是现有存储超时。
6. **Elevation of privilege**：stdio 等同本地代码执行。控制台登记默认关闭，必须双重
   放行，风险下限 L3（审批），并要求显式确认；批准路径同样检查；实际执行仍由工具
   网关自己的白名单决定。残余风险是运维把宽命令（如 `npx`）加入白名单，需在手册写明。
   缓解者是双重白名单、风险下限与服务端确认字段。

## 证据

- `docs/evidence/SLICE-363-console-mcp-registration.txt`
