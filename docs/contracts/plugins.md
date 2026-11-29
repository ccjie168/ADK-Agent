# 插件契约

插件让第三方在不改平台代码的前提下提供工具源。平台默认不加载任何插件。

## 发现方式

- entry point 组：`adk_agent.plugins`
- 平台版本常量：`adk_agent.core.plugins.PLUGINS_API`（当前 `1`）
- 加载开关：`adk-agent serve-tool-gateway --plugins`（默认关闭）。`plugins list`
  只读枚举，不需要开关。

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
- 工具名在插件之间必须唯一：重复的后者记为 `duplicate_tool_id` 并跳过。
- 插件工具与既有工具（`--tools`、连接器、MCP）冲突时拒绝启动（`invalid tool set`）。
- 插件是进程内代码，不获得额外信任：它只能通过调用方给出的参数工作，取密钥只能用
  `secret://` 引用（由工具网关的 `SecretProvider` 解析）。
- 失败审计：`serve-tool-gateway --plugins` 启动时为每个失败项发一条
  `plugin.load_failed` 审计：加载阶段的 `target` 是入口点名字，工具阶段的 `target`
  是插件 `name`；`error_code` 是固定原因或异常类型名。

## 示例

`examples/plugins/demo_plugin.py` 是一个只读示例：一个返回平台时间的工具，风险 L2
（会被抬到 L3）。测试里用伪造的 entry point 代替安装。

## 守护用例

- `tests/test_plugins.py::test_api_mismatch_is_rejected`
