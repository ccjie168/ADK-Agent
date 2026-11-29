# SLICE-NNN <标题>

状态: draft | planned | in_progress | review | gated | merged
风险级别: low | medium | high

> 由作者判定，拿不准取更高。`low` 只改文档或无运行时影响的类型/格式；`medium`
> 有运行时行为但不动鉴权、密钥、出网、租户隔离；命中其中任一项即 `high`。`high`
> 必须把下面的 5 问扩成 STRIDE（六类逐条写“不适用 / 由谁缓解”），补一张数据流图
> （Mermaid 或 ASCII），并为每个适用的威胁写至少一条负向用例。暂未由脚本校验。

## 意图（要什么，不写怎么写）

...

## 完成判据（可执行）

- [ ] 判据 1 -> 对应测试 `tests/test_xxx.py::test_ok`

## 反例（必须在实现前跑红）

- [ ] 反例 1: <非法输入 / 边界> -> 期望 <拒绝 / 报错> -> `tests/...::test_reject`

## 契约（如涉及对外接口）

- schema: `docs/contracts/xxx.json`

## 5 问威胁建模（10 分钟）

> 必填。缺这一节的非 merged slice 会被 `scripts/check_specs.py` 拒绝。

1. 数据：涉及哪些数据？
2. 调用方：谁会调用？
3. 信任边界：哪里跨信任边界？
4. 恶意输入最坏结果（-> 写成反例测试）
5. 失败是否泄露信息

## 证据

- 反例红: <贴输出>
- 实现后绿: <贴 `check --full` 输出>
