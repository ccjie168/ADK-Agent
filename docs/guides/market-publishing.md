# 第三方发布与目录接入

这份指南面向要为 ADK 生态目录发布资产的外部开发者：从包源目录、签名、本地验证，
到目录提交与 CI 认证。契约细节以 `docs/contracts/market.md`、`docs/contracts/cli.md`
为准；安装侧的信任模型见 `docs/guides/operations.md` 的「市场安装与 CLI 工具信任」。

## 适用范围（v1）

v1 的市场是**签名目录 + 静态一致性认证 + 可选离线包**，不是交易市场：

- 资产只有声明式只读的 `connector`、`template`、`policy`、`eval`、`cli` 五类。
  `plugin` 与未知类型拒绝；平台不执行包内代码，也不分发二进制。
- 没有账号体系、上传 API、评分、评论与交易。目录是目录运营方维护的
  `index.json` 与包文件，消费方通过 `--catalog DIR|URL` 读取。
- 目录索引由目录键签名；包由发布键签名。两者都是 Ed25519，公钥由消费方通过
  `--market-keys` 或 `ADK_MARKET_KEYS` 带外配置。
- `cli` 包只发布命令模板（argv 白名单），真实二进制由部署方自行安装。网关用
  `--cli-tools-dir` 读取安装文件，用 `--cli-enable` 选择工具，用 `--cli-path`
  解析命令并执行一次 `<command> --version`。

## 发布者要交付的三样东西

1. **包源目录**：`market.json` 加资产文件，未签名的源形态。
2. **签名的目录与包**：由 `scripts/build_market.py` 生成 `packages/*.zip` 与
   `index.json`。
3. **消费方信任文件**：只含公钥的 JSON，通常叫 `market-trust.json`。

v1 没有独立的发布者 Python 包；构建脚本随本仓库提供，发布者需要检出本仓库
（或把脚本与 `src/adk_agent` 一起打包进自己的流水线）运行。

## 1. 包源目录

源目录布局（一个子目录一个包；未声明的文件不会进入包，构建也不报错）：

```
market-src/
  connector.acme.inventory/
    market.json
    openapi.json
  cli.acme.kubectl/
    market.json
    cli.json
```

`market.json` 的源形态不含 `signature`、`key_id`、`created_at`；`assets` 每项只写
`path` 与 `type`，摘要由构建脚本重算后写入：

```json
{
  "schema_version": 1,
  "id": "connector.acme.inventory",
  "kind": "connector",
  "version": "1.0.0",
  "owner": "Acme",
  "description": "Acme inventory read-only connector",
  "license": "Apache-2.0",
  "platform": {"min": "0.1.0", "max": "0.2.0"},
  "permissions": {
    "read_only": true,
    "network_hosts": ["inventory.acme.example"],
    "secrets": ["secret://local/acme-inventory"]
  },
  "data_classes": ["internal"],
  "risk_level": "L2",
  "assets": [{"path": "openapi.json", "type": "openapi"}]
}
```

硬性约束：

- `id` 至少三段，第一段等于 `kind`，全局唯一，例如 `connector.acme.inventory`。
- `permissions.read_only` 必须为 `true`；`network_hosts` 与 `secrets` 必填，可为
  空数组；密钥只能写 `secret://` 引用，不能写值。
- `platform.min`/`platform.max` 是闭区间，安装与 `market verify` 按
  `adk_agent.__version__` 强制检查；`list`/`show` 只展示不过滤。
- 只有列入 `assets` 的文件才会进入包；未声明文件被忽略。符号链接、路径逃逸与
  Windows 危险文件名直接拒绝。
- 资产文本会扫描常见真实密钥形态（AWS access key、PEM 私钥、`sk-`/`ghp_`
  前缀 token），命中即拒绝。

各类资产的静态一致性要求：

| `kind` | 资产 | 一致性规则 |
| --- | --- | --- |
| `connector` | 至少一个 `openapi` | OpenAPI 3.x，`servers` 非空且为 https 或回环 http；路径项只允许 `get`/`head`/`summary`/`description`/`servers`/`parameters` 与 `x-*` 扩展；拒绝 `$ref` 路径项与非空顶层 `webhooks`；安装导入时至少一个操作带 `operationId` |
| `template` | 场景模板 JSON | 可解析为 `ScenarioTemplate`；`openapi_spec` 必须是包内资产；`auth_ref` 只允许 `secret://` |
| `policy` | `AccessPolicy` JSON | 可解析；不允许 `role="admin"` 且 `allow` 含 `*` 的绑定 |
| `eval` | 评估集 JSON | 可解析为 `EvalSuiteSpec`；只做静态校验，不在验证或安装时运行 |
| `cli` | 恰好一个 `type: cli` 资产且没有其他资产（文件名通常为 `cli.json`） | 可解析为 `CliToolSpec`；风险等级 L2–L4；命令、子命令、值规格与环境变量规则见下节 |

## 2. 生成密钥与信任文件

两把钥匙分工不同：

- **目录键**：签 `index.json` 与 `revocations.json`，由目录运营方持有。
- **发布键**：签每个包的 `package_digest`，由发布者持有。

`key_id` 是公开名字，不是秘密。先设好仓库位置与解释器，再在一个**仓库之外的
工作目录**运行后面的块：PEM 会写进当前目录，而本仓库不忽略 `*.pem`。解释器可用
检出里的本地 `.venv`（仓库不提交该目录；没有就自行创建并
`pip install -e ".[publish]"`），也可用装好本包的任意 Python。

```bash
ADK_REPO=/path/to/ADK-Agent
PY="$ADK_REPO/.venv/Scripts/python.exe"   # Linux/macOS: "$ADK_REPO/.venv/bin/python"
```

```bash
"$PY" - <<'KEYGEN'
import json

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey


def make(name: str) -> str:
    key = Ed25519PrivateKey.generate()
    with open(f"{name}.pem", "wb") as handle:
        handle.write(
            key.private_bytes(
                serialization.Encoding.PEM,
                serialization.PrivateFormat.PKCS8,
                serialization.NoEncryption(),
            )
        )
    return key.public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw
    ).hex()


trust = {
    "catalogs": {"acme": {"acme-catalog-1": make("catalog")}},
    "publishers": {"acme-market-1": make("publisher")},
}
with open("market-trust.json", "w", encoding="utf-8") as handle:
    json.dump(trust, handle, indent=2)
KEYGEN
```

- 私钥只放在发布流水线的秘密存储里，**不要**提交仓库，也不要写进包。
- `market-trust.json` 只含公钥，可以提交给消费方或放进仓库。
- 两个组都必须存在；`publishers` 为空时任何包都不可信。未知 `catalog_id` 或
  未知 `key_id` 一律拒绝，不回退到其他组。

## 3. 构建与签名

```bash
"$PY" "$ADK_REPO/scripts/build_market.py" \
  --source ./market-src --out ./catalog \
  --catalog-id acme --catalog-key ./catalog.pem --catalog-key-id acme-catalog-1 \
  --publisher-key ./publisher.pem --key-id acme-market-1
```

构建脚本会：

- 重算每个资产摘要，写入每包 `market.json`；
- 计算 `package_digest`，用发布键签名；
- 对每个包执行与 `market verify` 相同的校验（摘要、签名、平台、一致性）后才落盘，
  失败退出 1；
- 先写随机临时目录，全部成功后替换 `--out`（旧输出先改名为随机备份，替换失败
  则恢复；两步之间进程崩溃可能只剩备份）；`--out` 必须与 `--source` 分离，
  已存在时必须给 `--force`；
- 输出 `<out>/index.json` 与 `<out>/packages/<id>-<version>.zip`。

注意：一次构建对源树里的**所有包使用同一把发布键**（`--publisher-key`/`--key-id`）。
需要多把发布键时，由目录运营方拆分构建流程或重签。

## 4. 本地验证

构建完成后先在本地跑一遍目录 CI，再提交：

```bash
"$PY" "$ADK_REPO/scripts/check_market.py" \
  --catalog ./catalog --market-keys ./market-trust.json
# verified <N> entries（N 为目录条目数）
```

也可以单独验证一个包：

```bash
"$PY" -m adk_agent market verify \
  ./catalog/packages/connector.acme.inventory-1.0.0.zip \
  --market-keys ./market-trust.json
# verified connector connector.acme.inventory@1.0.0 package_digest=<64 hex> key=acme-market-1
```

消费者视角：

```bash
"$PY" -m adk_agent market list \
  --catalog ./catalog --market-keys ./market-trust.json
"$PY" -m adk_agent market show connector.acme.inventory \
  --catalog ./catalog --market-keys ./market-trust.json
"$PY" -m adk_agent market install connector.acme.inventory \
  --catalog ./catalog --market-keys ./market-trust.json \
  --target connectors --target-dir ./connectors
```

- 验证与安装都不执行包内容，所以 CI 可以安全运行。
- `market verify` 强制平台检查；`install` 在落盘前以 `market_invalid` 拒绝平台
  范围外的包。
- 连接器安装还要求 OpenAPI 至少有一个带 `operationId` 的 `get`/`head` 操作，
  否则 `market_invalid`（`openapi: no_operations`）；静态认证不检查这一点。
- 连接器安装后默认 disabled，启用仍需
  `connectors enable --connectors-dir <DIR> --id <id> --auth-ref secret://...`。
  控制面（`--registry-url`）存储没有 enable 接口，启用只支持文件存储模式。
- 安装写 `<target-dir>/.market/installed.json` 防降级；没有
  `--allow-downgrade` 时拒绝更低 semver。

## 5. 目录提交

v1 没有上传 API，也没有目录服务端。三条路径：

### 提交到本仓库的官方目录

在 `market/sources/<包名>/` 下提交 `market.json` 与资产，PR 里附上
`check_market.py` 的本地输出。合并后由维护者在仓库检出上用
`scripts/build_market.py` 以官方发布键手工重签；仓库当前没有自动发布流水线
（`.github/workflows` 里没有 `build_market`），也没有跟踪的官方 `index.json`。
因此包内 `key_id` 是官方值，不是提交者的。这是当前官方目录唯一支持的发布方式。

### 自建目录

用自己的目录键与发布键运行上面的构建命令，输出目录放到任意 https 或回环 http
静态站点（或直接分发目录包）。消费方信任文件里加：

```json
{"catalogs": {"acme": {"acme-catalog-1": "<64 hex>"}},
 "publishers": {"acme-market-1": "<64 hex>"}}
```

### 进入他方目录

只有公钥还不够：签名需要私钥，运营方拿到你的公钥也无法用你的 `key_id` 签包。
当前 `build_market.py` 一次构建只用调用方提供的一把发布键，且没有“接收已签名
包”的入口，所以实际可行的做法是：

- 运营方扩展流水线以接收并验证你已签名的包（当前脚本不支持，需要改造）；
- 或运营方用自己的发布键重签你的包，此时包内 `key_id` 变成运营方的值。

双方需带外确认采用哪种方式、最终的 `key_id` 与 `package_digest`，并把包摘要
记入发布证据。v1 不提供自助上传。

不得使用已有目录的 `catalog_id` 发布，除非持有该目录的签名键；索引验签只认
`catalogs.<catalog_id>` 组内的键。

## 6. CI 认证

发布者 CI 建议拆成两步：构建与验证在同一个需要私钥的 job；消费者或目录运营方
的只读校验用公钥即可。

```yaml
jobs:
  publish:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with:
          python-version: "3.13"
      - run: pip install -e ".[dev,publish]"
      - name: Build signed catalog
        env:
          CATALOG_KEY: ${{ secrets.ADK_CATALOG_KEY }}
          PUBLISHER_KEY: ${{ secrets.ADK_PUBLISHER_KEY }}
        run: |
          trap 'rm -f catalog.pem publisher.pem' EXIT
          printf '%s' "$CATALOG_KEY" > catalog.pem
          printf '%s' "$PUBLISHER_KEY" > publisher.pem
          python scripts/build_market.py \
            --source market-src --out catalog \
            --catalog-id acme --catalog-key catalog.pem --catalog-key-id acme-catalog-1 \
            --publisher-key publisher.pem --key-id acme-market-1
      - name: Verify catalog
        run: python scripts/check_market.py --catalog catalog --market-keys market-trust.json
      - uses: actions/upload-artifact@v4
        with:
          name: catalog
          path: catalog/
```

- `market-trust.json` 里只有公钥，随仓库提交；私钥只从 secrets 注入，用
  `trap ... EXIT` 保证构建失败时也删除，不让私钥留在 runner 工作区。
- `ADK_MARKET_KEYS` 适用于 `adk-agent market list/show/install` 等子命令，控制台
  也读取它；`scripts/check_market.py` 的 `--market-keys` 是必填文件参数，没有
  环境变量回退。
- 不要为了“跑通验证”在 CI 里放宽一致性规则或跳过签名；失败时脚本输出
  `market check failed: <code>: <detail>` 并退出 1。
- 下载别人的目录做校验时，URL 只接受 `https://` 或回环 http，不跟随重定向，
  不读代理环境变量，索引不超过 1 MiB。

## 7. 撤销与密钥轮换

- 撤销列表 `revocations.json` 与 `index.json` 同级，**只能用目录键签名**；发布
  键不能签撤销。`list`/`show`/`install`/`bundle` 自动发现同级撤销文件；
  `import-bundle` 读取离线包内的 `revocations.json` 成员，不查同级目录。
- 撤销是安装侧控制：已安装的包不会自动停用、删除或回滚；只拒绝新的安装、升级
  与重装。`--force` 与 `--allow-downgrade` 不能覆盖撤销。
- 撤销全部版本需要逐版本列出，或让目录运营方删除发布者键（删除后该键签的所有
  包都不可信）。
- 轮换发布键：新增 `key_id` 并让目录运营方加入信任组，重签并发布新版本；旧包与
  旧键保留到不再需要为止。轮换不改变包 `id` 与 semver 规则。
- 目录运营方轮换目录键时，消费方必须同步更新 `catalogs.<catalog_id>`；未知
  `key_id` 按 `market_untrusted` 拒绝，不会静默回退。

## 8. CLI 包的额外要求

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
      "args": {"resource": {"enum": ["pods", "deployments", "events"]}},
      "flags": [{"name": "--namespace", "value": {"pattern": "^[a-z0-9][a-z0-9-]{0,62}$"}}],
      "read_only": true
    }
  ],
  "output": "json",
  "timeout_seconds": 20,
  "max_output_bytes": 1048576
}
```

- 命令必须是裸命令名或绝对路径；拒绝 shell、解释器、安装器与 `python*`/
  `node*` 等族，拒绝 `.cmd`/`.bat`/`.ps1`/`.com` shim 与 Windows ADS。
- 每个子命令 `read_only` 必须为 `true`；参数与 flag 值只允许 `type`、`enum`、
  `pattern` 三选一及以上。
- `env` 值只能是 `secret://` 引用，拒绝 `PATH`、`LD_*`、`PYTHON*`、`NODE_*`
  等敏感名。
- 风险等级必须 L2–L4；L1 拒绝。`read_only` 是发布者声明，不是平台证明。
- 平台不分发二进制。部署方安装后在网关同时给 `--cli-tools-dir`（安装目录）和
  `--cli-enable <id>`（启用工具），通常再给 `--cli-path` 解析命令；只给
  `--cli-enable` 没有 `--cli-tools-dir` 会以 `cli_unavailable` 退出 1。安装时的
  OS/二进制检查只在给了 `--cli-path` 时执行，版本范围是 advisory，不执行。
- 执行审计记录 `tool_kind`、`exit_code`、`truncated`。

## 9. 常见拒绝与排查

| 码 | 常见原因 |
| --- | --- |
| `market_invalid` | 字段非法、id 不足三段或首段与 kind 不符、`read_only` 非 true、平台范围外、`cli` 包有多余资产或含写子命令、一致性规则失败 |
| `market_untrusted` | `key_id` 不在对应信任组，或签名无效 |
| `market_mismatch` | 资产摘要、包摘要、成员集合或撤销条目与声明不符 |
| `market_unsafe` | 路径逃逸、符号链接、Windows 保留名/ADS/尾随点 |
| `market_limit` | 包成员数超过 256、单文件/整包大小或压缩比超限；撤销文件超过 1 MiB 或 4096 项（索引条目超过 1000 按 `market_invalid` 拒绝） |
| `market_unavailable` | 路径不可读、zip 损坏、显式撤销文件不存在、签名键不可用 |
| `market_revoked` | 目标 `(id, version)` 命中已验签的撤销列表 |
| `market_lock_timeout` / `market_lock_unavailable` | 安装目录锁在 30 秒预算内不可得，或平台/权限不支持锁；不写安装资产或状态（`.market/` 目录与锁文件可能已创建） |

## 10. 发布前检查清单

- [ ] `id` 至少三段、首段等于 `kind`，全局唯一。
- [ ] `platform.min`/`max` 覆盖目标平台版本，安装与验证都能通过。
- [ ] `read_only` 为 `true`，`network_hosts` 与 `secrets` 明确列出，没有字面密钥。
- [ ] `assets` 与包内文件一一对应，没有未声明成员。
- [ ] 本地 `check_market.py` 输出 `verified <N> entries`。
- [ ] 私钥只在 secrets，构建后删除；仓库里只有公钥信任文件。
- [ ] 每次改动都升 `version`；不使用降级安装掩盖问题。
- [ ] `package_digest` 与 `index.json` 的 `generated_at` 记入发布证据。
- [ ] `cli` 包没有写命令，风险等级 L2–L4，未分发二进制。
- [ ] 撤销与轮换预案已和目录运营方对齐。

## 相关文档

- `docs/contracts/market.md`：包、索引、撤销、信任键、路径安全与错误码。
- `docs/contracts/cli.md`：CLI 工具资产的字段与网关启用规则。
- `docs/guides/operations.md`：安装目录信任模型、单写者约束与部署补偿。
