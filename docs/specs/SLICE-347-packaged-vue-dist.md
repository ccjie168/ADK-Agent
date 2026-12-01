# SLICE-347 随包分发 Vue 控制台产物（PROGRESS 第 18 条）

状态: in_progress
风险级别: medium（改变发布物内容与容器镜像；不涉鉴权、密钥、出网与租户隔离）
档位: full
依据: SLICE-343 验证发现的开放项 18

## 意图

wheel 只打包 `src/adk_agent`，Dockerfile 也不复制 `web/dist`；`console._WEB_DIST` 由
`Path(__file__).parents[2]` 推出，安装后落到 site-packages 的上级，找不到产物，
`--ui vue` 静默回落 legacy。CI 的 browser-smoke 只能用 `PYTHONPATH=src` 绕开。本切片
让产物随包分发：构建时把 `web/dist` 映射到 `adk_agent/web_dist`，运行时优先用包内
路径，开发树继续用仓库 `web/dist`；Dockerfile 在安装前复制产物。

## 完成判据

- [x] `pyproject.toml` 把 `web/dist` 强制包含为 `adk_agent/web_dist` ->
  `test_pyproject_ships_the_web_dist`
- [x] Dockerfile 在安装前复制 `web/dist` ->
  `test_dockerfile_copies_the_web_dist`
- [x] 运行时优先用包内 `web_dist`，没有时回落到仓库 `web/dist` ->
  `test_resolver_prefers_the_packaged_dist`、`test_resolver_falls_back_to_the_repo`
- [x] 构建出的 wheel 里真的有 `adk_agent/web_dist/index.html` 与 assets ->
  `test_built_wheel_contains_the_vue_shell`
- [x] CI 的 browser-smoke 不再需要 `PYTHONPATH=src`（改为安装后的包直接起 demo）->
  `test_browser_smoke_uses_the_installed_package`
- [x] `--full` 门禁通过

## 反例

实现前 wheel 里没有 `web/dist`，Dockerfile 也不复制它；新用例先红。`tests/test_demo.py`
对 `adk_agent/scenario_templates` 的既有权重断言不改。SLICE-343 的
`tests/test_browser_e2e.py` 守卫要求 CI 带 `PYTHONPATH=src`，与本次修复冲突，已按用户
2026-12-01 的批准把该断言翻转为禁止，其余断言未动。

## 契约（如涉及对外接口）

无对外接口变化。发布物新增 `adk_agent/web_dist/`；`console --ui vue` 在安装环境下
从此真正可用。

## 5 问威胁建模

1. **数据**：前端静态产物（index.html、assets）。不含密钥。
2. **调用方**：以 wheel/容器部署的 `console --ui vue` 用户。
3. **信任边界**：产物来自仓库构建，随包签名/镜像 digest 分发；运行时只读文件。
4. **恶意输入最坏结果**：产物缺失时仍回落 legacy（启动日志警告），不影响鉴权与 API。
5. **失败是否泄露信息**：无新增日志中的敏感内容。

## 证据

- `docs/evidence/SLICE-347-packaged-vue-dist.txt`
