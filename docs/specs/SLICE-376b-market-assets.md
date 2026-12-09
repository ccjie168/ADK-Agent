# SLICE-376b 内置市场资产与签名构建（ADR-0059）

状态: in_progress
风险级别: medium（新增构建脚本与示例资产；不新增运行时执行面）
档位: standard
依据: ADR-0059（用户 2026-12-07 确认）

## 意图

把仓库里的第一方连接器、场景模板、策略与评估集变成可复现的签名市场资产，并提供
构建脚本：

- 源目录只保存包内容与 `market.json` 骨架（不含签名、key_id、created_at 与资产
  摘要）；构建时计算摘要、签名、生成 zip 与 `index.json`。
- 仓库不保存私钥或构建产物；CI/维护者用 `--catalog-key` 与 `--publisher-key`
  临时生成。
- 首批 12 个资产：3 个只读 OpenAPI 连接器、5 个场景模板、2 个策略包、2 个评估集。

## 完成判据（可执行）

- [x] `scripts/build_market.py` 从源目录生成签名包与索引；生成的目录可被
  `verify_market_index` 与 `fetch_market_package` 验证 ->
  `test_market_build_script_builds_a_verifiable_catalog`
- [x] 构建时对每个包运行完整一致性认证（签名、平台、语义），非法包退出 1 ->
  `test_market_build_script_rejects_an_invalid_package`
- [x] `market/sources` 的 12 个内置资产可全部构建并验证 ->
  `test_builtin_market_sources_build_and_verify`
- [x] 仓库不含私钥或构建产物；源 `market.json` 不含 `signature`/`key_id`/
  `created_at`/资产 `digest`
- [x] 资产路径与源包目录不能逃出 `--source`（`..`、绝对路径、符号链接） ->
  `test_market_build_script_rejects_an_escaping_asset_path`、
  `test_market_build_script_rejects_a_symlinked_source_package`
- [x] 密钥不可用时给固定码而不是 traceback；已有输出必须 `--force`，且输出目录
  不能与源重叠 ->
  `test_market_build_script_reports_a_bad_key`、
  `test_market_build_script_requires_force_to_replace_output`、
  `test_market_build_script_replaces_output_with_force`、
  `test_market_build_script_rejects_output_inside_source`、
  `test_market_build_script_rejects_output_above_source`、
  `test_failed_force_build_keeps_the_previous_output`；
  staging 不再使用可预测路径，预置在旧路径的数据不会被删除 ->
  `test_market_build_script_does_not_delete_a_decoy_staging_path`
- [x] `market.json` 本身也不能是符号链接；非法 JSON 给固定码 ->
  `test_market_build_script_rejects_a_symlinked_manifest`、
  `test_market_build_script_reports_invalid_json`
- [x] 契约 `docs/contracts/market.md` 增加构建源格式与命令
- [x] `python scripts/check.py --full` 全绿

## 反例

- [x] 若源目录直接提交签名包与私钥：私钥进入仓库，任何人都能签目录；构建脚本
  必须在调用方提供密钥，仓库只存源。
- [x] 若构建只写 zip 不验证：发布者可以产出含写方法或真实密钥的包；构建在落盘
  前调用同一个 `verify_market_package_bytes`。
- [x] 若模板保留指向包外的 `openapi_spec`：安装后模板会找宿主任意文件；源模板
  统一改为 `base_url`，认证也会拒绝。
- [x] 若资产摘要由人填：源文件改动后摘要漂移；构建脚本重算摘要。

## 契约（如涉及对外接口）

`docs/contracts/market.md` 增加 `## 构建`：源目录布局、`market.json` 骨架字段、
命令参数、输出布局与“仓库不保存私钥/产物”的约束。

## 5 问威胁建模

1. 数据：第一方 OpenAPI、场景模板、策略与评估集源文件。
2. 调用方：维护者与目录 CI。
3. 信任边界：源文件在仓库内可信；构建密钥由调用方带外提供。
4. 恶意输入最坏结果：构建出未认证或被篡改的包、私钥入库。控制为构建前调用
   完整认证、密钥只从参数读取、仓库不保存产物。
5. 失败是否泄露信息：错误只给固定码与源目录名，不打印密钥。

## 证据

- `docs/evidence/SLICE-376b-market-assets.txt`
