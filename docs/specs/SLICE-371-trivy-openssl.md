# SLICE-371 镜像修复 openssl 高危漏洞（Trivy gate）

状态: in_progress
风险级别: low（只升级基础镜像里已存在的系统包，不改应用依赖与运行逻辑）
档位: micro
依据: CI gate 的 Trivy 镜像扫描（2026-12-04，PR #467 的 run 47318994835）

## 意图

CI 的 gate 在镜像扫描步骤发现 Debian 基础镜像里的 openssl / libssl3t64 /
openssl-provider-legacy 有 6 个 HIGH、0 个 CRITICAL 漏洞，修复版本已经在 Debian
仓库（3.5.10-1~deb13u1）。Dockerfile 里已经为 zlib1g/libzstd1 做过同类针对性
升级；本次把 openssl 这组包加入同一安装步骤，让镜像构建时取到修复版本。

不改应用依赖、不新增 Python 包、不改运行时行为。

## 完成判据（可执行）

- [ ] Dockerfile 的 apt 安装步骤包含 `libssl3t64`、`openssl`、
  `openssl-provider-legacy` -> 本地构建后 `dpkg-query -W` 显示修复版本
- [ ] 构建出的镜像中 `libssl3t64` 版本不低于 `3.5.10-1~deb13u1`
- [ ] CI gate 的 Trivy 镜像扫描对同一镜像返回 0 HIGH / 0 CRITICAL
- [ ] `--full` 门禁通过

## 反例

- [ ] 修复前，CI 的 Trivy 步骤以退出码 1 失败，报告 6 个 HIGH
  （CVE-2026-107494、CVE-2026-124709，来自 libssl3t64/openssl/
  openssl-provider-legacy）。对应 run 47318994835 的 gate job。
- [ ] 若只升级 `openssl` 而漏掉 `libssl3t64`，扫描仍会命中共享库漏洞。
- [ ] 若把 CVE 加入 `.trivyignore.yaml` 而不升级，属于安全风险接受，不在本切片
  范围内。

## 契约（如涉及对外接口）

无。镜像内容变化，不改变 CLI、HTTP 或配置契约。

## 5 问威胁建模

1. 数据：无新增数据；只替换系统库版本。
2. 调用方：镜像构建与运行方；无新入口。
3. 信任边界：Debian 官方仓库，构建时通过 HTTPS 与现有 apt 配置获取。
4. 恶意输入最坏结果：无新增输入面；升级包减少已知拒绝服务风险。
5. 失败是否泄露信息：构建失败只输出 apt/Trivy 的公开包与 CVE 信息，不含密钥。

## 证据

- `docs/evidence/SLICE-371-trivy-openssl.txt`
