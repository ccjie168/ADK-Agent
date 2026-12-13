# SLICE-400 市场兼容矩阵工具

状态: in_progress
风险级别: low（只读工具；不动安装、签名、信任与运行路径）
档位: full
依据: `docs/PROGRESS.md` P3 第 3 项；ADR-0061 兼容边界（不新增元数据）

## 意图

给目录运营方与部署方一个只读的兼容矩阵：对已验签的目录逐条显示包版本、平台
范围与当前平台是否支持，并对 `cli` 包附带发布者声明的 `requires.os` 与
`requires.binaries`（advisory）。工具不新增索引/包字段，不做依赖版本交叉校验，
因此不需要新 ADR。

矩阵用于回答“这份目录里哪些条目能在当前平台安装”，而不是替代 `market verify`
或安装时的强制平台检查。已撤销条目不计入矩阵；`--check` 让 CI 在存在不受支持
条目时失败。

## 完成判据（可执行）

- [ ] 矩阵列出目录中的全部可安装条目，包含 id、kind、version 与平台范围
  -> `tests/test_market_compat_matrix.py::test_market_matrix_lists_catalog_entries`
- [ ] 指定不支持的平台版本时行标记 `no`；`--check` 退出 1，不加 `--check` 退出 0
  -> `tests/test_market_compat_matrix.py::test_market_matrix_marks_unsupported_platforms_and_fails_check`
- [ ] `--json` 输出 `platform_version`/`total`/`supported`/`unsupported`/`revoked`
  与逐行数据
  -> `tests/test_market_compat_matrix.py::test_market_matrix_json_reports_counts`
- [ ] `cli` 行附带 `requires.os` 与 `requires.binaries`（名称与版本范围）
  -> `tests/test_market_compat_matrix.py::test_market_matrix_reports_cli_binary_requirements`
- [ ] 已撤销条目被过滤，`revoked` 计数正确；撤销摘要与目录条目不符时
  `market_mismatch` fail-closed
  -> `tests/test_market_compat_matrix.py::test_market_matrix_filters_revoked_entries`
  -> `tests/test_market_compat_matrix.py::test_market_matrix_rejects_a_revocation_digest_mismatch`
- [ ] 非三段 semver 的 `--platform-version` 按 `market_invalid` 退出 1
  -> `tests/test_market_compat_matrix.py::test_market_matrix_rejects_invalid_platform_versions`
- [ ] 目录或信任文件不可读时按 `market matrix failed: market_unavailable: ...`
  退出 1
  -> `tests/test_market_compat_matrix.py::test_market_matrix_rejects_unreadable_inputs`
- [ ] `docs/contracts/market.md` 增加工具契约；不新增 schema 字段。
- [ ] `docs/evidence/SLICE-400-market-compat-matrix.txt` 记录红/绿与门禁数字。
- [ ] `docs/PROGRESS.md` P3 第 3 项追加 SLICE-400 已交付、未合并并引用证据。
- [ ] `python scripts/check.py --fast` 与 `--full` 全绿。

## 反例（先红）

- 脚本不存在时，上述用例因
  `scripts/market_matrix.py` 不可执行而失败（红态）。
- 去掉 `filter_revoked_entries` 后，带签名撤销列表的目录会多出一行、`revoked`
  为 0（被 `test_market_matrix_filters_revoked_entries` 抓住）；撤销摘要不匹配
  若被静默忽略，`test_market_matrix_rejects_a_revocation_digest_mismatch` 会看到
  退出 0。
- 对所有 `cli` 行强制 `fetch_market_package` 会在平台范围外抛
  `market_invalid`，`--platform-version 0.3.0` 的用例会由退出 0 变成退出 1
  （被 `test_market_matrix_marks_unsupported_platforms_and_fails_check` 抓住）。
- 信任文件缺失时若吞掉 `OSError`，`test_market_matrix_rejects_unreadable_inputs`
  会看到退出 0。

## 5 问威胁建模（10 分钟）

1. **数据**：目录 `index.json`、可选的 `revocations.json`、`cli` 包的
   `cli.json`，以及输出到终端的条目元数据。
2. **调用方**：目录运营方与部署方的只读 CI/运维命令；不在服务请求路径上。
3. **信任边界**：与 `market verify` 相同，索引与包都必须通过现有验签；工具不
   新增信任路径，仍走目录 URL 的 https/回环限制、大小上限与 `trust_env=False`。
4. **恶意/异常输入最坏结果**：未签名或篡改的目录/包被当成兼容展示；控制为复用
   `verify_market_index` 与 `fetch_market_package`，失败即退出 1，不静默降级。
   撤销摘要不匹配仍按 `market_mismatch` fail-closed；已撤销条目只从展示中过滤。
5. **失败是否泄露信息**：错误只输出固定码与错误详情，不含包内容、信任键或
   撤销列表全文；矩阵行只含索引公开字段与 advisory 依赖声明。

## 证据

`docs/evidence/SLICE-400-market-compat-matrix.txt`：红态输出、绿态输出、门禁数字
与示例目录（`market/sources`）的 13 条矩阵结果。
