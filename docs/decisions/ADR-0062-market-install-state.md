# ADR-0062 市场安装状态：单写者文件锁与共享后端边界

状态: Accepted
日期: 2026-12-13
确认: 2026-12-13 用户逐条确认，进入实现。确认记录：
1. 接受 v1“文件状态 + stdlib 每目标目录锁 + 单写者约束”，v1 不实现
   Postgres/Redis 共享后端，只在代码内预留最小状态端口接缝。
2. 接受锁超时/不支持锁时 fail closed、不写任何文件，默认 30 秒，新增
   `market_lock_timeout`/`market_lock_unavailable`。
3. 接受禁止多副本共享可写 `<target-dir>`；控制台安装只在单一管理副本或发布
   流水线执行，网关只读挂载安装目录。
4. 接受 `state.meta.json` 多写者检测只做日志/审计提示，不阻断，不作为安全边界。
5. 接受 bundle 逐包加锁与非原子导入，并增加成功/失败汇总供运维重试。
6. 接受 `installed.json` 格式不变、状态键仍只有 id；旧/混合写者绕过锁作为迁移
   缺口记录。
7. Postgres 后端 deferred：本切片不实现，未来需单独 ADR/切片批准。
8. 接受新错误码映射：CLI 退出 1；控制台 409 `market_lock_timeout`、
   503 `market_lock_unavailable`。
9. SLICE-392 以 full 档位一次性交付文件锁、状态端口接缝与多写者提示。
依赖: ADR-0059（生态市场 v1）、ADR-0060（CLI 集成面）、ADR-0061（市场运维硬化）
相关: `src/adk_agent/registry/market.py`、`docs/contracts/market.md`、`docs/contracts/cli.md`、`docs/contracts/console.md`、`docs/guides/operations.md`

## 背景

### 现状

`src/adk_agent/registry/market.py` 把市场安装状态放在目标目录：

- `STATE_DIR = ".market"`、`STATE_FILE = "installed.json"`，路径为
  `<target-dir>/.market/installed.json`，内容是 `{id: version}` 的 JSON 对象。
- `install_market_package` 的顺序是：`directory.mkdir` → `_read_state` →
  比较同 id 的当前版本与目标版本（无 `--allow-downgrade` 时拒绝降级）→
  `_install_connector`/`_install_cli`/`_install_asset` 写资产 → 更新内存
  `state[id]` → `_write_state`。
- `_write_state` 先写同目录临时文件再 `os.replace`，所以**单次写是原子的**；
  但整个“读-比较-写”不是原子的，也没有跨进程或跨副本协调。
- 控制台 `POST /api/market/install` 与 CLI `market install`/`import-bundle`
  都调用同一个函数；控制台要求 `--connectors-dir` 能由文件型
  `FileConnectorStore` 管理。
- 撤销是另一套安装侧控制（ADR-0061）：撤销列表不重置、不推进
  `installed.json`，已安装包也不会因撤销自动停用。

### 问题

1. **并发安装丢状态。** 两个进程同时读到 `{A: "1.0.0"}`，分别安装 B 与 C，
   各自写回 `{A, B}`、`{A, C}`，后写者覆盖先写者；丢失的条目不会报错。若
   两者安装同一个 id，较旧版本可能在较新版本之后写回，降级保护被绕过。
2. **检查与写入之间有 TOCTOU。** 降级判断、目标文件是否已存在（`--force`）
   与最终写入不在同一个临界区；并发写者可以在检查之后、写入之前改变状态或
   目标文件。
3. **多副本要么共享目录，要么各看各的。**
   - 共享一个可写 `<target-dir>`：多副本对同一文件做 read-modify-write，
     丢更新概率随副本数上升；网络文件系统的原子替换、锁与缓存语义还不一致。
   - 各副本独立目录：A 上的安装与状态对 B 不可见，降级保护只在各自目录内
     有效；同一个 `(id, version)` 可能在不同副本上处于不同状态。
   ADR-0061 与运维手册已禁止共享可写安装目录，但没有给出单机并发写者的
   机制，也没有给出多副本的替代路径。
4. **降级保护依赖本地状态，状态本身是脆弱的。**
   - 状态文件缺失时 `_read_state` 返回 `{}`，等同“从未安装”，较旧版本可以
     直接安装；
   - 状态文件损坏时按 `market_invalid` 拒绝，这是 fail-closed，但需要人工修复；
   - 资产已写入、状态写失败时，资产存在而状态未推进，后续降级判断会偏松或
     偏紧；
   - 状态键只有 `id`，没有 `catalog_id`；不同目录的同 id 包共享同一条记录。
5. **撤销与状态是两套机制。** 本 ADR 只处理安装状态，不把撤销做成状态字段，
   也不引入运行时撤销检查；撤销的安装侧判据仍由 ADR-0061 定义。

不决定这些问题的风险是：同机并发安装可能静默丢失降级保护状态；多副本部署
只能依赖口头禁令；运维无法区分“确实没装过”与“状态丢了或被覆盖了”。

## 范围

本 ADR 只做设计，不实现行为。范围：

- 市场安装状态的跨进程/跨副本一致性边界；
- 文件锁、单写者约束与可选的状态存储端口；
- 错误码、失败方向、迁移、混合版本与多写者检测；
- 后续切片与契约变更。

不在本 ADR 内实现的：锁代码、Postgres/Redis 后端、状态格式迁移、控制台/CLI
参数、运行时撤销。上述都要在用户确认后按切片落地。

## 决定

### 1. v1 采用“文件状态 + stdlib 跨进程锁 + 单写者约束”，并预留状态端口

推荐组合：

- **保留** `<target-dir>/.market/installed.json` 作为 v1 唯一权威状态；
- 在同一目标目录上增加**跨进程排他锁**，覆盖“读状态 → 降级/存在性检查 →
  写资产 → 写状态”的整个临界区；
- 锁用 **Python 标准库**实现，不新增依赖；
- 多副本仍按**单写者/单副本**约束部署，不共享可写目标目录；
- 在代码内部抽出最小的状态存储端口，v1 只提供文件后端；Postgres/Redis
  后端只有在用户明确批准多副本共享状态后另开切片实现。

选择理由：

- 它直接修复同机现实存在的丢更新与 TOCTOU，成本是一个锁文件与错误码，
  不引入服务、凭据、网络或新依赖。
- 它与 ADR-0061 的本地写信任模型一致：锁防的是并发写者的意外交错，不是
  恶意写者；能改写目标目录的主体仍可绕过锁。
- 它保持离线安装：锁与状态都在本地，安装不需要网络或共享存储。
- 端口只隔离 `read`/`write`/`transaction`，v1 行为与控制台/CLI 接口不变；
  将来接 Postgres 时不需要再改调用方。

### 2. 锁的范围、实现与失败方向

锁文件：`<target-dir>/.market/install.lock`。放在 `.market/` 下，避免被
连接器/模板的 `*.json` 扫描当成资产。

临界区：`install_market_package` 在完成参数、target kind 与包身份检查后，
进入锁，然后在锁内完成：

1. `_read_state` 与状态格式校验；
2. 同 id 的降级比较；
3. 目标文件存在性与 `--force` 判断；
4. 资产写入；
5. `state[id] = version` 与 `_write_state`；
6. 释放锁。

网络读取、目录验签、包下载与发布者签名校验在锁外完成，避免把慢 I/O 放进
临界区；锁只保护“会改变目标目录或状态”的部分。

实现约束：

- POSIX 用 `fcntl.flock(fd, LOCK_EX | LOCK_NB)`，Windows 用
  `msvcrt.locking(fd, LK_NBLCK, 1)`；两者都是标准库。用非阻塞尝试加有界
  退避，不无限等待。
- 同一进程内再加一个按目标目录键控的进程内锁（线程锁或异步锁），因为
  控制台事件循环可能同时发起多个安装请求，且不同平台的 advisory lock 对
  同进程多句柄的语义不完全一致。该锁不能阻塞事件循环；控制台实现应把锁
  等待与状态 I/O 放到 worker 线程，或使用异步锁。
- 默认获取超时 30 秒；超时后**不写任何文件**，返回 `market_lock_timeout`。
  具体常量在实现切片中固定并写入契约，不新增 CLI 参数。
- 锁文件**不在释放时删除**，避免 unlink 与另一个写者 open 的竞争；进程退出
  或崩溃时由操作系统释放 advisory lock。锁文件固定写一个字节（Windows
  `msvcrt.locking` 需要可锁定的字节范围），不含业务数据。
- 文件系统或平台不支持 advisory lock（例如某些网络文件系统返回
  `ENOLCK`/`ENOTSUP`，或无法创建锁文件）时，**fail closed**，返回
  `market_lock_unavailable`，不允许“拿不到锁就无锁继续”。
- `import-bundle` 对每个包分别调用 `install_market_package`，因此是
  **逐包加锁**；一个包失败不会回滚已经成功的前序包。整个 bundle 不构成
  一个事务（见非目标）。

### 3. 状态端口与 v1 文件后端

内部端口（名称以实现切片为准，不进入公开契约）：

```text
read(target_dir) -> dict[str, str]
write(target_dir, state) -> None
locked(target_dir) -> context manager  # 文件后端同时承担锁
```

- v1 的 `FileStateStore` 就是现有 `_read_state`/`_write_state` 加上第 2 节
  的锁；错误码保持 `market_invalid`/`market_unavailable`。
- 端口不改变状态格式、不改变公开 API、不新增 CLI flag；控制台/CLI 仍只
  传 `target_dir`。
- 将来 `PostgresStateStore` 可把 `target_dir` 映射为部署配置的命名空间，
  用行锁或 `SELECT ... FOR UPDATE` 实现 `locked`；键仍按包 id，是否改成
  `(namespace, catalog_id, id)` 由后端的独立 ADR 决定。
- Redis 不作为 v1 候选的权威状态：缓存淘汰、持久化与故障切换会让降级
  状态丢失或回退，除非另有持久化与仲裁设计。

### 4. 单写者约束与多副本部署

v1 明确只保证：**同一个目标目录同一时刻只有一个写者完成 read-modify-write。**
不保证两个独立目标目录之间的状态一致。

- 同一主机上的多个 CLI/控制台进程写同一目标目录：文件锁串行化，状态不丢。
- 多个副本：
  - **禁止**共享可写的 `<target-dir>`。ADR-0061 的禁令继续有效；文件锁
    不能修复共享目录在文件系统缓存、原子替换与网络锁语义上的差异。
  - 每个副本使用独立目标目录时，状态各自独立；安装不会自动复制到其他
    副本。降级保护是**每个目录各自**的，不是全局的。
  - 推荐把安装作为发布流水线或单一管理副本的动作；网关以只读方式挂载
    安装目录。控制台若暴露安装接口，只应在一个管理副本上开放，或在
    反向代理层限制到该副本。
- 控制台并发：多个 `POST /api/market/install` 请求写同一 `--connectors-dir`
  时，锁保证状态串行更新；请求成功/失败语义不变，超时请求返回
  `market_lock_timeout`，不写任何内容。
- 多写者检测（v1 只做提示，不做协调）：
  - 在 `.market/state.meta.json` 写 `{schema_version, writer: {host, pid,
    tool}, written_at, state_digest}`，由文件后端在锁内、状态写成功后更新。
  - 下次安装若发现 `writer.host` 与当前主机不同，写审计/日志事件
    `market.state_multi_writer`，不改变安装结果；这提示“共享目录/多写者”
    部署与单写者约束冲突。
  - `state_digest` 与 `installed.json` 实际内容不一致时写
    `market.state_meta_mismatch` 提示；不自动修复，也不因此拒绝安装，因为
    本地写信任允许运维手工修复状态。
  - 该检测只能看到写入过 meta 的写者，无法看到旧版本写者或独立目录；
    它不是安全边界，也不替代共享后端。

### 5. 与 ADR-0061 及现有语义的一致性

- **本地写信任（ADR-0061 第 3 节）不变。** 锁只降低并发意外，不防恶意
  写者；能写目标目录的主体仍可改 `installed.json`、`<id>.json` 或忽略锁。
- **离线安装不变。** 锁文件与状态都在本地；`market install`/`import-bundle`
  仍不需要网络或共享存储。
- **CLI/控制台共用同一临界区。** 两者都经过 `install_market_package`，因此
  获得同一把目录锁；没有第二套状态写路径。
- **`--force` 语义不变。** 仍只允许覆盖已存在的目标文件；锁把存在性检查与
  写入放在同一临界区，不改变“未给 `--force` 时拒绝”的判据。
- **`--allow-downgrade` 语义不变。** 仍只在目标版本低于已记录版本时要求；
  锁不隐式授权降级，也不改变 semver 预发布比较规则。
- **撤销与状态仍分离。** 撤销检查在调用方、落盘前完成；锁不重放或缓存撤销
  列表。命中撤销仍拒绝安装，`--force`/`--allow-downgrade` 不能绕过；撤销
  不重置、不推进 `installed.json`（ADR-0061 第 1.4 节）。
- **bundle 导入仍是逐包、非原子。** 每个包独立加锁、独立更新状态；中途失败
  保留已成功的包。锁不提供跨包事务；这与现有行为一致。
- **idempotency 不在本 ADR 承诺范围。** 安装不是声明式幂等：重复安装同一
  版本通常仍需要 `--force`（目标已存在），不同版本仍走降级判断。锁只保证
  串行化，不会把重试变成幂等。超时失败可以安全重试（没有写入）；资产写入
  后状态写入失败的重试仍可能需要 `--force`。

### 6. 错误码与失败方向

| 码 | 场景 | CLI | 控制台 |
| --- | --- | --- | --- |
| `market_lock_timeout`（新） | 30 秒内拿不到目标目录锁 | 退出 1 | 409 |
| `market_lock_unavailable`（新） | 平台/文件系统不支持 advisory lock，或锁文件无法创建 | 退出 1 | 503 |
| `market_invalid`（现有） | 状态文件不是合法 JSON、不是 `{id: version}`、版本非法 | 退出 1 | 400 |
| `market_unavailable`（现有，扩展写入失败） | 状态读取/写入 OSError | 退出 1 | 502 |
| `market_state_unavailable`（预留） | 将来的共享状态后端不可达 | 退出 1 | 503 |

- 锁相关失败发生在资产写入与状态写入之前，因此不会留下半安装。
- 状态损坏按 `market_invalid` fail-closed，不自动重建、不回退到空状态；
  运维修复或恢复备份后再安装。
- 状态文件缺失仍是“空状态”（现有行为），本 ADR 不改成错误；这会允许降级，
  作为残余风险记录。若要求 fail-closed，需要另加“已安装资产 vs 状态”审计，
  属后续切片。
- 共享后端（若将来批准）不可达时不得回退到本地文件状态：回退会静默重置
  降级保护，方向错误。届时统一返回 `market_state_unavailable`。
- 多写者检测只写审计/日志，不返回错误；它是运维信号，不是一致性保证。
- CLI 文本沿用 `market install failed: <code>: <detail>`；不输出包内容、
  信任键或状态文件全文。

### 7. 迁移与兼容

- **格式不变。** `installed.json` 仍是 `{id: version}`，现有安装无需迁移；
  `market install` 的状态记录语义不变。
- **新增文件是加法。** `.market/install.lock` 与 `.market/state.meta.json`
  只出现在隐藏状态目录；连接器/模板扫描不递归 `.market`，不会当成资产。
  旧版本会忽略它们。
- **混合版本是真实缺口。** 旧版本不取锁，仍可能与新版本并发丢更新；
  旧版本也不会写 `state.meta.json`。升级时应保证同一目标目录只有一个写者
  在运行；无法强制旧版本取锁。发布说明必须写明这一点。
- **回滚。** 回退到只写 `installed.json` 的版本不会破坏状态；遗留的锁文件与
  meta 文件可保留，也可手工删除。回滚后重新暴露并发丢更新，这是安全能力
  降级，必须记录。
- **多写者检测。** 见第 4 节；共享目录上的 host 变化会告警，但旧版本写者、
  独立目录与恶意写者不可靠检测。检测结果不能作为“状态一致”的证明。
- **现有损坏状态。** 继续 `market_invalid`；本 ADR 不引入自动修复或从资产
  反推状态（见备选方案 d）。
- **状态键兼容。** 仍只用包 id；同一 id 在多个目录中共享一条记录。改成
  `(catalog_id, id)` 会改变格式与语义，需独立 ADR。

### 8. 非目标

- 托管的市场状态服务、公网 registry 或第三方状态 API。
- 跨包、跨 bundle 的分布式事务；本 ADR 不保证“全部成功或全部回滚”。
- 跨目录状态：状态键仍是包 id，不按 `catalog_id` 分桶。
- 运行时撤销检查；仍按 ADR-0061 由运维处置已安装包。
- 自动更新、自动启用/停用、自动卸载已安装包。
- 多副本之间的状态复制、仲裁、leader 选举或冲突合并。
- 自动从已安装资产重建状态；选项 (d) 已否决。
- 对恶意本地写者的防护；本地写信任模型不变。
- 网络文件系统上的锁语义保证；v1 不支持共享可写目标目录。
- 修改 `market.json`、`index.json`、`revocations.json` 或包格式。

## 契约变更（确认后）

- `docs/contracts/market.md`：新增“安装状态与并发”小节，写清锁文件、
  临界区、单写者约束、错误码、`state.meta.json` 提示、bundle 非原子与
  状态键只有 id；安装与状态格式本身不变。
- `docs/contracts/cli.md`：`market install`/`import-bundle` 补充
  `market_lock_timeout`/`market_lock_unavailable` 的文本与退出码；不新增
  flag。`market verify`/`list`/`show` 不受影响。
- `docs/contracts/console.md`：`POST /api/market/install` 增加 409
  `market_lock_timeout`、503 `market_lock_unavailable` 映射；新增
  `market.state_multi_writer`/`market.state_meta_mismatch` 审计提示；成功
  响应结构不变。
- `docs/guides/operations.md`：把“多副本共享状态属于 P2，需单独 ADR”改为
  指向 ADR-0062；补充单写者部署禁令、锁超时/损坏状态 runbook、混合版本
  注意事项与多副本安装建议。
- `docs/PROGRESS.md`：P2 第一条指向本 ADR，并在确认后登记切片。
- 不新增 `market.schema.json` 字段，不新增依赖；若将来批准 Postgres 后端，
  复用现有 `postgres` 可选依赖（`asyncpg`），并在独立切片更新配置契约。

## 切片（确认后执行）

建议顺序；实际编号以 `docs/PROGRESS.md` 为准。**2026-12-13 落地情况**：用户
要求把单写者约束文档化、文件锁与状态端口、多写者提示合并到 SLICE-392 一次
交付；Postgres 后端与独立的迁移/混合版本验证切片 deferred，按需再开。

1. **SLICE-A（docs-only）单写者与多副本部署禁令**：把第 4 节的约束写进
   `docs/guides/operations.md`、`docs/contracts/market.md`、
   `docs/contracts/console.md`。不改 `src/`，不新增错误码；用 PR 内的
   “文档反例”代替红态。目的：在代码锁落地前先停止“共享可写目录”的错误
   部署。
2. **SLICE-B（full，并发安全）文件锁与状态端口**：抽出内部状态端口与
   `FileStateStore`；实现 POSIX/Windows stdlib 锁、进程内锁、30 秒超时；
   把 `install_market_package` 的读-查-写包进临界区；新增
   `market_lock_timeout`/`market_lock_unavailable`；更新
   `market.md`/`cli.md`/`console.md`。测试必须包含强制交错（两个进程或
   两个并发请求）证明状态不丢、降级检查不被并发绕过、锁超时不写文件、
   不支持锁的文件系统 fail-closed、bundle 逐包加锁。证据文件
   `docs/evidence/SLICE-B-market-install-state.txt`。
3. **SLICE-C（micro）多写者检测**：写 `state.meta.json`，在 host 变化或
   摘要不一致时写审计/日志提示；不改变安装结果。补契约文字与锁定用例。
4. **SLICE-D（full，仅用户批准）Postgres 状态后端**：`PostgresStateStore`
   实现端口，用行锁/事务保证 read-modify-write；配置命名空间与连接串；
   不可达时 fail-closed 返回 `market_state_unavailable`，不回退本地文件。
   该切片需要用户单独批准，并更新部署/配置契约；不把 Postgres 变成默认。
5. **SLICE-E（micro/full）迁移与混合版本验证**：验证现有 `installed.json`
   无需迁移、旧版本忽略新文件、混合写者绕过锁的边界；补发布说明与证据。
   若发现状态写失败留下资产/状态不一致，记录残余风险，不在本 ADR 内引入
   事务。

每个代码切片仍需：先红后绿、`python scripts/check.py --fast`、
`--full`、精确 `git add`、独立只读验证；`docs-only` 切片按
`docs/guides/slice-checklist.md` 的档位执行。

## 后果

- 同机并发安装与同 id 竞争会在锁上串行化，降级检查与写入不再有 TOCTOU；
  状态丢失从“可能发生”变成“只有绕过锁或旧版本写者才会发生”。
- 不需要新依赖、新服务或新凭据；离线安装与本地写信任模型保持不变。
- 锁是目标目录级的粗粒度锁：不相关的包安装也会排队；长安装会让他人等待
  到超时，需要运维重试。
- 多副本问题没有被“解决”，只是被明确为单写者约束；真正的共享状态仍需
  单独的 Postgres 后端与 ADR/切片批准。
- 旧版本写者与恶意写者仍可绕过锁；状态损坏仍需人工修复；资产写入成功但
  状态写入失败仍不是事务。
- 新增锁文件与 meta 文件，以及两个锁错误码，增加少量运维与契约面。

## 备选方案

1. **(a) 保留文件状态，只文档化单写者约束，锁交给外部纪律或运维工具。**
   成本最低，但同机两个控制台请求或 CLI 与控制台并发仍会丢状态；平台不取
   锁，外部 `flock(1)` 之类的手段也无法覆盖所有调用方。否决为 v1 的唯一
   方案；其部署约束部分并入本 ADR。
2. **(b) 文件状态 + 每目标目录 stdlib 锁（推荐）。** 直接修复同机并发与
   TOCTOU，无新依赖，离线可用；不解决多副本。作为 v1 主方案。
3. **(c) 可插拔状态端口 + Postgres/Redis 后端。** 能真正支持多副本共享
   状态，但需要连接串、命名空间、迁移、故障模式与部署配置；Redis 的持久化
   与淘汰语义不适合作为降级状态的权威来源。Postgres 是唯一合理的候选，
   但应等用户明确需要多副本后再批准。v1 只保留端口接缝，不实现后端。
4. **(d) 从已安装文件派生状态，删除 `installed.json`。** CLI `<id>.json`
   有版本，但 `ConnectorSpec` 没有版本字段；templates/policies/evals 只能从
   文件名推断，id 与版本的解析不唯一；删除/重命名资产会丢状态；本地写者
   可伪造元数据。要可行必须给每类资产加版本元数据并迁移，超出本 ADR 范围。
   否决为 v1。
5. **引入 `portalocker` 等第三方锁库。** 能简化跨平台锁，但违反“无充分
   理由不加依赖”的偏好；stdlib 已能覆盖 POSIX/Windows 的本机锁，v1 不引入。
   若实现中发现 stdlib 无法覆盖目标平台，再单独评估。
6. **只加内存锁。** 只能串行化同一进程内的请求，跨进程（CLI 与控制台、
   两个控制台进程）仍丢状态。否决。
7. **在 `installed.json` 里加事务日志/版本号。** 需要新的状态格式、崩溃
   恢复与迁移；没有解决跨进程锁本身。后置。

## 用户确认记录（2026-12-13）

以下各项已由用户逐条确认，ADR 状态改为 **Accepted**：

1. **v1 方案**：接受“文件状态 + stdlib 每目标目录锁 + 单写者约束”，v1 不
   实现 Postgres/Redis 共享后端；只在代码内预留状态端口。
2. **失败方向**：接受锁超时/不支持锁时 fail-closed，不写任何文件；接受
   30 秒默认超时与新增 `market_lock_timeout`/`market_lock_unavailable`。
3. **单写者与多副本**：接受禁止多副本共享可写 `<target-dir>`；控制台安装
   只在单一管理副本或发布流水线执行，网关只读挂载安装目录。
4. **多写者检测**：接受 `state.meta.json` 只做审计/日志提示，不阻止安装，
   且只能检测共享目录上使用新版本的写者；不接受把它当安全边界。
5. **bundle 语义**：接受逐包加锁与非原子导入；中途失败保留已成功的包，
   并增加成功/失败汇总供运维重试。
6. **状态格式**：接受 `installed.json` 不变、状态键仍只有 id；旧/混合写者
   绕过锁作为迁移缺口记录。
7. **Postgres 后端**：本切片不实现；未来若需要多副本共享状态，再单独批准
   并另开 ADR/切片定义命名空间、迁移与故障语义。
8. **错误码与状态码**：接受第 6 节的新增映射（CLI 退出 1；控制台 409/503）。
9. **切片顺序与契约**：由 SLICE-392 一次性交付文件锁、最小状态端口接缝与
   多写者提示；docs-only 约束已并入同一契约更新。

## 残余风险

1. **旧版本/混合版本写者不取锁**：升级期间仍可能丢状态；平台无法强制旧
   版本遵守新锁。
2. **恶意本地写者**：能写目标目录的主体可篡改或删除 `installed.json`、
   锁文件或 meta，绕过锁与降级保护；与 ADR-0061 的本地写信任一致。
3. **多副本状态分叉**：独立目录之间不同步，降级保护只在本目录有效；平台
   不做自动复制或冲突合并。
4. **共享网络文件系统**：advisory lock 可能不可用或不可靠；v1 按不支持处理
   （fail-closed 或禁止部署），不承诺 NFS 语义。
5. **状态缺失**：文件不存在仍按空状态处理，较旧版本可直接安装；本 ADR 不
   引入“资产存在但状态缺失”的自动检查。
6. **资产与状态非原子**：资产写入成功、状态写入失败时可能留下不一致；没有
   跨文件事务或崩溃恢复日志。
7. **bundle 部分成功**：逐包导入不是事务；失败后已安装的包不会回滚。
8. **跨目录 id 冲突**：状态键只有 id，不同目录的同 id 包共享降级历史。
9. **锁粒度过粗**：同一目标目录的所有安装串行；长安装可能造成超时与重试
   风暴。
10. **撤销不随之改变**：撤销仍是安装侧控制，不自动停用或回滚已安装包；
    运行时撤销仍不在 v1 范围内。
11. **多写者检测不完整**：独立目录、旧版本写者与恶意写者无法可靠检测；
    meta 文件不是一致性证明。
