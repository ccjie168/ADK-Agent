# SLICE-335 被动 DAST baseline（ADR-0052 切片 4）

状态: in_progress
依据: ADR-0052 已确认（2026-11-29）；0052-3（SLICE-334）已合并

## 意图

每周在 CI 用 ZAP baseline 被动扫一遍 `adk-agent demo` 起的种子控制台，报告作为
artifact 留存。只做被动检查，不发主动攻击载荷；主动扫描仍按 ADR-0052 缓议。

## 契约（先改）

- 无对外接口变化；新增 `.github/workflows/dast.yml` 与 `.github/zap-rules.conf`。
- ZAP 镜像按 digest 固定；扫描目标是回环地址上的演示环境，与就绪探针同端口。
- 规则文件用 ZAP 的三段制（`id <TAB> level <TAB> message`），只对确定性规则设 FAIL。

## 完成判据

- [x] 工作流有每周计划与手动触发，先起 demo 再跑 `zap-baseline.py` ->
  `test_zap_baseline_runs_nightly_against_the_demo`
- [x] 就绪探针与扫描目标用同一个 demo 端口 ->
  `test_zap_targets_the_demo_readiness_port`
- [x] ZAP 以 root 运行并写报告到挂载目录，报告上传为 artifact（`if: always()`）->
  `test_zap_step_runs_as_root_and_writes_the_report`
- [x] ZAP 镜像固定到版本与 sha256 digest ->
  `test_zap_image_is_digest_pinned`
- [x] 只跑 baseline，不出现 full/api 主动扫描 ->
  `test_dast_is_passive_only`
- [x] 规则文件可被 ZAP 解析且含 FAIL 级确定性规则，扫描步骤引用它 ->
  `test_zap_rules_block_deterministic_findings`

## 反例

实现前没有 DAST 工作流；相关用例失败。

## 5 问威胁建模

1. **数据**：演示环境数据（假外部系统、假凭据），无真实密钥。
2. **调用方**：GitHub Actions 的计划任务或手动触发。
3. **信任边界**：容器内的 ZAP 访问回环 demo；不出网攻击其他目标。
4. **恶意输入**：扫描器只做被动请求；目标固定为 127.0.0.1:8080。
5. **失败是否泄露信息**：报告只留在 artifact；工作流不含密钥。

## 范围外

- 主动扫描（active scan）与登录态扫描。
- 对生产或多租户环境的扫描。

## 证据

- `docs/evidence/SLICE-335-dast.txt`
