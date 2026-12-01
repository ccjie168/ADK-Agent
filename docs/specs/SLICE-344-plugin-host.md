# SLICE-344 插件宿主进程与帧协议（ADR-0054 slice 1）

状态: in_progress
风险级别: high（新增进程隔离边界与插件协议；不涉真实密钥与出网）
档位: full
依据: ADR-0054 已确认（2026-12-01）

## 意图

插件目前与工具网关同进程（ADR-0047）：插件崩溃、死循环或改全局状态会带倒网关，
插件代码也能读网关内存。本切片落 ADR-0054 的第一层：每个插件一个宿主子进程
（`python -I -m adk_agent.plugins.host`）、复用沙箱的长度前缀 JSON 帧、父进程只通过
帧收发工具元数据与调用结果。本切片只交付库与协议，不接 CLI；网关接线、`--plugin-allow`
与 `plugin.load_failed` 审计留给下一刀。

## 完成判据

- [x] `adk_agent.plugins` 变成包，既有导出不变（`load_plugins`、`plugin_tools`、
  `failure_event`、`LoadedPlugins`）-> `test_plugin_package_keeps_exports`
- [x] 宿主列出工具元数据（id、风险、审批、写标记、数据类），插件风险被抬到 L3 ->
  `test_host_lists_tool_metadata`
- [x] 宿主同时支持同步与异步处理器，结果按 JSON 返回 ->
  `test_host_invokes_sync_and_async_tools`
- [x] 未知 tool id 返回 `unknown_tool` 错误帧 -> `test_host_rejects_unknown_tool`
- [x] 不可 JSON 序列化的结果返回 `invalid_result` 错误帧 ->
  `test_host_reports_invalid_result`
- [x] 父进程按 `-I`、临时工作目录、清空环境启动宿主；插件的 cwd/env 与网关不同 ->
  `test_plugin_host_spawns_isolated_process`
- [x] 入口点不存在或加载失败给 `PluginLoadFailed`（固定原因码） ->
  `test_plugin_host_reports_load_failure`
- [x] 调用超时会杀掉宿主并抛 `PluginHostCrashed` ->
  `test_plugin_host_times_out_and_kills`
- [x] `close()` 发 `shutdown` 并回收进程 -> `test_plugin_host_shutdown`
- [x] 父进程不 import 插件代码 -> `test_plugin_host_keeps_plugin_code_out_of_the_parent`
- [x] POSIX 上宿主应用 RLIMIT（内存/文件/进程数）；Windows 只做进程隔离与超时 ->
  `test_plugin_host_applies_posix_limits`
- [x] `--full` 门禁通过

## 反例

实现前没有 `adk_agent.plugins.host` 模块、宿主客户端与协议用例；新用例先红。现有
`tests/test_plugins.py` 覆盖的同进程加载行为必须保持绿（入口点 API 不变）。

## 契约（如涉及对外接口）

- 先改 `docs/contracts/plugins.md`：新增「宿主协议」章节（帧类型、字段、错误码、
  启动参数、隔离与限制、残余风险），并补 `## 守护用例`。
- 产品 CLI 不变；本切片不新增 `--plugin-allow`。

## 5 问威胁建模

1. **数据**：插件代码、工具元数据、调用参数与结果。密钥不进入宿主；网关解析
   `secret://` 引用后只把参数交给工具。
2. **调用方**：工具网关进程；双方只通过 stdin/stdout 的长度前缀 JSON 帧通信。
3. **信任边界**：插件代码比网关少信任。父进程用 `-I`、临时 cwd、清空环境启动宿主；
   帧沿用沙箱上限（32 MiB）；父进程校验帧类型、call id 与 tool id 后才转发。
4. **恶意输入最坏结果**：超大/截断/非 JSON 帧让该宿主崩溃并按 `plugin_crashed`
   失败，不带倒网关；插件向 stdout 打印会被重定向到 stderr，不污染协议；结果必须
   可 JSON 序列化；处理器异常只回类型名，不回异常文本。
5. **失败是否泄露信息**：stderr 只保留前 8 KiB 用于报错；不传密钥；本切片不写审计，
   下一刀在网关按固定原因码写 `plugin.load_failed`。

## 残余风险

- 子进程不是强安全边界：插件仍可开网络、读运行用户可读的文件；容器级隔离是后续演进。
- Windows 只做进程隔离与超时，不应用 RLIMIT。
- 常驻宿主用 `RLIMIT_CPU` 上限（默认 3600 秒 CPU 时间），超过会被内核杀掉；这是
  ADR-0054「继承沙箱 CPU 上限」与常驻生命周期之间的取舍，运维可调。

## 证据

- `docs/evidence/SLICE-344-plugin-host.txt`
