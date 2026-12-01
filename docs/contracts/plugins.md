# 插件契约

插件让第三方在不改平台代码的前提下提供工具源。平台默认不加载任何插件。

## 发现方式

- entry point 组：`adk_agent.plugins`
- 平台版本常量：`adk_agent.core.plugins.PLUGINS_API`（当前 `1`）
- 加载开关：`adk-agent serve-tool-gateway --plugins`（默认关闭）。`plugins list`
  只读枚举，不需要开关。
- 放行：`--plugin-allow <entry-point>`（可重复）。`--plugins` 是总开关；没有放行名单时
  不启动任何插件，未列出的插件不加载。
- 兼容：隐藏开关 `--plugin-in-process` 在过渡期保留旧同进程加载；它与
  `--plugin-allow` 互斥，两者都需要 `--plugins`。

## 插件对象

入口点必须解析为**可调用对象**（类或工厂函数），平台调用它得到插件实例；
版本由插件实例的 `api` 属性声明（见下表）：

| 属性 | 必需 | 说明 |
| --- | --- | --- |
| `name` | 是 | 非空字符串，用于展示与审计 |
| `version` | 否 | 展示用 |
| `api` | 是 | 必须等于 `PLUGINS_API`；不匹配的插件被拒绝并记录原因 |
| `tools()` | 否 | 返回可迭代的 `ToolSpec` 或 `(tool_id, callable, description)` 三元组；缺省即没有工具 |

`tools()` 抛出的异常、返回类型不对的条目、重复的 `tool_id` 都算该插件加载失败：
只跳过这个插件的工具并记录原因，其它插件照常加载，网关照常启动。

## 工具约束

- 插件工具的风险等级**不低于 L3**：插件返回 L2 或未标风险时，平台把它抬到 L3，
  并要求审批与幂等键。
- 工具名在插件之间必须唯一（同进程兼容路径）：重复的后者记为 `duplicate_tool_id`
  并跳过；宿主模式下重复直接拒绝启动（见「网关侧失败映射」）。
- 插件工具与既有工具（`--tools`、连接器、MCP）冲突时拒绝启动（`invalid tool set`）。
- 插件代码不获得额外信任：它只能通过调用方给出的参数工作，取密钥只能用
  `secret://` 引用（由工具网关的 `SecretProvider` 解析）。
- 失败审计：`serve-tool-gateway --plugins` 启动时为每个失败项发一条
  `plugin.load_failed` 审计：加载阶段的 `target` 是入口点名字，工具阶段的 `target`
  是插件 `name`；`error_code` 是固定原因或异常类型名。

## 宿主协议（ADR-0054）

每个插件跑在独立宿主子进程里；网关进程不 import 插件代码。协议复用沙箱的长度前缀
JSON 帧（`adk_agent/sandbox/frames.py`）：4 字节大端长度 + UTF-8 JSON，单帧上限
32 MiB。

启动命令由网关构造：

    python -I -m adk_agent.plugins.host --entry-point <entry-point 名> \
        [--group <组>] [--plugin-path <目录>]... \
        [--cpu-seconds N --memory-mb N --open-files N --file-bytes N --processes N]

- `-I`：忽略环境变量与用户 site，插件不能靠 `PYTHONPATH` 改导入路径。
- 工作目录是新建的临时目录；环境变量清空（Windows 只保留 `SYSTEMROOT`/`TEMP`/`TMP`）。
- `--plugin-path` 只用于测试与工具：把额外目录加入宿主的导入路径，网关不传。
- POSIX 上宿主在加载插件前设置 RLIMIT：CPU（默认 3600 秒）、内存（1024 MiB）、
  打开文件（256）、单文件（8 MiB）、进程数（64）。Windows 不设置。

### 帧

网关 → 宿主：

| `type` | 字段 | 说明 |
| --- | --- | --- |
| `list_tools` | 无 | 请求工具元数据 |
| `invoke` | `call_id`、`tool_id`、`args`（对象） | 调用一次工具 |
| `shutdown` | 无 | 宿主直接退出，不回响应帧 |

宿主 → 网关：

| `type` | 字段 | 说明 |
| --- | --- | --- |
| `tools` | `tools`：对象数组 | 每个工具含 `tool_id`、`data_classes`、`requires_approval`、`egress`、`write`、`idempotency_required`、`risk_level`、`delegation` |
| `result` | `call_id`、`result` | 处理器返回值，必须可 JSON 序列化 |
| `error` | 可选 `call_id`、`kind`、`message` | `message` 只放固定原因码或异常类型名 |

错误 `kind`：`load_failed`（入口点缺失/加载失败，`message` 是固定原因码）、
`invalid_frame`（帧结构不对）、`unknown_tool`、`tool_error`（处理器抛异常）、
`invalid_result`（结果不可 JSON 序列化）。父进程另外把超时、进程退出与非法帧映射为
`PluginHostCrashed`，下一刀在网关记为 `plugin_crashed`。

### 网关侧失败映射

- 宿主启动失败（入口点缺失、加载失败、加载期非法工具）：审计
  `plugin.load_failed` 并在 stderr 提示固定原因码，跳过该插件，其它插件照常启动。
- 调用期 `PluginHostCrashed`（超时、进程退出、非法帧）：该次调用失败，工具审计
  `error_code=plugin_crashed`。
- 宿主返回错误帧：工具审计 `error_code` 取 `kind`（`unknown_tool`、`tool_error`、
  `invalid_result`）。
- 宿主工具之间、宿主工具与既有工具重复 `tool_id`：拒绝启动（`invalid tool set`）。

### 隔离与治理边界

- 插件只能声明工具元数据并执行处理器；审批、幂等键、允许清单与审计仍在工具网关。
- 宿主把 `sys.stdout` 重定向到 stderr，插件打印不会污染协议。
- 工具风险仍由网关抬到至少 L3；宿主只做加载期的同一套校验。
- v1 没有热加载：插件更新后重启网关；也没有容器级隔离。

## 示例

`examples/plugins/demo_plugin.py` 是一个只读示例：一个返回平台时间的工具，风险 L2
（会被抬到 L3）。测试里用伪造的 entry point 代替安装。

## 守护用例

- `tests/test_plugins.py::test_api_mismatch_is_rejected`
- `tests/test_plugin_host.py::test_host_lists_tool_metadata`
- `tests/test_plugin_host.py::test_plugin_host_spawns_isolated_process`
- `tests/test_plugin_host.py::test_plugin_host_times_out_and_kills`
- `tests/test_plugin_gateway.py::test_plugin_allow_filters_entry_points`
- `tests/test_plugin_gateway.py::test_gateway_starts_no_plugin_without_allow`
- `tests/test_plugin_gateway.py::test_host_crash_maps_to_plugin_crashed`
