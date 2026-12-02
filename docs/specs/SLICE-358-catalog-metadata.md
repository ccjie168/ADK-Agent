# SLICE-358 工具目录元数据（FR-006）

状态: in_progress
风险级别: low（只读目录的加字段；不改执行语义）
档位: full
依据: 产品规格 FR-006「工具调用与目录」；架构复查要求目录含 schema/版本/Owner/超时/幂等

## 意图

FR-006 要求工具目录给出调用者做治理决策所需的元数据：输入 schema、版本、Owner、
超时与幂等。`ToolEntry` 已有数据分级、审批、风险、写标记与幂等声明，但缺输入 schema、
版本、Owner 与超时；`GET /api/tools` 甚至没有把已有的风险、写标记、幂等与委派模式
返回。本切片补齐 `ToolEntry` 的四个字段，并让目录接口返回全部治理元数据。

这些字段是声明式目录信息，不改变工具网关的执行语义：超时仍由连接器与调用方控制，
`input_schema` 只用于展示，不做运行时参数校验。

## 完成判据

- [ ] 目录文件接受 `input_schema`/`version`/`owner`/`timeout_seconds` 并原样读回 ->
  `test_catalog_entry_metadata_roundtrips`
- [ ] 非法值被拒：版本非法或超长、Owner 超长、超时 0 与 3601、schema 非对象或非有限
  浮点或序列化后超过 65536 字节、精确边界被接受 ->
  `test_catalog_entry_metadata_validation`
- [ ] 旧目录条目（无新字段）继续可读，默认 `version="1"`、`owner=""`、
  `timeout_seconds=None`、`input_schema=None` ->
  `test_catalog_entry_metadata_defaults_are_backward_compatible`
- [ ] 连接器条目带连接器超时，其余字段取默认 ->
  `test_connector_entry_carries_timeout_and_defaults`
- [ ] `GET /api/tools` 返回全部治理元数据（风险、写、幂等、委派、输入 schema、版本、
  Owner、超时）-> `test_api_tools_exposes_metadata`
- [ ] `--full` 门禁通过

## 反例

实现前 `ToolEntry` 禁止额外字段：带 `input_schema`/`version`/`owner`/`timeout_seconds`
的目录文件在切片前基线 `2693f36` 上校验失败（`ToolCatalogError`），连接器条目的
`timeout_seconds` 不存在，`/api/tools` 响应也缺这些键。实现后新用例转绿，旧目录用例
保持绿。

## 契约（如涉及对外接口）

- `docs/contracts/cli.md` 的 `--tool-catalog` 条目字段表补齐新旧字段。
- `docs/contracts/console.md` 的 `GET /api/tools` 示例与说明补齐返回字段。

## 5 问威胁建模

1. **数据**：管理员提供的目录 JSON 与连接器定义；不含业务正文。
2. **调用方**：目录发布者（管理员）与目录读取者（具备 `tools.read` 的角色）。
3. **信任边界**：目录是只读展示数据，不是执行授权；`input_schema` 不参与运行时
   校验，超时不约束执行。读取接口沿用既有能力与租户过滤。输入 schema 用序列化后
   64 KiB 上限约束，避免超大目录拖垮控制台响应。
4. **恶意输入最坏结果**：巨大的 schema 或超长 Owner 让响应变大；用 64 KiB、200 字符
   上限与字段校验拒绝。字段本身不改变授权或执行路径，伪造元数据只能误导读者，不能
   扩大权限。
5. **失败是否泄露信息**：校验失败只返回 `tool_catalog is invalid`，不回显字段值。

## 证据

- `docs/evidence/SLICE-358-catalog-metadata.txt`

