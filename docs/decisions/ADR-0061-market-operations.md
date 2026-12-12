# ADR-0061 市场运维硬化：撤销列表、兼容元数据与安装文件信任

状态: Accepted
日期: 2026-12-12
确认: 2026-12-12 用户逐条确认以下 8 项；原文保留作为记录。实际切片编号见
      `docs/PROGRESS.md`（387–390）。
依赖: ADR-0059（生态市场 v1）、ADR-0060（CLI 集成面）、ADR-0057（配置版本与
      关联发布）；ADR-0010（生命周期）只作概念参照，不改变其语义

## 背景

`docs/review/maturity-2026-12-12.md` 把“市场运维硬化”列为 P1，指出三个具体缺口：

- **撤销只有删信任键。** ADR-0059 写明“撤销即从对应组删除”，文件不携带过期时间，
  删除是唯一手段。删掉一个发布者键会让该发布者的全部包一起失效，无法只撤销某个
  有问题的包或版本，也无法在离线环境里发布撤销公告。
- **兼容只有平台版本范围。** `market.json` 只有 `platform.min`/`platform.max`
  （`src/adk_agent/core/market.py` 的 `MarketPlatform`），由
  `platform_supports` 在验包时检查；没有声明工具、依赖或权限层面的兼容关系，
  现有文档也没有写清 `list`、`install`、`verify` 各自检查什么。
- **安装文件不在加载时复核来源。** `market install --target cli` 把验签后的包
  转成 `<target-dir>/<id>.json`（`src/adk_agent/registry/market.py` 的
  `_install_cli`），网关启动时只做 Pydantic 校验（`src/adk_agent/tools/cli_tools.py`
  的 `_load_file`），不重算摘要、不重新验签。安装完成到网关启动之间，文件可被
  替换。

现状的信任与状态都在 `src/adk_agent/registry/market.py`：
`MarketTrust.verify_catalog`/`verify_publisher` 按角色分组验签，
`STATE_DIR`/`STATE_FILE` 把每个 id 的已安装版本写到
`<target-dir>/.market/installed.json`，`install_market_package` 只用这份状态
做降级判断；它不保留“历史最高版本”，也不防本地改写。

不决定这些问题的风险是：坏包只能靠全局删键治理；用户不知道升级是否会破坏
工具或权限；安装目录一旦可写，签名目录建立的供应链语义就被悄悄绕过。

## 范围

本 ADR 只处理 P1 的三项**设计**，不实现行为：

1. 按包/版本的撤销列表、检查点与已安装包处置。
2. 兼容元数据是否扩展，以及 `list`/`show`/`install`/`verify` 的检查边界。
3. `<target-dir>/<id>.json` 的信任模型与部署侧补偿。

本 ADR 不改变 ADR-0059 的包格式、目录格式、签名算法与信任锚；不引入新的密码学
原语；不处理 P2 的多副本市场状态、Windows Job 回退与 legacy 控制台退役。

## 决定

### 1. 撤销：包/版本用签名撤销列表，信任键仍靠删除

#### 1.1 信任键撤销保持“从信任文件删除”

- **目录键泄露**：从 `--market-keys` 的 `catalogs[catalog_id]` 组删除该 `key_id`。
  被泄露的键不能再签任何可信内容，因此**不能**由它签自己的撤销列表；信任锚的
  删除是唯一可信动作。
- **发布者键泄露**：从 `publishers` 组删除该 `key_id`。此后该发布者的所有包在
  `verify`/`install` 都失败（`market_untrusted`）。同时建议目录维护者发布撤销
  列表，明确哪些版本曾被该键签署，供客户端记录与公告。
- 轮换沿用 ADR-0059 的多 `key_id` 机制：先加入新键、重签目录与包，再删除旧键。
  删除旧键会让旧签名立即失效；过渡期不能同时信任已泄露的键。

#### 1.2 包/版本撤销新增签名撤销列表

新增可选的 `revocations.json`，与目录索引同级：

```json
{
  "schema_version": 1,
  "catalog_id": "official",
  "generated_at": "2026-12-12T10:00:00Z",
  "entries": [
    {
      "id": "cli.acme.kubectl",
      "version": "1.0.0",
      "package_digest": "<64 hex>",
      "reason": "malicious argv construction",
      "revoked_at": "2026-12-12T10:00:00Z"
    }
  ],
  "signature": "<128 hex>",
  "key_id": "catalog-1"
}
```

规则：

- **签署者**：目录键，必须来自该 `catalog_id` 对应的 `catalogs` 组。发布者不签
  撤销列表。理由：撤销是目录治理动作，不是发布者自证；发布者键泄露时也不能
  信任它签的“未撤销”。
- **作用域**：一个目录一份列表，`catalog_id` 必须与同目录 `index.json` 相等；
  不同目录各自独立，撤销不跨目录传播。独立执行 `market verify` 时没有目录，
  只按列表自身的 `catalog_id` 找 `catalogs` 信任组，不与索引比对。
- **条目粒度**：`id` 与 `version` 都必填，精确匹配；不接受通配符或“整个 id”。
  需要撤销某 id 的全部版本时，逐版本列出，或删除发布者键。这样可以避免一次
  误操作扩大爆炸半径。
- **可选 `package_digest`**：填写时用于钉住确切字节；id/version 相同但摘要不同
  的包按 `market_mismatch` fail-closed，不静默放行（同一 id/version 不应被重新
  打包）。推荐填写。
- **`reason`**：1–200 字符，含控制字符或换行即拒绝；只用于人读与错误详情，
  不回显资产内容。
- **`revoked_at`**：带时区，参与撤销内容摘要，仅作信息字段，不用于新鲜度判断。
- **上限**：文件不超过 1 MiB，`entries` 0–4096 项，`(id, version)` 唯一。
  空列表是合法的，表示“本目录已签名声明当前无撤销”，可用于覆盖旧公告。
- **摘要与签名**：`revocation_digest` 使用 `canonical_digest` 覆盖除
  `signature` 与 `generated_at` 外的全部字段；`signature` 是 Ed25519 对裸十六
  进制 `revocation_digest` 字符串的签名。算法与目录索引一致，复用
  `core.release.canonical_digest` 与 `registry.signing.verify_digest`。
- **发现顺序**：本地目录取 `<catalog>/revocations.json`（`--catalog` 指向
  `index.json` 时取同目录）；URL 目录取索引 URL 同级的 `revocations.json`。
  文件不存在（本地 `FileNotFoundError`、HTTP 404）视为“没有撤销数据”；其他
  读取或验签错误一律 fail-closed，不静默回退。
- **兼容旧目录**：没有 `revocations.json` 的目录仍然可用，但客户端只能得到
  “未知”而不是“无撤销”。需要强制撤销治理的部署应以目录维护者发布该文件为准。

#### 1.3 检查点

| 操作 | 撤销检查 | 行为 |
| --- | --- | --- |
| `market verify PATH --market-revocations FILE` | 给了才检查 | 命中 `market_revoked`；不给时保持 ADR-0059 的纯包校验 |
| `market list` | 读取同级撤销列表 | 过滤掉已撤销条目；列表读取或撤销文件无效时整体失败 |
| `market show ID [--version V]` | 读取同级撤销列表 | 指定版本被撤销返回 `market_revoked`；未指定版本时选未撤销的最高版本 |
| `market install` | 读取同级撤销列表，选择条目与验包后检查 | 命中 `market_revoked`；`--force` 与 `--allow-downgrade` 都不能覆盖撤销 |
| `market import-bundle` | 读取离线包内 `revocations.json` | 与 install 同一判据；命中 `market_revoked` |
| `market bundle` | 读取同级撤销列表 | 目录有撤销文件时把它写入离线包；写出前先验签 |
| 控制台 `GET /api/market/catalog` | 读取同级撤销列表 | 不返回已撤销条目；撤销文件无效时返回对应 `market_*` 码 |
| 控制台 `POST /api/market/install` | 同一列表 | 命中返回 409 `market_revoked`；不复用旧目录缓存绕过 |

- 撤销是**安装侧**控制，不是运行时杀开关。已安装的包不会因为列表更新而自动
  停用、删除或回滚。
- `market install` 的撤销检查发生在包摘要、发布者签名、平台与一致性认证之后、
  落盘之前；错误详情带 id、version 与 reason，不回显包内容。
- 独立 `market verify --market-revocations FILE` 需要信任文件里存在该列表
  `catalog_id` 对应的目录键；只有 `publishers` 组时按 `market_invalid` 拒绝
  撤销检查，不能降级成“未撤销”。
- 控制台目录不显示已撤销条目；已打开页面提交安装时仍由服务端重新检查，返回
  409 `market_revoked`。

#### 1.4 已安装包与抗回滚

- **不自动 disable，不自动删除。** 撤销可能发生在运行中的系统上；自动停用会
  突然打断正在执行的工作负载，也不是原子治理。平台只做“拒绝新的安装/升级”
  与“在列表、`show`、控制台里让用户看到原因”。
- **拒绝升级/重装。** 目标版本被撤销时，`install`/`import-bundle` 一律拒绝，
  包括 `--force`；不能用重装把已撤销版本重新写回。
- **运行时不在 v1 检查撤销。** `serve-tool-gateway` 没有目录与信任键，离线部署
  也无法保证撤销列表新鲜；v1 明确把“已安装 CLI 包在运行时继续执行”列为残余
  风险。处置由运维完成：停网关、删除或禁用 `<id>.json`/连接器/资产、重启，
  并按需轮换信任键。运行时撤销检查留到后续切片或 ADR。
- **抗回滚不变。** `.market/installed.json` 仍记录每个 id 的已安装版本；撤销
  不重置、不推进该记录。若当前安装的较新版本被撤销，安装较旧版本仍然需要
  `--allow-downgrade`；撤销不会隐式授权降级。`--allow-downgrade` 也不会绕过
  撤销检查。
- `--force` 的语义不变：只允许覆盖已存在的目标，不改变签名、摘要、平台、
  一致性与撤销判据。
- 撤销不改变 `.market/installed.json` 的格式；文件仍是本地写信任（见第 3 节），
  能改写它的本地攻击者也能绕过抗回滚。

#### 1.5 离线包

- `market bundle` 在目录存在 `revocations.json` 时，把该文件作为离线包根成员
  写入；成员集合因此从“`index.json` + 条目包”扩展为“可选 `revocations.json`
  + `index.json` + 条目包”。
- `market import-bundle` 对 `revocations.json` 执行与目录相同的验签、`catalog_id`
  匹配、大小与条目上限检查，并在安装前检查目标版本；命中 `market_revoked`。
- 撤销文件仍不携带公钥；公钥由部署方通过 `--market-keys` 带外配置，与
  ADR-0059 一致。
- 目录没有撤销文件时，离线包也不写该成员；导入端视为“没有撤销数据”。运维
  应在撤销公告后重新生成离线包，文档不得把“包里没有撤销文件”写成“没有撤销”。

### 2. 兼容元数据：v1 只强制平台范围，不新增字段

v1 保持最小：

- `market.json` 不新增字段；`MarketPackage` 仍是 `extra="forbid"`。
- **唯一强制检查**仍是 `platform.min`/`platform.max`，闭区间，按
  `adk_agent.__version__` 判断（当前 `0.1.0`，见 `platform_supports`）。
- `permissions.read_only`、`network_hosts`、`secrets` 是**授权与安装提示**，
  不是兼容性判断；v1 不把它们与平台或工具版本做交叉校验。
- `kind: cli` 的 `requires.os` 只在安装时给了 `--cli-path` 才检查；不给时跳过
  （ADR-0060 的既有行为）。
- `requires.binaries` 只检查“名字能在 `--cli-path` 解析为文件”，**不执行**
  `<command> --version`，`requires.binaries[].version` 仍然是发布者声明，属
  advisory；`market verify`、目录 CI 与安装都不执行外部命令。
- 不新增依赖版本范围、工具版本矩阵或权限兼容字段。理由：这些声明如果没有
  统一的验证器，会让用户误以为平台已经检查过；执行外部命令做版本探测又会把
  验包/CI 变成代码执行面。兼容矩阵属于 P3，届时若新增语义需要新 ADR。

各检查点的边界：

| 检查点 | 平台 `platform` | `requires.os` | 二进制存在 | 二进制版本 |
| --- | --- | --- | --- | --- |
| `market list`/`show` | 不检查，只展示 | 不检查 | 不检查 | 不检查 |
| `market verify` | 强制检查 | 不检查 | 不检查 | 不检查 |
| `market install`/`import-bundle` | 强制检查 | 仅 `--cli-path` 时检查 | 仅 `--cli-path` 时检查 | advisory，不检查 |
| 控制台目录 | 不检查，只展示 | 不检查 | 不检查 | 不检查 |
| 控制台安装 | 强制检查（复用 `fetch_market_package`） | 不适用（只装连接器） | 不适用 | 不适用 |

- `list`/`show` 不按平台过滤，是为了让用户看到完整目录并自行判断；`install`
  在真正落盘前拒绝范围外的包。
- 文档必须把“目录可见”与“本机可安装”分开写，不能用“已认证”暗示“兼容本机”。

### 3. 安装文件信任：明确接受本地写信任，不在加载时复核目录

**推荐并采用第 3 种方案：把 `<target-dir>` 视为本地可信状态，信任边界是安装
时的写权限，而不是加载时的密码学复核。**

威胁模型：

- 资产：`<target-dir>/<id>.json`（CLI 包）与 `<target-dir>/.market/installed.json`
  （抗回滚状态）。
- 对手：能在安装后写入 `<target-dir>` 或其父目录的本地主体。该主体也能改
  网关启动参数、`--cli-path` 指向的二进制、审计/密钥配置，甚至替换整个目录。
- 后果：攻击者可以替换 `spec.subcommands`、`command`、`env` 引用或把风险等级
  改低；网关会按被改后的声明注册工具。抗回滚状态也可被改写。
- 为什么不在加载时向目录复核：网关没有目录、网络与信任键；离线部署无法保证
  可达；目录内容会随时间变化，加载时复核会把“安装时已验证”变成“每次启动
  都要联网”，并引入新的失败模式。能改写安装目录的主体同样能改写目录缓存与
  信任配置，复核并不能建立新的边界。
- 为什么不在 `<id>.json` 里嵌摘要/签名：安装端只有发布者公钥，没有发布者私钥，
  无法为派生文件生成发布者签名；用平台自己的键签安装记录会引入新的密钥托管，
  而同一主机上的写者仍可同时替换记录与签名。摘要在同一个可写文件里也不是
  防篡改证明。若将来需要溯源，可以**加法**增加只读的 provenance 字段或旁路
  文件，但那属于可审计性，不是运行时安全边界。
- 因此：安装前的验签、包摘要、路径与一致性检查是信任建立点；加载时只做结构
  与路径安全校验，不声称“文件仍与目录一致”。

部署侧补偿（必须写进运维文档）：

- 安装目录归专用服务账号所有，权限收紧到仅该账号可写（POSIX 0700；Windows
  用等价 ACL）。
- 运行时以只读方式挂载安装目录；安装与运行分离，运行容器不挂可写卷。
- 不在多个副本之间共享可写的市场安装目录；多副本状态问题按 P2 单独处理。
- 控制台安装继续要求 `connectors.manage` 并写审计；CLI 安装由部署流水线执行，
  安装记录进入发布证据。
- 可选的文件完整性监控只作为检测，不作为平台承诺。

加载侧保持并补强现有校验：`--cli-enable` 的 id 形态与解析路径不逃逸
`--cli-tools-dir`（SLICE-382 已交付）、文件名与 `id` 一致、`extra="forbid"`、
`version`/`spec` 合法、命令与 OS 检查。加载不新增目录访问、网络访问或签名
字段。

**这是一项明确的安全风险接受**：安装后拥有写权限的主体可以替换工具定义，
平台不提供加载时密码学证明。需要用户确认后才能按此实施。

### 4. 范围边界与明确非目标

本 ADR 范围内：

- 签名撤销列表的格式、签名、发现、检查点、离线包行为与错误码。
- 兼容元数据的 v1 取舍与各检查点边界。
- 安装文件信任模型与部署补偿。
- 相应契约、CLI/控制台行为、测试、运维手册与证据。

明确不做：

- 账号、评分、评论、支付、分成、交易与结算。
- 托管市场服务、公网 registry、第三方发布门户。
- 自动更新、自动启用、自动停用、自动卸载已安装包。
- 代码型插件上架与执行；CLI 执行语义仍按 ADR-0060。
- 运行时撤销检查（v1 的已安装包残余风险，见第 1.4 节）。
- 多副本共享市场安装状态（P2，需单独 ADR）。
- legacy 控制台退役、Windows Job 回退（P2，各自需要决策）。
- 兼容矩阵自动化、跨平台/跨依赖版本验证（P3；新增元数据语义需新 ADR）。
- 新的信任锚、新的签名算法或密钥托管方案。

## 契约变更

- `docs/contracts/market.md`：新增 `revocations.json` 模型、签名范围、发现规则、
  检查点表、离线包成员、`market_revoked` 错误码、兼容检查边界与安装文件信任
  说明。
- `docs/contracts/market_revocations.schema.json`（新文件）：由
  `scripts/export_contracts.py` 从新的 `MarketRevocations` 模型导出。
- `docs/contracts/market.schema.json` 与 `market_index.schema.json`：不变。
- `docs/contracts/cli.md`：`market verify` 增加可选 `--market-revocations FILE`；
  `<id>.json` 明确为本地写信任，加载不复核目录；写明 `market_revoked` 的 CLI
  文本与退出码。
- `docs/contracts/console.md`：目录过滤已撤销条目；安装命中返回 409
  `market_revoked`；错误映射表补一行。
- `docs/guides/operations.md`：撤销公告与离线包刷新、安装目录权限/只读挂载、
  已安装包处置 runbook、残余风险。
- `docs/contracts/market.md` 的“守护用例”必须引用真实存在的测试名；
  由 `scripts/check_specs.py` 与代码切片共同锁定。

## 错误码

| 码 | 场景 | 退出/HTTP |
| --- | --- | --- |
| `market_revoked`（新） | 目标 `(id, version)` 命中已验签的撤销列表 | CLI 退出 1；控制台 409 |
| `market_invalid` | 撤销文件字段非法、`(id, version)` 重复、reason 超限、`catalog_id` 未配置 | CLI 退出 1；控制台 400 |
| `market_untrusted` | 撤销文件签名无效、`key_id` 不在该目录组 | CLI 退出 1；控制台 403 |
| `market_mismatch` | 撤销文件 `catalog_id` 与索引不一致，或 `package_digest` 不匹配 | CLI 退出 1；控制台 409 |
| `market_limit` | 撤销文件超过 1 MiB 或条目超过 4096 | CLI 退出 1；控制台 413 |
| `market_unavailable` | 撤销文件存在但不可读、HTTP 非 404 错误 | CLI 退出 1；控制台 502 |

- 自动发现的撤销文件不存在不是错误：按“没有撤销数据”继续，但文档必须说明
  混合版本与离线包的边界。显式 `--market-revocations FILE` 指向不存在的文件
  按 `market_unavailable` 拒绝，不能把“给了但没读到”当成“没有撤销”。
- CLI 文本：`market install failed: market_revoked: <id>@<version> is revoked:
  <reason>`；不输出包内容或信任键。
- `market verify` 只有在显式给了 `--market-revocations FILE` 时才可能返回
  `market_revoked`；目录命令自动发现同级文件。

## 迁移与兼容

- `market.json`、`index.json` 与已发布的包全部保持有效；本 ADR 不改它们的
  schema。
- 目录新增的 `revocations.json` 对旧客户端是**未知文件**：旧客户端不会主动
  读取，因此不会报错，但也不会获得撤销保护。混合版本期间必须把“旧客户端
  不检查撤销”写进发布说明。
- 离线包新增可选 `revocations.json` 成员。旧客户端按 ADR-0059 的“未引用成员
  即拒绝”会拒绝含该成员的新包；这是**有意的 fail-closed**，不做静默丢弃。
  升级两端后再生成/导入新包；需要旧客户端时继续使用旧包，并明确它不含撤销
  数据。
- `<target-dir>/<id>.json` 与 `.market/installed.json` 的格式不变，现有安装
  无需迁移。
- `market verify` 的新参数是可选的，旧命令不变；目录命令自动行为变化只在
  “目录带撤销文件”时出现。
- 控制台目录可能返回更少条目，安装可能新增 409 `market_revoked`；这是加法
  行为，不改变成功响应结构。
- 回滚方式：移除目录的 `revocations.json` 或使用不含它的离线包即可恢复到
  ADR-0059 行为；必须在变更记录里写明这是安全能力降级。

## 后果

- 目录维护者需要维护撤销列表、在公告后重签并重新生成离线包；多了一份需要
  签名和 CI 校验的制品。
- 坏包可以按版本精准撤销，不必让整个发布者失效；发布者键泄露时仍用删键，
  两者互补。
- 已安装包不会自动停用；安全事件响应依赖运维 runbook，平台不提供运行时
  杀开关，这是 v1 的明确取舍。
- 兼容语义保持简单，避免把未验证的依赖声明伪装成平台保证；代价是用户仍需
  自己判断工具/依赖兼容性。
- 安装文件按本地写信任处理，文档不再暗示“加载时仍验签”；代价是必须依赖
  文件权限与只读挂载，残余风险需要用户接受。
- 没有新增密码学原语或信任锚，复用现有 Ed25519、`canonical_digest` 与信任键
  文件。

## 备选方案

1. **只保留“删除信任键”**：否决。爆炸半径是发布者级，无法按版本撤销，也无法
   在离线环境发布撤销公告。
2. **撤销列表由发布者键签**：否决。发布者键泄露时，攻击者既能签坏包也能签
   “未撤销”；逐发布者分发撤销列表还会增加信任配置面。目录键是单一治理权威。
3. **带 `next_update`/过期时间的 CRL**：后置。需要时钟、新鲜度与离线容忍策略；
   v1 只用 `generated_at` 作信息字段，不把过期时间当安全判据。
4. **加载时向目录复核安装文件**：否决。网关没有目录/网络/信任键，离线不可用；
   能写安装目录的主体也能改目录缓存，复核不建立新边界。
5. **在安装文件里嵌摘要/签名**：不作为安全边界。安装端没有发布者私钥；平台
   签名会引入新密钥托管，且同一主机写者仍可同时替换文件与签名。将来可作为
   只读 provenance 加法字段，但不能替代文件权限。
6. **现在引入依赖版本范围与工具兼容矩阵**：否决为 v1。没有统一验证器时会误导
   用户；执行外部命令探测版本会扩大执行面。留到 P3，新增语义时另开 ADR。
7. **撤销后自动停用/删除已安装包**：否决为 v1。会无预警打断运行中的工作负载，
   也没有跨副本原子性；改为运维 runbook 显式处置。
8. **托管撤销服务/公网 registry**：超出范围，ADR-0059 已明确不做。

## 切片（已确认）

建议顺序如下；实际编号以 `docs/PROGRESS.md` 为准（387 核心、388 接入、
389 安装文件信任、390 兼容边界）。

1. **SLICE-387（full，安全面）撤销列表核心**：`MarketRevocations` 模型、
   `revocation_digest`、Ed25519 验签、大小/条目/reason 校验、
   `market verify --market-revocations FILE`、`market_revoked` 错误码、契约
   `docs/contracts/market.md` 与 `market_revocations.schema.json`；先红后绿。
2. **SLICE-388（full，安全面）撤销检查接入目录与安装**：目录/URL 自动发现、
   `list`/`show`/`install`/`import-bundle`/`bundle`、控制台目录过滤与 409
   `market_revoked`、离线包成员、`docs/contracts/console.md` 更新；覆盖撤销
   文件缺失、无效、签名错误、摘要不匹配与 `--force`/`--allow-downgrade` 不能
   绕过。
3. **SLICE-389（micro 或 docs-only）安装文件信任落地**：把第 3 节的威胁模型、
   部署控制与 runbook 写进 `docs/contracts/cli.md` 与
   `docs/guides/operations.md`；补锁定用例，确认加载只做结构/路径校验、不回源
   目录；若发现代码与文档不一致，按 micro 修正。
4. **SLICE-390（micro）兼容边界锁定**：契约写清第 2 节检查点表，补用例锁定
   `list` 不过滤平台、`install` 强制平台、`--cli-path` 才检查 OS/二进制、
   `requires.binaries[].version` 不执行；不改 schema。
5. **后续（另开 ADR/切片）**：运行时撤销检查、P3 兼容矩阵、多副本市场状态。

## 待用户确认（已确认）

以下 8 项已于 2026-12-12 由用户逐条确认，保留原文作为记录：

1. **撤销权威**：包/版本撤销列表由目录键签，发布者不自签；目录键/发布者键
   泄露仍靠从信任文件删除。接受“一个目录一份撤销列表、按 `(id, version)`
   精确撤销、可选 `package_digest`”。
2. **离线包兼容**：接受在离线包内加入可选 `revocations.json`，并接受旧客户端
   会 fail-closed 拒绝含该成员的新包（升级两端后再用）。
3. **已安装包处置**：接受“不自动停用/删除、拒绝升级/重装、运行时 v1 不检查、
   由运维 runbook 处置”的组合；如果要求运行时检查，需要另加网关参数与契约。
4. **兼容元数据**：接受 v1 不新增依赖/工具兼容字段，只强制平台范围；
   `requires.binaries[].version` 保持 advisory，兼容矩阵留到 P3。
5. **安装文件信任**：接受把 `<target-dir>` 作为本地可信状态，不在加载时向
   目录复核，也不把摘要/签名嵌入安装文件；接受第 3 节的残余风险与部署补偿。
   这是新的安全风险接受，必须由用户明确确认。
6. **错误码与状态码**：接受新增 `market_revoked`（CLI 退出 1、控制台 409）及
   “错误码”一节的映射。
7. **切片顺序**：接受“先核心、再接入、再文档/兼容锁定”的顺序；确认后把
   386–389 写入 `docs/PROGRESS.md` 并分配 spec。
8. **非目标**：确认第 4 节的非目标清单；尤其确认运行时撤销与 P2/P3 不随本
   ADR 一起实现。

## 残余风险

1. **安装文件本地写信任**：能写安装目录的主体可替换 CLI 工具定义；平台不提供
   加载时密码学证明。补偿是文件权限、只读挂载与安装/运行分离。
2. **运行时未检查撤销**：已安装的 CLI 包在被撤销后仍会继续执行，直到运维删除
   或停用；这不是运行时杀开关。
3. **撤销文件缺失、过期或可回放**：没有 `next_update`/过期时间，能控制目录
   文件服务的主体可以回放旧列表；离线包也可能不含撤销数据。部署需要控制目录
   来源与刷新流程。
4. **目录键泄露**：攻击者可以签恶意撤销列表（拒绝服务）或删掉撤销；信任键
   文件本身的保护在平台之外。发布者键泄露时，删键会让该发布者全部包失效，
   已安装包仍不受运行时影响。
5. **目录作用域**：同一包在多个目录中可能只在一个目录被撤销；客户端只信任
   自己配置的目录，不做跨目录合并。
6. **混合版本**：旧客户端忽略目录撤销文件，可能继续安装已撤销版本；旧客户端
   会拒绝含 `revocations.json` 的新离线包。
7. **连接器运行时撤销**：连接器没有稳定的版本字段，安装时可按目录版本检查，
   运行时无法按版本匹配；v1 不承诺连接器运行时撤销。
8. **抗回滚状态可写**：`.market/installed.json` 与本 ADR 的安装文件同属本地
   写信任，能改写它可以绕过降级保护。
9. **兼容性仍是单轴**：平台范围之外没有依赖/工具版本验证；用户需自行判断。
10. **撤销公告与审计**：CLI 的 `market install` 目前没有平台审计事件；撤销
    发布在目录侧，平台只保留错误与退出码。需要审计的部署应由流水线记录命令
    与包摘要。
