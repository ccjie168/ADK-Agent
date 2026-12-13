# SLICE-395 legacy 控制台退役 S1：默认切 Vue 与弃用警告（P2 生产硬化）

状态: in_progress
风险级别: medium（改变用户可见的默认前端壳；无鉴权、密钥、出网、租户隔离或存储变化）
档位: full（CLI 默认值与对外契约发生变化；ADR-0063 称 S1 为 standard，按
`docs/guides/slice-checklist.md` 归入 full）
依据: ADR-0063（2026-12-13 用户逐条确认全部 11 项，本切片标记 Accepted）；
      PROGRESS P2 第 3 项；ADR-0063「切片」S1

## 意图

执行 ADR-0063 的 S1：把 `console` 的用户可见默认前端壳从 legacy 切到 Vue，
保留 `--ui legacy` 一个弃用窗口，并在启动时给运维一条固定、可操作的告警。
本切片不删除任何 API、HTML 或行为，也不做 SSE 对齐（S2）与内联壳移除（S3）。

明确语义：

- `console --ui` 默认改为 `vue`；`--ui legacy` 仍可用，行为不变。
- 只有显式 `--ui legacy`（默认已是 `vue`，因此 `args.ui == "legacy"` 即显式）
  在进程启动时向 stderr 打一次固定弃用警告：legacy 已弃用、默认已是 Vue、
  移除触发为包含本切片的已发布版本（至少 `0.2.0`）或 2026-12-13 起 90 天
  （先到者）、迁移方式是去掉 `--ui` 或改用 `--ui vue`。警告不含 token 或配置内容。
- `--ui vue` 与不带 `--ui` 都不打该警告。
- 窗口内 Vue 产物缺失仍回落 legacy，但警告改为明确写“正在回落到已弃用的
  legacy 壳”、期望路径与移除触发；S3 才改为启动失败（ADR-0063 第 6 点）。
- 库 API `build_console_app(ui=...)` 的 Python 默认值**保持 `legacy`**：
  124 处测试与库调用直接构造应用，其中 legacy 专项断言（如
  `test_legacy_shell_default`）依赖该默认。用户可见默认以 CLI 为准；窗口内把
  库默认也切到 Vue 会改既有测试判据，超出 S1 的必要范围。该取舍写进契约与
  证据，S3 再统一拒绝 `legacy`。
- 不改 `/api/*`、鉴权、能力判定、`/guide` 或存储；不改 `web/` 与 `web/dist`。
- 验收脚本的 P13 仍断言 legacy 内联壳的设计变量与面板 id，默认切换后会静默改变
  它实际启动的壳。本切片给它显式加 `--ui legacy`，把“迁移 P13 到默认 Vue 路径”
  留给 S2（连同 SSE 对齐），避免默认值变化偷偷改变端到端验收覆盖面。

## 完成判据（可执行）

- [ ] `console` 的 argparse 默认 `--ui` 是 `vue`，显式 `--ui legacy` 仍被接受
  -> `tests/test_console_ui_deprecation.py::test_console_parser_defaults_to_vue`
  -> `tests/test_console_ui_deprecation.py::test_console_parser_keeps_legacy_choice`
- [ ] `console --ui legacy` 启动时向 stderr 打一次固定弃用警告，含移除触发与
  迁移方式，且不回显 token
  -> `tests/test_console_ui_deprecation.py::test_console_legacy_ui_warns_on_startup`
- [ ] 显式 `--ui vue` 不打弃用警告
  -> `tests/test_console_ui_deprecation.py::test_console_vue_ui_emits_no_deprecation_warning`
- [ ] 不带 `--ui` 的默认路径走 Vue 且不打弃用警告
  -> `tests/test_console_ui_deprecation.py::test_console_default_ui_emits_no_deprecation_warning`
- [ ] Vue 产物缺失时仍回落 legacy，但日志明确写回落、legacy 已弃用与移除触发
  -> `tests/test_console_ui_deprecation.py::test_vue_assets_missing_warns_loudly_and_falls_back`
- [ ] 既有 legacy 壳行为不变（直接构造应用时默认仍是 legacy 壳）
  -> `tests/test_console_vue.py::test_legacy_shell_default`
- [ ] 既有 Vue 壳行为不变
  -> `tests/test_console_vue.py::test_vue_shell_served`
- [ ] `docs/contracts/console.md` 的「前端壳（`--ui`）」写明默认 `vue`、
  legacy 弃用与警告、移除触发、产物缺失的窗口内回落，以及库默认值仍为
  `legacy` 的兼容取舍。
- [ ] `docs/contracts/cli.md` 的 `console` 参数说明与用法行同步 `--ui` 默认、
  警告文案要点与移除触发。
- [ ] `docs/guides/console-ui.html` 去掉“Vue 与 legacy 一致”的双壳措辞，并
  注明 legacy 已弃用、仅为窗口内兼容。
- [ ] `docs/guides/operations.md` 新增 S1 运维说明：如何识别启动警告、固定写
  `--ui legacy` 的部署如何迁移、窗口内回滚方式与 S3 触发。
- [ ] `scripts/prove_it_works.py` 的 P13 控制台启动显式带 `--ui legacy`，使既有
  legacy 壳断言仍覆盖原对象；S2 再把 P13 迁到默认 Vue 路径（含 SSE）。
- [ ] ADR-0063 状态改为 Accepted，记录 2026-12-13 的 11 项确认。
- [ ] `docs/PROGRESS.md` P2 第 3 项记录 SLICE-395 已交付、未合并并引用证据。
- [ ] `python scripts/check.py --fast` 与 `--full` 全绿。

红态说明（实现前实测）：

- 先写 `tests/test_console_ui_deprecation.py`，在未改 `src/` 的 5117c12 上运行
  `python -m pytest tests/test_console_ui_deprecation.py -q`，得到
  `4 failed, 2 passed`：
  - `test_console_parser_defaults_to_vue`：`assert 'legacy' == 'vue'`；
  - `test_console_legacy_ui_warns_on_startup`：stderr 没有弃用警告；
  - `test_console_default_ui_emits_no_deprecation_warning`：默认仍传
    `ui='legacy'`（断言 `legacy == vue` 失败）；
  - `test_vue_assets_missing_warns_loudly_and_falls_back`：基线日志为
    “vue assets are missing …; serving the legacy console”，没有
    “falling back”“deprecated”与移除触发。
- `test_console_parser_keeps_legacy_choice` 与
  `test_console_vue_ui_emits_no_deprecation_warning` 在基线即为绿，前者锁定
  `legacy` 选项未被删除，后者锁定不误报；按检查表在证据中说明。
- 既有 `tests/test_console_vue.py` 在基线与改动后均为绿，证明直接构造应用的
  legacy 默认未被本切片改变。

## 反例

- [ ] 若把 `build_console_app` 的 Python 默认也改成 `vue`：所有直接构造应用的
  legacy 专项断言会在未显式传 `ui` 时改为 Vue，等于改既有测试判据并让 124 处
  测试环境漂移；`test_legacy_shell_default` 会失败。
- [ ] 若 `--ui legacy` 不打警告或只在日志级别关闭时打：运维看不到移除信号，
  S3 时启动直接失败；锁定用例要求 stderr 含固定警告。
- [ ] 若默认 `vue` 也打 legacy 警告：每条正常启动都出现误导性告警，掩盖真正
  使用 legacy 的部署；锁定用例要求显式 `vue` 与默认路径无警告。
- [ ] 若警告拼接 token、请求头或配置值：启动日志会泄露鉴权材料；锁定用例要求
  stderr 不含 `token`。
- [ ] 若产物缺失时静默回落且不说明：打包缺陷表现为“旧界面”，运维会误以为
  Vue 仍可用；锁定用例要求日志写明回落、弃用与移除触发。
- [ ] 若在 S1 就删除回落或让缺产物启动失败：超出 ADR-0063 的窗口内安全网，
  会把打包偶发缺陷放大为不可用；本切片明确保留回落，S3 才 fail-closed。

## 5 问威胁建模

1. **数据**：CLI 启动参数、前端壳选择、`web/dist` 产物存在性；不接触 token、
   密钥、业务数据或存储。
2. **调用方**：本机运维与部署脚本（启动 `console`）、库调用方（测试直接
   `build_console_app`）。
3. **信任边界**：前端壳选择是本地启动配置，不是授权边界；`/api/*` 鉴权与
   能力判定完全不变。警告只写固定文案与产物路径，不写环境变量值。
4. **恶意/异常输入最坏结果**：若默认切换或警告误报，运维可能误以为仍在
   legacy 或以为已迁移；控制为固定文案、显式 `legacy` 才告警、默认路径锁定
   用例，以及窗口内保留回落。
5. **失败是否泄露信息**：警告只含弃用说明、版本/日期与迁移命令，不含 token、
   DSN、密钥或配置内容；产物缺失告警只含期望路径。

## 契约（如涉及对外接口）

- `docs/contracts/console.md`：前端壳一节改为默认 `vue`，写 legacy 弃用、
  启动警告、移除触发、窗口内产物缺失回落与库默认值兼容取舍。
- `docs/contracts/cli.md`：`console` 用法行与参数说明同步 `--ui` 默认、警告
  要点与移除触发。
- 不改 `docs/contracts/*.schema.json`，不改 `/api/*` 契约，不新增依赖或 flag。

## 证据

- `docs/evidence/SLICE-395-console-vue-default.txt`
- 用例：`tests/test_console_ui_deprecation.py`（6 个）与既有
  `tests/test_console_vue.py`
- 代码：`src/adk_agent/cli.py`（`--ui` 默认、警告文案与调用）、
  `src/adk_agent/console.py`（产物缺失告警）、`scripts/prove_it_works.py`
  （P13 显式 `--ui legacy`，S2 再迁 Vue）
