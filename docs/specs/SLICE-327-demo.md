# SLICE-327 演示模式与人话错误（ADR-0050 切片 2）

状态: active
依据: ADR-0050 已确认（2026-11-29）；0050-1（SLICE-326）已合并

## 意图

新用户不配置任何外部系统、密钥后端与网关，也能在五分钟内走完「安装 → 填密钥 →
试运行」：`adk-agent demo` 在回环地址起一个自带 mock 外部系统与演示数据的控制台。
同时把场景与连接器的错误码翻译成可操作的文案，业务用户不用截英文码去问运维。

## 契约（先改）

- `docs/contracts/scenarios.md`：控制台错误码对应的人话文案表（场景与连接器相关），
  前端按此映射；未知码仍显示固定文案 + 请求码。
- `docs/guides/scenarios.md`：新增「五分钟演示」一节：`adk-agent demo` 的用法、
  打印的三个步骤、停止方式。
- `demo` 命令约定：只允许回环地址；`--dir` 指定演示数据目录（缺省临时目录）；
  `--port` 缺省 8000；`--no-serve` 只准备数据并打印状态后退出（用于自动化验证）。

## 完成判据

- [x] `demo --no-serve` 写好演示数据并打印步骤 -> `test_demo_prepares_and_prints_steps`
- [x] 演示环境里的场景已实例化、连接器已启用、凭据已写、KEK 与审计落盘 ->
  `test_demo_seed_state`
- [x] 演示对话不离开本机（进程内确定性模型）-> `test_demo_agents_stay_local`
- [x] 模板随 wheel 打包且 Docker 构建上下文包含模板 -> `test_demo_templates_are_packaged`
- [x] 控制台按默认租户列出演示场景并显示已安装、ready -> `test_demo_console_lists_installed_scenarios`
- [x] 非回环地址拒绝 -> `test_demo_refuses_non_loopback`
- [x] 演示 mock 外部系统可访问 -> `test_demo_mock_connector_responds`
- [x] 场景页把已知错误码翻成人话 -> `test_scenarios_view_maps_error_codes`
- [x] 手册含五分钟演示 -> `test_guide_covers_the_demo`
- [x] `--full` 门禁通过

## 反例

实现前没有 `demo` 子命令，场景页直接显示英文错误码；用例失败。

## 5 问威胁建模

1. **数据**：演示数据在临时目录；演示密钥是随机生成的假值，只写入演示目录。
2. **调用方**：本机操作员；命令只绑定回环地址。
3. **信任边界**：mock 外部系统只在回环监听；演示 agent 用进程内确定性模型，
   不访问任何真实外部服务或模型通道。
4. **恶意输入**：`--dir` 由用户指定但只用于创建/写入演示数据；不对已存在目录做删除。
5. **失败是否泄露信息**：错误只打印固定说明与路径。

## 范围外

- 生产环境的演示数据清理与升级。
- 0050-3 导航与业务角色。

## 证据

- `docs/evidence/SLICE-327-demo.txt`
