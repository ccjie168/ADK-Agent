# 生态市场包契约（ADR-0059）

一个市场包是目录或 zip，包根有 `market.json`；包内含声明式资产文件。v1 只接受
只读资产，安装后默认 disabled。包本身不执行代码。

## `market.json`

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

- `schema_version` 固定为 `1`。
- `id`：`^[a-z0-9][a-z0-9._-]*$`，至少三段，第一段等于 `kind`，全局唯一。
- `kind`：`connector`、`template`、`policy`、`eval`、`cli`。`plugin` 及未知值
  拒绝（`market_invalid`）。`cli` 是 ADR-0060 的声明式只读命令模板，资产类型
  固定为 `cli`。
- `version`：semver，`^\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.-]+)?$`。
- `owner`/`description`：1–200 字符；`license`：1–100 字符。
- `platform`：`min`/`max` 为 semver，闭区间；当前平台版本为 `adk_agent.__version__`。
- `permissions.read_only` 必须为 `true`；`network_hosts` 与 `secrets` 必填（可为
  空数组），最多各 32 项；`secrets` 每项以 `secret://` 开头。
- `data_classes`：`public`/`internal`/`confidential`/`restricted`，最多 4 项。
- `risk_level`：`L1`–`L4`。
- `assets`：1–128 项，`path` 唯一；`digest` 是资产文件的裸 sha256（bare hex）。
  未列入 `assets` 的文件不得出现在包内（`market.json` 除外）。
- `signature`：128 hex；`key_id`：1–64 安全字符。
- `created_at` 必须带时区；不参与摘要。
- `extra="forbid"`，未知字段拒绝。

## `index.json`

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

- `catalog_id`：1–64 安全字符，必须已配置在 `catalogs` 组中。
- `entries`：1–1000 项，`(id, version)` 唯一；超过 1000 项按 `market_invalid`
  拒绝（模型层上限，不是 `market_limit`）。
- 条目字段与 `market.json` 同名语义一致；`permissions` 只含 `read_only` 且必须
  为 `true`；`package_digest` 是包树的 `package_digest`；`package_path` 必须
  通过路径规则且指向目录内相对路径。
- `generated_at` 必须带时区，不入摘要，仅作信息字段。
- `signature` 是 Ed25519 对裸十六进制 `catalog_digest` 字符串的签名；`key_id`
  指向该 `catalog_id` 组内的可信目录键。

`catalog_digest` 使用与 `package_digest` 相同的序列化规则，覆盖除 `signature`
与 `generated_at` 外的全部字段。

## `revocations.json`（ADR-0061）

可选的撤销列表，与目录索引同级：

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

- `schema_version` 固定为 `1`；`catalog_id` 规则与 `index.json` 相同。
- `entries`：0–4096 项，`(id, version)` 唯一；空数组合法，表示目录已签名声明
  当前无撤销。`id` 规则与包 id 相同；`version` 必须是 semver。
- `package_digest` 可选，填写时必须是 64 hex；用于钉住确切包字节。
- `reason` 可选，1–200 字符，含控制字符（含换行）即拒绝；只用于人读与错误
  详情。`revoked_at` 可选，必须带时区，参与摘要但不用于新鲜度判断。
- 不支持通配符或“整个 id”；撤销全部版本需要逐版本列出，或删除发布者键。
- `generated_at` 必须带时区，不参与摘要；`signature`/`key_id` 规则与索引相同。
- `revocation_digest` 使用 `canonical_digest` 覆盖除 `signature` 与
  `generated_at` 外的全部字段；`signature` 是 Ed25519 对裸十六进制
  `revocation_digest` 字符串的签名。时间字段按模型序列化后的 RFC 3339 值参与
  摘要。
- 文件不超过 1 MiB；超过按 `market_limit` 拒绝。
- **签署者**：只接受该 `catalog_id` 对应 `catalogs` 组内的键；发布者键不能签
  撤销列表。`key_id` 不在组内或签名无效按 `market_untrusted` 拒绝。
- **作用域**：一个目录一份列表；与同目录 `index.json` 比对时 `catalog_id`
  必须相等，否则 `market_mismatch`。独立 `market verify --market-revocations
  FILE` 没有索引，只按列表自身 `catalog_id` 找信任组。
- **发现顺序**：本地目录取 `<catalog>/revocations.json`（`--catalog` 指向
  `index.json` 时取同目录）；URL 目录取索引 URL 同级的 `revocations.json`。
  本地不存在或 HTTP 404 视为“没有撤销数据”；其他读取/验签错误 fail-closed，
  不回退到其他目录或发布者键。
- 显式 `--market-revocations FILE` 指向不存在的文件按 `market_unavailable`
  拒绝，不能当成“没有撤销”。

### 撤销检查点

| 操作 | 撤销检查 | 行为 |
| --- | --- | --- |
| `market verify PATH --market-revocations FILE` | 给了才检查 | 命中 `market_revoked`；不给时保持纯包校验 |
| `market list` | 读取同级撤销列表 | 过滤已撤销条目；列表或撤销文件无效时整体失败 |
| `market show ID [--version V]` | 读取同级撤销列表 | 指定版本被撤销返回 `market_revoked`；未指定时选未撤销的最高版本 |
| `market install` | 读取同级撤销列表，验包后、落盘前检查 | 命中 `market_revoked`；`--force`/`--allow-downgrade` 不能覆盖 |
| `market import-bundle` | 读取离线包内 `revocations.json` | 与 install 同一判据 |
| `market bundle` | 读取同级撤销列表 | 目录有撤销文件时验签后写入离线包 |

- 撤销是安装侧控制，不是运行时杀开关。已安装的包不会因列表更新自动停用、
  删除或回滚；只拒绝新的安装、升级与重装。
- 撤销条目 `package_digest` 与实际包摘要或目录条目摘要不一致时按
  `market_mismatch` fail-closed，不静默放行。
- `market install`/`import-bundle` 的撤销检查在包摘要、发布者签名、平台与
  一致性认证之后、落盘之前执行；错误详情带 `id`、`version` 与 `reason`，
  不回显包内容或信任键。

## 目录来源

- `--catalog DIR` 读取 `DIR/index.json`；`--catalog URL` 只接受 `https://` 与
  回环 `http://127.0.0.1`、`http://localhost`、`http://[::1]`；URL 不得携带
  用户名或密码。
- URL 目录的包路径相对索引 URL 所在目录解析（`.../dir/index.json` 的包在
  `.../dir/<package_path>`）。
- 不跟随重定向、不读代理环境变量、超时 10 秒；索引不超过 1 MiB，本地与远端都
  在读取前/流式读取时截断。
- 索引的 `catalog_id` 不在 `catalogs` 中时直接拒绝，不回退到其他组。

## 构建

源目录布局：

```
<source>/<package>/
  market.json          # 不含 signature/key_id/created_at，assets 只有 path/type
  openapi.json ...     # 资产文件
```

命令：

```
python scripts/build_market.py --source DIR --out DIR \
  --catalog-id official \
  --catalog-key CATALOG.pem --catalog-key-id catalog-1 \
  --publisher-key PUBLISHER.pem --key-id market-1 [--force]
```

- `--out` 必须在 `--source` 之外，且不能是源的祖先或子目录；已存在时必须给
  `--force`。
- 构建时重算每个资产摘要，写入 `market.json`，计算 `package_digest` 并签名。
- 每个包落盘前调用 `verify_market_package_bytes`（含一致性认证）；失败退出 1
  `market_invalid`。
- 输出先写到随机临时目录，全部成功后才替换 `--out`（旧目录先改名为随机备份，替换后删除；替换失败则恢复旧输出）；输出
  `<out>/packages/<id>-<version>.zip` 与 `<out>/index.json`。
- `market.json` 与资产路径都必须留在源目录内；符号链接拒绝。
- 仓库不保存私钥或构建产物；密钥由调用方临时提供。

## CLI 工具资产（ADR-0060）

`kind: cli` 的包恰好有一个 `type: cli` 资产，文件名通常为 `cli.json`：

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
      "args": {"name": {"type": "string", "pattern": "^[a-z0-9][a-z0-9.-]{0,62}$"}},
      "flags": [{"name": "--namespace", "value": {"pattern": "^[a-z0-9][a-z0-9-]{0,62}$"}}],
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

- `command` 是裸命令名或绝对路径（POSIX `/...` 或 Windows `X:\...` 或
  `X:/...`）。不得包含 shell 元字符、换行、NUL、`~`；绝对路径可含空格，但
  不能以点或空格结尾。Windows 路径在盘符后不得再出现 `:`（拒绝 ADS）。
  拒绝 shell/解释器/安装器（`sh`、`bash`、`powershell`、`cmd`、`sudo`、
  `curl`、`wget`、`apt`、`npm`、`env`、`xargs` 等，以及 `python*`、`pip*`、
  `perl*`、`ruby*`、`node*`、`php*` 族，按 basename 第一个点前的前缀判断）
  和 Windows shim 后缀 `.cmd`/`.bat`/`.ps1`/`.com`（大小写不敏感）。比较前
  去掉 Windows 会忽略的尾随点/空格和 `.exe` 后缀。
- `requires.binaries`：1–32 项，名称唯一且为裸命令名；`version` 可选，只允许
  semver 范围字符，最多 100 字符。平台不分发二进制。
- `requires.os`：`linux`/`darwin`/`windows` 的非空子集，唯一。
- `subcommands`：1–32 项，名称 `^[a-z][a-z0-9-]{0,62}$` 且唯一；
  `read_only` 必须为 `true`。`args` 是 0–16 个
  `^[a-z][a-z0-9_]{0,62}$` 键到值规格的映射，`flags` 0–32 项，
  名称 `^--[a-z][a-z0-9-]{0,62}$` 且同一子命令内唯一。
- 值规格（`args` 的值与 `flag.value`）只允许 `type`（`string`/`integer`/
  `boolean`）、`enum`（≤64 个标量）、`pattern`（≤200 字符的合法正则）；
  三者至少一个。平台不执行正则之外的业务语义。
- `output`：`json` 或 `text`；`timeout_seconds` 1–120；`max_output_bytes`
  64 KiB–4 MiB。
- `env`：0–16 项，键为 `^[A-Z_][A-Z0-9_]{0,63}$`，值为 `secret://` 引用。
  拒绝敏感名：`PATH`、`PATHEXT`、`COMSPEC`、`SYSTEMROOT`、`SYSTEMDRIVE`、
  `WINDIR`、`TEMP`、`TMP`、`TMPDIR`、`HOME`、`SHELL`、`IFS`、`BASH_ENV`、
  `ENV`、`NODE_OPTIONS`，以及 `LD_`、`DYLD_`、`PYTHON`、`NODE_`、`GIT_`
  前缀（大小写敏感，契约要求发布者用大写）。
- `extra="forbid"`；`cli` 包的风险等级必须为 L2–L4，L1 拒绝。
- 认证只做静态检查，**不执行** `command`，也不检查二进制是否存在；网关启用
  工具时才在 `--cli-path` 中解析 `command` 并执行一次 `<command> --version`
  （SLICE-381）。网关不读也不强制执行 `requires.os`/`requires.binaries`。
- `read_only: true` 是发布者声明，不是平台证明。

## 兼容检查边界（ADR-0061）

v1 只强制平台范围，不新增依赖/工具兼容字段。

- `market.json` 与 `index.json` 保持现有字段；`MarketPackage`、`MarketIndexEntry`
  与 `MarketPlatform` 仍是 `extra="forbid"`，`MarketPlatform` 只有 `min`/`max`。
  新增依赖版本、工具矩阵或权限兼容字段需要新 ADR。
- **唯一强制检查**是 `platform.min`/`platform.max`，闭区间，按
  `adk_agent.__version__` 用 `platform_supports` 判断。
- `permissions.read_only`、`network_hosts`、`secrets` 是授权与安装提示，不是
  兼容性判断；v1 不把它们与平台或工具版本做交叉校验。
- `requires.binaries[].version` 是发布者声明，属 advisory；验包、目录 CI 与
  安装都不执行外部命令，也不比较版本。

| 检查点 | 平台 `platform` | `requires.os` | 二进制存在 | 二进制版本 |
| --- | --- | --- | --- | --- |
| `market list`/`show` | 不检查，只展示 | 不检查 | 不检查 | 不检查 |
| `market verify` | 强制检查 | 不检查 | 不检查 | 不检查 |
| `market install`/`import-bundle` | 强制检查 | 仅 `--cli-path` 时检查 | 仅 `--cli-path` 时检查 | advisory，不检查 |
| 控制台目录 | 不检查，只展示 | 不检查 | 不检查 | 不检查 |
| 控制台安装 | 强制检查（复用 `fetch_market_package`） | 不适用（只装连接器） | 不适用 | 不适用 |

- `list`/`show` 不按平台过滤，是为了让用户看到完整目录并自行判断；`install`
  在真正落盘前以固定 `market_invalid` 拒绝范围外的包。
- 控制台目录同样只展示；安装复用 `fetch_market_package` 的强制平台检查。
- “目录可见/已认证”不等于“兼容本机”。安装成功也不等于本机可运行：`cli`
  包只在给了 `--cli-path` 时检查 OS 与二进制名称，未给时整段跳过；网关启用时
  自己在 `--cli-path` 中解析 `command` 并执行 `<command> --version`。
- 撤销过滤与平台展示相互独立：`list` 过滤已撤销条目，`show` 未指定版本时选
  未撤销的最高版本，两者都不因平台范围隐藏条目。

## 一致性认证

`market verify` 在包摘要、发布者签名与平台检查之后执行；`install` 与
`import-bundle` 复用同一套判断。失败统一 `market_invalid`，错误里带规则名与
资产路径，不回显内容。

- 所有可 UTF-8 或 UTF-16 解码的资产文本扫描常见真实密钥形态（AWS access key、
  PEM 私钥、`sk-`/`ghp_` 前缀 token）；可解析为 JSON 的资产再对解析后的规范化
  文本扫一遍。命中即拒绝；只允许 `secret://` 引用。
- `connector`：至少一个 `openapi` 资产；`openapi` 以 `3.` 开头；`servers`
  非空；每个 URL 为 https 或回环 http；`paths` 的路径项只允许
  `get`/`head`/`summary`/`description`/`servers`/`parameters` 与 `x-*` 扩展；
  拒绝 `$ref` 路径项与顶层 `webhooks`。
- `template`：资产可解析为 `ScenarioTemplate`；每个 `openapi_spec` 必须是包内
  资产路径；`auth_ref` 只允许 `secret://`（模型层已有）。
- `policy`：资产可解析为 `AccessPolicy`；任何 `role="admin"` 且 `allow` 含
  `*` 的绑定拒绝。
- `eval`：资产可解析为 `EvalSuiteSpec`；v1 只做静态校验，运行评估集仍是显式
  操作，不在 `verify`/安装中执行。
- `cli`：包内恰好一个 `cli` 资产且没有其他资产；资产可解析为 `CliToolSpec`，
  并满足上一节的命令、子命令、值规格与环境变量规则；风险等级不是 L1。认证
  不执行命令。
- 规则失败时 `verify` 与 `install` 均拒绝；目录 CI 不执行资产内容。

目录 CI：

```
python scripts/check_market.py --catalog DIR|URL --market-keys FILE
```

校验索引签名、条目身份与每个包的摘要/签名/一致性，成功输出
`verified <N> entries`；失败输出 `market check failed: <code>: <detail>` 并退出 1。
`cli` 包走与 `market verify` 相同的命令/子命令/环境静态认证；目录 CI 不执行
任何命令，也不检查二进制是否存在。

## 安装

```
adk-agent market install ID --catalog DIR|URL --market-keys FILE \
  --target connectors|templates|policies|evals|cli --target-dir DIR \
  [--cli-path DIRS] [--version V] [--force] [--allow-downgrade]
```

- 从目录找到 `(id, version)`；未给 `--version` 时取最高 semver。
- 包从目录根下 `package_path` 读取（URL 目录按同名路径拼接），重新执行
  SLICE-374 的包校验；包内 `id`/`kind`/`version` 必须与条目相等。
- 目标写入：
  - `connectors`：OpenAPI 资产导入 `FileConnectorStore`，默认 disabled；导入要求
    至少一个操作带 `operationId`，否则 `market_invalid`（`openapi:
    no_operations`），静态一致性认证不检查这一点；
  - `templates`/`policies`/`evals`：把资产文件写到
    `<target-dir>/<id>-<version><原扩展名>`；
  - `cli`：固定写到 `<target-dir>/<id>.json`，形状为
    `{"id","version","risk_level","data_classes","network_hosts","spec"}`，
    `spec` 是包内 `cli.json` 的内容（`InstalledCliTool`，见
    `docs/contracts/cli.md`）。默认不启用，不注册网关工具；`<id>.json` 已
    存在时同样要求 `--force`。
- `--cli-path DIRS` 只对 `--target cli` 生效：给了就检查 `requires.os`
  包含宿主 OS（`linux`/`darwin`/`windows`），且每个 `requires.binaries`
  名称能在 `DIRS`（`os.pathsep` 分隔）中解析为文件（Windows 只认 `.exe`，
  POSIX 要求可执行位）。检查不执行命令、不读版本。未给
  `--cli-path` 时整段 OS/二进制检查跳过，安装只做签名、摘要与静态一致性
  认证。`import-bundle` 接受同一组目标与 `--cli-path`。
- `<target-dir>/<id>.json` 与 `.market/installed.json` 都是本地写信任（ADR-0061
  第 3 节）：安装时的签名、摘要与一致性认证是信任建立点；网关加载只做结构、
  id/路径与命令存在性校验，不向目录复核、不联网，文件也不嵌签名或摘要。文件
  权限、只读挂载与安装/运行分离见 `docs/guides/operations.md` 的「市场安装与
  CLI 工具信任」。
- 安装写入与目标 kind 匹配的资产（不是 `assets[0]`）；校验过的类型与落盘的
  类型必须一致。
- 所有写入先写同目录临时文件再原子替换；目标已存在且未给 `--force` 时拒绝。
- `<target-dir>/.market/installed.json` 记录 `{id: version}`（放在隐藏子目录，
  避免被连接器/模板的 `*.json` 扫描当成资产）。目标已有同 id 的更高 semver 时
  拒绝，除非显式 `--allow-downgrade`；状态文件损坏时按 `market_invalid` 拒绝，
  不静默放行降级。semver 预发布版本低于同号的正式版本。
- 安装不启用连接器、不注册工具、不运行评估集。

## 安装状态与并发（ADR-0062）

v1 用**文件状态 + 标准库跨进程排他锁 + 单写者约束**保护一次安装的
read-modify-write；不新增依赖、不新增 CLI flag。

- **锁文件**：`<target-dir>/.market/install.lock`。放在隐藏状态目录，避免被
  连接器/模板的 `*.json` 扫描当成资产。**POSIX 锁文件为 0 字节**（`flock`
  不占用字节范围），**Windows 为 1 字节**（`msvcrt.locking` 需要锁一个字节
  范围；先取锁再在持锁状态下补写，避免与另一进程的强制字节锁冲突）。不含
  业务数据；释放时不删除，避免 unlink 与另一个写者 open 的竞争。
- **实现**：POSIX `fcntl.flock(fd, LOCK_EX | LOCK_NB)`，Windows
  `msvcrt.locking(fd, LK_NBLCK, 1)`；非阻塞尝试加有界退避。同一进程内另按
  目标目录加线程锁，等待在 worker 线程，不阻塞事件循环。
- **单一预算**：线程锁等待与 OS 锁等待共享同一个单调截止时间，默认总预算
  **30 秒**（实现常量，不暴露 flag），不是各 30 秒；任一段等待都消耗同一预算。
  获取期间协程被取消时，等待 worker 结束后释放已拿到的线程锁与 OS 锁
  （补偿），不遗留锁。
- **临界区**：完成参数、target kind 与包身份检查后进入锁，锁内完成
  `_read_state`、降级比较、目标存在性与 `--force` 判断、资产写入、
  `state[id]=version` 与状态写入、meta 更新。网络读取、目录验签、包下载与
  发布者签名校验在锁外完成。
- **失败方向与分类**：同一 30 秒预算内拿不到锁返回 `market_lock_timeout`；
  平台/文件系统不支持 advisory lock（如 `ENOLCK`/`ENOTSUP`）或锁文件
  `open`/`write` 因权限失败（`EACCES`/`EPERM`）返回 `market_lock_unavailable`。
  争用只在平台锁调用处判定：Windows `msvcrt.locking(LK_NBLCK)` 的 `EACCES`
  （errno 13）算 busy；POSIX `flock` 的 `EAGAIN`/`EWOULDBLOCK` 算 busy，
  `EACCES`/`EPERM` 不再算 busy。两者都在资产与状态写入之前失败，**不写任何
  安装内容**，不允许“拿不到锁就无锁继续”。
- **单写者约束**：锁只保证**同一目标目录同一时刻一个写者完成
  read-modify-write**，不保证不同目录之间一致。禁止多副本共享可写
  `<target-dir>`；文件锁不修复共享/网络文件系统的缓存、原子替换与锁语义。
  控制台安装只应在一个管理副本或发布流水线执行，网关以只读方式挂载安装目录。
  独立目录各自维护降级历史，状态键仍只有包 id。
- **多写者提示**：状态写成功后更新 `<target-dir>/.market/state.meta.json`：
  `{schema_version, writer:{host,pid,tool}, written_at, state_digest}`。
  下次安装发现 `writer.host` 与当前主机不同时写日志
  `market.state_multi_writer`；`state_digest` 与实际状态不一致时写
  `market.state_meta_mismatch`。二者只做日志/运维提示，**不改变安装结果、
  不自动修复、不是安全边界**；只能提示共享目录或用新版本写入过的写者。
- **迁移与混合版本**：`installed.json` 格式不变，现有安装无需迁移；新增文件是
  加法，旧版本忽略。旧版本/混合版本写者不取锁，升级期间仍可能丢状态；发布说明
  须写明同一目标目录只保留一个写者。回退到不取锁的版本会重新暴露并发丢更新。
- **外部后端 deferred**：Postgres/Redis 共享状态后端 v1 不实现；代码只保留
  文件状态端口的最小接缝。将来若批准，共享后端不可达时必须 fail closed
  （预留 `market_state_unavailable`）并禁止回退本地文件状态。

## 离线包

- `market bundle --out FILE --catalog DIR` 生成 zip，成员恰好为 `index.json`、
  每个条目的 `package_path`（目录内相对路径，通常是 `packages/...`）与可选的
  `revocations.json`（仅当目录存在该文件），不包含未引用文件。写出撤销成员前
  先验签。
- `market import-bundle FILE --market-keys FILE --target ... --target-dir DIR`
  先按第 2 节路径与大小规则校验成员集合，再验证索引签名、可选撤销文件签名与
  每个包，最后按 `install` 的同一套规则检查撤销并写入目标。
- 撤销文件仍不携带公钥；公钥由部署方通过 `--market-keys` 带外配置。
- 目录没有撤销文件时，离线包也不写该成员；导入端视为“没有撤销数据”。
- 未引用成员、重复/大小写冲突成员、被篡改的包、未知目录键一律拒绝。旧客户端
  会按“未引用成员”拒绝含 `revocations.json` 的新离线包，这是有意的
  fail-closed；升级两端后再生成/导入新包。
- `import-bundle` 仍**逐包加锁、非原子**：每个包独立完成 read-modify-write，
  中途失败不回滚已成功的包。CLI 输出成功/失败汇总，便于运维重试：

  ```json
  {"imported": 1, "ok": false, "succeeded": [{"id": "...", "version": "...", "path": "..."}],
   "failed": [{"id": "...", "version": "...", "error": "market_invalid"}]}
  ```

  人读为逐包 `installed ...` 与 `failed <id>@<version>: <code>: <detail>`，
  末尾一行 `imported <n>/<total> packages`。任一项失败时仍处理其余包，最终
  退出 1。

## 摘要

`canonical_digest(payload)` 与发布记录相同：`json.dumps(payload, sort_keys=True,
separators=(",", ":"), ensure_ascii=False)` 的 sha256，返回裸小写十六进制。

`package_digest` 覆盖成员集合与每个成员的字节：

1. 按相对 POSIX 路径排序全部成员（目录包与 zip 相同）。
2. 每个成员记为 `path + NUL + 文件 sha256 + 换行`。
3. `market.json` 的成员摘要用“去掉 `signature` 与 `created_at` 后按 `sort_keys`、
   紧凑分隔符、`ensure_ascii=False` 序列化”的 sha256，而不是原始文件字节（避免
   签名自身的循环引用）。`core.market.package_tree_digest` 是唯一实现。
4. 对第 2 步的字节串求 sha256，输出裸十六进制。

`signature` 是 Ed25519 对裸十六进制 `package_digest` 字符串的签名；签名原像编码与
`docs/contracts/release.md` 相同。

## 信任键

`--market-keys FILE` 与 `ADK_MARKET_KEYS` 是 JSON：

```json
{
  "catalogs": {"official": {"catalog-1": "<64 hex>"}},
  "publishers": {"market-1": "<64 hex>"}
}
```

- 两个组都必须存在；`publishers` 为空时所有包都未受信任。
- 目录索引只接受其 `catalog_id` 对应组内的键；未知 `catalog_id` 拒绝。
- 包签名只接受 `publishers` 组内的 `key_id`；同一键可同时出现在两处。
- 每个值必须是 64 hex Ed25519 公钥；键材料与 `--artifact-keys` 相同，文件结构
  不同。

## 路径安全

目录包、zip 包与后续离线包共用：

- 只允许相对 POSIX 路径；拒绝空路径、绝对路径、盘符、反斜杠、空段、`.`、`..`、
  符号链接；Windows 上额外拒绝 `:`、控制字符、保留设备名（大小写不敏感）与结尾
  点或空格。
- 每个路径解析后必须仍在包根内。
- 条目最多 256，单文件解压不超过 8 MiB，整包解压不超过 64 MiB，压缩比不超过
  100:1；zip 成员只按存储或 Deflate 读取。

## 错误码

| 码 | 含义 |
| --- | --- |
| `market_invalid` | 模型/字段非法（含签名缺失或格式错）、kind 不接受、`read_only` 非 true、平台范围外、缺信任键 |
| `market_untrusted` | key_id 未知、签名无效 |
| `market_mismatch` | 包摘要、资产摘要或成员集合与声明不符 |
| `market_unsafe` | 路径逃逸、符号链接、Windows 危险文件名 |
| `market_limit` | 包成员数、文件/包大小或压缩比超限；撤销文件超过 1 MiB 或超过 4096 项 |
| `market_unavailable` | 路径不可读、zip 损坏、非目录/zip、显式撤销文件不存在或不可读 |
| `market_revoked` | 目标 `(id, version)` 命中已验签的撤销列表 |
| `market_lock_timeout` | 同一 30 秒预算内拿不到 `<target-dir>/.market/install.lock`；不写安装资产或状态（`.market/` 目录与锁文件可能已创建） |
| `market_lock_unavailable` | 平台/文件系统不支持 advisory lock，或锁文件创建/写入因权限失败；不写安装资产或状态（`.market/` 目录与锁文件可能已创建） |

撤销文件字段非法、重复 `(id, version)`、`reason` 超限或 `catalog_id` 未配置按
`market_invalid`；撤销签名无效或 `key_id` 不在该目录组按 `market_untrusted`；
撤销 `catalog_id` 与索引不一致或 `package_digest` 不匹配按 `market_mismatch`。

CLI 失败时向 stderr 输出 `market <verb> failed: <code>: <detail>` 并退出 1。
`market_revoked` 的人读文本为
`<id>@<version> is revoked: <reason>`（无 `reason` 时省略冒号段）。

## CLI

```
adk-agent market verify PATH [--market-keys FILE] [--market-revocations FILE]
```

- 给了 `--market-revocations` 时，在包校验之后用该列表的 `catalog_id` 找
  `catalogs` 组验签并检查目标版本；命中退出 1 `market_revoked`。
- 未给时保持 ADR-0059 的纯包校验；目录命令自动发现同级撤销文件。

成功输出：

```
verified <kind> <id>@<version> package_digest=<hex> key=<key_id>
```

## 兼容矩阵工具（SLICE-400）

```
python scripts/market_matrix.py --catalog DIR|URL --market-keys FILE \
  [--platform-version V] [--check] [--json]
```

- 复用 `verify_market_index` 验签索引，并读取同级撤销列表；已撤销条目不计入矩阵。
- 每一行是一个可安装条目：`id`、`kind`、`version`、`platform.min`/`max`、
  当前平台是否支持（`platform_supports`，默认用 `adk_agent.__version__`，
  `--platform-version` 可指定待评估版本）。
- `cli` 条目会额外下载并验包，列出 `requires.os` 与 `requires.binaries`
  （名称与版本范围，advisory）；其他类型没有依赖元数据，平台范围外的 `cli`
  条目无法验包，两种情况依赖列都显示 `-`。
- 默认退出 0，只输出矩阵；`--check` 在存在不受当前平台支持的可安装条目时退出 1。
  `--platform-version` 必须是三段 semver，否则 `market_invalid`。其余输入错误
  按 `market <verb> failed: <code>: <detail>` 输出并退出 1；缺必需参数属 argparse
  用法错误，退出 2。
- `--json` 输出
  `{"platform_version","total","supported","unsupported","revoked","rows":[...]}`，
  `rows[]` 每项含 `id`/`kind`/`version`/`platform`/`supported`/`requires`。
- 不新增索引或包元数据字段，不做依赖版本交叉校验；新增依赖矩阵字段需要新 ADR
  （ADR-0061 的兼容边界不变）。

## 守护用例

- `tests/test_market_package.py::test_market_verify_rejects_an_undeclared_member`
- `tests/test_market_package.py::test_market_path_rejects_windows_hazards`
- `tests/test_market_package.py::test_market_loader_rejects_a_directory_junction`
- `tests/test_market_package.py::test_market_loader_rejects_a_corrupt_deflate_stream`
- `tests/test_market_package.py::test_market_trust_requires_role_groups`
- `tests/test_market_package.py::test_market_verify_cli_reports_codes`
- `tests/test_market_catalog.py::test_market_install_cli_writes_the_gateway_file`
- `tests/test_market_catalog.py::test_market_install_cli_rejects_a_wrong_target`
- `tests/test_market_catalog.py::test_market_install_cli_honors_force_and_downgrade`
- `tests/test_market_catalog.py::test_market_install_cli_checks_os_and_binaries`
- `tests/test_market_catalog.py::test_market_install_cli_rejects_a_non_executable_binary`
- `tests/test_market_catalog.py::test_market_install_cli_skips_the_binary_check_without_cli_path`
- `tests/test_market_catalog.py::test_market_install_cli_rejects_a_non_conforming_package`
- `tests/test_market_conformance.py::test_market_check_script_verifies_a_cli_package`
- `tests/test_market_conformance.py::test_market_check_script_rejects_an_invalid_cli_package`
- `tests/test_market_build.py::test_builtin_market_sources_build_and_verify`
- `tests/test_market_build.py::test_builtin_market_sources_include_a_cli_package`
- `tests/test_market_revocations.py::test_market_revocations_accept_a_signed_list`
- `tests/test_market_revocations.py::test_market_revocations_reject_a_tampered_signature`
- `tests/test_market_revocations.py::test_market_revocations_missing_file_is_not_an_error`
- `tests/test_market_revocations.py::test_market_verify_rejects_a_revoked_package`
- `tests/test_market_revocations.py::test_market_install_rejects_a_revoked_package`
- `tests/test_market_revocations.py::test_market_list_filters_revoked_entries`
- `tests/test_market_revocations.py::test_market_bundle_round_trips_revocations`
- `tests/test_market_revocations.py::test_market_import_bundle_rejects_a_revoked_package`
- `tests/test_market_compat_boundary.py::test_market_list_and_show_display_out_of_range_platforms`
- `tests/test_market_compat_boundary.py::test_market_verify_enforces_platform_bounds_with_market_invalid`
- `tests/test_market_compat_boundary.py::test_market_install_enforces_platform_bounds_with_market_invalid`
- `tests/test_market_compat_boundary.py::test_console_market_install_enforces_platform_bounds`
- `tests/test_market_compat_boundary.py::test_market_install_without_cli_path_skips_os_and_binary_checks`
- `tests/test_market_compat_boundary.py::test_requires_binary_version_is_advisory_and_never_executed`
- `tests/test_market_compat_boundary.py::test_market_gateway_enable_resolves_the_command_and_runs_version_check`
- `tests/test_market_compat_boundary.py::test_market_schema_rejects_new_compatibility_fields`
- `tests/test_market_install_lock.py::test_concurrent_installs_serialize_without_lost_update`
- `tests/test_market_install_lock.py::test_lock_timeout_fails_closed_without_writes`
- `tests/test_market_install_lock.py::test_unsupported_lock_backend_fails_closed`
- `tests/test_market_install_lock.py::test_state_meta_records_the_writer`
- `tests/test_market_install_lock.py::test_import_bundle_summary_reports_partial_failure`
