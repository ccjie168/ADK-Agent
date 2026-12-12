# SLICE-389 安装文件信任落地（ADR-0061 切片 3）

状态: in_progress
风险级别: medium（安全风险接受落地；文档与锁定用例，无行为变化）
档位: micro
依据: ADR-0061 第 3 节与用户 2026-12-12 确认第 5 项；SLICE-382 已交付安装与
      加载校验，SLICE-387/388 已交付撤销侧

## 意图

把 ADR-0061 第 3 节已经接受的安全模型写成可执行、可引用的约定：

- `<target-dir>/<id>.json` 与 `.market/installed.json` 是**本地可信状态**；
  安装时的验签、包摘要与一致性认证是信任建立点。
- 网关加载只做结构、id/路径与命令存在性校验；不访问目录、不联网、不重算摘要，
  文件里也不嵌签名或摘要。加载成功不代表文件仍与目录一致。
- 威胁模型、部署补偿（专用账号、`0700`/ACL、只读挂载、安装/运行分离）与撤销
  在运行时的边界写进契约与运维手册。
- 用锁定用例记录“没有目录也能加载”和“schema 合法但被篡改仍加载”是**接受的
  边界**，不是待修复缺陷。

本切片不改加载、安装或撤销代码；若发现代码与 ADR 不一致，按 micro 修正。
运行时撤销检查、文件内嵌 provenance 与多副本共享状态仍不在范围内。

## 完成判据（可执行）

- [ ] 没有目录、没有 `.market/installed.json` 时，已安装文件仍能加载；把
  `registry.market` 的目录读取、验包与撤销函数替换成失败桩后加载仍成功，证明
  加载不调用目录或网络校验 ->
  `test_cli_tools_load_an_installed_file_without_a_catalog_or_network`
- [ ] 把已安装文件改成 schema 合法但内容不同的版本（降低 `risk_level`、改
  `version`、新增子命令）后仍能加载，并反映篡改后的声明；这是 ADR-0061 接受
  的本地写信任边界 ->
  `test_cli_tools_load_a_tampered_schema_valid_file_under_accepted_local_write_trust`
- [ ] 安装文件不接受 `signature`/`package_digest` 字段（`extra="forbid"`），
  证明格式不把签名或摘要当作加载时证明 ->
  `test_cli_tools_reject_signature_or_digest_fields_in_an_installed_file`
- [ ] `docs/contracts/cli.md` 在 `market install` 与声明式 CLI 工具两处写明本地
  写信任、加载不复核、文件不嵌签名/摘要，并链接运维手册。
- [ ] `docs/contracts/market.md` 的安装节写明同一信任模型与运维手册交叉引用。
- [ ] `docs/guides/operations.md` 新增「市场安装与 CLI 工具信任（ADR-0061）」，
  含威胁模型、部署补偿、轮换/替换 runbook 与撤销在运行时的边界。
- [ ] `docs/PROGRESS.md` 的 P1 条目把 SLICE-389 记为已交付、未合并，并引用证据。
- [ ] `python scripts/check.py --fast` 与 `--full` 全绿。

红态说明：本切片锁定的是 SLICE-382 已经实现的行为，新增用例在基线即为绿，无法
先写红态。按 `docs/guides/slice-checklist.md` 的“写不出红态时在 spec 里说明”
处理；文档反例是旧契约与手册没有写明“加载不复核、文件不嵌签名”，下方“反例”
列出这些缺失会造成的错误认知。

## 反例

- [ ] 若加载时为“更安全”重新读取目录或联网验签：离线部署无法启动，且能写
  安装目录的主体同样能改目录缓存；锁定用例把目录函数替换成失败桩后仍应加载。
- [ ] 若文档暗示“加载时仍验签”或“文件里有摘要可证明来源”：运维会省略文件
  权限与只读挂载，真正的信任边界被掩盖；文档必须明确残余风险。
- [ ] 若把摘要或签名加进 `<id>.json`：安装端没有发布者私钥，平台签名还引入
  新密钥托管；同一主机写者能同时替换文件与签名。模型保持 `extra="forbid"`。
- [ ] 若把“schema 合法但被篡改仍加载”当成缺陷去修：会推翻 ADR-0061 已确认的
  信任模型；用例名称与断言必须陈述这是接受的行为。
- [ ] 若撤销被写成运行时杀开关：已安装工具不会因目录更新自动停用，运维会误以为
  无需处置；手册必须写清撤销只影响新的安装/升级/重装。
- [ ] 若多副本共享可写安装目录而文档不禁止：副本间状态不一致且写权限面扩大；
  手册明确只支持单写者/单机，共享后端留到 P2 与新 ADR。

## 5 问威胁建模

1. 数据：已签名 CLI 包、安装后的 `<id>.json`、`.market/installed.json` 与
   `--cli-enable` 列表。
2. 调用方：运维/发布流水线执行安装，工具网关按启用列表加载；控制台安装需要
   `connectors.manage`。
3. 信任边界：安装时的签名、摘要、路径与一致性检查；加载时的信任来自安装目录
   写权限，而不是文件内容或目录复核。
4. 恶意输入最坏结果：安装后能写目录的主体替换 `command`/`subcommands`/`env`
   或降低 `risk_level`，网关按其声明执行；补偿是专用账号、`0700`/ACL、只读挂载
   与安装/运行分离，FIM 只作检测。
5. 失败是否泄露信息：加载错误只给固定 `cli_unavailable` 与文件名，不回显文件
   内容、命令输出或路径外数据；本切片不执行命令。

## 契约（如涉及对外接口）

- `docs/contracts/cli.md`：`market install --target cli` 的本地写信任说明；
  声明式 CLI 工具加载只做结构/路径/存在性校验，不访问目录或网络，不接受
  `signature`/`package_digest` 字段。
- `docs/contracts/market.md`：安装节的 `<target-dir>` 信任模型与运维手册交叉引用。
- `docs/guides/operations.md`：威胁模型、部署补偿、轮换 runbook、撤销运行时边界。

## 证据

- `docs/evidence/SLICE-389-install-file-trust.txt`
