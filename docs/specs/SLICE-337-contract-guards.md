# SLICE-337 契约守护用例标注与校验

状态: in_progress
风险级别: medium（门禁的 specs 步收紧；不涉鉴权、密钥、出网与租户隔离）
档位: full
依据: 用户 2026-11-30 确认的流程补丁第 3 项；SLICE-336（`2db76fc`）已完成前三项

## 意图

让「契约由哪些用例守护」成为可校验的事实。每个 `docs/contracts/*.md`（README 除外）在末尾
增加 `## 守护用例` 一节，列出真实的 `tests/...::test_*`；`scripts/check_specs.py` 在门禁的
specs 步检查这一节存在、至少引用一个用例、且引用的用例真实存在。

## 完成判据

- [x] 缺少 `## 守护用例` 的契约被拒绝 ->
  `test_contract_without_guards_is_rejected`
- [x] 有节但没有用例引用的契约被拒绝 ->
  `test_contract_without_guard_refs_is_rejected`
- [x] 引用的用例不存在时报告 `unknown-test` ->
  `test_contract_guard_must_exist`
- [x] 引用的用例存在时通过 ->
  `test_contract_guard_passes_when_known`
- [x] 只读取 `## 守护用例` 节内的引用，不把契约正文里的用例名当守护 ->
  `test_contract_guard_section_does_not_read_other_sections`
- [x] `main()` 汇总契约问题并以非零退出 ->
  `test_main_flags_contract_guard_problems`
- [x] README 不要求守护用例 ->
  `test_contract_dir_skips_readme`
- [x] 仓库内所有契约都声明了真实存在的守护用例 ->
  `test_repository_contracts_declare_existing_guards`
- [x] 围栏里的假标题不算守护节 ->
  `test_contract_guard_ignores_headings_inside_fences`
- [x] 守护节在下一个二级标题处结束 ->
  `test_contract_guard_section_stops_at_next_heading`
- [x] 同时引用存在与不存在的用例时只报后者 ->
  `test_contract_guard_reports_only_unknown_names`
- [x] `--full` 门禁通过

## 反例

实现前 `check_contract` 不存在，六条单元用例直接报错；契约没有守护节时 `check_specs.py`
仍然通过，且引用一个不存在的用例也不会被拦。补齐校验与契约标注后全部转绿。

## 契约（如涉及对外接口）

- 约定写在 `docs/contracts/README.md`；不改任何 `*.schema.json` 与产品代码。
- 守护用例形状沿用 spec 的引用规则：反引号包住的 path::test_name 或裸用例名。

## 5 问威胁建模

1. **数据**：契约文档与测试名，无业务数据。
2. **调用方**：门禁 `scripts/check_specs.py`、CI 的 specs 步、独立验证代理。
3. **信任边界**：契约文本是人工维护的输入；测试名通过 AST 从 `tests/` 枚举，不执行测试代码。
4. **恶意输入最坏结果**：契约里写入不存在的用例名会让门禁失败（fail-closed）；写入重复名只
   重复校验；不执行任何被引用代码，因此没有代码执行面。
5. **失败是否泄露信息**：只输出契约路径与用例名，无敏感内容。

## 证据

- `docs/evidence/SLICE-337-contract-guards.txt`
