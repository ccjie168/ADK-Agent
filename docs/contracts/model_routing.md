# 模型路由与降级契约（SLICE-355）

运行路径上的模型调用按 Agent manifest 的 `model_policy` 与 `model_alias` 解析候选，
候选失败时按顺序降级。HTTP 模型网关的同一语义见 `model_gateway_request.schema.json`
与 `ModelPolicy`；本文只补充运行路径（控制台 / ADK Llm）的行为。

## 候选解析

- `model_alias` 指向 `model_policy.model_aliases` 里唯一定义的 alias。
- 候选准入：provider 在 `provider_allowlist`、model 在 `model_allowlist`（空表不限制）、
  请求的 data classes 是候选 `allowed_data_classes` 的子集（空表不限制）。
- 无任何准入候选：`ModelDenied`，审计 `model.call`/`denied`/`alias_not_allowed`，
  不尝试任何 provider。声明了 alias 的 Agent 始终走 alias 模式：alias 未定义或
  准入为空时拒绝，绝不静默回落到 artifact 的具体模型。

## 降级

- 候选按声明顺序尝试。
- 某个候选在**产生任何响应之前**失败（包括构建 delegate 失败）：写一条
  `model.call`/`error` 审计（带该候选的 provider/model 与 `fallback_count`），继续
  下一个候选。
- 某个候选已经产出部分响应后失败：不降级，直接抛出（避免同一答案重复/拼接）。
- 所有候选失败：`ModelUnavailable`，保留最后一个异常为 cause。
- 成功：写 `model.call`/`ok` 审计，`target=provider:model` 是实际使用的候选，
  `fallback_count` 是它的下标，`model_alias` 是 alias 名。

## 运行接线

- 控制台 `_wrap_model` 在根 Agent 有 manifest 时使用 manifest 的 `model_policy`、
  `model_alias` 与 `data_scopes`。初始 delegate 始终是 artifact 自带的模型；所有
  候选（含第一个）在调用时按 `build_model("<provider>:<model>")` 惰性构建，构建
  失败照常写 error 审计并降级。
- manifest 有 `model_policy` 但没有 `model_alias` 时使用该策略（provider 必须在
  allowlist 内），不再退回单 provider 策略。
- manifest 只作用于发布的根 Agent；子 Agent 保持自己的模型与单 provider 策略。
- 没有 manifest 的文件加载 Agent 保持单 provider 行为（`provider_allowlist=[provider]`），
  且候选失败原样抛出原异常（不包装成 `ModelUnavailable`）。

## 守护用例

- `tests/test_model_fallback_runtime.py::test_gateway_llm_falls_back_to_the_next_candidate`
- `tests/test_model_fallback_runtime.py::test_gateway_llm_does_not_fall_back_after_partial_output`
- `tests/test_model_fallback_runtime.py::test_wrap_model_uses_the_manifest_alias`
