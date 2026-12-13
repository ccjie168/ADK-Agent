# SLICE-396 legacy 控制台退役 S2：Vue 对齐 `/api/live` 自动刷新与 P13 迁默认壳（P2 生产硬化）

状态: in_progress
风险级别: medium（前端行为与端到端验收路径变化；不改鉴权、密钥、出网、租户隔离或存储）
档位: full（对外契约描述与端到端验收覆盖面变化）
依据: ADR-0063（Accepted，2026-12-13 用户逐条确认 11 项）「切片」S2；
      PROGRESS P2 第 3 项；SLICE-395 把 P13 迁默认 Vue 路径留给 S2

## 意图

执行 ADR-0063 的 S2，补上 legacy 独有行为的 Vue 对等实现，并产出退役守护：

- 新增共享 Vue composable `web/src/composables/useLiveRefresh.ts`，订阅
  `GET /api/live` 的 SSE `tick`。断线按 3 秒起步、上限 30 秒的退避重连，
  组件卸载时中止连接并清掉重连定时器；环境缺少流式能力时静默跳过，不抛错。
- 把自动刷新接进 legacy 会刷新的五个 Vue 视图：总览（运维指标）、配额、
  检索、语义层、模型（含默认模型）。只在视图挂载且当前主体具备对应能力时
  建立连接：前四个按 `ops.read`，模型按 `model.read`；无能力时不建连、不请求。
- 不新增轮询定时器，不新增依赖，不复制 legacy 的 DOM/内联函数。
- 把 `scripts/prove_it_works.py` 的 P13 从显式 `--ui legacy` 迁到默认 Vue 路径，
  断言 Vue 产物标记与打包内的 `/api/live`、五个视图端点，继续断言
  `/api/overview` 四张卡、`/api/live` tick、`/api/rag` 与 `/api/model`。
- 新增结构守护：composable 存在且具备订阅/重连/卸载关闭/降级；五个视图都
  引用它；构建产物包含 `/api/live`；P13 不再固定 legacy。
- 更新 `docs/contracts/console.md`、`docs/guides/console-ui.html`、
  ADR-0063 的 S2 实施记录、证据与 PROGRESS。

语义说明：`/api/live` 受 Bearer 鉴权保护，而浏览器 `EventSource` 不能携带
`Authorization` 头。本切片沿用 legacy 内核的 fetch + `ReadableStream` 方式读取
同一个 SSE 端点（与 `/api/chat/stream` 一致），因此“对齐”的是行为与端点，
不是传输对象；不把 token 放进查询串，避免引入新的凭据泄露面。

范围外：删除 legacy 内联壳、改 `--ui` 取值、S3 的 fail-closed、清理
`/api/live` 端点、SSE 增量差异推送。

## 完成判据（可执行）

- [ ] 共享 composable 订阅 `/api/live`，解析 `tick` 并回调刷新
  -> `tests/test_console_vue_live_refresh.py::test_live_refresh_streams_from_live_endpoint`
- [ ] 流结束或网络失败后按退避重连，基准 3 秒、上限 30 秒
  -> `tests/test_console_vue_live_refresh.py::test_live_refresh_reconnects_with_backoff`
- [ ] 组件卸载时中止连接并清掉重连定时器
  -> `tests/test_console_vue_live_refresh.py::test_live_refresh_closes_on_unmount`
- [ ] 环境缺少 `fetch`/`AbortController` 等流式能力时静默跳过
  -> `tests/test_console_vue_live_refresh.py::test_live_refresh_degrades_when_streaming_is_unavailable`
- [ ] 总览、配额、检索、语义层、模型五个视图都引用 composable，并按
  `ops.read` / `model.read` 门控
  -> `tests/test_console_vue_live_refresh.py::test_live_refresh_wired_into_the_five_views`
- [ ] `web/dist` 的构建产物包含 `/api/live`，防止忘记重建
  -> `tests/test_console_vue_live_refresh.py::test_built_bundle_includes_live_refresh`
- [ ] P13 不再显式 `--ui legacy`，改为断言默认 Vue 壳与产物标记
  -> `tests/test_prove_p13_vue.py::test_prove_p13_uses_the_default_vue_shell`
- [ ] 既有 legacy SSE 端点与 `test_index_has_live_refresh` 行为不变。
- [ ] `docs/contracts/console.md` 前端壳与 `/api/live` 小节写明 Vue 对等刷新、
  能力门控与 fetch 流式传输（EventSource 不能带 Bearer 头）。
- [ ] `docs/guides/console-ui.html` 写明 Vue 控制台的自动刷新范围与重连行为。
- [ ] ADR-0063 增加 S2 实施记录；PROGRESS P2 第 3 项记录 SLICE-396。
- [ ] `python scripts/check.py --fast` 与 `--full` 全绿；P13 在默认 Vue 路径通过。

红态说明（实现前实测，基线 `dd3a1ee`）：

- `tests/test_console_vue_live_refresh.py` 与 `tests/test_prove_p13_vue.py`
  在实现前运行：composable 文件不存在、五个视图没有 `useLiveRefresh`、
  构建 bundle 里没有 `/api/live` 字符串、P13 仍含 `--ui legacy`，用例失败。
- 既有 `tests/test_console.py::test_index_has_live_refresh` 与
  `tests/test_console.py::test_live_endpoint_streams_tick` 在基线与改动后均为绿，
  锁定服务端端点与 legacy 壳行为不变。

## 反例

- [ ] 若每个视图各自 `setInterval` 轮询：与 legacy 的 SSE 语义不同且重复请求；
  守护用例要求无轮询、只有 `/api/live` 订阅。
- [ ] 若 composable 在卸载后继续重连：页面切走后仍占用 SSE 连接；卸载用例要求
  `abort()` 与 `clearTimeout`。
- [ ] 若无能力也建立连接：无权主体发起多余请求并可能持续收到 403；
  视图用例要求 `ops.read`/`model.read` 门控。
- [ ] 若把 token 拼进 `/api/live?token=...`：凭据进入 URL、代理日志与浏览器历史；
  本切片拒绝该做法，契约与证据写明使用 Bearer 头的 fetch 流。
- [ ] 若只改 `web/src` 不重建 `web/dist`：实际服务仍是旧包，自动刷新不存在；
  产物用例要求 bundle 含 `/api/live`。
- [ ] 若 P13 继续固定 `--ui legacy`：默认壳切换后验收仍覆盖旧壳，S3 删除后
  P13 直接失效；P13 用例要求默认路径与 Vue 标记。

## 5 问威胁建模

1. **数据**：SSE `tick` 只含服务端时间戳；自动刷新读取的是既有 `/api/*` 的
   业务摘要（概览卡、配额、检索、语义、模型），不新增数据面。
2. **调用方**：已登录的控制台浏览器会话；连接沿用同一 bearer token 与既有
   能力判定。
3. **信任边界**：浏览器 → 控制台 `/api/*`。本切片不改变鉴权与能力检查；
   `/api/live` 仍由 Bearer 中间件保护，不使用查询串 token。
4. **恶意/异常输入最坏结果**：恶意或异常的服务端流让前端反复重连；缓解为
   3 秒起步、30 秒上限的退避，卸载即停止，且没有业务数据写入。
5. **失败是否泄露信息**：流失败只静默重试或停止，不向页面回显 token、错误
   细节或服务端内部信息。

## 契约（如涉及对外接口）

- `docs/contracts/console.md`：前端壳一节补 Vue 对等自动刷新；`GET /api/live`
  一节写明订阅、退避、能力门控与 fetch 流式传输（EventSource 无法带 Bearer 头）。
- 不改 `/api/*` 请求/响应结构、状态码、鉴权或能力检查，不新增依赖。

## 证据

- `docs/evidence/SLICE-396-console-vue-live.txt`
- 用例：`tests/test_console_vue_live_refresh.py` 与 `tests/test_prove_p13_vue.py`
- 代码：`web/src/composables/useLiveRefresh.ts`、五个视图、`web/dist`、
  `scripts/prove_it_works.py` 的 P13。
