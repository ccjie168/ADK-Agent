# SLICE-372 修正 P14 验收夹具的模型白名单

状态: in_progress
风险级别: low（只改验收夹具的输入数据，不改产品行为与断言）
档位: micro
依据: `prove_it_works` P14 在 2026-12-04 的全量验收失败；SLICE-355 的 manifest
模型策略

## 意图

P14 先用默认模型 `openai/proof-stub` 与 agent A 对话，再通过
`PUT /api/model-config` 把默认模型切换为 `openai/proof-stub-2`，加载 agent B 并
期待它使用新默认模型。

验收夹具 `_write_agent_project` 给所有 agent 写的 manifest 是
`model_allowlist: ["openai/proof-stub"]`。SLICE-355 之后控制台按 manifest 的模型
策略守卫每次调用，因此 agent B 在切换后被拒绝：
`ModelDenied: model 'openai/proof-stub-2' is not allowed by policy`。

本次只让 P14 的两个 agent 在 manifest 里同时允许两个 stub 模型。断言、产品行为与
manifest 策略本身都不变。

## 完成判据（可执行）

- [ ] P14 的 agent A/B manifest 允许 `openai/proof-stub` 与
  `openai/proof-stub-2`，`--only P14` 通过
- [ ] 其他检查的夹具仍只允许 `openai/proof-stub`，行为不变
- [ ] 全量 `prove_it_works` 14/14 PASS
- [ ] `--full` 门禁通过

## 反例

- [ ] 修复前 `--only P14` 失败：`AssertionError: {"error":"agent run failed"}`，
  控制台日志为 `ModelDenied: model 'openai/proof-stub-2' is not allowed by
  policy`（`/tmp/p14-red-master.log`）。
- [ ] 若只改断言而不改夹具，或让产品忽略 manifest 的 `model_allowlist`，都是在
  绕过模型治理，不在本切片范围。

## 契约（如涉及对外接口）

无。只改 `scripts/prove_it_works.py` 的测试夹具。

## 5 问威胁建模

1. 数据：验收脚本里的 manifest 输入；无产品数据。
2. 调用方：本地验收脚本。
3. 信任边界：无新增；manifest 策略仍由控制台执行。
4. 恶意输入最坏结果：夹具放行一个本地 stub 模型，不影响生产 manifest。
5. 失败是否泄露信息：失败输出只有断言与 HTTP 错误文本，不含密钥。

## 证据

- `docs/evidence/SLICE-372-prove-p14-model-allowlist.txt`
- `docs/evidence/prove-2026-12-04.txt`（全量验收）
