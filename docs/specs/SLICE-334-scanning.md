# SLICE-334 平台扫描与依赖更新（ADR-0052 切片 3）

状态: in_progress
依据: ADR-0052 已确认（2026-11-29）；0052-2（SLICE-333）已合并

## 意图

把平台配置纳入扫描：Trivy config 扫 k8s 清单与 Dockerfile，HIGH/CRITICAL 失败；
依赖更新交给 Dependabot；解析器加属性测试。GitHub 的 secret scanning 与 push
protection 已确认开启，记录在证据里。

## 契约（先改）

- 无对外接口变化。
- CI 在镜像扫描之后增加两条 `trivy config`；新增 `.github/dependabot.yml`。
- k8s 容器声明 `readOnlyRootFilesystem: true`。

## 完成判据

- [x] 所有 k8s 容器声明只读根文件系统 ->
  `test_read_only_root_filesystem_is_declared`
- [x] CI 用 Trivy config 扫 `deploy/k8s` 与 `Dockerfile` ->
  `test_trivy_scans_manifests`
- [x] Dependabot 覆盖 pip、npm、github-actions、docker ->
  `test_dependabot_covers_pip_npm_actions_docker`
- [x] `safe_join` 在随机安全段下不越出根目录，拒绝遍历形状 ->
  `test_safe_join_keeps_every_safe_segment_under_the_root`、
  `test_safe_join_rejects_traversal_shapes`
- [x] 凭据引用随机安全段可往返，畸形值被拒绝 ->
  `test_credential_reference_round_trips_safe_segments`、
  `test_credential_reference_rejects_malformed_values`
- [x] `--full` 门禁通过

## 反例

实现前清单没有 `readOnlyRootFilesystem`（Trivy 报 5 条 HIGH），CI 不扫配置，
Dependabot 文件不存在，解析器没有属性用例；相关用例失败。

## 5 问威胁建模

1. **数据**：清单与 Dockerfile 的配置；不涉及业务数据。
2. **调用方**：CI 与本地门禁；Dependabot 只开 PR。
3. **信任边界**：容器运行时文件系统、第三方依赖来源与基础镜像。
4. **恶意输入**：随机路径段与畸形凭据引用，全部断言拒绝或包含。
5. **失败是否泄露信息**：Trivy 只输出规则与位置；Dependabot 不含密钥。

## 范围外

- 0052-4 被动 DAST baseline。
- 运行中的集群加固与网络策略。

## 证据

- `docs/evidence/SLICE-334-scanning.txt`
