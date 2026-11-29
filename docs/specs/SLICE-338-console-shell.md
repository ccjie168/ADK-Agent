# SLICE-338 控制台按请求读取 index.html

状态: in_progress
风险级别: low（只改控制台静态壳的读取时机，不涉鉴权、密钥、出网与租户隔离）
档位: micro
依据: 2026-11-30 实操发现：`web/dist` 重建后旧进程引用已删除的哈希资源，页面白屏

## 意图

控制台启动时把 `web/dist/index.html` 读进内存并缓存，资源哈希随重建变化后，旧进程仍返回
旧壳，浏览器请求的 `/assets/index-<旧哈希>.js` 已被删除，页面白屏。改成每次请求 `/` 与
`/auth/callback` 时读取当前 `index.html`，与 `/assets` 的实时静态文件保持一致。

## 完成判据

- [x] 同一进程内改写 `index.html` 后，下一次 `/` 返回新内容 ->
  `test_vue_shell_is_read_per_request`
- [x] 既有 Vue 壳与资源用例继续通过 ->
  `test_vue_shell_served`、`test_vue_assets_served`
- [x] `--full` 门禁通过

## 反例

实现前壳在 `build_console_app` 时缓存。用例先写 `first shell`、构建应用、改写为
`second shell` 再请求，第二次仍返回 `first shell`，用例红。改为按请求读取后转绿。

## 契约（如涉及对外接口）

- 无对外接口变化；`GET /` 与 `GET /auth/callback` 的响应内容与之前相同，只是读取时机变晚。
- 磁盘上 `index.html` 缺失时的行为保持不变（构建时存在才会挂 Vue 壳；运行中缺失会抛
  `FileNotFoundError`，与静态资源目录被删一致）。

## 5 问威胁建模

1. **数据**：前端静态壳，无业务数据。
2. **调用方**：浏览器 `GET /` 与 `/auth/callback`。
3. **信任边界**：磁盘上的构建产物；进程只读自己的 `web/dist`。
4. **恶意输入最坏结果**：能改写 `web/dist/index.html` 的人本就能改写静态资源；每次读文件
   多一次 I/O，不引入注入面（内容按 HTML 原样返回）。
5. **失败是否泄露信息**：文件缺失时抛错，与既有静态挂载失败同类，不新增泄漏。

## 证据

- `docs/evidence/SLICE-338-console-shell.txt`
