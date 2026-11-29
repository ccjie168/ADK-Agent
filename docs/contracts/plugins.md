# 插件契约

插件让第三方在不改平台代码的前提下提供工具源。平台默认不加载任何插件。

## 发现方式

- entry point 组：`adk_agent.plugins`
- 平台版本常量：`adk_agent.core.plugins.PLUGINS_API`（当前 `1`）
- 加载开关：`adk-agent serve-tool-gateway --plugins`（默认关闭）。`plugins list`
  只读枚举，不需要开关。

## 插件对象

entry point 必须指向一个对象（实例或类实例化后的工厂都可以，平台会调用它）：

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
- 工具名全局唯一：与既有工具或其它插件冲突即报错（`invalid tool set`）。
- 插件是进程内代码，不获得额外信任：它只能通过调用方给出的参数工作，取密钥只能用
  `secret://` 引用（由工具网关的 `SecretProvider` 解析）。
- 失败审计：`serve-tool-gateway --plugins` 启动时为每个失败项发一条
  `plugin.load_failed` 审计，`target` 是入口点名字，`error_code` 是异常类型名。

## 示例

`examples/plugins/demo_plugin.py` 是一个只读示例：一个返回平台时间的工具，风险 L2
（会被抬到 L3）。测试里用伪造的 entry point 代替安装。
