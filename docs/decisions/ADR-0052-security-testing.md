# ADR-0052 安全测试能力补齐：DAST、前端扫描与 Agent 对抗性回归

状态: Accepted   日期: 2026-11-29   签字: 用户（会话确认，2026-11-29）

## 背景

当前门禁已有 SAST（CodeQL Python + bandit）、依赖审计（pip-audit）、密钥扫描
（detect-secrets 与 baseline）、镜像漏洞（Trivy）与 SBOM。但对照「经 Cloudflare
把控制台暴露给手机、并支持多租户」的目标，还有四类空白。

1. 没有 DAST，也没有自动化的鉴权矩阵。HTTP 入口的「无 token、错租户、低权限角色、
   越权租户参数」组合主要靠 handler 单测与人工验证代理，覆盖不到中间件与路由顺序；
   运行中的响应头、Cookie 与信息泄露也没有任何扫描。
2. 前端没有 SAST 与依赖审计。CodeQL 只配了 `python`，CI 没有 `npm audit`，而
   `web/` 有一整套前端依赖。
3. Agent 专项威胁没有持续回归。提示注入、工具越权、连接器出网、跨租户数据带出
   只有个案用例与设计约束，没有对抗性套件。
4. 平台侧扫描不完整。Trivy 只扫镜像漏洞，不扫 k8s 清单与 Dockerfile 配置；密钥
   只扫当前工作树，不扫 git 历史；依赖升级靠手动。

## 决定

### 1. P0 动态鉴权矩阵与前端扫描进 CI

- 新增 `tests/security/test_authz_matrix.py`，用 TestClient 对控制台敏感路由做矩阵：
  匿名、错 token、只读角色、跨租户、管理员，逐条断言状态码与错误码。矩阵由路由
  清单驱动，新增路由漏登记时用例失败。这是业务逻辑层的动态测试，**不能用通用
  DAST 扫描器替代**。
- CI 的 CodeQL 增加 `javascript-typescript`，扫描 `web/src`。
- CI 增加 `npm audit --audit-level=high`，接受项写进带过期日的 `web/.npmignore.yaml`
  一类的允许清单，过期即失败。
- 隧道部署检查写进运维手册：非回环绑定必须有 bearer token 或 OIDC；`adk-agent demo`
  不得挂隧道。

### 2. P1 被动 DAST baseline（ZAP baseline）

- 新增一个独立的 nightly（或每周）CI job，用 OWASP ZAP 的 **baseline** 模式扫
  `adk-agent demo` 起的种子控制台：只做被动检查，不发主动攻击载荷、不写业务数据。
- 扫描对象固定为回环地址、演示数据与假密钥；报告作为 artifact 留存，不把请求内容
  发往第三方。
- 只对确定性规则设阻塞阈值（缺失安全响应头、Cookie 属性、信息泄露一类），扫描器
  自身抖动不阻塞合并；失败按 ADR-0023 分诊。
- ZAP 镜像按 digest 固定版本。**主动扫描（active scan）不在本 ADR 范围内**，触发
  条件是真正公网多租户上线或出现外部合规要求，届时另写 ADR。

### 3. P1 Agent 对抗性回归

- 新增 `tests/security/test_agent_abuse.py`，用进程内脚本模型（不新增模型通道）覆盖：
  提示注入诱导调用未授权工具、连接器路径越界、数据分级不允许的出网、跨租户读取、
  MCP 工具描述注入。
- 每条用例断言「拒绝且审计有记录」，不只看返回码。

### 4. P1 平台扫描补齐

- Trivy config 扫 `deploy/k8s/` 与 `Dockerfile`，HIGH/CRITICAL 失败。
- 开启 GitHub secret scanning 与 push protection；仓库内做一次历史扫描并留存证据，
  不把密钥哈希写进仓库。
- 依赖更新交给 Dependabot（pip、npm、github-actions、docker 四个生态），
  自动 PR 仍走完整门禁。

### 5. P2 解析器模糊测试

- 用 property-based 测试覆盖 `safe_join`、manifest 解析、OpenAPI 导入与凭据引用
  解析；新增 dev 依赖需在实现切片时锁定版本并进 `requirements/dev.lock`。

## 切片

1. **0052-1 鉴权矩阵与前端扫描**：矩阵用例、CodeQL JS/TS、`npm audit`、手册
   隧道检查。
2. **0052-2 Agent 对抗性回归**：脚本模型与五类滥用用例、审计断言。
3. **0052-3 平台扫描与依赖更新**：Trivy config、secret scanning 与历史扫描证据、
   Dependabot、property-based 测试。
4. **0052-4 被动 DAST baseline**：ZAP baseline 的 nightly job、种子环境、报告
   artifact、阻塞阈值与分诊说明。

实现顺序：等 ADR-0050（进行中）与 ADR-0051（待确认）交付后再开始（用户
2026-11-29 决定）。

## 后果

- CI 时间增加，预计每个 PR 多 2 到 4 分钟；CodeQL JS 与 Trivy config 可并行。
- 前端依赖与 k8s 清单的问题会在 PR 阶段暴露，而不是上线后。
- Agent 滥用用例把「设计约束」变成可回归的断言。
- 被动 DAST 提供一层运行时的响应头、Cookie 与信息泄露检查，但只覆盖通用问题，
  业务逻辑仍靠鉴权矩阵与对抗性用例。
- 新增 dev 依赖与 CI 工具（含 ZAP 镜像）需要维护版本、允许清单与分诊记录。

## 风险与回滚

- 风险：DAST 类用例不稳定。处理：矩阵用例只断言确定性的状态码与错误码，不依赖
  时序；外部扫描器只做 baseline，不阻塞在易抖动的规则上。
- 风险：`npm audit` 噪音大。处理：只拦 high/critical，允许清单带过期日。
- 风险：历史密钥扫描可能扫出旧泄露。处理：先出报告，按 ADR-0023 分诊；需要轮换的
  密钥由运维处理，不在本 ADR 内自动改历史。
- 风险：ZAP baseline 自身抖动或规则误报。处理：只在 nightly 跑，阻塞阈值限定为确定性
  规则，镜像按 digest 固定；误报进带过期日的允许清单。
- 回滚：每项都是独立的测试文件或 CI job，单独关闭不影响现有门禁入口。

## 替代方案

- **只做年度外部渗透**：没有回归能力，否决。
- **引入 SaaS DAST**：会把请求内容送到第三方，与本地优先的部署目标冲突，否决；
  需要时另行评估自托管方案。
- **全量主动扫描阻塞每个 PR**：会改状态、触发审批与配额，噪音与成本高，暂缓；
  触发条件写在决定 2。
- **把所有扫描都塞进 `check.py`**：会拖慢本地 `--fast`，否决；重扫描留在 CI。

## 与其他 ADR 的关系

- 延续 ADR-0023 的告警分诊规则与 ADR-0041 的控制台能力模型。
- 复用 ADR-0046 的 ADK 隔离墙与 ADR-0050 的演示/鉴权边界。
- 不改变 ADR-0031 的审计格式；滥用用例只消费现有事件。
