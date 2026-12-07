# ADR-0059 生态市场 v1：签名目录、一致性认证与离线包

状态: Accepted（2026-12-07）
日期: 2026-12-07
依赖: ADR-0008（工件与信任）、ADR-0044（载入侧构建签名）、ADR-0048（场景模板）、
      ADR-0054（插件隔离）、ADR-0057（签名发布记录）

## 背景

平台的连接器、场景模板、策略包与评估集目前以“内置示例 + 手工导入”为主：

- 连接器示例在包里，控制台的 OpenAPI 导入只接受内置示例（CLI
  `connectors import-openapi --spec` 接受任意文档）；没有版本、Owner、兼容范围与
  签名。
- 场景模板只有 5 个内置文件，没有目录、更新与来源校验。
- 插件有 entry point 与宿主隔离，但没有包格式、签名与安装流程。
- 控制台只能看内置示例，没有可搜索、可安装、可离线导入的资产目录。

试点条件受限期间，先把“资产化”做扎实，既能形成生态，也能为将来的跨系统 PoC
准备连接器与模板。单人、半年、私有化的约束要求 v1 简单、可验证、可离线。

## 决策

v1 做**签名目录 + 一致性认证 + 离线包**，不做交易型市场。资产以声明式为主，
代码型插件后置。

### 1. 资产类型与优先级

| 类型 | v1 | 说明 |
| --- | --- | --- |
| 连接器（OpenAPI/MCP） | 支持 | 只读优先；安装后默认 disabled |
| 场景模板 | 支持 | 声明依赖的连接器与凭据引用 |
| 策略包 | 支持 | `AccessPolicy` 与工具授权/审批模板 |
| 评估集 | 支持 | `EvalSuiteSpec`，可在 CI 运行 |
| 工具插件 | 不支持 | 代码执行与沙箱签名另开 ADR |
| Agent 蓝图 | 后置 | 先复用模板与 manifest |

### 2. 包格式

一个资产包是目录或 zip，根目录有 `market.json`。zip 允许单个顶层目录包裹，此时
`market.json` 在该目录内，该目录就是包根；不接受多个顶层条目、也不接受
`market.json` 与包裹目录并列：

```json
{
  "schema_version": 1,
  "id": "connector.sap.material",
  "kind": "connector",
  "version": "1.0.0",
  "owner": "ADK First Party",
  "description": "SAP material master read-only connector",
  "license": "Apache-2.0",
  "platform": {"min": "0.1.0", "max": "0.2.0"},
  "permissions": {
    "read_only": true,
    "network_hosts": ["sap.example.com"],
    "secrets": ["secret://local/sap"]
  },
  "data_classes": ["internal"],
  "risk_level": "L2",
  "assets": [
    {"path": "openapi.json", "type": "openapi", "digest": "<64 hex>"}
  ],
  "signature": "<128 hex>",
  "key_id": "market-1",
  "created_at": "2026-12-07T10:00:00Z"
}
```

- `id` 使用 `<kind>.<publisher>.<name>`，小写安全字符，全局唯一。
- `version` 使用 semver；同一 id 的新版本不得改变既有字段语义。
- `platform` 是平台版本范围，超出范围拒绝安装。
- `permissions.read_only` 在 v1 必须为 `true`；写连接器不接受。
- `package_digest` 是**包内容摘要**，覆盖成员集合与每个文件的字节：按相对路径
  排序，把每个成员记为 `path + NUL + 文件 sha256 + 换行`；`market.json` 先去掉
  `signature` 与 `created_at` 字段再按 `canonical_digest` 序列化，用该序列化的
  sha256 作为成员摘要。对整串求 sha256，输出 bare hex。目录包与 zip 包使用同一
  算法，因此未声明的成员无法混入。
- `assets[].digest` 是单个资产文件的裸 sha256（bare hex），用于逐资产校验。
- `created_at` 不入摘要，仅作信息字段，不用于新鲜度或排序判断。
- 签名使用 Ed25519；密钥材料与 `--artifact-keys` 相同（64 hex Ed25519 公钥），
  文件结构不同（本 ADR 按角色分组）。`signature` 是对裸十六进制
  `package_digest` 字符串的签名，与 ADR-0008 及 `docs/contracts/release.md`
  的既有约定一致。

包内路径与归档安全是 v1 的强制控制，目录包、zip 包、离线包与安装目标全部适用：

- 只允许相对 POSIX 路径；拒绝绝对路径、盘符、反斜杠、空段、`.`、`..` 与符号
  链接（zip 的 symlink 条目、目录包里的符号链接）。
- 在 Windows 上额外拒绝 `:`（NTFS 备用数据流）、控制字符、保留设备名
  （`CON`、`NUL`、`PRN`、`AUX`、`COM1` 到 `COM9`、`LPT1` 到 `LPT9`，含带扩展名
  形式，大小写不敏感）以及结尾的点或空格。
- 每个路径解析后必须仍位于包根或安装根内；实现用 `Path.resolve()` 加
  `is_relative_to()`，参照 `src/adk_agent/scenarios.py:170`；归档解压参照
  `src/adk_agent/backup.py:140` 的 `filter="data"`。
- 条目上限 256，单文件解压上限 8 MiB，整包解压上限 64 MiB；压缩比超过 100:1
  或声明大小与实际大小不符即拒绝。
- zip 成员只按存储或 Deflate 读取，不解压嵌套归档、不执行任何成员。
- 安装先解压到同目录临时目录，校验通过后原子替换；目标已存在且未给 `--force`
  时拒绝覆盖。

### 3. 目录索引

目录是一个静态 `index.json`，可放在 Git 仓库、对象存储或企业内网文件服务：

```json
{
  "schema_version": 1,
  "catalog_id": "official",
  "generated_at": "2026-12-07T10:00:00Z",
  "entries": [
    {
      "id": "connector.sap.material",
      "kind": "connector",
      "version": "1.0.0",
      "owner": "ADK First Party",
      "summary": "SAP material master, read-only",
      "platform": {"min": "0.1.0", "max": "0.2.0"},
      "permissions": {"read_only": true},
      "data_classes": ["internal"],
      "risk_level": "L2",
      "package_digest": "<64 hex>",
      "package_path": "packages/connector.sap.material-1.0.0.zip"
    }
  ],
  "signature": "<128 hex>",
  "key_id": "catalog-1"
}
```

- 目录索引单独签名；`key_id` 参与签名内容。
- `catalog_digest` 是 `canonical_digest` 覆盖除 `signature` 与 `generated_at`
  外的全部字段；`signature` 覆盖 `catalog_digest`。`generated_at` 不入摘要，
  避免每次重签都改变签名内容；其余字段（含 `key_id` 与每个条目的
  `package_digest`、`package_path`）都被覆盖。
- `package_path` 遵循第 2 节的路径规则，只允许目录内相对路径。
- 安装时包内 `market.json` 的 `id`、`kind`、`version` 必须与条目一致；不一致
  拒绝。`generated_at` 仅作信息字段，不用于新鲜度或排序判断。
- 客户端可配置多个目录（官方、企业私有），每个 `catalog_id` 固定自己的信任键
  （第 4 节）。
- 条目只引用包摘要与相对路径；安装前重新校验包摘要与签名。
- 目录本身不执行代码，不依赖账号体系。

### 4. 信任模型

- 信任锚按角色与目录分开存放，既避免发布者键冒充目录键，也避免一个目录的键签
  另一个目录的索引。`--market-keys FILE` 与 `ADK_MARKET_KEYS` 是 JSON：
  `{"catalogs": {"official": {"catalog-1": "<64 hex>"},
  "corp": {"catalog-2": "<64 hex>"}},
  "publishers": {"sap-publisher-1": "<64 hex>"}}`；
  每个值仍是 64 hex Ed25519 公钥。
- 索引的 `catalog_id` 必须在 `catalogs` 中；只接受该组内的 `key_id`；未知
  `catalog_id` 直接拒绝，不回退到其他组。包签名只接受 `publishers` 组里的
  `key_id`。同一个键可以出现在多处，但必须显式重复声明。
- 目录签名验证通过后，条目才可信；包摘要必须与条目一致；包内资产摘要必须与
  `market.json` 一致。
- 发布者签名在 v1 必填。目录签名是第二层：目录签名保证“这个条目被目录维护者
  收录”，发布者签名保证“这个包由声明的发布者产出”。单独执行
  `market verify PATH` 只要求发布者签名与包内一致性，不要求目录。
- 第一方资产的发布者键由目录维护者持有；外部发布者提供公钥，由部署方带外加入
  `--market-keys` 的 `publishers` 组。
- 离线包包含 `index.json` 与条目引用的包文件，不含未引用成员，也**不包含信任
  公钥**；公钥仍由部署方带外配置。
- 密钥轮换沿用信任键多 id 机制；撤销即从对应组删除。过渡期可保留旧 id，但文件
  不携带过期时间，删除是唯一的撤销手段。
- 不信任匿名目录、未签名目录与 HTTP 明文目录（回环开发地址除外）。

### 5. 一致性认证

`market verify PATH` 必须检查：

1. `market.json` 与资产 Schema 合法；id/version/owner/license 齐全；按目录安装
   时，包内 `id`/`kind`/`version` 与条目一致。
2. 包与归档路径满足第 2 节安全规则；条目数、单文件大小、整包大小与压缩比在限
   内；解压前后不出现符号链接或路径逃逸。
3. 包成员集合恰好等于 `market.json` 加 `assets[].path`；拒绝未声明成员、重复
   成员与仅大小写不同的成员。包摘要、资产摘要、发布者签名与 `key_id` 正确。
4. 不含真实密钥；只允许 `secret://` 引用；detect-secrets 无命中。
5. 连接器：OpenAPI 3.x 合法；`servers` 为 https 或回环 http；只读；不声明写方法；
   风险等级不低于目录策略；`auth_ref` 只允许 `secret://`。
6. 场景模板：可 dry-run 实例化；声明的连接器依赖存在；不内嵌凭据。
7. 策略包：`AccessPolicy` Schema 合法；不包含通配 admin 授权。
8. 评估集：`EvalSuiteSpec` 合法；用例可在本地运行。
9. 平台版本范围满足；不满足时拒绝安装并给出原因。
10. 插件包：v1 直接拒绝，错误码固定。

认证失败的资产不得进入目录；目录 CI 对每次提交运行同一套认证。

### 6. 安装与离线

CLI：

```
adk-agent market list [--catalog DIR|URL] [--market-keys FILE]
adk-agent market show ID [--version V] [--market-keys FILE]
adk-agent market verify PATH [--market-keys FILE]
adk-agent market install ID|PATH [--target connectors|templates|policies|evals]
                          [--market-keys FILE] [--force] [--allow-downgrade]
adk-agent market bundle --out FILE [--catalog DIR|URL] [--market-keys FILE]
adk-agent market import-bundle FILE [--market-keys FILE] [--force]
```

- 连接器安装到现有 connector store（文件或 Postgres），**默认 disabled**；
  启用仍需 `connectors enable --id --auth-ref secret://...`。
- 模板安装到 `--scenarios-templates-dir`；策略包安装到策略目录；评估集安装到
  评估目录。
- 安装与导入都走第 2 节路径规则：先校验再落盘，写到临时目录后原子替换；同名
  资产已存在且未给 `--force` 时拒绝。
- 降级保护：目标位置已有同 id 的更高 semver 时拒绝安装，除非显式
  `--allow-downgrade`；不同 id 互不影响。目录签名本身不提供抗回滚，这条由
  客户端记录已安装版本后强制执行。
- 安装不自动注册工具、不自动启用、不自动运行。
- 离线包是 zip 容器，内含 `index.json` 与条目引用的包文件，不含未引用成员；
  沿用第 2 节的路径、大小与压缩规则，导入前做与在线安装相同的校验。只安装
  条目引用的包；出现未引用成员即拒绝。
- 离线包在内网导入时只做本地校验，不访问公网。
- 控制台 v1 只做目录浏览与连接器安装：
  - `GET /api/market/catalog` 使用 `connectors.read`；
  - `POST /api/market/install` 使用 `connectors.manage`；
  - 不新增能力，不改变现有 RBAC。
- 现有 `/api/connector-examples` 保留一个版本，目录页优先读取市场。

### 7. 治理

- 每个资产必须有 Owner、semver、平台兼容范围、许可证、数据分级与风险等级。
- 弃用提前一个版本公告；目录保留历史版本，不删除已安装版本。
- id 命名空间归发布者所有；目录维护者负责防抢注与安全复核。
- 目录 CI 校验签名、认证、路径安全与兼容性；不合规直接失败。
- 抗回滚：客户端记录每个 id 已安装的最高版本；没有显式 `--allow-downgrade`
  时拒绝降级（第 6 节）。
- 指标：认证通过率、安装成功率、离线导入成功率、新连接器上线时间、外部贡献数。

### 8. 明确不做

- 账号、评分、评论、支付、分成。
- 托管市场服务与公网 registry。
- 代码型插件上架与执行。
- 允许资产携带真实密钥、直连生产库或声明写操作。
- 未签名目录与未签名包的信任。
- 自动启用连接器或自动运行评估集。

## 后果

- 企业内网可以在无公网条件下获得可验证的资产；第一方连接器与模板可以快速复制
  到试点。
- 目录与包格式成为新的对外契约，需要长期兼容；v1 字段冻结后只做加法。
- 单人维护成本集中在目录 CI 与认证规则；不做交易市场，避免账号与支付负担。
- 插件市场推迟，直到签名、沙箱与权限声明成熟。

## 备选方案

1. **托管市场 + 账号/评分/支付**：被否，v1 无此需求，私有化部署也不兼容。
2. **直接用 PyPI/npm 分发**：被否，信任模型与声明式资产不匹配，且无法离线。
3. **无签名 Git 目录**：被否，供应链风险不可接受。
4. **v1 直接支持代码插件**：被否，沙箱、签名与权限声明尚未验证。
5. **只做内置示例，不做目录**：被否，无法形成生态与版本治理。

## 切片

1. SLICE-374：包模型（`market.json`）、`canonical_digest`、Ed25519 发布者签名、
   信任键文件格式（`catalogs` + `publishers`）与发布者校验、路径与归档安全、
   `market verify`、Schema 与契约 `docs/contracts/market.md`；先红后绿。
2. SLICE-375：目录索引与 `catalog_digest` 范围、按 `catalog_id` 接入 `catalogs`
   信任键、`market list/show/install/bundle/import-bundle`、降级保护；文件与离线
   路径优先。
3. SLICE-376：一致性认证规则、内置连接器/模板迁移、目录 CI 与 10 到 15 个第一方
   资产。
4. SLICE-377：控制台目录页与连接器安装（复用现有能力）；贡献指南与运维手册。
5. SLICE-378（后置）：插件包规范与沙箱签名，需另开 ADR。

## 确认记录

用户于 2026-12-07 确认以下五点（全部接受）：

- v1 只做签名目录、认证与离线包，不做交易型市场。
- v1 只支持声明式资产，代码插件后置。
- 连接器安装后默认 disabled，启用仍需显式 `connectors enable`。
- 复用 `connectors.read`/`connectors.manage`，不新增能力。
- 目录信任锚由部署方带外配置，离线包不携带公钥。

实现从 SLICE-374 开始；本 ADR 在 SLICE-374 内标 Accepted。
