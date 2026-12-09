# SLICE-377 控制台市场目录页（ADR-0059）

状态: in_progress
风险级别: medium（新增控制台读接口与安装写接口；复用已交付的市场校验）
档位: standard
依据: ADR-0059（用户 2026-12-07 确认）

## 意图

控制台接入签名市场：管理员浏览目录条目，并把连接器包安装进本地连接器存储。
目录与信任键只由启动参数提供，不在页面里编辑；安装复用
`verify_market_index`/`fetch_market_package`/`install_market_package`，不另写一套
校验。

## 完成判据（可执行）

- [x] `console --market-catalog DIR|URL` 与 `--market-keys FILE`（或
  `ADK_MARKET_KEYS`）启用市场面；两者缺一返回 404 `market_not_configured` ->
  `test_console_market_catalog_requires_configuration`
- [x] `GET /api/market/catalog` 需要 `connectors.read`，返回已验签目录的条目摘要，
  不含包路径与签名材料 ->
  `test_console_market_catalog_lists_verified_entries`
- [x] 目录签名无效或信任键不匹配时返回固定错误码，不返回条目 ->
  `test_console_market_catalog_rejects_an_untrusted_index`
- [x] `POST /api/market/install` 需要 `connectors.manage`；把与目录条目匹配的
  连接器包写入 `--connectors-dir`，默认 disabled，并写审计事件 ->
  `test_console_market_install_registers_a_disabled_connector`
- [x] 安装接口只接受连接器包；非连接器条目返回 400 `market_invalid` ->
  `test_console_market_install_rejects_a_non_connector`
- [x] 没有本地连接器目录（例如 `--registry-url` 存储）时返回
  400 `market_install_requires_file_store` ->
  `test_console_market_install_requires_a_file_store`
- [x] 已存在同 id 连接器且未给 `force` 时返回 400 `market_invalid` ->
  `test_console_market_install_requires_force_to_replace`
- [x] 目录/安装错误按 `market_*` 码映射 HTTP 状态，不回显包内容 ->
  `test_console_market_errors_map_to_status_codes`
- [x] Vue 导航新增“市场”页，按 `connectors.read`/`connectors.manage` 显示；
  `web/dist` 重新构建并提交
- [x] `docs/contracts/console.md` 增加市场启动参数与两个接口
- [x] `python scripts/check.py --full` 全绿

## 反例

- [x] 若目录条目直接交给浏览器渲染而不验签：伪造条目可以诱导管理员安装任意包；
  读取接口只返回 `verify_market_index` 通过后的条目。
- [x] 若安装接口信任请求体里的摘要或 URL：浏览器可指定任意来源；安装只接受
  目录里的 `id`/`version`，包由服务端从已验签目录读取并重新校验。
- [x] 若安装后自动启用连接器：未审阅的端点立刻暴露给 agent；安装保持 disabled。
- [x] 若把 `package_path` 回给前端再由前端回传：路径可被改写；前端只传 id 与
  version。
- [x] 若无本地目录也接受安装：安装会写到进程当前目录或失败不可预期；没有
  `--connectors-dir` 时直接拒绝。

## 契约（如涉及对外接口）

`docs/contracts/console.md` 增加：

- 启动参数 `--market-catalog`、`--market-keys`（回退 `ADK_MARKET_KEYS`）与
  “本地连接器目录才可安装”的约束。
- `GET /api/market/catalog`：能力、响应字段、错误码与状态。
- `POST /api/market/install`：能力、请求体、响应、错误码与状态、审计事件。

## 5 问威胁建模

1. 数据：已签名目录索引、包清单与 OpenAPI 资产。
2. 调用方：持有 `connectors.read` 的浏览者；持有 `connectors.manage` 的管理员。
3. 信任边界：目录与信任键由启动参数注入；HTTP 请求体不可信。
4. 恶意输入最坏结果：安装伪造或被篡改的包、把包写到目录外、自动启用未审阅
   端点。控制为服务端重新验签与路径校验、只按 id/version 选择、默认 disabled、
   无本地目录拒绝安装。
5. 失败是否泄露信息：错误只给固定 `market_*` 码与条目 id，不回显资产内容或
   信任键。

## 证据

- `docs/evidence/SLICE-377-console-market.txt`
