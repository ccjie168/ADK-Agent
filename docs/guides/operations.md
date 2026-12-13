# 运维手册：多副本部署

适用版本: SLICE-100。示例清单在 `deploy/k8s/multi-replica.yaml`，单机示例在 `deploy/k8s/deployment.yaml` 与 `docker-compose.yml`。本手册不覆盖托管数据库的供给、TLS 终止和服务网格。

前提：

- PostgreSQL 15 或更新，所有共享状态在同一个库或同一组库。
- Redis 7 或更新，只用于限流计数，可丢。
- Kubernetes 1.28 或更新；镜像由现有 `Dockerfile` 构建。
- 所有节点与数据库做 NTP 对时。

## 拓扑

| 工作负载 | 副本 | 对外 | 本地状态 |
| --- | --- | --- | --- |
| `adk-console` | 3 | Service `adk-console:80` | 无 |
| `adk-mcp` | 3 | Service `adk-mcp:80` | 无 |
| `adk-audit` | 2 | Service `adk-audit:80` | 无 |
| `adk-registry` | 2 | Service `adk-registry:80` | 无 |

共享状态：

| 变量 | 存储 | 内容 |
| --- | --- | --- |
| `SESSION_URL` | Postgres | ADK 会话，必须 `postgresql+asyncpg://` 或 `memory://` |
| `REGISTRY_DATABASE_URL` | Postgres | 发布版本、生命周期、评测报告、连接器 |
| `ARTIFACT_URL` | Postgres | 工件字节；与注册表可同库 |
| `GRANT_URL` | Postgres | 工具临时授权 |
| `AUDIT_DATABASE_URL` | Postgres | 每租户审计哈希链 |
| `APPROVAL_DATABASE_URL` | Postgres | 审批请求与决定 |
| `QUOTA_URL` | Postgres | 配额计数与并发租约 |
| `RATE_LIMIT_URL` | Redis | 跨副本固定窗口计数 |

文件后端（目录收件箱、JSONL 审计、文件注册表、`SESSION_DB`）只用于单机或演示。多副本下任何一个文件后端都会让副本看到不同状态，清单里禁止 PVC 与 `SESSION_DB`。

## 环境变量

除 `PORT`、`ADK_AGENT_MODEL`、`ANTHROPIC_BASE_URL` 这类非敏感值外，所有 DSN、token、密钥环都从 Secret `adk-agent-secrets` 用 `secretKeyRef` 注入。示例键名见 `deploy/k8s/secret.example.yaml`。

| 变量 | console | mcp | audit | registry |
| --- | --- | --- | --- | --- |
| `SESSION_URL` | 是 | 是 | 否 | 否 |
| `AUDIT_DATABASE_URL` | 是 | 是 | 是 | 是 |
| `APPROVAL_DATABASE_URL` | 是 | 否 | 否 | 否 |
| `GRANT_URL` | 是 | 否 | 否 | 否 |
| `QUOTA_URL` | 是 | 是 | 否 | 否 |
| `RATE_LIMIT_URL` | 是 | 是 | 是 | 是 |
| `REGISTRY_DATABASE_URL` | 否 | 否 | 否 | 是 |
| `ARTIFACT_URL` | 否 | 否 | 否 | 是 |
| `ADK_AUDIT_KEYRING` | 是 | 是 | 是 | 是 |
| `ADK_ARTIFACT_KEYS` | 否 | 否 | 否 | 是 |
| `ADK_MCP_AUTH_TOKEN` | 是 | 是 | 是 | 是 |

限流必须同时给 `--rate-limit`；只设 `RATE_LIMIT_URL` 不会开启限流。示例命令已带 `--rate-limit 120 --rate-limit-window 60`，审计与注册表用 240。

生产环境建议用 OIDC 替代共享 Bearer token：各服务加 `--oidc-config`，控制台去掉 `--role admin`，授权由 token 的租户与角色决定。共享 token 只适合演示与内网。

没有 OIDC 时（共享 Bearer token 或免鉴权），控制台主体的租户固定为 `local`、用户为 `console_user`，角色来自 `--role`。此时 RAG 只能检索 `local` 租户的文档，审计与配额也落在 `local`。正式部署必须用 OIDC：租户取自 token 的 `tenant` claim（`tenant_claim` 可改名，缺少该 claim 的 token 被拒绝），各服务按该租户隔离。

控制台的浏览器登录需要在同一配置文件加 `browser` 段。`redirect_uri` 必须与控制台的真实地址一致，回调路径固定为 `/auth/callback`：

```json
{
  "issuer": "https://idp.example.com",
  "audience": "adk-console",
  "jwks_url": "https://idp.example.com/jwks",
  "browser": {
    "client_id": "adk-console",
    "authorization_endpoint": "https://idp.example.com/authorize",
    "token_endpoint": "https://idp.example.com/token",
    "redirect_uri": "https://adk.example.com/auth/callback",
    "scopes": ["openid", "profile", "email"]
  }
}
```

浏览器只拿到授权端点、client id 与回调地址；`token_endpoint` 和 `client_secret_env` 留在服务端。机密客户端把 `client_secret_env` 指向环境变量名，不要写明文。没有 `browser` 段时控制台仍可用手工 Bearer token 登录。

## 首次部署

1. 建库建角色。配额表的行级安全要求应用角色拥有表且不是 superuser、没有 `BYPASSRLS`，否则策略被绕过。审计与审批 v1 没有 RLS，靠服务层过滤。
2. 起 Redis。限流计数可丢，不需要持久化。
3. 写 Secret。推荐 `kubectl create secret generic adk-agent-secrets --from-literal=...` 或外部密钥管理，不要提交真实值。审计密钥环是 JSON，所有写审计的进程必须用同一份。
4. `kubectl apply -f deploy/k8s/multi-replica.yaml`，等四个 Deployment 就绪。表结构在首次使用时用 `CREATE TABLE IF NOT EXISTS` 自动创建，没有独立迁移工具；滚动升级只做加法，破坏性变更需要单独迁移评审。
5. 用 `adk-agent publish` 向注册表发布一个版本，再让控制台用 `--registry-url` 指向 `adk-registry`。控制台示例命令用镜像内的 minimal agent；生产用 `--agent-ref` 从注册表加载。
6. 冒烟：四个 `/healthz` 返回 200；控制台能列版本与工具；审批接口在 `APPROVAL_DATABASE_URL` 设置后可用；`adk-agent verify-audit --audit-db "$AUDIT_DATABASE_URL"` 通过。
7. Service 默认 ClusterIP。需要外部访问时在入口层做 TLS 与认证，不要直接暴露未鉴权端口。

## 发行与升级

- 依赖锁由 `pip-tools` 生成，不要手改。两个文件都在 `requirements/`，全部 `==` 且带哈希。重新生成：

  ```bash
  docker run --rm -v "$PWD:/w" -w /w python:3.13-slim bash -lc '
    pip install --quiet "pip-tools>=7.4" && mkdir -p requirements &&
    pip-compile --generate-hashes --no-emit-index-url --no-emit-trusted-host \
      --output-file requirements/runtime.lock \
      --extra build --extra claude --extra litellm --extra http --extra oidc --extra publish --extra redis --extra otel pyproject.toml &&
    pip-compile --allow-unsafe --generate-hashes --no-emit-index-url --no-emit-trusted-host \
      --output-file requirements/dev.lock \
      --extra dev --extra build --extra claude --extra litellm --extra http --extra oidc --extra publish --extra redis --extra otel pyproject.toml
  '
  ```

  改 `pyproject.toml` 后必须重编两个锁，diff 和代码一起评审。不要在镜像或 CI 里用范围安装。
  只升单个依赖时，先从当前锁生成约束文件（去掉要升的包），再用 `--constraint`
  编译，避免把未计划升级的传递依赖一起带上；SLICE-403 用这个方法只升了
  `litellm` 与 `filelock`。锁必须在 Linux 的 `python:3.13-slim` 里编译：在
  Windows 上编译会把 MCP 的 `pywin32` 写成无平台标记的行，Linux 安装会失败。
- dev 锁用 `--allow-unsafe`，把 `pip` 与 `setuptools` 固定下来。`pip-tools` 依赖未固定的 `setuptools`，CI 用 `--require-hashes` 安装时必须有这个 pin。
- 默认镜像包含 `litellm`，因为未设置 `ADK_AGENT_MODEL` 时模型默认回退到 LiteLLM 的 `deepseek/deepseek-v4-pro`。国内模型用 `litellm:deepseek/<model>`，凭据放在 Secret 的 `DEEPSEEK_API_KEY`（或 LiteLLM 对应的 provider 变量）。也可以继续用清单里的 Anthropic 兼容端点。
- CI 按 `dev.lock` 安装后跑门禁，构建镜像，Trivy 扫描 `HIGH,CRITICAL` 可修复项，并上传 SBOM。扫描失败不得合入。
- 发布走 `.github/workflows/release.yml`，手动触发，只在 `master` 上运行。输入 `image` 填自建 registry 的完整引用且不带 tag，例如 `registry.local:5000/adk/adk-agent`；自建 registry 只能内网访问时，`runner` 填能连到它的自托管 runner 标签。凭据用仓库 secret `REGISTRY_USERNAME` 与 `REGISTRY_PASSWORD`。workflow 先跑完整门禁与 Trivy，扫描通过才推送，digest 写进 `release.txt` 与 run summary。
- 推送成功后本地执行 `python scripts/release_digest.py --image <image> --digest <digest>`，脚本只改两个清单里的 digest 行，再按正常 PR 评审合并。脚本拒绝带 tag、带 digest 或没有 registry 前缀的镜像引用，也拒绝格式不对的 digest。
- `image:` 只接受 `<registry>/<path>@sha256:<digest>`，不接受 `:latest` 或可移动标签。自建 registry 建议用 HTTPS；用 HTTP 内网 registry 时，runner 的 Docker daemon 要显式把它加入 insecure registries。
- 受限网络构建时可传 `--build-arg PIP_INDEX_URL=<mirror>` 与 `--build-arg APT_MIRROR=<debian mirror>`。这两个 arg 都不写进镜像；锁里的哈希仍然校验下载的包。
- 镜像构建会把基础镜像里的 `zlib1g` 升到当前安全版本。基础镜像快照早于该更新，不升级就会被 Trivy 拦下。
- 扫描的接受风险写在 `.trivyignore.yaml`，每条必须有 `statement` 与 `expired_at`。到期后 Trivy 会重新报出，必须修复或重新评审后延期。当前一条：`setuptools` 只存在于基础镜像被删除的层里，合并后的文件系统没有它。`filelock` 的 40 条接受风险已由 SLICE-403 移除：litellm 升到 1.109.2、filelock 升到 4.5.3，不再需要忽略。
- 基础镜像的 digest 写在 `Dockerfile` 的 `ARG PYTHON_IMAGE` 里。升级基础镜像是显式提交，重新构建、重新扫描、重新跑门禁。
- 回滚用上一个 digest 重新 apply，不重建镜像。数据库 schema 只做加法，旧镜像可以在新表结构上运行；破坏性变更必须单独评审。
- `gemini` 不在默认镜像里。需要时另建带该 extra 的镜像和锁，不要在生产镜像里临时 `pip install`。

### 控制台 legacy 壳弃用窗口（ADR-0063 S1）

- 默认前端壳已是 Vue；启动 `console` 不再需要 `--ui vue`。
- 固定写 `--ui legacy` 的启动脚本、Compose 或 Helm 会在每次启动的 stderr 看到一条
  弃用警告。迁移方式：去掉 `--ui legacy`（默认 Vue）或改为 `--ui vue`。
- 移除触发：包含该弃用的已发布版本（至少 `0.2.0`）发布，或 2026-12-13 起满 90 天，
  二者先到。届时 `--ui legacy` 启动失败（argparse 退出 2）。
- 窗口内若 `web/dist/assets` 缺失，控制台记录警告并回落到已弃用的 legacy 壳；
  这是打包缺陷的安全网，不是可长期依赖的部署方式。请重建 `web/dist` 或重装包含
  `adk_agent/web_dist` 的 wheel/镜像。S3 后缺产物会启动失败（退出 1）。
- 窗口内回滚：直接 `--ui legacy` 回到旧壳；不需要数据迁移，API 与存储不变。
- 无遥测：平台无法统计仍在使用 legacy 的部署，以启动警告与发布说明为准。

## 市场安装与 CLI 工具信任（ADR-0061）

`market install --target cli` 把验签后的包写成 `<target-dir>/<id>.json`，
`serve-tool-gateway` 启动时按 `--cli-enable` 读取它。这里明确采用的安全模型是：
**安装目录是本地可信状态，信任边界是安装后的写权限，不是加载时的密码学复核。**
平台不在加载时重算包摘要、不验签、不访问目录或网络，文件里也不嵌签名或摘要。
发布侧的包源、签名、目录提交与 CI 认证见 `docs/guides/market-publishing.md`。

### 威胁模型

- 资产：`<target-dir>/<id>.json`（工具定义）与 `<target-dir>/.market/installed.json`
  （抗降级状态）。
- 对手：安装完成后能写 `<target-dir>` 或其父目录的本地主体。该主体同样能改
  `--cli-path` 指向的二进制、网关启动参数、审计与密钥配置，甚至替换整个目录。
- 后果：可替换 `command`、`subcommands`、`env` 引用或改低 `risk_level`；网关会
  按被改后的声明注册并执行工具。`.market/installed.json` 也可被改写，从而绕过
  降级保护。
- 为什么不在加载时向目录复核：网关没有目录、网络与信任键，离线部署不可达；
  能写安装目录的主体也能改目录缓存与信任配置，复核不建立新边界。
- 为什么不在文件里嵌签名/摘要：安装端没有发布者私钥；平台签名需要新的密钥
  托管，且同一主机写者可以同时替换文件与签名。把摘要放进可写文件不构成防篡改
  证明。

### 部署补偿

- 安装目录归专用服务账号所有，仅该账号可写：POSIX `chmod 0700 DIR`；Windows
  用等价 ACL，例如
  `icacls DIR /inheritance:r /grant:r "<service>:(OI)(CI)F"`。
- 运行与安装分离：安装由发布流水线或运维在可写挂载里执行；`serve-tool-gateway`
  以只读方式挂载同一目录，运行容器不挂可写卷。例如
  `docker run -v /srv/adk/cli-tools:/etc/adk/cli-tools:ro ...`；Kubernetes 用
  `volumeMounts[].readOnly: true`。
- **禁止**在多个副本之间共享可写的市场安装目录。单写者约束见下方
  「并发安装与单写者约束（ADR-0062）」。
- 控制台安装继续要求 `connectors.manage` 并写审计；CLI 安装由部署流水线执行，
  安装命令与包摘要进入发布证据。
- 可选的文件完整性监控只用于检测，不是平台承诺的运行时保护。

### 并发安装与单写者约束（ADR-0062）

- 同一 `<target-dir>` 上的安装由 `<target-dir>/.market/install.lock` 保护
  （stdlib advisory lock，默认 30 秒超时），覆盖读状态、降级/存在性检查、
  写资产与写状态。CLI、离线包导入与控制台安装共用同一把锁。
- 拿不到锁时 fail closed：`market_lock_timeout`（稍后重试）或
  `market_lock_unavailable`（平台/文件系统不支持）；两者都不写任何内容。
- 锁只保证同一目录同一时刻一个写者完成 read-modify-write，**不修复共享目录**。
  禁止多副本共享可写 `<target-dir>`；文件锁不承诺网络文件系统的缓存、
  原子替换或锁语义。
- 多副本部署：安装作为发布流水线或**单一管理副本**的动作；网关只读挂载安装
  目录。控制台若开放安装，只在一个管理副本上启用或在反向代理层限制到该副本。
  独立目录各自维护降级历史，状态键只有包 id。
- `.market/state.meta.json` 记录 writer（host/pid/tool）、时间与状态摘要；检测到
  不同主机写者或摘要不一致时只写日志 `market.state_multi_writer` /
  `market.state_meta_mismatch`，不阻断安装。它是运维提示，不是安全边界。
- 升级/回滚：旧版本写者不取锁，升级期间同一目标目录只保留一个写者；回退到
  不取锁的版本会重新暴露并发丢更新。`installed.json` 格式不变，无迁移。

### Runbook：轮换或替换已安装 CLI 工具

1. 在暂存目录安装新版本，不直接改运行目录：

   ```bash
   adk-agent market install <id> --catalog <DIR|URL> --market-keys <FILE> \
     --target cli --target-dir /srv/adk/cli-tools.new --version <version>
   ```

   目标版本低于已记录版本时再显式加 `--allow-downgrade`；暂存目录已有同名文件
   时用 `--force`。撤销命中时安装直接失败，`--force` 与 `--allow-downgrade`
   都不能绕过。
2. 检查暂存目录里的 `<id>.json`：`id`、`version`、`command`、`subcommands` 与
   `risk_level` 符合预期，`version` 与发布记录和包摘要一致。
3. 停掉使用该工具的 `serve-tool-gateway`（或先从 `--cli-enable` 移除该 id 再
   滚动重启），把旧目录改名保留，将新目录换入运行位置：

   ```bash
   mv /srv/adk/cli-tools /srv/adk/cli-tools.old
   mv /srv/adk/cli-tools.new /srv/adk/cli-tools
   chmod 0700 /srv/adk/cli-tools
   ```

4. 按只读方式重新挂载并启动网关，确认 `cli.version_check` 审计成功。
5. 回滚：停网关，把 `cli-tools.old` 换回原位，重新挂载并重启。旧目录要保留到
   新版本验证完成；只读挂载下运行进程不会写安装目录。
6. 删除旧目录前确认没有进程仍持有旧路径。

### 撤销在运行时的边界

- `market` 的撤销列表是**安装侧**控制：阻止新的安装、升级与重装（含
  `--force`/`--allow-downgrade`），并让 `list`/`show`/控制台隐藏已撤销条目。
- 运行时 v1 **不检查撤销**。已安装的 `<id>.json` 不会因为目录发布撤销而自动
  停用、删除或回滚；`serve-tool-gateway` 没有目录、网络与信任键。
- 发生撤销时的处置：停网关，从 `--cli-enable` 移除该 id，或删除/移走
  `<id>.json`，必要时轮换信任键或删除发布者键，再重启。平台不提供运行时杀
  开关，子进程按超时与进程树终止规则收束。
- `.market/installed.json` 与安装文件同属本地写信任；能改写它就能绕过降级保护，
  撤销不会重置或推进该记录。

### Windows Job Object 与 CLI 执行

Windows 上 `serve-tool-gateway` 为每个 CLI 子进程创建一个 Job Object 并立即
`AssignProcessToJobObject`；超时、输出超限或取消时用 `TerminateJobObject`
终止整个 Job，孙进程也一起收束。Job Object 是该平台执行 CLI 工具的强制要求；
只杀直接子进程会留下孤儿。

**失败模式（fail-closed）**：如果网关进程自身已在一个不允许 breakaway 的 Job
中（IDE 集成终端、CI runner 为清理进程创建的 Job 等），分配会失败。网关先终止
已启动的子进程、等待其退出，再对该次调用返回 `cli_unavailable`（detail 含
`cannot assign the job object`）。这是预期的拒绝，不是崩溃：网关继续服务，
其它工具与接口正常，只有 CLI 工具不可用；不会留下孤儿进程，也不会自动重试。
在原环境重试只会得到同样结果。

**支持部署**：让网关作为 Windows 服务或独立进程运行，不要从会限制子进程的
IDE 终端或 CI Job 沙箱里直接拉起。v1 不请求 `CREATE_BREAKAWAY_FROM_JOB`，也
不设置 `JOB_OBJECT_LIMIT_BREAKAWAY_OK`：宿主的进程清理边界优先，平台不为拿到
独立 Job 而削弱它。

**诊断**：失败调用固定是 `cli_unavailable`。要确认网关是否在 Job 内，可在网关
所在主机上用下面的脚本检查它的 PID；输出 `True` 表示在 Job 中。PID 可用
`Get-Process` 或服务管理器查到。

```python
# check_job.py: 检查指定 PID 是否在 Job 中（Windows）
import ctypes
import sys
from ctypes import wintypes

kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
kernel32.OpenProcess.restype = wintypes.HANDLE
kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
kernel32.IsProcessInJob.restype = wintypes.BOOL
kernel32.IsProcessInJob.argtypes = [
    wintypes.HANDLE,
    wintypes.HANDLE,
    ctypes.POINTER(wintypes.BOOL),
]
kernel32.CloseHandle.argtypes = [wintypes.HANDLE]

pid = int(sys.argv[1])
handle = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
if not handle:
    raise SystemExit(f"OpenProcess failed: {ctypes.get_last_error()}")
in_job = wintypes.BOOL()
ok = kernel32.IsProcessInJob(handle, None, ctypes.byref(in_job))
kernel32.CloseHandle(handle)
if not ok:
    raise SystemExit(f"IsProcessInJob failed: {ctypes.get_last_error()}")
print(bool(in_job.value))
```

**非回退**：`taskkill /T` 不是 v1 的进程树终止回退。它按 PID 树竞态终止，
PID 可被复用，也不覆盖 Job 语义；v1 在分配失败时失败关闭，而不是静默降级为
只杀直接子进程。

**残余风险**：在受限 Job 中部署时 CLI 工具按设计不可用，重试无益，应改部署
方式；从 spawn 到分配完成之间子进程有极短窗口不受网关 Job 约束（失败时立即
终止）；外层 Job 的 kill-on-close 等策略仍由宿主决定；不同 Windows 版本的
嵌套 Job 行为可能不同，平台只承诺上面的失败关闭语义。

## 会话存储的租户隔离（ADR-0019、ADR-0020）

`--session-rls` 把会话表的租户隔离交给 Postgres RLS。默认关闭，只在 `SESSION_URL` 是 Postgres 且 `--session-tenant-scope` 打开时可用。范围是 `sessions`、`events`、`user_states`、`app_states` 四张表。

启用顺序：

1. 确认 `SESSION_URL` 指向共享 Postgres。应用角色要能建表。
2. 启动一次 console 或 serve，创建一个会话，让 ADK 建出 `sessions`、`events`、`user_states`、`app_states`。没有表时 `enable-rls` 退出 1 并提示。
3. 用这四张表的属主角色运行 `adk-agent sessions enable-rls --database-url "$SESSION_URL"`，预期输出 `session rls enabled`。命令幂等，可以重跑。
4. 重启服务并加 `--session-tenant-scope --session-rls`。启动检查会看四张表的 `relrowsecurity`、`relforcerowsecurity` 和策略；缺失时退出 1。
5. 用两个不同租户的 token 各开一次会话，确认 `/api/sessions` 互不可见。
6. 决定旧数据。开启后 `user_id` 与 `app_name` 都带租户前缀，旧的 plain `app_name` 会话与 `app_states` 都读不到。生产环境要先迁移或明确接受丢弃。

角色要求：

- 应用角色必须是四张表的属主，不能是 superuser，不能有 `BYPASSRLS`。superuser 永远绕过 RLS，用它验证会得到假阳性。
- 策略安装与运行时用同一角色。换角色后先 `ALTER TABLE ... OWNER TO ...`，再重跑 `enable-rls`。

行为：

- 租户取自已认证 principal，不取 `user_id` 或 `app_name`。传别的租户的 `user_id` 读到 0 行。
- 运行外的会话调用由控制台与 MCP 设置请求上下文；运行路径用 invocation principal。
- 开启后会话服务看到的 `app_name` 是 `<tenant>:<agent>`。`app_states` 按这个前缀隔离，控制台、MCP、审计与 manifest 里的 agent 名不变。
- 没有冒号前缀的 legacy `user_id` 与没有租户前缀的 `app_name` 在开启后不可见，不自动迁移。

回滚：

1. 去掉 `--session-rls` 重启服务。表与策略保持原样，只是不再强制。
2. 需要彻底移除策略时，用属主执行 `ALTER TABLE <t> DISABLE ROW LEVEL SECURITY` 和 `DROP POLICY <t>_tenant ON <t>`。这会降低隔离，按破坏性变更评审。
3. 不要用 `DROP TABLE` 回滚，会丢会话数据。

排障：

- 启动报 `session table ... does not enforce RLS`：策略没装或表被重建。重跑 `sessions enable-rls`。
- 会话列表为空：检查 token 的 tenant、`user_id` 前缀与 `app_name` 前缀是否一致，以及 `--session-tenant-scope` 是否打开。
- 应用级状态读不到：确认写入方的 `app_name` 带当前租户前缀，且写入方与读取方用同一租户 token。
- 安装策略报权限错误：当前角色不是表属主，或表是由别的角色建的。换属主角色再跑。

## 模型护栏

- `serve-model-gateway --guardrails <file>` 加载 JSON 规则；不传则关闭，行为与之前一致。
- 内置规则覆盖邮箱、手机号、身份证号的脱敏，以及中英文提示注入的阻断。规则可以只对 `input`、只对 `output` 或两者生效。
- 命中阻断时返回 403 `model_denied`，provider 不会被调用；命中脱敏时请求或响应里的原文被替换为 `[redacted]`。
- 每次拦截或脱敏写 `guardrail.input` / `guardrail.output` 审计，只记规则 id 与原文哈希，不记原文。
- 正则非法或配置文件不合法时服务拒绝启动。规则文件不要写真实密钥或 DSN。

## 模型预算

- `serve-model-gateway` 按租户累计已花费美元，上限取自注册表解析的 `manifest.model_policy.budget_usd`。
  达到上限后返回 403 `model_denied`，审计 `error_code=budget_exceeded`；降级候选同样受检查。
- 计数在进程内存里，多副本各自记账，重启清零。跨副本共享预算尚未实现。
- 模型策略：网关按注册表里 manifest 的 `model_policy` 执行 `provider_allowlist` 与 `model_allowlist`。
  `model_allowlist` 为空表示不限模型；非空时直连请求、别名候选与 `GatewayLlm` 包装调用都必须命中，
  否则 403 `model_denied`：直连拒绝审计 `model_not_allowed`，别名无候选审计 `alias_not_allowed`。
  控制台虽然用 `GatewayLlm` 包装模型，但合成策略只含 provider，不含 manifest 的 `model_allowlist`，
  所以 console 里的 agent 不受该 allowlist 约束；生产要把模型调用统一走网关。

## RAG 向量存储（pgvector，ADR-0035）

向量库与平台库共用同一个 Postgres。数据在 `adk_rag_chunks` 表里，主键 `(tenant, source_id, chunk_id)`，列包括 `body`、`embedding vector(N)`、`data_classes text[]` 与 `allowed_subjects text[]`。

安装与建表：

1. 在承载 `adk_rag_chunks` 的库里一次性安装 pgvector 扩展。pgvector 不是受信扩展，建它需要 superuser 或 DBA。`PgVectorRagStore` 首次连接会执行 `CREATE EXTENSION IF NOT EXISTS vector`；扩展已存在时该语句只发 NOTICE 后跳过，不再检查建扩展权限，所以应用角色本身不需要这项权限，但由它首连安装时就需要。
2. 同一段 schema 还会建表并安装策略。首次启动后确认三件事：`SELECT extversion FROM pg_extension WHERE extname = 'vector';` 有值、`\d adk_rag_chunks` 的 `embedding` 是 `vector(N)`、`pg_class.relrowsecurity` 与 `relforcerowsecurity` 都为真。
3. 生产环境可以由 DBA 预建扩展与表，但应用角色必须是 `adk_rag_chunks` 的属主，不能只给 DML。每个进程首次建立连接池时都会重跑这段 schema，其中的 `CREATE TABLE IF NOT EXISTS`、`ENABLE/FORCE ROW LEVEL SECURITY`、`DROP POLICY` 与 `CREATE POLICY` 需要表属主权限。只给 DML 的角色首连就失败，异常被包成 `RagStoreUnavailable`。另外 `CREATE TABLE IF NOT EXISTS` 即使表已存在，也会先检查 schema 上的 `CREATE` 权限，所以应用角色还要对建表所在的 schema 有 `CREATE`，或者直接拥有该 schema。生产上先由 superuser/DBA 装好扩展，再把 `adk_rag_chunks` 的属主与 schema 权限授予应用角色。

租户隔离：

- 表启用并强制 RLS，策略 `adk_rag_chunks_tenant` 的判定是 `tenant = current_setting('app.tenant_id', true)`。每次写入（重新摄取是整源替换）与检索都在事务里先 `SET LOCAL` 等价的 `set_config`，事务结束即失效，不会漏到池里的下一条连接。
- 应用角色必须是表的属主，不能是 superuser，不能有 `BYPASSRLS`。superuser 永远绕过 RLS，用它验证会得到假阳性。
- 不要为了排障临时 `DISABLE ROW LEVEL SECURITY`。检索路径不提供无 ACL 的降级分支。

维度与重建索引：

- `PgVectorRagStore(url, dimensions=N)` 的 `N` 必须等于 embedding 模型输出的维度。维度不符时写入与检索都抛 `RagStoreUnavailable`，见下节。
- `vector(N)` 的维度写在列定义里，改维度不是改参数，而是要重建：新建列或新表（例如 `embedding_v2 vector(M)`）、按新模型重新摄取全部来源、校验行数、再切换读取方，最后删除旧列。不要原地 `ALTER` 旧列后继续用旧向量。
- 摄取与检索必须用同一 `provider`/`model`。换 embedding 模型等于换向量空间，新旧向量不能混在同一列里比较。

索引与重建：

- schema 只建表与策略，不自动建 ANN 索引，检索是租户内全量 `<=>` 排序。行数到十万级前这么做可以接受；更大时手工建索引：

  ```sql
  CREATE INDEX IF NOT EXISTS adk_rag_chunks_embedding
      ON adk_rag_chunks USING hnsw (embedding vector_cosine_ops);
  ```

- `hnsw` 对 `vector` 类型上限 2000 维，超过要先降维或改用 `halfvec`。建索引后跑一次 `ANALYZE adk_rag_chunks`。
- 批量重新摄取或删掉大量来源后，索引会膨胀。低峰时执行 `REINDEX INDEX CONCURRENTLY adk_rag_chunks_embedding;`，不要用阻塞式的 `REINDEX`。

失败模式（fail-closed）：

- 扩展缺失、维度不符、驱动或 SQL 报错都统一抛 `RagStoreUnavailable`。调用方拿到的是异常，不是空引用列表，检索不会退化成无 ACL 的路径。
- 空结果与故障要分开处理：空列表表示没有问题匹配 ACL 的文档，`RagStoreUnavailable` 表示存储不可用。告警只看后者。
- 配置了 `RagGuard` 时，低置信度与提示注入的引用在返回前被过滤掉，不会出现在结果里。没配置就不过滤，生产环境应配置。置信度是截断到 `[0, 1]` 的余弦相似度（`max(0, 1 - distance)`），manifest 的 `min_confidence` 与它比较；默认 `0.5` 等价于相似度门槛 `0.5`。

多副本：

- 向量与索引都在共享 Postgres 里，副本无本地状态。同一事务提交后其他副本立即可见，不需要副本间同步或预热。
- 扩容前确认所有副本指向同一个库。指错库的副本只会查到自己的数据，表现为部分租户检索为空，不是报错。
- 每个副本首次连上时都会执行同一段 schema。语句本身幂等，但多个副本同时首启时 Postgres 的 `CREATE EXTENSION IF NOT EXISTS` 与 `CREATE TABLE IF NOT EXISTS` 仍可能撞唯一索引而报错，该副本的首次请求会失败并抛 `RagStoreUnavailable`。重试即恢复，数据不会损坏。要求首启零失败就用 DBA 先建好扩展与表，再滚动副本。
- `adk_rag_chunks` 与其它 `adk_*` 表一起进 `pg_dump`，备份与恢复顺序同「备份与恢复」一节。
- `adk-agent rag ingest` 与 `adk-agent rag search` 是手工装料与自检入口，参数见 `docs/contracts/cli.md`。

### 运行时检索（ADR-0036）

- `console` 与 `serve-triggers` 接受 `--rag-db URL`、`--rag-dimensions N`、`--rag-model MODEL`、
  `--rag-provider NAME`（默认 `litellm`）。不给 `--rag-db` 完全不启用；给了但缺维度或模型退出 1。
- 只有 manifest 里 `rag.enabled=true` 的 agent 会检索。控制台对**注册表记录**生效：按需加载（市场页
  加载）与启动时的 `--agent-ref` 都会带上该记录的 manifest；`--agents` 文件加载没有 manifest，永远
  不启用。触发服务按 pinned 记录生效。
- 检索在调模型前做一次，结果拼在用户消息最前面；`top_k`、`min_confidence`、`data_classes` 全部来自
  manifest。配置了审计后端时，查询嵌入写 `model.embed`、每次检索写一条 `rag.retrieve`（计数、状态、
  延迟，不含查询与片段）；没配审计后端时不写。
- 失败语义：`rag.on_error=deny`（默认）让本次运行失败；`degrade` 记审计后不带上下文继续，是显式的
  风险接受，审计里能看到 `status=error`。
- 预算：运行时的嵌入预算来自 `manifest.model_policy.budget_usd`，由进程内 `BudgetTracker` 累计，多副本
  各自记账。`--budget-usd` 只是 `rag ingest`/`rag search` 的参数，`console` 与 `serve-triggers` 不接受，
  写上会被 argparse 拒绝。
- 现状与缺口：MCP（`serve`/`serve-many`）与 A2A（`serve-a2a`）同样接受 `--rag-*`，按注册表记录的
  manifest 生效，文件加载的 `--agent` 不检索。`execution_tier=sandboxed` 的触发同样按 pinned
  manifest 检索，检索失败返回 `rag_unavailable`（500）。`--rag-dimensions` 必须是正整数，0 或负数
  在启动时退出 1。
- 升级顺序：先装扩展与表，再给控制台、触发、MCP 或 A2A 加 `--rag-*` 重启，最后改 agent 的 manifest。注意 `rag`
  块参与摘要，改动等于换一个发布摘要，同一版本不能覆盖发布，必须升版本号重新发布；触发要把 pinned
  版本改到新版本记录。回滚同理：发布一个不带 `rag` 块的新版本，或把触发指回旧版本，不要试图改回
  已发布的旧版本。表可以留着，不影响关闭检索后的运行。

## 扩缩容

- 扩副本前逐项确认上表里的共享后端都已设置。任一文件后端仍在用时禁止扩容。
- 审计写入在租户内由 advisory lock 串行化。副本数增加的是读取与其它租户的并行度，单租户写入吞吐不会随副本线性增长。扩缩容前用 `scripts/loadtest.py` 复测。
- 审批等待是轮询。副本多、待办多时提高轮询开销；按 `--approval-ttl` 与 `poll_seconds` 设预期延迟。
- 跨副本限流依赖 `RATE_LIMIT_URL`。Redis 故障时回退到每进程限流，配额不跨副本，属于已知降级。
- 控制台的 `--max-loaded-agents` 决定每副本内存上限，扩容不改变单副本上限。

## 备份与恢复

- `pg_dump` 覆盖所有 `adk_*` 表与会话表；工件字节若在 `ARTIFACT_URL` 指向的库内，同一份 dump 带走。对象存储另行备份。
- Redis 不需要备份，恢复后限流窗口从零开始。
- 恢复后先 `adk-agent verify-audit --audit-db "$AUDIT_DATABASE_URL"`。验签失败说明密钥环不匹配或数据被改，不要带病上线。
- 审批归档用 `adk-agent approvals prune --db "$APPROVAL_DATABASE_URL" --older-than SECONDS`；审批表与归档表都要在备份范围内。
- 工件验签公钥（`ADK_ARTIFACT_KEYS`）和审计密钥环要单独备份，否则备份无法验证。
- 恢复顺序：数据库就绪、Secret 就绪、再滚动 Pod。Pod 无本地状态，重建不丢数据。

## 密钥轮换

- **审计签名**：`ADK_AUDIT_KEYRING` 支持 `active`、`keys`、`legacy`。轮换是加法：新 key 加入 `keys` 并设为 `active`，旧 key 留在 `keys`（无 kid 的旧记录用 `legacy`）。删掉历史用过的 key 会让整链验证在该记录处失败。更新 Secret 后滚动所有写审计的进程。
- **Bearer token**：共享 token 轮换需要客户端同步换值，做不到零停机。需要零停机就用 OIDC。
- **工件验签**：新增 key id 并发布新版本，旧公钥保留到所有旧版本退役。
- **页面一键发布（compose）**：生成、配置、信任集、轮换与撤销步骤见
  `docs/guides/compose-signing.md`；私钥只从文件读，与审计 keyring、凭据 KEK 分离。
- **数据库口令**：在 Postgres 改角色口令，更新 Secret，滚动重启。连接池会重连。
- **凭据数据密钥（Vault Transit，ADR-0027）**：应用令牌只需要 `transit/encrypt|decrypt|rewrap/<key>`
  的 `update` 权限；轮换执行 `vault write -f transit/keys/<key>/rotate`，再对各租户跑
  `credentials rewrap`。不要删除旧版本密钥，除非确认所有记录都已 rewrap；低于
  `min_decryption_version` 的旧记录会 fail-closed。Vault 不可达时凭据解析返回
  `secret_unavailable`，控制面 503，不回退本地 KEK，按 fail-closed 处理并恢复 Vault。

凭据密钥后端相关变量：`ADK_SECRET_BACKEND`（`local`|`vault`）、`ADK_VAULT_ADDR`、
`ADK_VAULT_KEY`、`ADK_VAULT_TOKEN_FILE` 或 `ADK_VAULT_TOKEN`、`ADK_VAULT_TRANSIT_MOUNT`、
`ADK_VAULT_NAMESPACE`、`ADK_VAULT_CACERT`、`ADK_VAULT_TIMEOUT`。vault 模式与
`ADK_SECRET_KEKS`/`ADK_SECRET_KEKS_FILE` 互斥；令牌文件在 POSIX 上不得被组或其他用户读取。

## 时钟

- 审批与审计的过期判断用数据库的 `now()`，不是进程时钟。本机实测主机时钟曾比 Postgres 容器快约 4 秒。
- 节点与数据库都必须做 NTP。审批截止时间要远大于时钟偏差；不要把 TTL 设成几秒。
- 审计记录的时间戳由写入进程生成，跨主机排查按 trace id 关联，不依赖时间先后。

## 故障模式

| 故障 | 表现 | 处理 |
| --- | --- | --- |
| Postgres 不可达 | 审批接口 503 `approval_unavailable`；注册表与配额请求失败；审计写入失败 | 恢复数据库，Pod 自动重连；不要切回文件模式 |
| Vault 不可达或令牌过期 | 凭据解析 `secret_unavailable`；控制面 503；`rewrap` 退出 1 | 恢复 Vault 或续令牌；不要切回本地 KEK，旧记录会 fail-closed |
| Redis 不可达 | 限流回退到每进程计数 | 容量按单副本上限估算，恢复后自动回到共享计数 |
| `SESSION_URL` 误设为 `memory://` | 会话在副本间不共享 | 改成 Postgres DSN 并滚动 |
| 会话 RLS 策略缺失 | 带 `--session-rls` 启动退出 1，提示 `sessions enable-rls` | 以属主角色重跑命令，再重启 |
| 某个写方审计密钥环不同 | `verify-audit` 在该租户该序号失败 | 统一 Secret 后滚动全部写方，不要重签历史 |
| 审批长时间无人处理 | 请求到期后从待办消失，执行器收到超时 | 提高值守频率或缩短 TTL；归档用 prune |
| 审计写吞吐成为瓶颈 | 单租户写入排队 | 按租户分流或提高单租户上限；先压测再改 |
| 模型 provider 故障 | 熔断打开，返回 `ModelUnavailable` | 等熔断半开或切换 provider 配置 |
| 网关在限制子进程的 Windows Job 中 | CLI 调用返回 `cli_unavailable`，detail `cannot assign the job object`；其它接口正常 | 改为服务或独立进程重启网关，用 `check_job.py` 确认；不要用 `taskkill /T` 兜底 |
| 节点驱逐 | Pod 重建，无数据丢失 | PDB 保住控制台至少 2 副本 |

## 值守检查

- 四个 Service 的 `/healthz` 与受保护的 `/metrics`。抓取账号要绕过限流或使用独立 token。
- 审批待办数量与最老待办年龄：`GET /api/approvals`。到期请求不会出现在列表里，积压看审计的 `approval.request` 事件。
- 审计链每日验证一次：`verify-audit --audit-db`。失败按租户与序号定位。
- 校验口径以**存储内容**为准（ADR-0037，见 `docs/contracts/audit_chain.md`）：每条记录的哈希按落盘
  的事件 JSON 规范化后重算，不用当前代码重新序列化。只要存储内容能被当前规范形式复现，升级新增审计
  字段就不会让历史链断掉，SLICE-188 之前写出的记录也按原样通过；这类「原本失败的链又通过了」属于
  预期，不是规则放松。
- 存储内容与 `hash` 已经对不上的记录不会因升级恢复。例如历史上按 `-0.0` 写入、存储把它变成 `0.0`
  的行，规范化后仍与旧哈希不符，继续按断链调查；不要重签历史或整链重建，那会销毁证据。
- 断链表示存储内容与记录 `hash` 在当前口径下对不上，常见原因是存储被改或记录损坏，切换校验器的
  升级也可能暴露既有不一致。按报告里的租户与序号定位，比对 `event` 与 `hash`；签名密钥环不一致会
  报签名失败，与断链分开处理。
- Postgres：连接数、advisory lock 等待、`adk_audit_records` 与 `adk_approvals` 的增长、WAL 与磁盘。
- Redis：内存与淘汰；淘汰只影响限流精度。
- 日志与指标不得出现 token、DSN 或待审 `input`。发现即按泄露处理并轮换。
- OTel 默认关闭。设置 `OTEL_EXPORTER_OTLP_ENDPOINT` 后导出 `agent.run`、`model.call`、`tool.call` 与 `a2a.call`，属性只含租户、run、agent、模型、token 用量与成本，不含 prompt、completion 或工具参数原文。导出失败只告警一次，不影响运行；审计链继续是权威记录。
- 公开仓库已启用 GitHub secret scanning、push protection 与 Dependabot security updates。自定义 pattern 与 validity checks 需要付费套餐，当前关闭。仓库根的 `.secrets.baseline` 是 detect-secrets 的已审基线；门禁只读它、不改写，新命中会让门禁失败。更新基线必须单独提交并评审。已接受漏洞的到期由 `.trivyignore.yaml` 的 `expired_at` 控制，`check.py` 与 `sbom.py` 会停止忽略过期项。
- 滚动升级前跑一次 `python scripts/check.py --full`，升级后重跑冒烟与验签。
- 发布前或变更治理面之后，在验收机上跑 `python scripts/prove_it_works.py`：它起真实进程与一个临时
  pgvector 容器，覆盖发布加载、工具授权、MCP、A2A、RAG、审批、触发、共享配额与备份恢复。前提是
  Docker 可用、镜像源能取到 `pgvector/pgvector:pg15`（脚本当前写的是本机可用的镜像源地址，换网络时
  改 `scripts/prove_it_works.py` 里的镜像名），并在虚拟环境安装 `[litellm]` extra（模型与嵌入走本地
  桩，不调用外部 API，但没有 litellm 通道会起不来）。12 项全 PASS 才算通过；默认跑完删除临时工作目录，
  需要保留日志与 `report.json` 时加 `--keep`。结果与已知限制见 `docs/evidence/prove-2026-11-21.txt`。

## 安全扫描报告（安全面板）

`GET /api/security` 的「扫描」卡读取 `console --security-report PATH` 指定的 JSON。该文件由
`scripts/security_report.py` 在构建流水线生成：

    python scripts/security_report.py \
        --codeql-sarif codeql.sarif \
        --pip-audit-json pip-audit.json \
        --out security-report.json [--notes "nightly"]

- CodeQL 只统计**未压制**的 SARIF 结果：只有 `status` 为 `accepted`（或未给 status）的压制算关闭，
  `rejected`/`underReview` 仍算开放；跨 run 累加。
- 依赖漏洞取 `pip-audit --format json` 的 `vulns` 数，兼容旧版列表与新版 `{"dependencies": [...]}` 两种布局。
- 输出严格遵循 `docs/contracts/security_report.schema.json`；`generated_at` 为 UTC、秒级、`Z` 结尾。
- 输入缺失、无法解析、形状不对或输出不可写时退出 2 且不写半成品文件（先写临时文件再原子替换）；
  面板保持「未提供扫描报告」，不会把失败显示成 0。
- 本脚本只汇总构建产物，不在运行时重跑扫描器；把哪次流水线的产物写到哪个环境由运维决定。
