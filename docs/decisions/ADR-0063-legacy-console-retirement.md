# ADR-0063 legacy 控制台退役：Vue 成为唯一前端壳

状态: Accepted
日期: 2026-12-13
确认: 2026-12-13 用户逐条确认全部 11 项（见「确认记录」）；实现切片 S1 为 SLICE-395
依赖: ADR-0041（控制台 Vue 产品化）、ADR-0050（业务化控制台）、ADR-0051（业务控制台）、ADR-0060（CLI 集成面）、ADR-0061（市场运维硬化）
相关: `src/adk_agent/console.py`、`src/adk_agent/cli.py`、`web/`、`docs/contracts/console.md`、`docs/contracts/cli.md`、`docs/guides/console-ui.html`、`docs/PROGRESS.md`

## 确认记录

2026-12-13 用户逐条确认全部 11 项：

1. 接受退役 legacy 控制台，并以 Vue 作为唯一前端壳。
2. 接受推荐路径：冻结 → 默认 Vue + 弃用警告的一个发布/90 天窗口 → 移除。
3. 移除触发取包含 S1 的已发布版本（至少 `0.2.0`）或确认后 90 天，二者先到；
   接受 90 天兜底可能早于任何发布。
4. 默认切换在 S1 发生（推荐），不等到 S3。
5. S3 后 `--ui legacy` 启动失败（argparse 退出 2），不静默服务 Vue。
6. S3 后 Vue 产物缺失启动失败、不再回落 legacy。
7. 接受不承诺内联 HTML/DOM/JS 兼容，只保留 `/api/*`。
8. legacy 独有的 `/api/live` SSE 自动刷新补到 Vue（S2）。
9. 若 S2 发现 legacy-only 功能，必须先补到 Vue 才能移除。
10. 切片顺序与档位：S1 standard、S2 standard/full、S3 full；S4 另评估
    `/api/live` 等遗留端点。
11. 发布说明与手册由 S1/S3 切片负责更新，不另开 docs-only 切片。

## 背景

### 双壳现状清单

控制台目前同时维护两套前端壳，二者共用同一组 `/api/*` 路由、同一套鉴权与能力判定：

| 维度 | legacy 内联壳 | Vue 壳 |
| --- | --- | --- |
| 入口 | `console.py` 的 `_INDEX_HTML`（第 261–2736 行，约 2,476 行 HTML/CSS/JS，占 `console.py` 7,298 行的约 34%） | `web/dist/index.html`；开发树用 `web/dist`，安装后用包内 `adk_agent/web_dist`（SLICE-347） |
| 选择方式 | `console --ui legacy`（当前默认） | `console --ui vue` |
| 构建参数 | `build_console_app(..., ui="legacy")`（函数默认值） | `build_console_app(..., ui="vue")` |
| 页面 | `TABS` 20 个：`overview`、`ask-ai`、`chat`、`registry`、`tools`、`connectors`、`credentials`、`peers`、`runs`、`sessions`、`approvals`、`grants`、`plans`、`audit-panel`、`quota`、`rag`、`model`、`semantics`、`import`、`policy` | 31 个视图文件、31 个导航条目：总览、场景、我的任务、对话、审批、记录、Agent、注册表、运行、计划、会话、Ask AI、策略、角色、用户、授权、安全、工具、连接器、市场、凭据、对端、语义层、检索、配额、新建 Agent、模型、生态、导入、设置、使用说明 |
| 服务端路由 | 全部共用；`console.py` 当前 79 个 `/api/*` 路由、86 个 HTTP 路由 | 同左 |
| 渲染点 | `GET /` 与 `GET /auth/callback` 返回内联 HTML | `GET /` 与 `GET /auth/callback` 返回 `web/dist/index.html`；`/assets` 挂载 Vue 产物 |
| 静态手册 | `GET /guide` 返回 `docs/guides/console-ui.html` | 同左 |
| 产物缺失时 | 不适用 | `ui == "vue"` 且 `web/dist/assets` 不存在时，记录警告并回落 legacy（SLICE-347 之前的打包缺口；SLICE-347 已让 wheel 与镜像带上产物，回落现在只是安全网） |
| 测试覆盖 | 单元测试默认走 legacy 壳；内联 JS 不被执行，只断言 HTML 片段或路由响应 | 浏览器端到端冒烟（ADR-0053）与 Vue 组件/静态检查覆盖 |
| 文档承诺 | `docs/contracts/console.md` 写“默认 `legacy`”；`console-ui.html` 多处写“Vue 与 legacy 一致” | 同左 |

测试面的事实：`tests/` 下有 111 个 `test_console*` 文件；`build_console_app(` 共 124 处调用、分布在 74 个文件，其中只有 4 处显式传 `ui="vue"`，其余都使用 legacy 默认。legacy 壳的专项断言集中在 `tests/test_console_vue.py`（含 `test_legacy_shell_default`），另有 `tests/test_console.py` 与 `tests/test_console_oidc_login.py` 对 `GET /` 做“包含 `ADK Console`”的宽松断言。

最近一次双壳维护成本可以直接观察：SLICE-384 把 Ask AI 入口统一为 `chat.run` 时，Vue 侧要改右上角胶囊、侧栏、命令面板/首页共享的 `/ask-ai` 导航数据与页面拒绝态，legacy 侧还要单独改 `tab-ask-ai` 与 `#ask-ai` 面板；`POST /api/ask-ai` 的服务端授权没有变化。也就是说，同一项能力变更要在两个壳里各改一遍。

### 功能对照：只在 legacy 里的东西

按 `TABS` 与 Vue 导航/视图逐项对照，**没有发现只在 legacy 里存在的页面级功能**；legacy 的 20 个面板都有 Vue 对应页面。Vue 反而多出 legacy 从未提供的页面：Agent 中心、新建 Agent 向导、场景、我的任务、角色、用户、安全、设置、生态，以及市场页与市场安装/撤销反馈（SLICE-377、SLICE-388）。legacy 壳内没有 `market` 字符串，也没有市场、角色、用户、安全、设置、生态或 Agent 中心入口。

发现的 legacy 独有**行为**（不是页面功能）：

1. legacy 内联 JS 通过 `GET /api/live` 的 SSE `tick` 自动刷新总览、配额、检索、语义层与模型数据，并每 3 秒重连；Vue 对应的总览/配额/检索/语义/模型视图当前只在挂载时读取一次，没有 `EventSource` 或 `setInterval` 自动刷新循环。退役前必须决定：把自动刷新补到 Vue，或把“页面不自动刷新”作为明确接受的行为变化。
2. legacy 的 DOM id、内联函数名与 `TABS` 数组是未文档化的实现细节；外部脚本若依赖它们，不属于兼容承诺。

### 问题

1. **同一套 API 写两遍 UI。** 任何面板、按钮或能力门控变化都要在 `_INDEX_HTML` 与 Vue 视图/`nav.ts` 中各做一次；漏改就形成行为分叉。SLICE-384 是最新例子。
2. **两个能力展示面。** legacy 用 `data-capability` 属性加内联 `can()` 判定，Vue 用 `nav.ts` 与路由守卫；两者默认值、页面集合与拒绝态可以不一致。SLICE-384 已要求两边 Ask AI 都按 `chat.run`，但这类一致性只能靠人工记得。
3. **legacy 默认让新功能不可见。** 市场安装/撤销、CLI 资产、Agent 中心、场景/任务、角色/用户、安全与设置都只在 Vue 壳提供；而 `--ui` 默认仍是 `legacy`，用户不加 `--ui vue` 就看不到这些能力。功能越往后加，默认体验与产品能力越脱节。
4. **测试与维护成本持续增长。** 约 34% 的 `console.py` 是内联 HTML/JS，但没有 JS 测试执行它；单元测试只验证字符串或路由响应，浏览器端到端冒烟只覆盖 Vue。124 处测试构造默认boot legacy 壳，壳的一点点变化都可能影响大量测试的默认环境。
5. **回落掩盖发布缺陷。** `--ui vue` 产物缺失时静默回落 legacy，会让“镜像/wheel 漏带 `web_dist`”表现为旧界面而不是启动失败。SLICE-347 已修好打包，这个回落继续保留只会让人误以为 Vue 仍可用。
6. **不决定的风险。** 继续双壳意味着后续每个控制台切片都要为 legacy 做一次“是否同步、是否测试、是否文档”的决策；默认壳与产品能力继续分叉；退役成本只会随时间上升。

## 范围

本 ADR 只做设计，不实现行为。覆盖：

- 双壳清单、退役理由、功能对照；
- 退役路径与显式触发条件；
- `--ui`、`/guide`、HTML/JS 客户端、测试与文档的兼容策略；
- 迁移、回滚、保障措施；
- 确认后的切片顺序、文件与契约变更；
- 非目标、残余风险与待用户确认项。

不在本 ADR 内实现：删除内联壳、切换默认值、改 CLI、改契约、改测试、发版。上述都要在用户确认后按切片落地。

## 决定（建议）

### 1. 目标状态

Vue 是唯一前端壳。`console.py` 不再包含内联 HTML/CSS/JS；`--ui` 不再提供可用的 `legacy` 选项；所有 `/api/*`、鉴权、能力判定与 `/guide` 行为保持不变。

### 2. 推荐路径：冻结 → 一个发布窗口的弃用 → 移除

在四个选项中推荐 **(c) 冻结 + (b) 默认 Vue 并告警的弃用窗口**，然后移除：

1. **冻结（ADR 确认即生效）**：legacy 不再新增功能、不再新增面板、不再跟随能力变更；只允许安全修复与阻断性缺陷修复。新功能只进 Vue。
2. **弃用窗口（一个发布或 90 天）**：默认切到 Vue；`--ui legacy` 仍可用但每次启动打一条弃用警告；文档标记 legacy 已弃用并写清移除触发。SLICE-347 的“Vue 产物缺失回落 legacy”只在窗口内保留。
3. **移除**：删除内联壳与 `legacy` 选项；`--ui` 只接受 `vue`；Vue 产物缺失改为启动失败，不再回落。

不选立即移除：默认是 legacy，立即删除会让所有不加 `--ui vue` 的现有启动方式直接变成 Vue，没有任何告警或回滚窗口，且未验证的 SSE 自动刷新差异会立刻暴露。

不选无限期保留：成本与分叉不会停止，且 legacy 默认继续遮蔽市场/CLI 等新能力。

### 3. 显式触发条件（仓库没有发布列车）

定义：

- **T0** = 用户确认本 ADR 的日期。
- **S1（弃用切片）** = 把默认切到 Vue、加弃用警告、更新文档的切片。
- **S2（对齐与守护切片）** = 补齐/明确 legacy 独有行为差异、加退役守护测试的切片。
- **S3（移除切片）** = 删除内联壳与 `legacy` 选项的切片。

触发规则：

1. 冻结从 **T0** 开始，不等 S1。
2. S1 在 T0 后即可合并；目标版本是下一个 minor（当前 `pyproject.toml` 为 `0.1.0`，即 **0.2.0**）。
3. S3 的开工条件是：S1 已合并、S2 已完成，并且满足以下**任一**条件：
   - 包含 S1 的一个已发布版本（至少 `0.2.0`）已经发布（“一个发布”条件）；或
   - **T0 起已满 90 天**（日期兜底条件）。
   两者取先到者。
4. 因为仓库没有固定发布列车，不能只写“下个版本移除”；90 天兜底保证即使不发版，退役也有确定的时间上限。
5. 若 90 天先到而从未发布包含 S1 的版本，S3 仍可执行；这会让只升级二进制、从未看到过弃用警告的用户直接遇到 `--ui legacy` 启动错误，作为残余风险记录。

### 4. 默认值与 `--ui` 语义

| 阶段 | 默认 | `--ui vue` | `--ui legacy` | Vue 产物缺失 |
| --- | --- | --- | --- | --- |
| T0 到 S1 合并前 | `legacy`（不变，但冻结） | 正常 Vue | 正常 legacy，无新功能 | 警告并回落 legacy（现状） |
| S1 合并后到 S3 前 | **`vue`** | 正常 Vue | 接受，打一条弃用警告，仍服务 legacy | 警告并回落 legacy（仅窗口内的安全网） |
| S3 合并后 | `vue` | 正常 Vue（`--ui` 保留为兼容别名） | **启动失败**：argparse 退出 2，提示 `legacy` 已移除、改用默认或 `--ui vue` | **启动失败**：CLI 退出 1，提示安装包缺少 `adk_agent/web_dist`，需重装/重建 |

- S3 后保留 `--ui` 参数（choices 只有 `vue`），让写死 `--ui vue` 的脚本继续工作；不再提供环境变量或隐藏开关切回 legacy。
- `build_console_app(ui=...)` 是库内 API：用户可见默认以 CLI 为准，S1 起 CLI 默认 `"vue"`；库内 Python 默认值在窗口内保持 `"legacy"`，避免改变 124 处直接构造应用与既有 legacy 测试判据（SLICE-395 的兼容取舍）。S3 后传 `"legacy"` 抛 `ValueError`（或等价的专用异常），传未知值同样拒绝；测试必须覆盖这两种拒绝。
- 不使用“`--ui legacy` 静默服务 Vue”作为兼容方案：它会让调用方以为仍在用 legacy，掩盖配置错误，也保留不了真正的 legacy 行为；移除后应当显式失败。
- 弃用警告只在进程启动时打一次，内容包含：legacy 已弃用、默认已是 Vue、移除触发（版本或日期）、以及 `--ui vue`/去掉参数的迁移方式。不输出 token 或配置内容。

### 5. Vue 产物缺失：窗口内回落，移除后 fail-closed

- 窗口内保留现有回落：`ui == "vue"` 且 `(_WEB_DIST / "assets").is_dir()` 为假时，记录警告并服务 legacy。这样打包缺陷不会在弃用期造成完全不可用。
- S3 后删除回落：启动时检查 `index.html` 与 `assets` 目录，缺失则**启动失败**，而不是每个请求返回 500。错误信息必须可操作：指出期望路径（包内 `adk_agent/web_dist` 或开发树 `web/dist`），并提示重装 wheel/镜像或先构建 `web/dist`。
- 若实现选择在 `build_console_app` 内抛异常，CLI 顶层捕获后打印固定文案并退出 1；库调用方看到异常类型，测试可锁定。
- `pyproject.toml` 的 `adk_agent/web_dist` 打包规则与 Dockerfile 的产物复制保持不动；SLICE-347 的守护用例继续有效。

### 6. 功能对齐判据

S3 前必须逐项确认：

1. **页面**：legacy 的 20 个 `TABS` 每个都有 Vue 路由、视图与至少一个现有测试；不允许“legacy 有、Vue 没有”的页面。
2. **行为**：legacy 独有的 `/api/live` SSE 自动刷新必须二选一：补到 Vue，或由用户明确接受“Vue 页面不自动刷新”。本 ADR 推荐补到 Vue（或至少补到总览/配额/检索/语义/模型这些 legacy 会刷新的页面），但这是待确认项。
3. **能力**：legacy 的每个 `data-capability` 与 Vue 的 `nav.ts`/路由守卫逐项对照；Ask AI 已统一为 `chat.run`（SLICE-384），其余能力以 `docs/contracts/console.md` 为准。
4. **登录**：Vue 已有静态 token 与 OIDC PKCE 两种登录方式，不依赖 legacy 壳；浏览器存储键的变化不影响服务端。
5. **静态手册**：`/guide` 与 `docs/guides/console-ui.html` 在两种壳下都可用；退役后继续可用。
6. **UI 之外的兼容**：79 个 `/api/*` 路由、鉴权、能力判定、租户隔离、SSE 语义不变。

### 7. 沟通

- S1 启动警告 + 发布说明（release notes）写明弃用与移除触发。
- `docs/contracts/console.md`、`docs/guides/console-ui.html` 标注 legacy 已弃用；S3 后删除 legacy 描述。
- `docs/PROGRESS.md` 登记 T0、S1、S2、S3 的状态与触发日期。
- 不使用遥测；无法统计还有多少部署在用 legacy，这是残余风险，不用“应该没人用”作为依据。

## 兼容性

### `--ui legacy`

- **窗口内**：接受，启动警告，行为不变。任何依赖 legacy 特定 DOM/JS 的自动化仍可运行，但已被告知会移除。
- **移除后**：启动失败（argparse 退出 2）。不静默回落到 Vue，也不保留“隐藏 legacy”开关。
- **库调用方**：`build_console_app(ui="legacy")` 在 S1 后仍可用（带 warning 日志），S3 后抛异常。

### HTML/JS 客户端

- 官方只承诺 HTTP API 与服务端行为；内联壳的 DOM 结构、元素 id、全局函数、`TABS` 顺序从未写入契约，不作为兼容面。
- 依赖 `GET /` HTML 的外部抓取/脚本在退役后失效，属于已声明的破坏性变化；迁移方式是改用 `/api/*`。
- `/api/*` 客户端完全不受影响：路由、请求体、响应体、状态码、鉴权与能力检查均不变。

### 静态 `/guide`

- `GET /guide` 继续返回 `docs/guides/console-ui.html`，两种壳下都开放且无需鉴权；S3 后仍保留。
- 仅删除手册中“Vue 与 legacy 一致”之类双壳措辞，改为只描述 Vue。

### 测试

- `tests/test_console_vue.py`：`test_legacy_shell_default` 在 S1 保留（库内 Python 默认仍为 legacy），CLI 默认由 `tests/test_console_ui_deprecation.py` 锁定；S3 删除 legacy 壳相关断言，保留 Vue 壳、产物读取与静态资源用例。
- `tests/test_console.py`、`tests/test_console_oidc_login.py`：当前对 `GET /` 只断言包含 `ADK Console`，Vue 壳同样满足则不改；若 S3 后断言依赖内联 HTML，改为断言 Vue 标记。
- 124 处 `build_console_app` 调用中绝大多数只测 API，不受壳变化影响；S1 必须跑全量门禁，确认默认值变化没有改变 API 行为。
- 新增退役守护用例：CLI 默认壳是 Vue；`--ui legacy` 在窗口内有警告，S3 后退出 2；产物缺失在 S3 后启动失败；`_INDEX_HTML` 已不存在（S3）。
- 浏览器端到端冒烟继续以默认参数（不带 `--ui`）启动，确保默认路径就是 Vue。

### 文档

- `docs/contracts/console.md` 的「前端壳（`--ui`）」一节改写：S1 记默认 `vue` 与 `legacy` 弃用；S3 只保留 `vue`。
- `docs/contracts/cli.md` 的 `console --ui` 参数说明同步。
- `docs/guides/console-ui.html` 删除双壳一致措辞；`docs/guides/compose-signing.md`、`docs/guides/scenarios.md` 中的 `--ui vue` 可保留（显式写法仍有效）或去掉（默认已是 Vue）。
- 发布说明写明 `--ui legacy` 的移除版本/日期与迁移方式；`docs/PROGRESS.md` 更新状态。

## 迁移与回滚

### 迁移

- **无服务端数据迁移。** 退役只改前端壳与启动参数；注册表、审计、审批、会话、凭据、市场状态等存储格式不变。
- **浏览器状态。** Vue 使用 `sessionStorage` 保存 token 与主题；legacy 的登录态不迁移。用户重新登录即可，不需要服务端操作。
- **部署参数。** 固定写 `--ui legacy` 的启动脚本/Compose/Helm 必须在 S1 后改为默认或 `--ui vue`；S3 后会启动失败。发布说明与启动警告都要给出这条迁移指令。
- **发布物。** wheel/镜像必须继续包含 `adk_agent/web_dist`。S3 后缺产物是启动错误，不再是“回落 legacy”。

### 回滚

- **窗口内回滚**：直接 `--ui legacy` 即可回到旧壳；也可发一个把默认改回 legacy 的补丁版本。这是推荐路径保留弃用窗口的主要理由。
- **移除后回滚**：回退 S3 的提交并重新发版（legacy 代码仍在 git 历史）；或者回退到上一个二进制版本。没有数据转换或 schema 回滚。
- **混合版本**：旧版本仍支持 `--ui legacy`；新版本 S3 后拒绝。新旧副本同时运行时，只有前端壳不同，API 与存储仍兼容。

### 保障措施

1. **功能对齐清单**：S2 产出逐项清单（20 个 legacy 页面 × Vue 路由/测试、能力映射、SSE 行为决策），作为 S3 的进入条件。
2. **默认路径守护**：浏览器冒烟与关键控制台用例不带 `--ui`，确保默认就是 Vue；防止有人把默认又改回 legacy。
3. **静态守护**：S3 的测试断言 `_INDEX_HTML` 不存在、`--ui legacy` 被拒绝、产物缺失启动失败；防止 legacy 代码被悄悄恢复。
4. **能力一致性**：以后能力变更只改 Vue 与 `nav.ts`；`docs/contracts/console.md` 不再出现双壳措辞。
5. **沟通**：启动警告 + release notes + 契约/手册 + PROGRESS 四处一致，写明同一移除触发。
6. **不混切片**：S3 只做移除与必要测试/文档，不夹带新功能或无关重构，便于回滚与审查。

## 非目标

- 删除或修改任何 `/api/*` 路由（包括 S3 后可能不再被 Vue 使用的 `/api/live`）、鉴权、能力判定、租户隔离或审计语义。
- 重写 Vue 页面、增加新功能、改 `web/` 的设计系统或构建链。
- 删除 `docs/guides/console-ui.html` 或 `/guide`。
- 改动与前端壳无关的 “legacy” 概念：A2A 共享 token 的 legacy 模式、审计 keyring 的 `legacy` 键、无前缀的 legacy `user_id`/`app_name`、`--plugin-in-process` 等。
- 建立发布列车、CI 自动发版或版本号策略；90 天只是退役触发兜底。
- 为第三方 HTML 抓取器、旧浏览器或未文档化的 DOM id 提供兼容层。
- 在冻结期把 Vue 新功能回填到 legacy。
- 遥测或使用量统计。

## 残余风险

1. **未见警告的用户会直接遇到移除。** 只升级二进制、不看 release notes 的部署在 S3 后带 `--ui legacy` 会启动失败；错误信息可操作，但仍是中断。
2. **90 天兜底可能早于任何发布。** 仓库没有发布列车；若 90 天内没有发版，移除会在没人看到弃用警告的情况下发生。接受或改为“必须等一个发布”需用户拍板。
3. **功能清单可能不完整。** 本 ADR 的对照基于当前代码；未文档化的 legacy 行为（DOM id、脚本、SSE 刷新）可能还有遗漏。S2 必须重新核对，发现 legacy-only 功能就阻塞移除并先补 Vue。
4. **SSE 自动刷新差异。** 若不在 Vue 补上，依赖自动刷新的用户会感到行为退化；本 ADR 推荐补上，但待确认。
5. **产物缺失从“旧界面”变成“启动失败”。** S3 后打包缺陷更难被忽略，但也意味着没有 legacy 兜底；SLICE-347 的打包测试与启动错误是唯一防线。
6. **默认切换影响所有用户。** 即便功能对齐，Vue 的布局、交互与浏览器要求与 legacy 不同；培训材料与书签可能滞后。
7. **Vue 依赖面更集中。** legacy 退役后，前端完全依赖 Vue 构建产物与浏览器 JavaScript；这不是新增依赖，但把可用性集中到一个壳上。
8. **无法量化 legacy 使用率。** 没有遥测，只能靠启动警告与发布说明；不能用“应该没人用”代替证据。
9. **API 表面残留。** `/api/live` 等只被 legacy 使用的端点会保留，形成无消费者的额外表面；清理需要单独评估，不在本 ADR 内。

## 切片（确认后执行）

建议顺序；实际编号与档位以 `docs/PROGRESS.md` 为准。所有代码切片仍须先红后绿、跑 `python scripts/check.py --fast`/`--full`、精确 `git add`、独立只读验证。

1. **S1（standard）默认切换与弃用警告**
   - `cli.py` 的 `--ui` 默认改为 `vue`，帮助文字写明 legacy 已弃用与移除触发。
   - `console.py` 的 `build_console_app` Python 默认 `ui` 窗口内保持 `"legacy"`（用户可见默认由 CLI 决定，理由见第 4 点）；`--ui legacy` 启动时打一次弃用警告（含触发条件）。
   - `docs/contracts/console.md`/`cli.md` 更新；`console-ui.html` 标注弃用。
   - 测试：默认壳是 Vue；`--ui legacy` 仍服务 legacy 且有警告；窗口内产物缺失仍回落 legacy。
   - 发布说明模板写明迁移方式。
2. **S2（standard/full）对齐与守护**
   - 产出 20 个 legacy 页面 × Vue 路由/测试 × 能力映射清单。
   - 决定并实现 `/api/live` 自动刷新差异：推荐补到 Vue（总览/配额/检索/语义/模型），或记录用户明确接受的行为变化。
   - 浏览器冒烟改为不带 `--ui` 的默认路径；新增静态守护，防止默认被改回 legacy。
   - 若发现 legacy-only 功能，先补 Vue，移除阻塞。
3. **S3（full）移除内联壳**
   - 删除 `_INDEX_HTML` 与所有内联 CSS/JS；`render_shell`/`vue_shell` 简化为只服务 Vue。
   - `--ui` choices 只保留 `vue`；`build_console_app(ui="legacy")` 抛异常；未知值拒绝。
   - 删除产物缺失回落；启动检查失败即退出 1，错误信息指向重建/重装 `web_dist`。
   - 更新/删除 legacy 专项测试，新增移除守护用例。
   - 更新契约、手册、release notes、PROGRESS；不改 `/api/*`、鉴权或存储。
4. **S4（可选，独立评估）遗留端点清理**
   - 若 `/api/live` 在 S2 后仍无任何 Vue 消费者，评估删除或标注内部保留；需要单独的兼容性决定，不并入 S3。

### 文件与契约（确认后）

- `src/adk_agent/console.py`：`_INDEX_HTML`（第 261–2736 行）、`render_shell`、`vue_shell`/`ui` 分支、`build_console_app` 的 `ui` 默认值与校验、启动产物检查、`/assets` 与开放路径前缀（`ui == "vue"` 判断）、S3 后删除 legacy 分支。
- `src/adk_agent/cli.py`：`console` 子命令的 `--ui`（约第 3418 行）默认值、choices、help；启动异常到退出码的映射。
- `tests/`：`tests/test_console_vue.py`（默认/legacy/Vue 壳）、`tests/test_console.py`、`tests/test_console_oidc_login.py`（`GET /` 断言）、`tests/test_packaged_web_dist.py`（产物打包）、新增退役守护用例。
- `docs/contracts/console.md`：前端壳与 `/guide` 小节；`docs/contracts/cli.md`：`console --ui`。
- `docs/guides/console-ui.html`、`docs/guides/compose-signing.md`、`docs/guides/scenarios.md`（`--ui vue` 写法）。
- `docs/PROGRESS.md`、`docs/releases/*`（release notes）。
- `pyproject.toml`/`Dockerfile`：不改打包规则，只作为 S3 启动检查的事实依据。
- 不改 `docs/contracts/*.schema.json`，不改 `/api/*` 契约，不新增依赖。

## 备选方案

1. **(a) 立即移除。** 代码最少、没有弃用期；但当前默认是 legacy，所有不加 `--ui vue` 的部署会立即换壳，SSE 自动刷新等差异没有缓冲，也没有回滚开关。否决为推荐方案。
2. **(b) 弃用窗口，默认 Vue + 警告。** 平滑、可回滚；窗口内仍要维护 legacy（冻结成本）。作为推荐路径的组成部分。
3. **(c) 冻结 legacy（不再加功能）后再移除。** 停止分叉扩大，成本最低；单用 (c) 没有明确移除时间，可能无限期保留。与 (b) 组合后成为推荐方案。
4. **(d) 无限期保留。** 不改变现状；但双壳维护、能力分叉、默认壳遮蔽新功能的问题会持续，且每个控制台切片都要为 legacy 做一次决策。否决。
5. **(e) 保留 `legacy` 参数但静默服务 Vue。** 看似兼容，实则让调用方误以为 legacy 仍在；一旦有 DOM 依赖会得到更难诊断的失败。否决；S3 应显式启动失败。
6. **(f) 把 legacy 拆成独立可选包/插件后保留。** 需要新包、发布与测试基础设施，且没有已知用户需求；在确认有人依赖前不投入。否决为 v1 方案。

## 后果

- 正面：控制台只剩一个前端壳、一个能力展示面、一套页面测试；`console.py` 减少约 2,476 行内联代码；新功能默认对所有用户可见；打包缺陷不再被静默回落掩盖。
- 负面：默认用户会经历一次 UI 切换；固定 `--ui legacy` 的部署必须改参数；没有遥测，无法精确知道影响面；`/api/live` 自动刷新差异需要先补或明确接受。
- 中性：`/api/*`、鉴权、能力、租户隔离、存储与 `/guide` 不变；legacy 概念在其他子系统（A2A、审计 keyring、会话 ID）中继续存在，与本 ADR 无关。

## 实施记录

### S2（SLICE-396，2026-12-13）

- 新增共享 Vue composable `web/src/composables/useLiveRefresh.ts`，订阅
  `GET /api/live` 的 `tick`：3 秒起步、30 秒上限退避重连，组件卸载中止连接，
  无流式能力时静默跳过。`/api/live` 需要 Bearer 头，`EventSource` 不能携带，
  因此与 legacy 一样用 fetch + ReadableStream 读取，不把 token 放进查询串。
- 总览、配额、检索、语义层（`ops.read`）与模型/默认模型（`model.read`）五个
  Vue 视图接入自动刷新，无能力时不建立连接，不新增轮询。
- `scripts/prove_it_works.py` 的 P13 从显式 `--ui legacy` 迁到默认 Vue 路径，
  断言 Vue 壳、构建产物与 `/api/live`、五个视图端点；legacy 壳的专项断言仍由
  既有单元用例覆盖，直到 S3 删除。
- 新增结构守护：composable、五个视图接线、构建产物包含 `/api/live`、P13 不再
  固定 legacy。S3 的“S2 已完成”进入条件已满足；S3 仍受发布版本（至少
  `0.2.0`）或 2026-12-13 起 90 天的触发约束。

## 待用户确认

以下 11 项已于 2026-12-13 全部确认，结论见文首「确认记录」；本节保留原问题清单作为决策轨迹：

1. **是否接受退役 legacy 控制台并以 Vue 作为唯一壳。**
2. **是否接受推荐路径**：冻结 → 默认 Vue + 弃用警告的一个发布/90 天窗口 → 移除。
3. **移除触发**：包含 S1 的已发布版本（至少 `0.2.0`）或确认后 90 天，二者先到；是否接受 90 天兜底可能早于任何发布。
4. **默认切换时点**：S1 就把默认改为 `vue`（推荐），还是等 S3 才改。
5. **`--ui legacy` 的最终行为**：S3 后启动失败（推荐，argparse 退出 2），还是静默服务 Vue。
6. **Vue 产物缺失**：S3 后启动失败、不再回落 legacy（推荐）。
7. **HTML/JS 客户端**：是否接受不承诺内联 DOM/JS 兼容，只保留 `/api/*`。
8. **legacy 独有的 `/api/live` SSE 自动刷新**：补到 Vue（推荐），还是接受 Vue 页面不自动刷新的行为变化。
9. **功能对齐阻塞条件**：若 S2 发现 legacy-only 功能，是否必须补到 Vue 后才能移除（推荐“是”）。
10. **切片顺序与档位**：S1 standard、S2 standard/full、S3 full；S4 是否另行评估 `/api/live` 等遗留端点。
11. **发布说明与沟通责任**：是否由本 ADR 的 S1/S3 切片负责更新 release notes 与手册，还是另开 docs-only 切片。
