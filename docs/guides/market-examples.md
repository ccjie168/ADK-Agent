# 生态市场示例矩阵

这份页面把仓库里现成的市场示例按资产类型列成一张矩阵，并给出每条示例从构建、
验签到安装、检查的完整命令。发布侧规则见 `docs/guides/market-publishing.md`，
字段约束见 `docs/contracts/market.md`。

## “可运行”在 v1 指什么

市场包是声明式只读资产，平台不执行包内代码。示例能离线跑通的环节是：

1. 用 `scripts/build_market.py` 重算摘要并签名；
2. 用 `scripts/check_market.py` 与 `market verify` 做静态认证；
3. 用 `market install` 落到目标目录；
4. 用对应的列表命令确认它被正确加载（连接器、场景模板）。

真正调用外部系统、执行 CLI 或运行评估还需要部署侧的地址、凭据、二进制与模型
通道；示例里的 `example.invalid`、`secret://` 引用与空绑定就是为此留的占位。

## 示例来源

- `market/sources/`：13 个可直接构建的第一方包，覆盖五类资产。
- `examples/connectors/`：8 份连接器示例（6 份 OpenAPI + 2 份 MCP），供控制台
  导入或 `connectors register` 使用；不是市场包。

| 类型 | 示例包 |
| --- | --- |
| `connector` | `connector.official.sap-material`、`connector.official.manhattan-inventory`、`connector.official.mes-workorders` |
| `template` | `template.official.contract_review`、`template.official.employee_onboarding`、`template.official.expense_approval`、`template.official.procurement_quote`、`template.official.support_ticket` |
| `policy` | `policy.official.ops`、`policy.official.readonly` |
| `eval` | `eval.official.materials`、`eval.official.support` |
| `cli` | `cli.official.kubectl` |

所有示例都是 `1.0.0`、平台范围 `0.1.0–0.2.0`、`read_only: true`。

## 一次性构建本地目录

先设好仓库位置与解释器，在仓库之外的工作目录执行：

```bash
ADK_REPO=/path/to/ADK-Agent
PY="$ADK_REPO/.venv/Scripts/python.exe"   # Linux/macOS: "$ADK_REPO/.venv/bin/python"
```

生成两把临时密钥与信任文件（只在本地演示用，不要提交）：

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
    "catalogs": {"official": {"catalog-1": make("catalog")}},
    "publishers": {"market-1": make("publisher")},
}
with open("market-trust.json", "w", encoding="utf-8") as handle:
    json.dump(trust, handle, indent=2)
KEYGEN
```

构建并校验整个示例目录：

```bash
"$PY" "$ADK_REPO/scripts/build_market.py" \
  --source "$ADK_REPO/market/sources" --out ./catalog \
  --catalog-id official --catalog-key ./catalog.pem --catalog-key-id catalog-1 \
  --publisher-key ./publisher.pem --key-id market-1
# built 13 packages into .../catalog

"$PY" "$ADK_REPO/scripts/check_market.py" \
  --catalog ./catalog --market-keys ./market-trust.json
# verified 13 entries
```

浏览目录：

```bash
"$PY" -m adk_agent market list --catalog ./catalog --market-keys ./market-trust.json
"$PY" -m adk_agent market show template.official.contract_review \
  --catalog ./catalog --market-keys ./market-trust.json
```

下面每条安装命令都复用同一个 `./catalog` 与 `./market-trust.json`。

## 矩阵

| 类型 | 包 id | `--target` | 安装后检查 | 真正运行还缺什么 |
| --- | --- | --- | --- | --- |
| 连接器 | `connector.official.sap-material` | `connectors` | `connectors list --tenant local --connectors-dir <dir>` | 可访问的 `base_url` 与凭据；示例用 `https://example.invalid` |
| 场景模板 | `template.official.contract_review` | `templates` | `scenario list --templates-dir <dir>` | 实例化所需的发布键、连接器与术语目录 |
| 策略 | `policy.official.readonly` | `policies` | 文件可解析；控制台/发布命令加载 | 空 `bindings` 加载后默认拒绝（deny-by-default），需补绑定 |
| 评估集 | `eval.official.materials` | `evals` | 文件可解析；`eval` 读取 | 同名 agent 的 `agents` 字典与模型通道 |
| CLI | `cli.official.kubectl` | `cli` | `<id>.json` 含 `spec` | 本机 `kubectl`、`--cli-path` 与网关启用 |

## 1. 连接器

```bash
"$PY" -m adk_agent market install connector.official.sap-material \
  --catalog ./catalog --market-keys ./market-trust.json \
  --target connectors --target-dir ./connectors
# installed connector.official.sap-material@1.0.0

"$PY" -m adk_agent connectors list --tenant local --connectors-dir ./connectors
```

输出里应看到 `enabled: false` 与导入后的操作
`connector.official.sap-material.listMaterials`（L2、只读）。安装后默认 disabled；
启用需要凭据引用：

```bash
"$PY" -m adk_agent connectors enable --connectors-dir ./connectors \
  --id connector.official.sap-material \
  --auth-ref secret://local/sap-material
```

示例的 `servers` 是 `https://example.invalid`，只用于演示导入与启用状态；把它换成
真实地址并注入凭据后才会真正调用。没有凭据存储时，启用只登记引用，不校验值。

`examples/connectors/` 里的 8 份 OpenAPI/MCP 示例是更完整的连接器样本，可用控制台
「连接器」页预览与导入，或用 `connectors register` 登记 MCP。

## 2. 场景模板

```bash
"$PY" -m adk_agent market install template.official.contract_review \
  --catalog ./catalog --market-keys ./market-trust.json \
  --target templates --target-dir ./templates
# installed template.official.contract_review@1.0.0

"$PY" -m adk_agent scenario list --templates-dir ./templates
```

列表里的实例 id 是模板自己的 `id`（例如 `contract-review`），不是包 id。模板文件
落到 `<target-dir>/<包 id>-<version>.json`，`scenario list` 扫描该目录。

真正实例化用 `scenario instantiate`，需要发布键、构建键、注册表、连接器与术语
目录；它不在本次示例范围内。模板字段见 `docs/contracts/scenarios.md`。

## 3. 策略包

```bash
"$PY" -m adk_agent market install policy.official.readonly \
  --catalog ./catalog --market-keys ./market-trust.json \
  --target policies --target-dir ./policies
# installed policy.official.readonly@1.0.0
```

安装后是普通 `AccessPolicy` JSON，落在
`<target-dir>/policy.official.readonly-1.0.0.json`。`policy.official.readonly` 的
`bindings` 是空数组，而策略引擎是 **deny-by-default**：一旦加载，没有绑定放行的
动作（包括 `agent.run`）都会被拒绝。示例只演示分发与加载链路，**不要**直接拿它
启动控制台，否则会进入 deny-all；先补上需要的角色绑定再加载。

消费方按文件路径使用：控制台用 `console --policy <文件>`，发布用
`releases publish --policy <文件>`（其余参数照各自的 `--help` 补齐）。控制台只在
给出 `--policy` 时启用 RBAC 与 `/api/policy`；发布时策略快照会进入 release 摘要。

## 4. 评估集

```bash
"$PY" -m adk_agent market install eval.official.materials \
  --catalog ./catalog --market-keys ./market-trust.json \
  --target evals --target-dir ./evals
# installed eval.official.materials@1.0.0
```

安装后是 `EvalSuiteSpec` JSON。示例声明 `"agent": "materials-bot"`，要运行它需要
一个同名的 agent 字典：

```python
# agents.py
agents = {"materials-bot": my_agent}
```

```bash
"$PY" -m adk_agent eval ./evals/eval.official.materials-1.0.0.json \
  --agents ./agents.py
```

`eval` 会真正调用模型，因此需要可用的模型通道；静态认证与安装都不执行评估集。
示例用例是冒烟输入，不能当作质量基线。

## 5. CLI 工具

```bash
"$PY" -m adk_agent market install cli.official.kubectl \
  --catalog ./catalog --market-keys ./market-trust.json \
  --target cli --target-dir ./cli-tools
# installed cli.official.kubectl@1.0.0
```

安装后的 `<target-dir>/cli.official.kubectl.json` 形状是
`{"id","version","risk_level","data_classes","network_hosts","spec"}`，`spec` 是包内
`cli.json`。示例只声明 `get`/`describe` 两个只读子命令，命令是 `kubectl`。

未给 `--cli-path` 时安装不检查操作系统与二进制名称；真实运行在启动
`serve-tool-gateway` 时同时给 `--cli-tools-dir ./cli-tools`、`--cli-enable
cli.official.kubectl` 与 `--cli-path <kubectl 所在目录>`（其余启动参数照常）。
网关启动时会在 `--cli-path` 中解析 `kubectl` 并执行一次 `kubectl --version`；二进制
不存在则以 `cli_unavailable` 退出。平台不分发二进制。

## 离线包

`import-bundle` 要求离线包里的条目全部匹配同一个 `--target`，所以按类型分别打包。
以连接器为例，用只含一个包的源目录构建、打包并导入：

```bash
mkdir -p ./connector-src
cp -r "$ADK_REPO/market/sources/sap-material" ./connector-src/
"$PY" "$ADK_REPO/scripts/build_market.py" \
  --source ./connector-src --out ./connector-catalog \
  --catalog-id official --catalog-key ./catalog.pem --catalog-key-id catalog-1 \
  --publisher-key ./publisher.pem --key-id market-1
"$PY" -m adk_agent market bundle --out ./connector-bundle.zip \
  --catalog ./connector-catalog --market-keys ./market-trust.json
"$PY" -m adk_agent market import-bundle ./connector-bundle.zip \
  --market-keys ./market-trust.json \
  --target connectors --target-dir ./connectors-offline
# imported 1/1 packages
```

`import-bundle` 对每个包独立加锁、非原子；输出 `imported <n>/<total>` 汇总。离线包
里带 `revocations.json` 时会在安装循环前逐条检查，任一包命中 `market_revoked` 即
整体失败，不会跳过该包继续安装其余包。

## 清理

示例只用临时目录与临时密钥：删除工作目录即可。不要把 `catalog.pem`、
`publisher.pem` 或生成的 `catalog/` 提交仓库；信任文件只含公钥，可以保留。

## 相关文档

- `docs/guides/market-publishing.md`：包源、签名、目录提交与 CI 认证。
- `docs/contracts/market.md`：包、索引、撤销、安装与错误码。
- `docs/contracts/cli.md`：CLI 工具资产与网关启用。
- `docs/guides/operations.md`：安装目录信任模型与单写者约束。
