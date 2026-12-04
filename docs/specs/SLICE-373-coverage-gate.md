# SLICE-373 NFR-009 覆盖率门禁

状态: in_progress
风险级别: low（只改门禁与 dev 依赖；不改运行时代码）
档位: micro
依据: NFR-009（覆盖率 ≥80%）；用户 2026-12-05 批准新增 `pytest-cov`

## 意图

把 NFR-009 的 “覆盖率 ≥80%” 落到唯一门禁 `scripts/check.py`：`test` 步骤在运行
测试时同时统计 `adk_agent` 包的覆盖率，低于 80% 以非零退出，`--fast`、pre-commit
`--full` 与 CI 使用同一判据。

新增 dev 依赖 `pytest-cov`（携带 `coverage`），在 Python 3.13 容器里重编
`requirements/dev.lock`，保证 CI 的 `--require-hashes` 安装可用。

当前基线：带 Postgres 为 22691 条语句、3307 条未覆盖，覆盖率 85.43%；不带数据库
为 4242 条未覆盖，覆盖率 81.31%。

## 完成判据（可执行）

- [ ] `scripts/check.py` 的 `test` 步骤带 `--cov=adk_agent` 与
  `--cov-fail-under=80` -> `test_gate_enforces_coverage`
- [ ] 基线覆盖率不低于 80%（带本机 `TEST_POSTGRES_URL` 的全量运行）
- [ ] 阈值真实生效：用 `--cov-fail-under=100` 跑子集，pytest 退出 1
- [ ] `pytest-cov` 与 `coverage` 已进入 `requirements/dev.lock`，无其他版本变化
- [ ] `--full` 门禁通过

## 反例

- [ ] 在 master `8b0a4e8` 的临时 worktree 里放入 `tests/test_gate_coverage.py`，
  测试失败：`assert '--cov=adk_agent' in ['-m', 'pytest', '-q']`
- [ ] 未加阈值时，`pytest --cov-fail-under=100 -q tests/test_core_roles.py`
  退出 1，提示 `Required test coverage of 100% not reached`
- [ ] 若把覆盖率统计放在单独的第二次 pytest 运行里，全量门禁时间翻倍；本切片
  选择在现有 test 步骤内统计，只增加插桩开销

## 契约（如涉及对外接口）

无对外接口变化；门禁行为变化记录在 README 的“怎么跑”与 PROGRESS。

## 5 问威胁建模

1. 数据：测试覆盖率数据，不涉及业务数据。
2. 调用方：开发者、pre-commit、CI。
3. 信任边界：无新增；覆盖率工具只在测试进程内运行。
4. 恶意输入最坏结果：无；覆盖率低只会让门禁失败。
5. 失败是否泄露信息：输出只有文件与行号统计，不含密钥或业务内容。

## 证据

- `docs/evidence/SLICE-373-coverage-gate.txt`
