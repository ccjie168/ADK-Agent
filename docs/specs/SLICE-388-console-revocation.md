# SLICE-388 撤销接入控制台（ADR-0061 切片 2）

状态: in_progress
风险级别: high（安全面：控制台目录过滤与安装拒绝；撤销列表来自不可信文件/HTTP）
档位: full
依据: ADR-0061（用户 2026-12-12 确认全部 8 项）；SLICE-387 已交付核心

## 意图

把 SLICE-387 已交付的签名撤销列表接入控制台市场面：

- `GET /api/market/catalog` 与 CLI 一样自动发现并验签同级 `revocations.json`，
  不返回已撤销条目；撤销文件坏掉时 fail-closed，返回既有 `market_*` 码。
- `POST /api/market/install` 在选条目、取包与验包之后、写入之前检查撤销；
  命中返回 409 `market_revoked`，`force`/`allow_downgrade` 不能绕过，失败不写
  连接器文件，也不改 `.market/installed.json`。
- 控制台页面显示固定中文撤销错误，不展示已撤销条目。

本切片不改撤销文件格式、签名算法或 CLI 行为，也不做运行时撤销检查与安装文件
加载时复核（留给 389/390 与后续 ADR）。

## 完成判据（可执行）

- [ ] 目录同级有合法撤销列表时，`GET /api/market/catalog` 不返回已撤销条目，
  其余条目照常返回 ->
  `test_console_market_catalog_hides_revoked_entries`
- [ ] 撤销列表签名被篡改时，目录与安装都 fail-closed，返回 403
  `market_untrusted`，不返回条目、不写文件 ->
  `test_console_market_revocation_tamper_fails_closed`
- [ ] 撤销列表结构非法（malformed JSON/字段非法）时，目录与安装都返回 400
  `market_invalid`，不返回条目、不写文件 ->
  `test_console_market_revocation_malformed_fails_closed`
- [ ] 安装被撤销的 `(id, version)` 返回 409 `market_revoked`，连接器文件与
  `.market/installed.json` 都不出现 ->
  `test_console_market_install_rejects_a_revoked_version`
- [ ] 省略 `version` 且最高版本被撤销时返回 409，不静默安装较旧的未撤销版本 ->
  `test_console_market_install_refuses_revoked_highest_version`
- [ ] `force=true` 与 `allow_downgrade=true` 不能绕过撤销；已有安装文件与
  `installed.json` 状态保持不变 ->
  `test_console_market_install_keeps_existing_state_when_revoked`
- [ ] 目录带撤销列表但目标未被撤销时，连接器安装仍成功（既有行为不回退） ->
  `test_console_market_install_allows_unrevoked_with_revocations`
- [ ] `MarketView.vue` 含 `market_revoked` 的固定中文错误文案，`web/dist`
  重新构建并提交 ->
  `test_console_market_vue_shows_revoked_error`
- [ ] `docs/contracts/console.md` 写明目录过滤、撤销自动发现与 409
  `market_revoked` 映射；`python scripts/check.py --full` 全绿

## 反例

- [ ] 若目录读取不带 `with_revocations`：控制台会把已撤销版本展示给管理员，
  诱导其安装；目录与安装必须用同一份已验签列表。
- [ ] 若撤销文件无效时回退成“无撤销”：攻击者只需破坏文件即可恢复已撤销条目；
  读取、解析与验签错误必须按 `market_*` 码整体失败。
- [ ] 若撤销检查早于取包或只看目录条目摘要：同号重打包与 `package_digest`
  不匹配可通过；检查必须在取包验签之后、落盘之前，并带实际包摘要。
- [ ] 若 `force`/`allow_downgrade` 能绕过撤销：重装或降级会把已撤销版本写回；
  撤销判据先于覆盖判断，失败不触碰已有文件与状态。
- [ ] 若最高版本被撤销时静默选较旧版本：用户会在不知情下安装非预期版本；
  未指定版本仍选最高版本，命中撤销即拒绝。
- [ ] 若只改前端隐藏条目而服务端不过滤：直接调用 API 仍能安装撤销版本；
  过滤与 409 必须在服务端执行。

## 契约（如涉及对外接口）

`docs/contracts/console.md`：

- `GET /api/market/catalog`：同级 `revocations.json` 自动发现、目录键验签、
  已撤销条目过滤、缺失视为无撤销、无效按上表 fail-closed。
- `POST /api/market/install`：验包后、落盘前检查目标 `(id, version)` 与包摘要，
  命中 409 `market_revoked`；`force`/`allow_downgrade` 不绕过；失败不写文件与
  状态；最高版本被撤销时不降级安装。
- 错误映射表补 `market_revoked` -> 409。

## 5 问威胁建模

1. 数据：目录索引、包、同级签名撤销列表，以及安装目标目录里的连接器文件与
   `.market/installed.json`。
2. 调用方：持有 `connectors.read` 的浏览者与 `connectors.manage` 的管理员；撤销
   文件由目录维护者用目录键签名。
3. 信任边界：目录与撤销文件来自本地目录或 HTTP，属不可信输入；启动参数提供
   信任键。HTTP 请求体仍不可信。
4. 恶意输入最坏结果：展示并安装已撤销的恶意包、用无效撤销文件恢复条目、用
   `force` 重写已撤销版本、破坏已安装状态。控制为目录键验签、fail-closed 状态
   映射、取包后按实际摘要检查、落盘前拒绝、失败不触碰已有文件。
5. 失败是否泄露信息：错误只给固定 `market_*` 码；不返回撤销列表内容、签名、
   信任键或包资产。

## 证据

- `docs/evidence/SLICE-388-console-revocation.txt`
