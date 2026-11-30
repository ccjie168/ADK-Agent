# SLICE-339 会话驱动缺失映射为 SessionStoreUnavailable

状态: in_progress
风险级别: medium（只改错误映射，不涉鉴权、密钥、出网与租户隔离）
档位: micro
依据: PROGRESS 记录的既有缺口：`SESSION_URL=postgresql+asyncpg://...` 缺 asyncpg 时
      抛裸 `ValueError`，而不是带安装提示的 `SessionStoreUnavailable`

## 意图

ADK 的 `DatabaseSessionService` 在 `create_async_engine` 阶段把缺驱动的 `ImportError`
包装成 `ValueError("Database related module not found for URL ...")`，`__cause__` 才是
ImportError。平台目前只捕获构造期的 `ImportError`，所以用户看到裸 `ValueError`。
按 `__cause__` 判定并映射为 `SessionStoreUnavailable`；坏 DSN 等其它 `ValueError`
仍原样抛出，不误报成缺驱动。

## 完成判据

- [x] 缺 asyncpg 时抛 `SessionStoreUnavailable` 且带安装提示 ->
  `test_missing_asyncpg_maps_to_unavailable`
- [x] `ValueError` 的 cause 不是 ImportError 时原样抛出，不被误报为缺驱动 ->
  `test_non_import_value_error_is_not_mapped`
- [x] 被包装成 `ValueError` 的 ImportError 仍映射为 `SessionStoreUnavailable` ->
  `test_wrapped_import_error_is_mapped`
- [x] 既有的导入器缺失用例继续通过 -> `test_missing_driver_hint`
- [x] `--full` 门禁通过

## 反例

实现前用 `sys.meta_path` 拦截 `asyncpg` 导入、清掉已加载的 asyncpg 模块后构造服务，
得到 `ValueError`（cause 为 `ModuleNotFoundError`），用例红。按 `__cause__` 映射后转绿。

## 契约（如涉及对外接口）

- 错误类型从 `ValueError` 变为 `SessionStoreUnavailable`，属于修复既有缺口；CLI 与服务的
  错误提示路径不变，安装提示沿用 `_INSTALL_HINT`。

## 5 问威胁建模

1. **数据**：SESSION_URL（可能含密码），错误消息只含脱敏后的 URL。
2. **调用方**：`console`、`serve`、`serve-many`、`serve-a2a`、`serve-triggers` 的启动路径。
3. **信任边界**：数据库驱动与 DSN 来自部署配置。
4. **恶意输入最坏结果**：坏 DSN 若被误判为缺驱动，运维会装错依赖；用 `__cause__` 判定
   保证只有真正的 ImportError 才映射。
5. **失败是否泄露信息**：`SessionStoreUnavailable` 只给固定安装提示；ADR 包装的 ValueError
   已脱敏 URL。

## 证据

- `docs/evidence/SLICE-339-session-driver-error.txt`
