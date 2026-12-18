# ODP Core PRD v0.1

> 产品代号：**ODP Core**（Ontology Delivery Platform，最小可用版）  
> 文档状态：**Build-ready**，可直接作为 coding agent 的开发输入  
> 版本：v0.1  
> 日期：2026-10-25  
> 目标读者：产品经理、FDE、前端/后端工程师、SRE、任何参与实现的大模型或 coding agent  
> 关联文档：`palantir-l0-basic-plan.md`、`palantir-ui-reverse.md`、`odp-solution.md`、`schema/README.md`

---

## 0. 一页纸

### 0.1 产品是什么

ODP Core 是一个 **多租户 SaaS 的业务本体建模与执行平台**，让客户或 FDE 用一套 schema 定义：

- 业务对象（Object Type）与属性
- 对象之间的关系（Link Type）
- 可执行的动作（Action Type）
- 动作的参数、校验、权限、审批和副作用

同一份 schema 同时驱动：

- Web 管理界面
- 对象录入/编辑表单
- REST API
- MCP tools（供 AI agent 调用）
- 审批表单
- 审计事件
- 对象浏览器

### 0.2 MVP 必须跑通的闭环

```text
创建租户/项目
  → 定义对象、关系、动作
  → 校验并发布 schema
  → 手工录入对象，或 CSV 导入
  → 在对象浏览器中查询
  → 执行动作
  → 需要审批时进入审批箱
  → 写入对象、记录审计、写入 outbox
  → AI agent 通过 MCP 完成同样的查询与动作
```

### 0.3 MVP 不做什么

- 不做 Palantir Foundry 的完整复制，不做 Workshop/Quiver/Slate 级低代码应用搭建。
- 不做完整数据集成平台；MVP 数据入口是**手工表单 + CSV**，PostgreSQL 连接器放 P1。
- 不引入 Kafka、Iceberg、Trino、Temporal、图数据库；MVP 用 PostgreSQL + 进程内规则引擎 + 简单审批表。
- 不做任意用户代码/函数执行；动作规则只支持声明式原语。
- 不做 overlay 合并；MVP 用“模板克隆”，overlay 放 P1。
- 不做自动计费、SAML、SCIM、实时流、移动端、复杂多级审批。
- 不复制 Palantir 的界面、商标、文案或受保护实现。

### 0.4 成功标准

| 指标                  | MVP 目标   |
| ------------------- | -------- |
| 自助客户首次发布本体（TTFO）    | ≤ 30 分钟  |
| 首次执行动作              | ≤ 60 分钟  |
| schema 发布成功率        | ≥ 95%    |
| 动作执行成功率（排除业务校验失败）   | ≥ 99%    |
| 对象查询 p95（单类型 1 万对象） | ≤ 300 ms |
| 动作执行 p95            | ≤ 500 ms |
| MCP 工具调用成功率         | ≥ 98%    |
| 跨租户数据泄露             | 0        |
| MVP 可用性             | 99.5%    |

### 0.5 参考技术栈

| 层     | 选型                                                              |
| ----- | --------------------------------------------------------------- |
| Web   | Next.js 15 + TypeScript + Tailwind + shadcn/ui + TanStack Table |
| API   | Python 3.12 + FastAPI + Pydantic v2 + SQLAlchemy 2 + Alembic    |
| DB    | PostgreSQL 16（JSONB、pg_trgm、pgcrypto）                           |
| 队列    | PostgreSQL job queue（`FOR UPDATE SKIP LOCKED`）+ worker          |
| 对象存储  | S3 兼容（本地 MinIO）                                                 |
| Agent | Python MCP SDK，Streamable HTTP                                  |
| 规则    | CEL（`cel-python`），受限沙箱                                          |
| 认证    | 内置邮箱密码 + OIDC；JWT + API Key                                     |
| 可观测   | OpenTelemetry + Prometheus + Grafana + 结构化日志                    |
| 部署    | Docker Compose（本地）+ Helm（SaaS/K8s）                              |

> 参考栈是 v0.1 的默认实现。替换任何组件必须写 ADR，并保持 API、schema、MCP 契约不变。

### 0.6 如何使用本 PRD

- **产品/FDE**：读第 0–3 章，确认 MVP 边界和用户旅程；第 13.2 节是待拍板问题。
- **Coding agent**：先读第 0、2、4、7、8、11 章，再按 11.1 的里程碑逐个实现；每完成一个里程碑，用 11.5 的验收矩阵自测。
- **前端**：以第 5、6 章的页面和状态为准；所有 API 调用使用第 7 章生成的 client。
- **后端**：以第 4、7、8、9 章为准；所有写操作必须满足权限、事务、审计、幂等。
- **SRE**：以第 9、10 章为准；上线前完成第 14.F 的检查清单。
- **范围控制**：第 2.2 的 P1 功能默认不实现；任何新增需求先写 ADR，再决定是否进入 MVP。

---

## 1. 背景与目标

### 1.1 问题

FDE 在客户现场反复做同一件事：

1. 理解客户业务对象和关系。
2. 把理解写成表格、文档、代码或某个低代码平台里的配置。
3. 把对象关系接到数据和流程上。
4. 给业务人员一个能查、能改、能审批的界面。
5. 给 AI agent 一套可发现、可调用、可审计的工具。

现状的问题：

- 知识沉淀在文档和人的脑子里，换一个客户就要重做。
- schema、API、表单、权限、审计各写一遍，互相对不上。
- AI agent 直接操作数据库或内部 API，缺少契约、权限和审计。
- 客户自助建模门槛高，FDE 介入又缺少协作和交接机制。
- 平台越做越像“低代码大杂烩”，核心语义层反而没有沉淀。

### 1.2 产品定位

ODP Core 不是数据平台，也不是 BI 工具。它只做三件事：

1. **本体建模**：定义对象、关系、动作、约束。
2. **本体执行**：用同一份 schema 驱动录入表单、查询、动作、审批、审计和 agent 工具。
3. **本体交付**：让客户自助或 FDE 辅助完成建模，并把成果沉淀为可复用模板。

### 1.3 目标用户

| 角色           | 描述                   | 核心诉求              |
| ------------ | -------------------- | ----------------- |
| 客户业务建模者      | 业务分析师、运营负责人、流程 owner | 不写代码也能定义对象和动作     |
| 客户管理员        | IT/业务系统负责人           | 管成员、权限、API Key、审计 |
| 客户业务用户       | 运营、财务、供应链专员          | 查对象、执行动作、处理审批     |
| FDE          | 平台方的交付工程师            | 快速建模、导入数据、交接给客户   |
| AI agent 开发者 | 客户或 FDE 的 agent 构建者  | 发现工具、调用动作、拿到结构化错误 |
| SaaS 运维      | 平台方 SRE              | 部署、监控、备份、升级、排障    |

### 1.4 产品原则

1. **Schema as Code**：schema 可导出 YAML/JSON，可版本化、可 diff、可 review。
2. **Action as Contract**：动作定义一次，同时生成 UI 表单、REST 端点、MCP tool、审计事件。
3. **No Uncontrolled Write**：所有写入必须经过 action、系统数据录入 action 或 import；不允许裸 PATCH 绕过校验、权限和审计。手工录入表单由平台按 schema 生成，底层仍走系统 action。
4. **Tenant First**：所有查询默认带租户边界；跨租户只能通过显式、限时、审计的 support grant。
5. **Human in the Loop**：高风险动作必须审批；agent 不能绕过审批。
6. **Boring Infrastructure**：MVP 不追求组件数量，优先 PostgreSQL 单库和模块化单体。
7. **Agent Friendly**：结构化输入输出、幂等、明确错误码、可发现工具、无 raw SQL。
8. **Palantir-shaped, not Palantir-compatible**：借鉴原语和工作流，不复制界面和实现。
9. **FDE-led Delivery**：建模、视图与自动化由 FDE 用 schema/代码/模板完成并交付；客户只使用日常操作界面。**不投入面向客户的拖拽搭建器/傻瓜化自助配置**（2026-11-25 用户口径）。

### 1.5 非目标

- 不是通用低代码平台。
- 不是数据仓库/湖仓/ETL 平台。
- 不是完整 BPMN 工作流引擎。
- 不是图数据库或图分析产品。
- 不是 Palantir 的兼容替代品。
- 不在 MVP 阶段支持任意 Python/JavaScript 函数。

---

## 2. 范围

### 2.1 MVP 必须交付

| 模块       | 能力                                                                   |
| -------- | -------------------------------------------------------------------- |
| 租户与认证    | 注册、登录、OIDC、租户、成员、角色、邀请                                               |
| 项目管理     | 项目 CRUD、项目切换                                                         |
| 本体设计器    | Object Type、Property、Link Type、Action Type、Interface、Shared Property |
| 草稿与发布    | 单草稿、校验、diff、发布、版本历史、回滚                                               |
| 模板       | 内置零售/供应链模板；模板安装为项目草稿                                                 |
| 数据录入     | 手工新建/编辑/归档表单；CSV 上传、字段映射、预览、异步导入、错误报告、upsert                         |
| 对象浏览器    | 列表、搜索、筛选、排序、详情、关系、新建/编辑入口、审计时间线                                      |
| 动作运行时    | 参数校验、CEL 条件、声明式规则、权限、幂等、事务                                           |
| 审批       | 单步审批、quorum N、审批箱、通过/拒绝、禁止高风险自批                                      |
| 审计       | schema、数据、动作、成员、API Key、support grant 的不可变审计                         |
| Outbox   | 动作成功后写 outbox；事件查询 API；worker 重试                                     |
| REST API | OpenAPI 3.1、统一错误、分页、幂等、API Key                                       |
| MCP      | runtime profile + builder profile；工具发现、查询、执行、草稿编辑                    |
| FDE 支持   | 限时 support grant、草稿协作、客户发布                                           |
| SaaS 部署  | Docker Compose、Helm、迁移、健康检查、备份、监控                                    |
| 运维       | Runbook、告警、SLO、恢复演练                                                  |

### 2.2 P1（MVP 之后 1–2 个迭代）

> **状态校正（2026-11-25）**：原 P1 清单已全部落地或重新归类；当前权威状态见 §11.6 与 §11.7。下列 ✅ 为历史条目留存，便于追溯。

- ✅ PostgreSQL 数据源连接器（含 REST/CSV、剖析、增量、调度、血缘）。
- ✅ Agent 数据录入：`data:write` scope + MCP typed create/update tools。
- ✅ Webhook 订阅与 HMAC 签名（含投递日志/DLQ 与管理 UI，§9.82）。
- ✅ 对象批量动作（后端 + 对象浏览器多选 UI，§9.65）。
- ✅ 团队/组管理 UI 增强。
- ✅ 动作 dry-run / 影响预览（§9.78）+ 补偿发起 UI（§9.79）。
- ✅ 自主度阶梯 L0–L5、Agent 预算与自动降级（§9.86/§9.87）。
- ✅ 多级/串行审批、升级与委托（§9.75–§9.77）。
- ✅ SSO/SAML、SCIM、字段级脱敏（§9.89–§9.91）。
- ⬜ Overlay（L1 模板 + L2 租户扩展）：历史 P1/P2 分歧，现统一转入 §11.7 R4。
- ⬜ 自定义域名、多区域部署、计费与用量配额：商业化/非功能项，仍属 §11.6.4 的 P2，不在 §11.7 功能路线内。

### 2.3 P2 / 明确不做

> 2026-11-25 校正：把「完整 Workshop/Slate 级低代码」与「任意无沙箱代码」继续排除，但**受限函数层**与**元数据驱动的轻量视图/收件箱配置**不再被本条排除，已列入 §5.17 / §11.7 R2–R3。

- Iceberg/Trino/Kafka/Temporal 集成。
- 图数据库、图算法、图可视化编辑器。
- 任意无沙箱代码执行、自定义容器（**受限确定性函数层除外**，见 R2）。
- 完整 Workshop/Slate/Quiver 级低代码页面搭建、BI 报表、数据准备（**轻量 Object View/Inbox 配置除外**，见 R3）。
- 应用市场、模板交易。
- 移动端原生 App。
- 实时协同编辑。

### 2.4 关键假设

1. 首批客户能用手工表单补录少量数据，用 CSV 批量导入；两者都必须可用。
2. 单个项目对象量 ≤ 100 万，单对象类型 ≤ 10 万，PostgreSQL JSONB 足够。
3. 首批动作以声明式规则为主，不需要任意代码。
4. 客户愿意让高风险动作进入人工审批。
5. FDE 与客户共用同一套 UI，通过角色和 support grant 区分。
6. MVP 单区域部署即可，数据驻留放 P1。

### 2.5 v0.2 产品化能力评审（2026-11-19）

> 结论：后端闭环已达到 demo-complete，但「客户自己从登录走到第一个动作」的产品壳与最后一公里仍有断点。v0.2 不以新增运行时原语为目标，而是补齐入口、数据导入/导出、审计可见性、通知、开发者控制台与企业身份基线。详细矩阵与批次见 §11.6。

**评审方法**：逐条走查 §3.3 旅程 A–D 与 §3.2 Persona 权限表，对照实际路由、OpenAPI、MCP 工具、Web 组件与手册取证；只列用户可感知的断点，非功能项单独归入发布门槛。

**P0（阻断自助使用或损害演示可信度）**

1. **入口与导航**：`/w/{tenant}` 与 `/w/{tenant}/p/{project}` 均返回 404；没有租户首页/项目首页、项目切换器、待审批徽标；Settings 面包屑指向 404；登录后固定进入 onboarding；根 `/` 仍是 E1 时代的里程碑页面。**（2026-11-19 已交付，§9.67）**
2. **CSV 导入 UI**：只有 REST 端点；§5.7 要求的上传 → 对象类型 → 字段映射 → 预览 → insert/upsert → 异步任务 → 错误 CSV 下载没有 Web 入口。
3. **开发者控制台**：API Key 只有 API，没有创建/列表/撤销页面；OpenAPI 下载、MCP 配置片段、工具测试台、schema 导出、`llms.txt` 入口均缺；MCP `llms.txt` 仍写“API keys arrive in D9”并缺少写工具/语义检索。
4. **审计中心**：只有对象级时间线；没有租户级筛选/详情/导出，`auditor` 角色没有可视化入口。
5. **通知**：审批待办、动作失败、同步失败没有应用内通知或徽标（§5.16 MVP 明确要求）。**已交付（2026-11-22，§9.71）。**
6. **数据出口**：对象列表没有 CSV 导出；项目/租户导出缺失（§3.2 权限表已承诺“导出项目”）。**均已交付（§9.72 / §9.95）。**
7. **身份基线**：MFA、修改密码、OIDC 绑定 UI 缺失；租户 `timezone`/`locale` 已存储，但所有页面时间仍按 UTC 展示。**已交付（2026-11-21，§9.73；时区贯通全站）。**
8. **环境文案**：生产/登录模式下仍显示 “DEV MODE / 无登录 / Development context · no authentication”。**（2026-11-22 已交付，§9.74）**

**P1（治理闭环与企业采购）**：多级/串行审批、dry-run 影响预览、补偿操作 UI、Webhook 投递日志/DLQ、全局搜索、对象/动作类型详情与引用、FDE 待发布提案、模型配置与 token/成本、API/MCP 限流、SSO/SAML/SCIM、监控告警与备份自动化。**全部已交付（2026-11-24，§11.6.3）。**

**P2（规模化/商业化；2026-11-25 校正）**：计费与配额、自定义域名/多区域、Helm/HA、英文 i18n 与移动端适配。功能项 Overlay/行级权限转入 §11.7 R4，定时动作/自动化转入 R3。

---


## 3. 用户与场景

### 3.1 核心 Jobs-to-be-Done

| JTBD  | 说明                                      |
| ----- | --------------------------------------- |
| 建模    | 我要把业务里的对象、关系、动作说清楚，并且能被系统执行。            |
| 验证    | 我要知道 schema 是否合法、是否会破坏已有数据。             |
| 录入/导入 | 我要手工补录单个对象，也要能把客户现有 Excel/CSV 批量变成对象实例。 |
| 查询    | 我要按业务条件找到对象，并看到它的关系和历史。                 |
| 执行    | 我要在受控条件下修改业务状态，而不是直接改数据库。               |
| 审批    | 我要确保高风险动作有人复核。                          |
| 交接    | 我要把 FDE 建的模型交给客户自己维护。                   |
| Agent | 我要让 AI agent 发现并调用业务动作，且不越权。            |
| 运维    | 我要能部署、监控、备份、升级和排障。                      |

### 3.2 Persona 与权限

| 角色       | 租户角色                      | 典型权限                           |
| -------- | ------------------------- | ------------------------------ |
| Owner    | `owner`                   | 全部；删除租户；发布 schema              |
| Admin    | `admin`                   | 成员、API Key、项目、发布 schema        |
| Builder  | `builder`                 | 编辑草稿、手工录入、导入数据、执行动作、提交发布       |
| Operator | `operator`                | 查询对象、手工录入/编辑、执行动作、审批           |
| Viewer   | `viewer`                  | 只读对象、schema、审计摘要               |
| Auditor  | `auditor`                 | 只读审计、导出审计                      |
| FDE      | `builder` + support grant | 在授权范围内编辑草稿、手工录入、导入、查看审计；默认不能发布 |

> 角色是租户级；MVP 不做项目级自定义角色。动作级权限可以在 Action Type 中进一步收窄到角色或组。  
> 本文中的 `builder+` 指 owner/admin/builder；`operator+` 指 owner/admin/builder/operator；`viewer+` 指 owner/admin/builder/operator/viewer（不含 auditor）。

| 能力         | owner | admin | builder | operator | viewer | auditor |
| ---------- | ----- | ----- | ------- | -------- | ------ | ------- |
| 管理成员/组     | ✓     | ✓     |         |          |        |         |
| 创建/归档项目    | ✓     | ✓     | 创建      |          |        |         |
| 编辑 draft   | ✓     | ✓     | ✓       |          |        |         |
| 发布 schema  | ✓     | ✓     |         |          |        |         |
| 手工新建/编辑对象  | ✓     | ✓     | ✓       | ✓        |        |         |
| 归档对象       | ✓     | ✓     |         |          |        |         |
| 导入数据       | ✓     | ✓     | ✓       |          |        |         |
| 查看 schema  | ✓     | ✓     | ✓       | ✓        | ✓      | ✓       |
| 查询对象       | ✓     | ✓     | ✓       | ✓        | ✓      |         |
| 执行动作       | ✓     | ✓     | ✓       | ✓        |        |         |
| 审批         | ✓     | ✓     | 按角色/组   | 按角色/组    |        |         |
| 创建 API Key | ✓     | ✓     |         |          |        |         |
| 查看审计       | ✓     | ✓     |         |          |        | ✓       |
| 导出项目       | ✓     | ✓     |         |          |        |         |

> `riskTier` 为 `high`/`critical` 的 Object Type，手工新建/编辑收紧到 `builder+`；归档仍为 owner/admin。

### 3.3 核心用户旅程

#### 旅程 A：客户自助建模

1. 注册并创建租户。
2. 创建项目，选择“空白”或“零售/供应链模板”。
3. 在向导中创建第一个 Object Type，例如 `Supplier`。
4. 添加属性 `supplierId`、`name`、`riskTier`。
5. 创建 Link Type `Supplier supplied SKU`。
6. 创建 Action Type `ApproveSupplier`。
7. 校验 schema，查看 diff，发布 v1。
8. 先手工新建一个供应商验证表单，再上传 `suppliers.csv` 批量导入。
9. 在对象浏览器中搜索供应商、编辑字段。
10. 执行 `ApproveSupplier`，在审计中看到记录。
11. 创建 API Key，复制 MCP 配置，让 agent 查询供应商。

#### 旅程 B：FDE 辅助交付

1. FDE 收到客户邮件和样例 Excel。
2. 客户管理员创建 support grant，邀请 FDE 进入项目。
3. FDE 导入 YAML pack 或从模板开始，编辑草稿。
4. FDE 手工录入样例数据，并用 CSV 批量导入，验证对象、表单和动作。
5. FDE 提交“待客户发布”，附 change summary。
6. 客户 Owner 查看 diff，批准发布。
7. FDE 创建 API Key（或客户自己创建），配置 agent。
8. support grant 到期自动失效，客户继续维护。

#### 旅程 C：AI agent 执行动作

1. Agent 用 API Key 连接 MCP。
2. 调用 `list_object_types`，发现 `Refund`。
3. 调用 `describe_object_type`，拿到字段和主键。
4. 调用 `query_objects`，找到待审批退款。
5. 调用 `describe_action`，拿到 `ApproveRefund` 的参数 schema 和 MCP tool 名（默认 `approve_refund`）。
6. 调用 `approve_refund`，带 `idempotencyKey`。
7. 如果动作需要审批，返回 `pending_approval` 和 executionId。
8. 人工在审批箱通过后，agent 调用 `get_action_execution` 看到 `succeeded`。
9. Agent 调用 `list_audit_events` 核对写入。

#### 旅程 D：SaaS 运维

1. SRE 用 Helm 部署到 staging。
2. 运行迁移 Job。
3. 跑 smoke test：健康检查、登录、发布 schema、执行动作。
4. 观察 Grafana：API p95、5xx、队列深度、动作失败率。
5. 每周验证备份恢复。
6. 发布新版本：滚动更新，必要时回滚镜像和迁移。

---

## 4. 领域模型

### 4.1 本体原语

MVP 支持以下原语，字段定义以 `schema/odp-ontology-pack.schema.json` 为准：

| 原语                    | 说明                               | MVP                    |
| --------------------- | -------------------------------- | ---------------------- |
| `objectTypes`         | 业务对象，含主键、标题键、属性                  | 必须                     |
| `properties`          | 对象属性，含类型、必填、默认值、枚举               | 必须                     |
| `linkTypes`           | 对象关系，支持 1:1、1:N、N:1、M:N          | 必须                     |
| `actionTypes`         | 可执行动作，含参数、规则、权限、审批               | 必须                     |
| `interfaces`          | 对象的能力契约，声明一组属性；Object Type 可实现接口 | 必须（基础）                 |
| `sharedPropertyTypes` | 可复用属性定义                          | 必须（基础）                 |
| `projections`         | 对象/动作投影到 MCP/REST/form           | 必须（启停 + toolName/path） |
| `queries`             | 预置查询                             | P1                     |
| `function` 规则         | 任意函数                             | 不做                     |

### 4.2 Object Type 规则

- `apiName` 全局唯一，符合 `^[A-Za-z][A-Za-z0-9_]*$`。
- 必须声明 `pluralDisplayName` 和 `status`（`active`/`draft`/`deprecated`）。
- 必须有且只有一个 `primaryKey` 属性。
- 必须有 `titleKey` 属性，用于 UI 展示。
- 属性类型以 schema 的 `dataType.type` 为准。MVP UI 暴露：`string`、`integer`、`long`、`double`、`decimal`、`boolean`、`date`、`timestamp`、`json`、`enum`、`objectRef`、`shared`。`array`、`struct` 可导入/导出，UI 编辑放 P1。
- `objectRef` 必须声明 `objectType`；`shared` 必须声明 `sharedPropertyType`。
- 支持 `sensitive` 和 `classification`；`sensitive` 属性不得出现在结构化日志中，审计导出默认掩码。
- 必填属性在手工录入、导入和动作写入时必须校验。
- `projections.form: false` 且 `required: true` 的属性必须提供合法 `default`，否则发布校验失败；避免生成无法提交的表单。
- 对象实例不允许裸 PATCH；手工录入走平台生成的 `system:create:<ObjectType>` / `system:update:<ObjectType>` 动作，导入走 import job。
- 对象实例有单调递增的 `revision`；编辑必须带 `If-Match`/`expectedRevision`，冲突返回 `VERSION_CONFLICT`。

### 4.3 Link Type 规则

- 支持 `ONE_TO_ONE`、`ONE_TO_MANY`、`MANY_TO_ONE`、`MANY_TO_MANY`。
- 每条 link 有 `from` 和 `to`，包含对象类型和可选的外键属性。
- M:N 关系不要求外键，直接写 `object_links`。
- 1:N/M:N 的基数在动作和导入时校验。
- UI 不提供图编辑器；对象详情页展示关系列表和计数。

### 4.4 Action Type 规则

Action Type 由以下部分组成（示例与 `schema/odp-ontology-pack.schema.json` 对齐）：

```yaml
apiVersion: odp/v1alpha1
kind: OntologyPack
metadata:
  name: refund-approval
  version: 0.1.0
  layer: L1
spec:
  objectTypes:
    - apiName: Refund
      displayName: 退款
      pluralDisplayName: 退款单
      status: active
      primaryKey: refundId
      titleKey: refundNumber
      properties:
        - apiName: refundId
          displayName: 退款 ID
          dataType: { type: string }
          required: true
          unique: true
        - apiName: refundNumber
          displayName: 退款编号
          dataType: { type: string }
          required: true
        - apiName: status
          displayName: 状态
          dataType:
            type: enum
            values: [pending, approved, rejected]
          required: true
        - apiName: approvedAmount
          displayName: 批准金额
          dataType:
            type: decimal
            precision: 18
            scale: 2
  actionTypes:
    - apiName: ApproveRefund
      displayName: 审批退款
      description: 财务审批通过后，将退款状态改为 approved。
      status: active
      parameters:
        - name: refund
          displayName: 退款单
          dataType:
            type: objectRef
            objectType: Refund
          required: true
        - name: approvedAmount
          displayName: 批准金额
          dataType:
            type: decimal
            precision: 18
            scale: 2
          required: true
      rules:
        - type: modifyObject
          object: "$refund"
          assignments:
            status: approved
            approvedAmount: "$approvedAmount"
      submissionCriteria:
        - engine: cel
          expression: "refund.status == 'pending'"
          message: 只有待审批退款可以审批
          severity: error
      permissions:
        execute:
          roles: [finance-approver, admin]
      governance:
        riskTier: high
        autonomy:
          maxLevel: L3
          requiresHumanApproval: true
          approval:
            roles: [finance-approver]
            quorum: 1
            timeout: PT24H
      sideEffects:
        - type: event
          topic: refund.approved
          delivery: outbox
          idempotencyKey: "$refund.refundId:$action.id"
      audit:
        enabled: true
```


MVP 支持的规则原语：

| 规则 | 说明 |
|---|---|
| `createObject` | 创建对象；可指定主键 |
| `modifyObject` | 修改对象属性 |
| `deleteObject` | 软删除对象 |
| `createLink` | 创建关系 |
| `deleteLink` | 删除关系 |

副作用不通过 rule 表达，写在 `sideEffects`。MVP 仅执行 `type: event` + `delivery: outbox`；`webhook`/`notification` 只记录、不投递（P1）。

限制：MVP 每个 Action Type 最多一个 target `objectRef`。需要两个对象引用的动作（转账、合并、转移）放 P1，或用一个目标对象 + 业务字段表达。

不支持 `function`、`httpCall`、`script`。遇到未支持规则，发布校验直接失败。

#### 4.4.1 系统数据录入动作

为了支持手工录入，平台为每个 `active` Object Type 生成三个 **系统动作**：

| 动作 | 用途 | 默认权限 |
|---|---|---|
| `system:create:<ObjectType>` | 新建对象 | `operator+`（高风险 `builder+`） |
| `system:update:<ObjectType>` | 修改对象属性 | `operator+`（高风险 `builder+`） |
| `system:archive:<ObjectType>` | 软删除/归档对象 | `owner`/`admin` |

> 高风险指 Object Type 的 `governance.riskTier` 为 `high`/`critical`。未声明时按 `medium` 处理。

规则：

- 系统动作在发布时生成，不写入 `actionTypes`，不可在 schema 中编辑或删除。
- 系统动作与普通动作共用执行、权限、事务、审计、outbox、幂等逻辑；区别是参数由平台生成，执行内置 create/update/archive 原子操作，不运行用户声明的 rules/CEL。
- Create 参数 = 所有 `projections.form != false` 的可写属性（主键无默认值时包含主键）；Update 参数 = 除主键外的可见属性 + `expectedRevision`；Archive 参数 = `expectedRevision` + 可选 `reason`。`expectedRevision` 来自 `If-Match`，不放在请求 body。
- `projections.form: false` 的属性不出现在表单，系统动作也拒绝修改；缺省视为 `true`。业务状态字段应通过此开关或业务动作管理。
- 手工录入是数据维护通道，不执行 Action Type 的 criteria/rules，也不替代业务动作；high/critical 对象默认只允许 `builder+` 手工新建/编辑。
- 需要由业务规则保护的状态字段，必须设 `projections.form: false`，通过动作修改；否则手工编辑可以改这些字段（仍会记审计）。
- 系统动作默认不审批；高风险对象的手工修改审批放 P1。
- 审计事件：`object.created`、`object.updated`、`object.archived`。
- Outbox 主题同名；idempotencyKey 使用 `<objectType>:<primaryKey>:<revision>`。
- 系统动作**不暴露给 MCP runtime**；只通过 Web 表单和 REST 数据录入端点调用。数据录入端点只接受人类 JWT，API Key/MCP 调用返回 `HUMAN_SESSION_REQUIRED`；Agent 写入数据放 P1（需要单独 scope）。
- REST 端点见 7.3：`POST /objects/{object_type}`、`PATCH /objects/{object_type}/{primary_key}`、`DELETE /objects/{object_type}/{primary_key}`。
- 手工表单由已发布 schema 生成；MVP 不支持自定义表单布局，批量编辑放 P1。

例如，退款状态只允许业务动作修改，不允许手工改：

```yaml
- apiName: status
  displayName: 状态
  dataType:
    type: enum
    values: [pending, approved, rejected]
  required: true
  default: pending
  projections:
    form: false
```

### 4.5 动作执行语义

1. **认证**：用户 JWT 或 API Key。
2. **租户/项目边界**：从 token 或 key 解析，不接受请求体指定租户。
3. **动作存在性**：必须是当前已发布 schema 中的 Action Type，或平台生成的 `system:create/update/archive` 动作。
4. **参数校验**：JSON Schema + 类型转换 + 必填；系统动作额外校验 `If-Match`/`expectedRevision`。
5. **目标对象解析**：动作最多有一个 `objectRef` 参数作为目标；按该参数的 `primaryKey` 解析对象。无 `objectRef` 参数的动作是全局动作。系统动作的目标由路径 `{primary_key}` 解析。目标不存在返回 `OBJECT_NOT_FOUND`。
6. **权限**：调用者角色/组必须命中 `permissions.execute`。
7. **提交条件**：CEL 逐条求值；失败返回 `ACTION_CRITERION_FAILED`。CEL 上下文：每个参数名直接作为变量（`objectRef` 参数解析为对象），并提供 `user`、`now`、`action`。
8. **审批判断**：若 `governance.autonomy.requiresHumanApproval` 为 true，创建 `pending_approval`，不写业务数据。
9. **事务执行**：审批通过后，开启事务，按顺序执行规则；系统数据录入动作执行内置原子写入。
10. **审计**：每个被修改对象写 before/after。
11. **Outbox**：事务内写 outbox，提交后由 worker 处理。
12. **返回**：executionId、status、result、auditEventIds。

### 4.6 幂等

- `POST /actions/{actionType}/execute` 必须带 `Idempotency-Key`；手工新建/编辑/归档同样必须带。
- 唯一约束：`(tenant_id, project_id, action_type, idempotency_key)`。
- 相同 key 重试：
  - 已成功：返回原结果。
  - 待审批：返回原 execution。
  - 失败：返回原失败结果，不重复执行。
- 幂等查找必须发生在对象 `revision` 校验之前：同一 key 重试时，即使对象 revision 已推进，也返回原执行结果。
- 每个动作对应的 MCP tool 同样要求 `idempotencyKey`。

### 4.7 版本模型

- 每个项目同一时间只有 **一个 draft**。
- draft 有单调递增的 `revision`；写入必须带 `expectedRevision` 或 `If-Match`，冲突返回 `VERSION_CONFLICT`。
- 状态：`draft` → `published` → `archived`；`published` 不可修改，`archived` 只读保留。
- 发布后，draft 变为 `published`，系统自动从该版本复制出新的 draft。
- 回滚 = 从历史版本复制出一个新 draft，再发布。
- diff 以“当前 draft vs 当前 published”为主，也支持任意两个版本。
- 破坏性变更规则：
  - 删除属性、修改属性类型、修改主键：若该对象类型已有实例，禁止发布。
  - 新增必填属性：必须提供默认值，或该对象类型无实例。
  - 删除对象类型/关系/动作：若被引用或已有实例，禁止发布。
- 发布时写审计事件，记录 diff 摘要和操作者。

### 4.8 租户与权限

- 所有租户级表带 `tenant_id`。
- 所有项目级表带 `tenant_id` + `project_id`。
- Repository 层统一注入租户过滤；集成测试必须覆盖跨租户访问。
- API Key 绑定 `tenant_id` + 可选 `project_id` + scopes。
- MCP 连接绑定 API Key，不能切换租户。
- support grant 是唯一的跨租户入口，必须显式创建、限时、审计。

### 4.9 审计与 Outbox

**审计事件**（append-only）：

- `schema.draft_created`
- `schema.draft_updated`
- `schema.published`
- `schema.rollback_started`
- `object.created`
- `object.updated`
- `object.archived`
- `object.imported`
- `action.requested`
- `action.approved`
- `action.rejected`
- `action.succeeded`
- `action.failed`
- `member.invited`
- `member.role_changed`
- `api_key.created`
- `api_key.revoked`
- `support_grant.created`
- `support_grant.revoked`
- `mcp.tool_called`
- `mcp.tool_failed`

审计字段：`tenant_id`、`project_id`、`actor_type`、`actor_id`、`event_type`、`resource_type`、`resource_id`、`before`、`after`、`metadata`、`ip`、`user_agent`、`created_at`。

系统数据录入在 `action_executions` 中记录 `action_type=system:create/update/archive:*`，并写 `object.created/updated/archived` 审计；不重复写 `action.*` 事件。

**Outbox**：

- 动作事务内写入 `outbox_events`。
- worker 用 `FOR UPDATE SKIP LOCKED` 拉取。
- 状态：`pending` → `sent` / `failed` → `dead`。
- MVP 只提供事件查询 API；webhook 投递放 P1。
- 重试策略：指数退避，最多 8 次，之后 dead。

### 4.10 ERD

```text
tenants 1 ── * memberships * ── 1 users
users 1 ── * user_identities
users 1 ── * sessions
tenants 1 ── * invitations
tenants 1 ── * projects
tenants 1 ── * groups 1 ── * group_members
tenants 1 ── * api_keys
tenants 1 ── * support_grants
ontology_templates (system-level)
projects 1 ── * ontology_versions
ontology_versions 1 ── * object_types_index
ontology_versions 1 ── * link_types_index
ontology_versions 1 ── * action_types_index
projects 1 ── * objects
objects 1 ── * object_links
projects 1 ── * import_jobs
projects 1 ── * action_executions
action_executions 1 ── * action_approvals
action_approvals 1 ── * action_approval_votes
tenants 1 ── * audit_events
tenants 1 ── * outbox_events
```

### 4.11 数据字典

| 表 | 关键字段 | 说明 |
|---|---|---|
| `tenants` | `id`, `name`, `slug`, `status` | 租户 |
| `users` | `id`, `email`, `password_hash`, `name`, `status` | 用户；OIDC 用户可为空密码 |
| `user_identities` | `id`, `user_id`, `provider`, `subject` | OIDC 身份绑定 |
| `invitations` | `id`, `tenant_id`, `email`, `role`, `token_hash`, `expires_at`, `accepted_at` | 成员邀请 |
| `auth_tokens` | `id`, `user_id`, `type`, `token_hash`, `expires_at`, `used_at` | 邮箱验证/重置密码 |
| `sessions` | `id`, `user_id`, `refresh_token_hash`, `expires_at`, `revoked_at` | 会话/refresh token |
| `memberships` | `tenant_id`, `user_id`, `role` | 租户成员 |
| `groups` | `id`, `tenant_id`, `name` | 审批/权限组 |
| `group_members` | `group_id`, `user_id` | 组成员 |
| `projects` | `id`, `tenant_id`, `name`, `slug` | 项目 |
| `ontology_templates` | `id`, `name`, `version`, `industry`, `schema_json`, `status` | 系统模板 |
| `ontology_versions` | `id`, `project_id`, `version`, `revision`, `status`, `schema_json`, `change_summary` | schema 版本，source of truth |
| `object_types_index` | `version_id`, `api_name`, `primary_key`, `title_key`, `config_json` | 查询索引，非 source of truth |
| `link_types_index` | `version_id`, `api_name`, `from_type`, `to_type`, `cardinality` | 查询索引 |
| `action_types_index` | `version_id`, `api_name`, `target_object_type`, `config_json` | 查询索引；目标类型由 `objectRef` 参数推导 |
| `objects` | `id`, `tenant_id`, `project_id`, `object_type`, `primary_key`, `title`, `data`, `revision`, `deleted_at` | 对象实例；`revision` 用于编辑乐观锁 |
| `object_links` | `id`, `tenant_id`, `project_id`, `link_type`, `from_object_id`, `to_object_id` | 关系实例 |
| `data_sources` | `id`, `tenant_id`, `project_id`, `type`, `config_encrypted` | CSV 源；P1 Postgres |
| `import_jobs` | `id`, `project_id`, `object_type`, `status`, `stats`, `error_report` | 导入任务 |
| `action_executions` | `id`, `project_id`, `action_type`, `actor`, `idempotency_key`, `status`, `input`, `result`, `error` | 动作执行 |
| `action_approvals` | `id`, `execution_id`, `status`, `required_roles`, `required_groups`, `quorum`, `approval_count` | 审批单；规则快照 |
| `action_approval_votes` | `id`, `approval_id`, `user_id`, `decision`, `comment` | 审批票 |
| `outbox_events` | `id`, `tenant_id`, `project_id`, `topic`, `payload`, `status`, `attempts`, `idempotency_key` | 事务性事件 |
| `audit_events` | `id`, `tenant_id`, `event_type`, `resource`, `before`, `after` | 不可变审计 |
| `api_keys` | `id`, `tenant_id`, `project_id?`, `profile`, `prefix`, `key_hash`, `scopes`, `expires_at` | API Key；profile=`runtime`/`builder` |
| `support_grants` | `id`, `tenant_id`, `project_id`, `grantee_user_id`, `scopes`, `expires_at` | FDE 限时访问 |
| `job_queue` | `id`, `type`, `payload`, `status`, `available_at`, `locked_by` | 后台任务 |

关键索引：

- `objects (tenant_id, project_id, object_type)`
- `objects (tenant_id, project_id, object_type, primary_key) WHERE deleted_at IS NULL` 唯一
- `objects USING GIN (data)`
- `objects USING GIN (title gin_trgm_ops)`
- `object_links (tenant_id, project_id, link_type, from_object_id)`
- `object_links (tenant_id, project_id, link_type, to_object_id)`
- `object_links (tenant_id, project_id, link_type, from_object_id, to_object_id) WHERE deleted_at IS NULL` 唯一
- `action_executions (tenant_id, project_id, created_at DESC)`
- `action_executions (tenant_id, project_id, action_type, idempotency_key)` 唯一
- `action_approval_votes (approval_id, user_id)` 唯一
- `audit_events (tenant_id, project_id, created_at DESC)`
- `outbox_events (status, available_at)`
- `outbox_events (tenant_id, project_id, idempotency_key)` 唯一
- `job_queue (status, available_at)`

---

## 5. 功能需求

### 5.1 注册、登录与 Onboarding

**用户故事**：作为新客户，我可以在 10 分钟内创建租户、项目和第一个对象类型。

**要求**：

- 支持邮箱 + 密码注册；密码最少 12 位；Argon2id 哈希。
- 支持 OIDC 登录（Google/Microsoft/Keycloak），配置由环境变量提供。
- 注册后创建用户、租户、默认项目，角色为 `owner`。
- 邮箱验证；未验证用户只能访问 onboarding。
- Onboarding 向导 4 步：
  1. 租户名称与 slug。
  2. 创建项目（名称、模板：空白/零售供应链）。
  3. 创建第一个 Object Type（名称、主键、标题键、2 个属性）。
  4. 完成页：去导入数据 / 去创建动作 / 查看 MCP 配置。
- 支持邀请成员；邀请链接 7 天有效。

**验收**：

- 新用户注册后自动进入 onboarding，不出现空仪表盘。
- 重复邮箱返回 `EMAIL_ALREADY_EXISTS`。
- OIDC 用户首次登录自动创建用户并绑定 identity。
- 未验证邮箱不能创建 API Key。

### 5.2 租户、成员与组

**要求**：

- 租户有 `name`、`slug`、`status`、`timezone`、`locale`。
- 成员角色：`owner`、`admin`、`builder`、`operator`、`viewer`、`auditor`。
- 至少保留一个 owner；owner 不能移除自己。
- 支持创建组（`groups`）和组成员，用于动作权限与审批。
- 成员列表显示角色、状态、最后活跃时间。
- 角色变更立即生效；写审计。
- MVP 不做项目级角色；项目继承租户角色。

**验收**：

- viewer 不能调用任何写 API。
- builder 不能管理成员和 API Key。
- 非成员访问租户资源返回 404，不泄露存在性。
- 移除成员后，其 refresh token 失效。

### 5.3 项目

**要求**：

- 项目是 schema、数据、动作、审计的隔离单元。
- 项目字段：`name`、`slug`、`description`、`template_source`。
- 支持创建、重命名、归档；归档后只读。
- 项目切换器位于顶部导航。
- 每个租户 MVP 最多 10 个项目（可配置）。


**验收**：

- 归档项目不能发布 schema 或执行动作。
- 跨项目对象/动作不能互相引用。
- 项目 slug 在租户内唯一。

### 5.4 本体设计器

**要求**：

- 左侧导航：Objects、Links、Actions、Interfaces、Shared Properties、Data、Audit。
- Object Type 列表：名称、apiName、属性数、动作数、实例数、最近修改。
- Object Type 详情页 Tab：
  - Overview：显示名、描述、主键、标题键、图标、颜色。
  - Properties：表格编辑；支持必填、默认值、枚举、`objectRef`、`shared`。
  - Links：出边/入边关系。
  - Actions：以该对象类型为 `objectRef` 目标参数的动作。
  - Data：实例数、最近导入。
  - Usage：被哪些动作/接口引用。
- 新建 Object Type 使用向导：基本信息 → 属性 → 主键/标题键 → 可选默认动作 → 保存草稿。
- Property 编辑支持拖拽排序；apiName 创建后不可改。
- Link Type 编辑：from/to、基数、外键属性、显示名。
- Action Type 编辑分 Tab：
  - Basics：apiName、displayName、描述、目标对象（由唯一 `objectRef` 参数推导）；接口在 Object Type 上声明。
  - Parameters：参数表格；可标记 `objectRef` 目标参数。
  - Rules：声明式规则列表。
  - Criteria：CEL 表达式与错误文案。
  - Permissions：角色/组。
  - Governance：`riskTier`、`autonomy.maxLevel`、`autonomy.requiresHumanApproval`、审批角色/组、quorum、timeout。高风险/严重风险动作固定禁止自批，MVP 不提供 per-action 开关。
  - Side Effects：`type`、`topic`、`delivery`、`idempotencyKey`。
  - Projections：MCP `toolName`/启停、REST `path`、form layout。
  - Test：用样例对象和参数试运行（只校验，不写库）。
- Interfaces、Shared Properties 在 draft schema 内编辑；MVP 不提供独立 CRUD 端点。
- 所有编辑写 draft，不直接影响生产。
- 提供 YAML/JSON 导入导出。
- 提供“复制 apiName”“查看引用”“删除前检查引用”。

**验收**：

- 删除被动作引用的属性时，校验失败并指出引用位置。
- 修改主键时，若对象类型有实例，校验失败。
- Action Type 的 `permissions.execute` 为空时，不能保存。
- 高风险动作（`riskTier` 为 `high`/`critical`）必须开启 `audit.enabled`。
- 设计器刷新页面后草稿不丢。

### 5.5 校验、Diff 与发布

**要求**：

- 校验分两层：
  1. JSON Schema 校验（结构）。
  2. 语义校验（唯一性、引用、主键、FK、动作、权限、审批、CEL 语法）。
- 校验结果返回 `errors[]` 和 `warnings[]`，含路径、代码、文案、修复建议。
- Diff 显示 added/removed/changed，按对象类型/关系/动作分组。
- 每个 Action Type 最多有一个 `objectRef` 参数作为目标对象，且目标参数必须 `multiple: false`；多于一个校验失败；没有则为全局动作。
- Object Type 实现接口时，必须包含接口的全部属性，且 `dataType` 兼容；缺失或不兼容校验失败。
- `shared` 必须引用存在的 Shared Property Type；`objectRef` 必须引用存在的 Object Type；`array`/`struct` 递归校验。
- Link Type 的 from/to 必须存在；声明外键时，外键属性必须存在且类型匹配；基数与唯一性约束一致。
- Action Type 的规则引用对象/关系必须存在；assignments 的属性必须存在且类型兼容；CEL 表达式必须可解析。
- 启用的 MCP `toolName` 必须唯一；启用的 REST `path` 必须唯一；动作的 `permissions.execute` 不能为空。
- `riskTier` 为 `high`/`critical` 的动作必须 `audit.enabled: true`。
- 同一动作的 `sideEffects[].idempotencyKey` 必须唯一；缺失时发布校验失败。
- 发布前必须通过校验。
- 破坏性变更：
  - 有实例时禁止删除/改类型/改主键。
  - 新增必填属性必须有默认值或对象类型无实例。
  - 删除被引用对象/动作/关系时禁止。
- 发布操作需要 `owner` 或 `admin`；FDE 只能提交待发布。
- 发布后生成新版本号（整数递增），写审计，刷新索引表。
- 版本历史支持查看、diff、导出、回滚（回滚生成新 draft）。
- 发布使用数据库事务；失败不留下半发布状态。

**验收**：

- 校验失败时发布按钮禁用，API 返回 `ONTOLOGY_INVALID`。
- 发布后对象浏览器立即可见新属性（旧对象缺失字段显示空）。
- 回滚后新 draft 内容与目标版本一致。
- 并发发布同一项目时，只有一个成功，另一个返回 `VERSION_CONFLICT`。

### 5.6 模板

**要求**：

- 内置模板：`retail-supply-chain`，来自 `schema/examples/retail-supply-chain.pack.yaml`。
- 模板安装 = 把 pack 复制为项目 draft；不是 overlay。
- 安装时检查 apiName 冲突；冲突则要求用户选择“跳过冲突项”或“取消”。
- 模板页面显示对象数、关系数、动作数、版本。
- FDE 可以上传 YAML pack 作为模板安装。
- P1 才支持 overlay 和模板升级。

**验收**：

- 安装模板后 draft 可校验、可发布。
- 模板中的占位角色（如 `finance-approver`）在发布前必须由租户绑定到实际组/角色，否则 warning。
- 模板安装不覆盖已有 draft，除非用户确认。

### 5.7 数据录入：手工表单与 CSV 导入

#### 手工录入

**用户故事**：作为运营/业务用户，我不想为了改一条数据去写 CSV，我要在页面上直接新建、编辑、归档对象。

**要求**：

- 对象列表页有“新建”按钮；对象详情页有“编辑”“归档”按钮。
- 表单由当前已发布 schema 生成，支持 MVP 数据类型：string、integer、long、double、decimal、boolean、date、timestamp、json、enum、objectRef、shared。
- `projections.form: false` 的属性不显示、不可提交；试图通过 API 修改返回 422。
- `projections.form: false` 的必填属性必须有合法 `default`，否则发布被阻止。
- `array` 和非 shared 的 `struct` 属性不渲染；它们通过 CSV 或动作写入。若必填且无 `default`，该 Object Type 只能通过 CSV/动作创建。
- Create 表单：
  - 主键无默认值时显示主键输入；有默认值时隐藏并自动生成。
  - 显示标题键和全部必填属性。
  - 可选属性折叠在“更多字段”区域。
  - enum 用下拉，boolean 用开关，date/timestamp 用日期选择器，objectRef 用对象选择器，shared struct 展开子字段。
- Edit 表单：
  - 主键只读；只允许修改可写属性。
  - PATCH 只提交改动字段；服务端与现有对象合并后做完整校验。
  - 打开时记录 `revision`；保存时带 `If-Match`/`expectedRevision`。
  - 冲突时提示“数据已被其他人修改”，展示最新值和当前输入，允许刷新后重试。
- 保存前做前端 + 后端双重校验；错误定位到字段。
- 保存走系统动作 `system:create:<ObjectType>` / `system:update:<ObjectType>`，不是裸 PATCH。
- 保存后按 `titleKey` 重新计算对象 `title`。
- 新建/编辑/归档都带 `Idempotency-Key`；编辑和归档还带 `If-Match`。
- 权限：
  - 新建/编辑：`operator+`，仅人类 JWT；API Key 调用返回 403。
  - `riskTier` 为 `high`/`critical` 的对象：新建/编辑收紧为 `builder+`。
  - 归档：`owner`/`admin`，二次确认，软删除。
- 每次保存写审计（`object.created` / `object.updated` / `object.archived`）和 outbox 事件。
- 未保存离开页面时提示。
- “保存并继续新建”保留上一次的非主键字段（可选）。
- MVP 不做自定义表单布局、批量编辑、行内编辑。
- 系统动作不暴露给 MCP；REST 端点见 7.3。

**验收**：

- 新建一个对象后立即出现在对象列表和对象详情。
- 必填缺失、类型错误、枚举非法、主键重复均被拦截，字段级提示。
- `projections.form: false` 的属性不出现在表单，API 提交被 422 拒绝。
- high/critical 对象对 operator 隐藏新建/编辑入口，API 返回 403。
- 两个用户同时编辑同一对象，后保存者收到 `VERSION_CONFLICT`，数据不被覆盖。
- viewer 看不到新建/编辑按钮；auditor 不能访问表单。
- 归档后默认列表不显示，审计可查。
- 相同 `Idempotency-Key` 重试新建/编辑返回原结果，不重复写审计/outbox。
- 手工录入和 CSV 导入写入同一张对象表、同一套审计。

#### CSV 导入

**要求**：

- 支持 `.csv`，UTF-8，逗号分隔；最大 100 MB / 100,000 行。
- 流程：上传 → 选择 Object Type → 字段映射 → 预览 10 行 → 选择 insert/upsert → 提交异步任务。
- 必填字段、类型、枚举、唯一主键校验。
- 错误报告：行号、列名、错误码、原始值；可下载 CSV。
- 部分成功：`partial` 状态；成功行保留，失败行报告。
- upsert 以主键匹配；更新时写审计（`object.imported`，含 before/after 摘要），并按 `titleKey` 重算 title。
- 导入完成后可选“重建关系”：根据 reference 属性生成 `object_links`。
- 导入文件存 S3/MinIO；任务完成后保留 7 天。
- 导入任务可取消。
- 任务状态：`queued` → `running` → `succeeded` / `partial` / `failed` / `cancelled`。

**验收**：

- 100,000 行导入在 5 分钟内完成（本地基准）。
- 主键重复且 insert 模式返回行级错误。
- 错误报告行号与原始 CSV 一致。
- 导入不会绕过必填/类型校验。
- 跨租户项目不能读取导入文件。

### 5.8 对象浏览器

**要求**：

- 对象列表：标题键 + 最多 5 个配置列；支持列显隐；顶部有“新建”按钮。
- 搜索：标题/主键模糊搜索（pg_trgm）。
- 筛选：按属性 `eq/neq/in/contains/gt/lt`；最多 5 个条件。
- 排序：最多 2 个字段。
- 分页：`limit`（默认 50，最大 200）+ `offset`。
- 对象详情：
  - 属性分组展示。
  - 出边/入边关系，按 Link Type 分组，显示数量。
  - 可用动作列表；点击打开动作表单。
  - 审计时间线（最近 50 条）。
- 对象详情提供“编辑”“归档”入口；编辑走系统数据录入 action，不做任意字段裸改。
- 复杂状态变更仍通过业务 Action Type 完成。
- 空状态引导手工新建或 CSV 导入。
- URL 可分享，保留筛选条件。

**验收**：

- 查询只返回当前租户/项目数据。
- 无效筛选字段返回 `INVALID_FILTER`，不执行 SQL。
- 对象详情不存在返回 404。
- 手工新建/编辑后列表和详情立即可见。
- 并发编辑返回 `VERSION_CONFLICT`，不覆盖他人修改。
- 删除对象（软删除）后默认列表不显示。
- 关系计数与 `object_links` 一致。

### 5.9 动作运行时

**要求**：

- 动作可从 Web、REST、MCP 三处执行，语义一致。
- 系统数据录入动作只从 Web/REST 执行，不走 MCP；其余执行语义与普通动作一致。
- 输入参数由 JSON Schema 生成表单和 API 校验。
- 目标对象由动作中唯一的 `objectRef` 参数确定；无 `objectRef` 的动作是全局动作。
- 执行前展示：
  - 目标对象摘要。
  - 参数表单。
  - 将触发的规则摘要。
  - 审批要求。
- 提交后返回 executionId；同步执行成功则直接返回结果。
- 需要审批时返回 `pending_approval`，不修改业务数据。
- 事务内完成规则、对象写入、审计、outbox。
- 失败回滚，记录 `error`，状态 `failed`。
- 支持 `Idempotency-Key`。
- 支持 `test` 模式（校验 + 只读影响预览：对象字段 diff、关系变化、副作用解析；不写库），见 §9.78。
- 执行状态机：
  - 无审批：`pending` → `running` → `succeeded` / `failed`
  - 有审批：`pending_approval` → `approved` → `running` → `succeeded` / `failed`
  - 审批分支：`pending_approval` → `rejected` / `cancelled`

**验收**：

- 同一幂等键重复提交只产生一条 execution。
- 参数类型错误返回 `ACTION_VALIDATION_FAILED`，含字段路径。
- CEL 条件失败返回 `ACTION_CRITERION_FAILED`，含失败表达式。
- 无权限返回 403 `ACTION_PERMISSION_DENIED`。
- 事务失败时对象、审计、outbox 均无残留。
- 动作成功后每条 `sideEffect` 有且仅有一条对应 outbox 事件。

### 5.10 审批

**要求**：

- 动作通过 `governance.autonomy.requiresHumanApproval` 开启审批，并配置审批角色/组、quorum、timeout。
- 审批箱显示当前用户有权处理的待审批项。
- 审批详情显示：动作、对象、参数、before/after 预览、申请人、风险等级、审批规则。
- 通过/拒绝必须填写 comment（拒绝必填，通过可选）。
- quorum N：收集 N 张 approve 后执行；任一 reject 立即拒绝。
- P1-1a：`approval.stages[]` 支持多级串行；上一级 quorum 达成后进入下一级（通知 + 审计），全部通过才执行；每级独立超时，按当前级窗口自动取消。
- P1-1c：operator+ 成员可为指定时间窗设置审批代理人；审批箱/通知按代理人解析，代理投票与审计记录 `delegatedFrom`，撤销或到期即时失权。
- 高风险/严重风险动作固定禁止自批：申请人不能审批自己的请求。MVP 不提供 per-action 开关。
- 审批操作写审计；审批人不能修改参数。
- 审批单状态：`pending` → `approved` / `rejected` / `cancelled`。
- 审批超时：MVP 不自动过期；P1 加 SLA 和升级。
- 支持取消自己的待审批请求。

**验收**：

- 审批通过后只执行一次。
- 拒绝后状态 `rejected`，对象无变化。
- 非授权用户看不到审批项，直接访问返回 403。
- 自批被拒绝时返回 `SELF_APPROVAL_FORBIDDEN`。
- 并发审批不会导致重复执行（行锁 + 状态机）。

### 5.11 审计

**要求**：

- 审计事件 append-only；API 不提供 update/delete。
- 支持按时间、事件类型、actor、resource 过滤。
- 审计详情显示 before/after JSON diff。
- 支持导出 CSV/JSON（最多 100,000 条）。
- 保留 365 天；P1 可配置。
- 审计中包含 requestId、IP、userAgent、actorType（user/api_key/fde_support/system）。
- 敏感字段（密码、API Key）永不写入。

**验收**：

- schema 发布、动作执行、成员变更、API Key 创建都有审计。
- 审计查询跨租户隔离。
- 导出文件包含当前筛选条件。
- 数据库层面禁止普通应用角色 UPDATE/DELETE `audit_events`。

### 5.12 API Key 与开发者设置

**要求**：

- API Key 格式：`odp_<prefix>_<secret>`；只显示一次；存 SHA-256 hash。
- scopes：`ontology:read`、`objects:read`、`actions:execute`、`audit:read`、`ontology:write_draft`、`data:import`。
- MVP 不提供 `data:write`；手工录入只接受人类 JWT，API Key 不能代替。
- 可设置过期时间（默认 90 天）和项目范围。
- 列表显示前缀、名称、scopes、最后使用、过期时间、状态。
- 支持撤销；撤销立即生效。
- 开发者页面提供：
  - OpenAPI 下载。
  - MCP 配置片段。
  - schema 导出（YAML/JSON）。
  - 工具列表与测试控制台。
  - `llms.txt` 链接。

**验收**：

- 明文 key 只在创建响应中出现一次。
- 撤销后 1 秒内 API/MCP 调用失败。
- scope 不足返回 403 `SCOPE_REQUIRED`。
- key 不能访问其他租户/项目。

### 5.13 MCP 接入

**要求**：

- 提供 Streamable HTTP MCP endpoint：`/mcp`。
- 认证：`Authorization: Bearer <API Key>`。
- 两种 profile：
  - `runtime`：查询对象、描述 schema、执行动作、查审计。
  - `builder`：读取/编辑 draft、校验、diff、提交待发布；不能发布。
- 工具列表由当前项目已发布 schema 动态生成描述。
- 工具调用与 REST 共用 service 层，不重复实现业务逻辑。
- 所有工具返回结构化 JSON；错误含 code/message/details/requestId。
- 提供 `llms.txt` 和 `/api/v1/projects/{id}/mcp/tools` 供 agent 发现。
- 速率限制：每 key 60 req/min；动作执行 10 req/min。

**验收**：

- MCP 客户端能列出工具并调用 `query_objects`。
- 动作对应的 MCP tool（如 `approve_refund`）无 `idempotencyKey` 时返回参数错误。
- builder profile 调 `publish` 工具不存在。
- 工具调用写审计（`mcp.tool_called`，可采样）。
- 跨项目 key 不能查询其他项目。

**交付状态（2026-12-06）**：两种 profile 均已交付。`runtime` 为对象/动作/审计工具；`builder` 增加 `get_ontology_draft` / `update_ontology_draft` / `validate_ontology_draft` / `diff_ontology_draft` / `submit_publish_proposal` / `list_publish_proposals`，仅 builder+ 角色或 `ontology:write_draft` 支持授权可见；MCP 侧不存在 `publish` 工具，发布仍由 owner/admin 在 Web 决策。未做：API Key 的 builder scope（Agent 用 API Key 时仍为 runtime profile，builder profile 走人类会话或支持授权）。

### 5.14 FDE Support Grant

**要求**：

- 客户 owner/admin 可创建 support grant，授权某个 FDE 用户在限定时间内访问项目。
- scopes：`project:read`、`ontology:write_draft`、`data:import`、`actions:execute`、`audit:read`。
- 最长 30 天；可随时撤销。
- FDE 接受邀请后进入项目，顶部显示“支持模式”横幅。
- 所有 FDE 操作审计标记 `actor_type=fde_support` 和 `grant_id`。
- 默认不能发布；发布必须由客户 owner/admin 执行。
- grant 到期自动失效；API/UI 立即拒绝。

**验收**：

- 过期 grant 无法访问项目。
- 撤销后 FDE 的 refresh token/session 失效。
- FDE 不能邀请成员或创建 API Key。
- 客户可以在审计中看到 FDE 的所有操作。

### 5.15 Agent-friendly 横切要求

- 所有错误结构化，带可执行的 remediation hint。
- 所有列表接口支持稳定分页和明确排序。
- 所有写操作支持幂等（动作必须；导入用 job id）。
- 所有时间 ISO 8601 UTC；金额用字符串 decimal。
- 所有 API 有 OpenAPI 3.1 描述，CI 校验 breaking change。
- MCP 工具描述包含：用途、何时使用、必填参数、副作用、权限、示例。
- 提供 `llms.txt`：
  - 产品一句话。
  - API base URL。
  - MCP endpoint。
  - 认证方式。
  - 常用工具与示例。
  - 禁止事项（不要尝试 raw SQL、不要绕过审批）。
- 不提供 raw SQL、任意 HTTP 代理、文件系统访问工具。

### 5.16 通知与设置

- 交易邮件（邮箱验证、重置密码、成员邀请）MVP 必须，通过 SMTP 发送。
- 业务通知（审批提醒、动作结果）MVP 只做应用内徽标/toast；邮件通知 P1。
- 租户设置：名称、时区、语言、默认项目。
- 用户设置：姓名、密码、OIDC 绑定、会话管理。
- 危险操作二次确认：删除项目、撤销 key、移除成员、发布破坏性变更。
- 所有设置变更写审计。

### 5.17 FDE 辅助建模与落地运营能力（v0.3 规划，2026-11-25）

> **目标**：让 FDE 能用 schema/代码/模板把客户真实业务域完整搬进本体，生成客户日常操作界面与自动化并交付；客户只使用，不自建、不拖拽配置（遵循 §1.4 第 9 条 FDE-led Delivery）。
> **原则**：沿用 §1.4；借鉴 Palantir 原语但不复制界面与实现；不引入任意无沙箱代码；不建客户自助搭建器；每一项能力必须由同一份 schema 驱动 Web / REST / MCP / 审计。
> **依赖与排期**见 [§11.7](#117-v03-功能路线fde-辅助建模与落地运营2026-11-25)；缺口基线见 [`docs/palantir-parity-review-2026-11-25.md`](docs/palantir-parity-review-2026-11-25.md)。

#### 5.17.1 R1：语义表达力（属性与关系）

> **进度（2026-11-26）**：R1-1 已交付——Value Type 声明/语义校验、`editOnly` / `valueFormatting` / `conditionalFormatting` 属性元数据、发布时嵌入 `_valueTypeConfig`、运行时 `editOnly` 与值类型约束执行（全量 742 passed）。R1-2 已交付——受限算术派生表达式的 SQL 编译，列表筛选/排序、CSV 导出、分面与聚合（group_by + count/sum/avg/min/max）均可用；跨关系聚合（`derived.aggregate`）支持详情与列表读取，可选表达式可用 `aggregate` 变量加工；发布复杂度门禁（全量 750 passed）。R1-3 已交付——type groups 与 link properties（迁移 0035，关系实例属性可写入/读取/审计；未声明属性的链接类型兼容自由数据），**R1 语义深度批次完成**（全量 753 passed）。R2-1 已交付——命名 CEL 函数注册表（`spec.functions`）、发布校验、只读调用 API 与 `function.called` 审计（全量 756 passed）。R2-2 已交付——动作 `function` 规则在执行与影响预览双路径展开为原始编辑，共用单事务/校验/审计/幂等（全量 757 passed）。R2-3 已交付——函数自定义聚合（逐行求值 + sum/avg/min/max/count 归约 + API），**R2 业务逻辑批次完成**（全量 758 passed，OpenAPI 164 paths / 199 operations）。R3-1a/b 已交付——`spec.objectViews` 定义、校验、读取 API 与通用渲染页（截图 78/79）；R3-2 已交付——`spec.automations` 条件→动作自动化、worker 巡检、当日幂等与审计（2026-12-05 补齐：时间窗/数据集刷新/组合条件、函数/通知/回退效果、暂停静默、手动执行与审计历史，截图 93）；R3-3 已交付——批量只读 scenario what-if（`POST /scenarios/preview`），**R3 FDE 视图与自动化交付批次完成**（全量 765 passed，OpenAPI 168 paths / 203 operations）。R4-1 已交付——发布前影响分析（`GET /ontology/impact`，列出受影响动作/视图/自动化/同步）；R4-2 已交付——`spec.objectPolicies` 对象级策略在列表/详情/分面/聚合/导出统一执行；R4-3 已交付——从已发布本体生成 TypeScript/Python 类型化 SDK 与 `GET /sdk`；R4-4a 已交付——`spec.qualityRules` 与只读质量评估 `GET /quality`；R4-4b 已交付——`spec.entityResolutions` 重复检测与 owner/admin 归档合并；R4-5a/b 已交付——`timeseries` 属性与范围查询、关联对象事件时间线；R4-6 已交付——L2/L3 Overlay plan/apply 与另存模板（复用本体导出）；R4-7 已交付——敏感字段标记展示（maskedFields API + Web）。**v0.3 R1–R4 全部完成**，全量 789 passed，OpenAPI 178 paths / 213 operations。

**Value Type（可复用值类型）**

- 声明精度/标度、单位、货币、时区语义、枚举显示标签与约束，可作为 shared value type 被多个属性引用并版本化。
- 发布时做结构校验与类型兼容检查；运行时在手工表单、CSV 导入、REST 写入、MCP 写入、导出与审计中统一执行。
- 与现有 `dataType` 兼容：旧 schema 继续有效，新字段为可选扩展。

**属性元数据**

- `displayName` / `description` / `valueFormatting` / `conditionalFormatting` / `required` / `editOnly` / `baseType` / `sensitive` / `classification`。
- `required` 与 `editOnly` 必须在服务层（不只是 Web）执行，违反返回稳定错误码与字段级 details。
- 条件格式只影响展示，不影响校验与导出值。

**派生属性 v2**

- 现有读时 CEL 派生升级为查询层派生：可被列表筛选、分面、聚合、图表与导出使用；不能用于写入。
- 支持对关联对象的聚合（如"订单行的金额求和""按 BOM 汇总成本"），表达式需限制最大深度/步数与耗时，超限发布时拒绝。
- 派生字段在 API 响应中稳定出现，带 `derived` 标记；搜索/分面/聚合遇派生字段时走统一编译路径，禁止裸 SQL 注入。

**Link 语义**

- Link 实例可带属性（link properties）；声明来源（外键/join/人工）、时间窗与自动反向标签。
- 关系查询支持按 link 属性筛选；反向遍历不产生重复边。

**Type Group（领域分组）**

- 对象类型可按领域分组，影响 Ontology 导航、设计器列表与对象索引页；不改变权限与数据模型。

**验收**：FDE 用 YAML/设计器在**不预计算、不改代码**的前提下，建出含 20+ 对象类型、跨 link 聚合字段、必填/只读/格式化约束的客户域模型；派生字段能被筛选与图表直接使用。

#### 5.17.2 R2：受限函数层（kinetic 扩展）

**函数定义与执行**

- 在项目中定义函数（受限语法/受限 Python 子集或 DSL），随本体版本一起发布与回滚；可单测、有版本号与变更摘要。
- 沙箱约束：无网络、无文件、无进程/环境变量、无任意依赖；确定性、超时与内存上限；不可递归调用自身。
- 函数可读取对象属性、遍历 link、返回对象集/标量/聚合结果，并可提出 Ontology edits（staged writes）。

**Function-backed actions**

- 动作规则可调用函数；一次执行内多个对象的编辑以 staged writes 提交，全成功或全回滚，沿用现有幂等键、revision 乐观锁、审计与 outbox。
- 支持自定义聚合函数作为 KPI/图表指标的计算来源。

**治理与边界**

- 函数调用写审计（调用者、函数版本、输入摘要、耗时、结果状态）；错误码可编程处理。
- 明确非目标：任意代码、自定义容器、动态依赖安装、直连外部网络（外部数据仍走连接器/Webhook）。

**验收**：客户能把"按 BOM 汇总成本 → 阈值判断 → 一次编辑多个对象"表达为一个可单测、可发布、可审计的动作，且无需 FDE 写运行时代码。

#### 5.17.3 R3：FDE 视图与自动化交付

**配置即代码的对象视图**

- Object View 以 schema/YAML 定义：分区、属性列表、link 面板、可用动作、筛选器与默认排序；随本体版本发布，可作为模板复用与定制。
- Inbox / Triage 模式同样由配置生成：对象集 + 列配置 + 动作按钮 + 决策入口，用于异常工单、审批、质量调查等客户日常操作。
- 基础组件：指标卡、对象表、图表、时间线、筛选器、动作按钮，以及"条件→显示/跳转"的事件连线；由 FDE 在配置中声明，不提供客户拖拽搭建器。
- 明确非目标：完整 Workshop/Slate 画布、BI 报表、面向客户的低代码页面搭建。

**FDE 定义的业务自动化**

- 条件：定时/时间窗、对象集谓词、属性阈值、数据集刷新完成；可组合，写在版本化配置中。
- 效果：提交动作、运行函数、发通知、fallback；支持手动执行、重试、暂停/静默、执行历史与执行身份。
- 审批边界：高风险动作即使由自动化触发仍需人工审批；低风险例外需显式配置并写审计。
- 自动化定义随本体发布，不向客户暴露规则编辑器。

**Scenario what-if（最小）**

- 从当前对象集克隆工作副本，应用动作 dry-run，对比 before/after，可丢弃；不做场景合并与长期持久化。

**验收**：FDE 用一份可版本化配置生成客户专属收件箱与"阈值→自动动作"；客户侧只使用日常界面，不自建、不拖拽配置；自动化运行有历史与审计。

#### 5.17.4 R4：信任与规模

**对象级策略与 markings**

- 对象级授权策略（按属性谓词/组/角色），classification/markings 标记在对象与属性上；在列表、详情、搜索、导出、审计、AI 工具输出中统一执行。
- 支持多源对象视图（同一逻辑对象聚合多个来源），带来源优先级。

**分支与影响分析**

- 从已发布版本开分支，做 delta 编辑，提案评审，合并时冲突检测；保留现有发布提案作为轻量路径。
- 变更影响报告（blast radius）：列出受影响的对象属性、动作、查询、视图、同步映射与自动化。

**类型化 SDK（OSDK）**

- 从已发布本体生成 TypeScript / Python 客户端：类型化对象、link 遍历、动作调用、查询运行；版本与本体版本绑定；认证沿用会话/API Key。

**数据质量与实体解析**

- 质量规则（必填/类型/枚举/唯一/引用完整性）与隔离区；规则失败可见、可导出。
- 多源实体解析：匹配规则、黄金记录、来源优先级与人工裁决。

**时序与事件**

- 时间序列属性类型与事件对象/时间窗、时间线视图；限于 PostgreSQL 实现，不引入时序数据库。

**Overlay 与模板**

- L1 行业模板 + L2 租户扩展，`plan/diff/apply`；FDE 可把客户定制另存为可升级模板。

**验收**：企业客户可完成对象级授权评审；建模变更前能看到受影响资产清单；FDE 用生成 SDK 构建/接入客户前端；FDE 能把一次交付沉淀为可复用模板。

---

## 6. UX 与信息架构

### 6.1 全局导航

```text
┌──────────────────────────────────────────────────────────────┐
│ ODP  [Tenant ▼]  [Project ▼]        Search   Docs   User ▼  │
├───────────────┬──────────────────────────────────────────────┤
│ Objects       │                                              │
│ Links         │              主内容区                        │
│ Actions       │                                              │
│ Interfaces    │                                              │
│ Shared Props  │                                              │
│ Data          │                                              │
│ Audit         │                                              │
│ Developers    │                                              │
│ Settings      │                                              │
└───────────────┴──────────────────────────────────────────────┘
```


- 桌面优先，最小宽度 1280；1024 以下折叠侧栏。
- 顶部显示 draft/published 状态；有未发布变更时高亮。
- 全局搜索 MVP 只搜对象标题/主键，不搜 schema。
- 所有页面有 loading skeleton、空状态、错误状态、无权限状态。

### 6.2 页面清单

| 路由 | 页面 | 关键能力 |
|---|---|---|
| `/login` | 登录 | 密码/OIDC |
| `/register` | 注册 | 创建用户 |
| `/onboarding` | 向导 | 租户/项目/首个对象 |
| `/w/[tenant]/home` | 首页 | 快速开始、最近动作、待审批 |
| `/w/[tenant]/projects` | 项目列表 | CRUD/归档 |
| `/w/[tenant]/p/[project]/ontology` | 本体概览 | 对象/关系/动作统计 |
| `/.../ontology/objects` | 对象类型列表 | 搜索/新建 |
| `/.../ontology/objects/[apiName]` | 对象类型详情 | 属性/关系/动作/数据/引用 |
| `/.../ontology/links` | 关系列表 | 新建/编辑 |
| `/.../ontology/actions` | 动作列表 | 搜索/新建 |
| `/.../ontology/actions/[apiName]` | 动作编辑 | 参数/规则/条件/权限/审批/测试 |
| `/.../ontology/draft` | 草稿与 diff | 校验/发布/丢弃 |
| `/.../ontology/versions` | 版本历史 | 查看/diff/回滚/导出 |
| `/.../objects/[objectType]` | 对象列表 | 搜索/筛选/分页/新建 |
| `/.../objects/[objectType]/new` | 新建对象 | schema 生成表单 |
| `/.../objects/[objectType]/[id]` | 对象详情 | 属性/关系/动作/审计/编辑/归档 |
| `/.../objects/[objectType]/[id]/edit` | 编辑对象 | schema 生成表单 + 乐观锁 |
| `/.../actions` | 动作目录 | 按对象分组 |
| `/.../actions/inbox` | 审批箱 | 通过/拒绝 |
| `/.../actions/executions` | 执行日志 | 筛选/详情 |
| `/.../data` | 数据 | 上传/导入任务/错误报告 |
| `/.../audit` | 审计 | 筛选/导出 |
| `/.../developers` | 开发者 | API Key/OpenAPI/MCP |
| `/.../settings` | 设置 | 成员/组/租户 |

### 6.3 关键页面线框

**本体设计器**

```text
┌────────────────────────────────────────────────────────────────────┐
│ Retail / Ontology / Order          Draft v4  [Validate] [Publish]  │
├──────────────┬─────────────────────────────────────────────────────┤
│ Objects      │ Order                                  [Delete]     │
│  Order       │ orderId · string · primary key                      │
│  Refund      │ orderNumber · string · title                        │
│  Supplier    │                                                     │
│ Links        │ [Properties 7] [Links 2] [Actions 3] [Data] [Usage] │
│ Actions      │ ┌──────────┬────────┬──────────┬─────────┐          │
│  Approve...  │ │ apiName  │ type   │ required │ default │          │
│              │ ├──────────┼────────┼──────────┼─────────┤          │
│              │ │ orderId  │ string │ yes      │ —       │          │
│              │ │ status   │ enum   │ yes      │ pending │          │
│              │ └──────────┴────────┴──────────┴─────────┘          │
│              │ [+ Add property]                                    │
└──────────────┴─────────────────────────────────────────────────────┘
```

**对象浏览器**

```text
┌────────────────────────────────────────────────────────────────────┐
│ Objects / Refund   [Search] [Filter 2] [Columns] [Import] [New]    │
├──────────────┬──────────┬────────────┬────────────┬───────────────┤
│ refundId     │ status   │ amount     │ supplier   │ createdAt     │
├──────────────┼──────────┼────────────┼────────────┼───────────────┤
│ RF-1001      │ pending  │ 120.00 CNY │ SUP-01     │ 2026-10-20    │
│ RF-1002      │ approved │ 88.00 CNY  │ SUP-02     │ 2026-10-21    │
└──────────────┴──────────┴────────────┴────────────┴───────────────┘
```

**手工录入 / 编辑**

```text
┌────────────────────────────────────────────────────────────────────┐
│ Objects / Refund / New                                             │
│                                                                    │
│ Refund ID *        [ RF-1003              ]                        │
│ Status *           [ pending            ▼ ]                        │
│ Amount *           [ 120.00               ] CNY                    │
│ Supplier           [ SUP-01             ▼ ]                        │
│ Reason             [ 客户重复下单                       ]           │
│                                                                    │
│ Validation: ✓ required  ✓ type  ✓ unique  ✓ permission             │
│                                                                    │
│ [Cancel]              [Save]              [Save and create another]│
└────────────────────────────────────────────────────────────────────┘
```

**动作表单**

```text
┌────────────────────────────────────────────────────────────────────┐
│ Approve Refund                                                     │
│ Refund: RF-1001 · pending · 120.00 CNY                             │
│                                                                    │
│ Approved amount *  [ 120.00 ]                                      │
│ Comment            [ 财务复核通过                 ]                │
│                                                                    │
│ Checks: ✓ status=pending  ✓ amount<=requested  ✓ permission        │
│ Approval: required · finance-approver · quorum 1 · no self-approve │
│                                                                    │
│ [Cancel]                         [Submit for approval]             │
└────────────────────────────────────────────────────────────────────┘
```

**MCP 配置**

```text
MCP URL: https://api.example.com/mcp
API Key: odp_live_xxx  [Copy]  (只显示一次)

{
  "mcpServers": {
    "odp": {
      "url": "https://api.example.com/mcp",
      "headers": { "Authorization": "Bearer ${ODP_API_KEY}" }
    }
  }
}

Discovery: list_object_types, describe_object_type, query_objects,
           get_object, list_links, list_actions, describe_action,
           get_action_execution, list_audit_events
Actions:   approve_refund, ship_order, ...（每个 Action Type 一个工具）
```

### 6.4 设计约束

- 不做 Palantir 像素级复刻；使用自有设计 token。
- 数据密集页面优先可读性：等宽 ID、右对齐数字、状态 badge。
- 数据录入/编辑表单必须由 Object Type schema 生成，不能为每个对象手写页面。
- 表单错误定位到字段，顶部有错误摘要。
- 危险操作使用红色按钮 + 输入名称确认。
- 所有异步任务显示进度/状态，不阻塞页面。
- 键盘可达；核心流程可不用鼠标完成。
- 文案中文优先，所有字符串走 i18n key，P1 加英文。
- 时间显示租户时区，API 存 UTC。
- 金额不使用浮点展示；后端返回字符串。

---

## 7. REST API 契约

### 7.1 约定

- Base URL：`/api/v1`
- Content-Type：`application/json`
- 认证：`Authorization: Bearer <JWT | API Key>`；手工录入与审批端点只接受人类 JWT，API Key 返回 403 `HUMAN_SESSION_REQUIRED`。
- 租户/项目从 token 或路径解析；请求体不得覆盖。
- ID：UUIDv7。
- 时间：ISO 8601 UTC，例如 `2026-10-25T08:00:00Z`。
- 金额：decimal 字符串，例如 `"120.00"`。
- 请求 ID：响应头 `X-Request-Id`；客户端可传，服务端校验/生成。
- 幂等：普通动作和手工录入必须带 `Idempotency-Key`；导入用 job id。
- 乐观锁：对象编辑用 `ETag`/`If-Match`（值为 `revision`）；draft 编辑用 `If-Match`（值为草稿 `revision`）。
- 分页：`limit`（默认 50，最大 200）+ `offset`；响应含 `total`。
- 排序：`sort=field:asc,field2:desc`，最多 2 个。
- 过滤：`filter` 为 JSON 字符串，白名单操作符。
- 版本：`/api/v1`；breaking change 升 v2。
- OpenAPI 3.1 是契约源文件；CI 必须做 breaking change 检查。
- 路由注册顺序：静态路径（`inbox`、`export`）必须在动态 `{id}` 之前，避免被吞掉。

### 7.2 错误格式

```json
{
  "error": {
    "code": "ACTION_CRITERION_FAILED",
    "message": "只有待审批退款可以审批",
    "details": [
      {
        "path": "submissionCriteria[0]",
        "expression": "refund.status == 'pending'",
        "actual": "approved"
      }
    ],
    "requestId": "req_01J...",
    "hint": "请刷新对象状态后重试，或选择其他退款。"
  }
}
```

HTTP 状态：

| 状态 | 场景 |
|---|---|
| 400 | 参数/JSON 解析错误 |
| 401 | 未认证/过期 |
| 403 | 无权限/scope 不足/自批禁止 |
| 404 | 资源不存在或跨租户 |
| 409 | 版本冲突/幂等冲突/状态冲突 |
| 422 | 业务校验失败（schema/action/import） |
| 429 | 限流 |
| 500 | 未预期错误 |
| 503 | 依赖不可用/维护 |

### 7.3 端点表

> `P` = `/api/v1/projects/{project_id}`；`T` = `/api/v1/tenants/{tenant_id}`

| 方法 | 路径 | 用途 | 权限/scope |
|---|---|---|---|
| POST | `/auth/register` | 注册并创建租户 | public |
| POST | `/auth/login` | 密码登录 | public |
| POST | `/auth/verify-email` | 验证邮箱 | public |
| POST | `/auth/resend-verification` | 重发验证邮件 | public |
| POST | `/auth/forgot-password` | 发起重置密码 | public |
| POST | `/auth/reset-password` | 重置密码 | public |
| POST | `/auth/accept-invite` | 接受成员邀请 | public |
| POST | `/auth/refresh` | 刷新 token | refresh token |
| POST | `/auth/logout` | 注销 | auth |
| GET | `/auth/oidc/authorize` | OIDC 跳转 | public |
| GET | `/auth/oidc/callback` | OIDC 回调 | public |
| GET | `/me` | 当前用户 | auth |
| PATCH | `/me` | 更新资料 | auth |
| GET | `/me/sessions` | 我的会话 | auth |
| DELETE | `/me/sessions/{id}` | 撤销会话 | auth |
| GET | `/tenants` | 我的租户 | auth |
| GET | `/tenants/{id}` | 租户详情 | member |
| PATCH | `/tenants/{id}` | 更新租户 | owner/admin |
| GET | `T/members` | 成员列表 | member |
| POST | `T/members/invite` | 邀请成员 | owner/admin |
| PATCH | `T/members/{user_id}` | 改角色 | owner/admin |
| DELETE | `T/members/{user_id}` | 移除成员 | owner/admin |
| GET | `T/groups` | 组列表 | member |
| POST | `T/groups` | 创建组 | owner/admin |
| PATCH | `T/groups/{id}` | 改组 | owner/admin |
| DELETE | `T/groups/{id}` | 删组 | owner/admin |
| GET | `T/groups/{id}/members` | 组成员 | member |
| PUT | `T/groups/{id}/members` | 替换组成员 | owner/admin |
| GET | `T/api-keys` | key 列表 | owner/admin |
| POST | `T/api-keys` | 创建 key | owner/admin |
| DELETE | `T/api-keys/{id}` | 撤销 key | owner/admin |
| GET | `T/support-grants` | 支持授权列表 | owner/admin |
| POST | `T/support-grants` | 创建支持授权 | owner/admin |
| DELETE | `T/support-grants/{id}` | 撤销 | owner/admin |
| GET | `/templates` | 系统模板列表 | member |
| GET | `/projects` | 项目列表 | member |
| POST | `/projects` | 创建项目（可带 `template`） | builder+ |
| GET | `P` | 项目详情 | member |
| PATCH | `P` | 更新项目 | builder+ |
| DELETE | `P` | 归档项目 | owner/admin |
| POST | `P/ontology/install-template` | 安装模板为 draft | builder+ |
| GET | `P/ontology/versions` | 版本列表 | member |
| GET | `P/ontology/draft` | 当前 draft | member |
| PUT | `P/ontology/draft` | 覆盖 draft schema（`If-Match` revision） | builder+ |
| POST | `P/ontology/draft/validate` | 校验 | builder+ |
| GET | `P/ontology/draft/diff` | draft vs published | member |
| POST | `P/ontology/draft/publish` | 发布 | owner/admin |
| POST | `P/ontology/draft/discard` | 丢弃 draft | builder+ |
| GET | `P/ontology/versions/{version}` | 版本详情 | member |
| POST | `P/ontology/versions/{version}/rollback` | 回滚为 draft | owner/admin |
| GET | `P/ontology/export` | 导出 YAML/JSON | member |
| POST | `P/ontology/import` | 导入 YAML/JSON 为 draft | builder+ |
| GET | `P/object-types` | 对象类型索引 | member |
| GET | `P/object-types/{api_name}` | 对象类型详情 | member |
| GET | `P/link-types` | 关系列表 | member |
| GET | `P/action-types` | 动作列表 | member |
| GET | `P/action-types/{api_name}` | 动作详情 | member |
| GET | `P/objects/{object_type}` | 对象列表 | viewer+ |
| POST | `P/objects/{object_type}` | 手工新建对象（系统 action） | operator+（仅人类 JWT） |
| GET | `P/objects/{object_type}/{primary_key}` | 对象详情 | viewer+ |
| PATCH | `P/objects/{object_type}/{primary_key}` | 手工编辑对象（`If-Match` revision） | operator+（仅人类 JWT） |
| DELETE | `P/objects/{object_type}/{primary_key}` | 归档对象（软删除） | owner/admin（仅人类 JWT） |
| GET | `P/objects/{object_type}/{primary_key}/links/{link_type}` | 关系列表 | viewer+ |
| POST | `P/actions/{action_type}/execute` | 执行动作 | operator+ / `actions:execute` |
| GET | `P/action-executions` | 执行日志 | viewer+ |
| GET | `P/action-executions/inbox` | 我的审批箱 | approver |
| GET | `P/action-executions/{id}` | 执行详情 | viewer+ |
| POST | `P/action-executions/{id}/approve` | 审批通过 | approver |
| POST | `P/action-executions/{id}/reject` | 审批拒绝 | approver |
| POST | `P/action-executions/{id}/cancel` | 取消自己的请求 | requester |
| GET | `P/data-sources` | 数据源列表 | builder+ |
| POST | `P/data-sources` | 创建 CSV 源 | builder+ |
| POST | `P/imports` | 创建导入任务 | builder+ / `data:import` |
| GET | `P/imports` | 导入任务列表 | builder+ |
| GET | `P/imports/{id}` | 任务详情/错误报告 | builder+ |
| POST | `P/imports/{id}/cancel` | 取消任务 | builder+ |
| GET | `P/audit-events` | 审计查询 | auditor/owner/admin |
| GET | `P/audit-events/export` | 审计导出 | auditor/owner/admin |
| GET | `P/outbox-events` | Outbox 事件查询 | admin/auditor |
| POST | `P/export` | 创建项目导出任务 | owner/admin |
| GET | `P/exports/{id}` | 导出任务状态/下载 | owner/admin |
| GET | `P/mcp/config` | MCP 配置 | member |
| GET | `P/mcp/tools` | 工具清单 + schema | member |
| POST | `/mcp` | MCP Streamable HTTP | API Key |
| GET | `/llms.txt` | Agent 指南 | public |
| GET | `/openapi.json` | OpenAPI 3.1 | public |
| GET | `/healthz` | 健康 | public |
| GET | `/readyz` | 就绪 | public |
| GET | `/metrics` | Prometheus | internal |


> 数据录入端点默认 `operator+`；`high`/`critical` 对象类型收紧为 `builder+`，且只接受人类 JWT。

### 7.4 关键示例

**执行动作**

```http
POST /api/v1/projects/prj_01J.../actions/ApproveRefund/execute
Authorization: Bearer odp_live_xxx
Idempotency-Key: 7f3c2a1e-...
Content-Type: application/json

{
  "parameters": {
    "refund": { "objectType": "Refund", "primaryKey": "RF-1001" },
    "approvedAmount": "120.00"
  }
}
```

> `refund` 是 Action Type 中 `dataType.type=objectRef` 的目标参数。调用方不需要额外传 `objectType`/`primaryKey`；服务端从参数中解析目标对象。

需要审批：

```json
{
  "executionId": "exe_01J...",
  "status": "pending_approval",
  "approval": {
    "id": "apr_01J...",
    "quorum": 1,
    "approvers": ["group:finance-approver"]
  },
  "auditEventId": "aud_01J..."
}
```

**查询对象**

```http
GET /api/v1/projects/prj_01J.../objects/Refund?limit=50&offset=0&sort=createdAt:desc
```

```json
{
  "items": [
    {
      "id": "obj_01J...",
      "objectType": "Refund",
      "primaryKey": "RF-1001",
      "title": "RF-1001",
      "data": {
        "refundId": "RF-1001",
        "status": "pending",
        "amount": "120.00",
        "currency": "CNY"
      },
      "revision": 3,
      "createdAt": "2026-10-20T09:00:00Z",
      "updatedAt": "2026-10-21T10:00:00Z"
    }
  ],
  "total": 1,
  "limit": 50,
  "offset": 0
}
```

> 对象列表和详情都返回 `revision`；详情响应带 `ETag: "<revision>"`，供编辑时 `If-Match` 使用。

**手工新建对象**

```http
POST /api/v1/projects/prj_01J.../objects/Refund
Authorization: Bearer ...
Idempotency-Key: 3b0e...
Content-Type: application/json

{
  "data": {
    "refundId": "RF-1003",
    "status": "pending",
    "amount": "120.00",
    "currency": "CNY"
  }
}
```

```json
{
  "id": "obj_01J...",
  "objectType": "Refund",
  "primaryKey": "RF-1003",
  "title": "RF-1003",
  "data": { "refundId": "RF-1003", "status": "pending", "amount": "120.00", "currency": "CNY" },
  "revision": 1,
  "createdAt": "2026-10-25T08:00:00Z"
}
```

**手工编辑对象**

```http
PATCH /api/v1/projects/prj_01J.../objects/Refund/RF-1003
Authorization: Bearer ...
Idempotency-Key: 7c1a...
If-Match: "1"
Content-Type: application/json

{
  "data": { "status": "approved" }
}
```

```json
{
  "id": "obj_01J...",
  "objectType": "Refund",
  "primaryKey": "RF-1003",
  "title": "RF-1003",
  "data": { "refundId": "RF-1003", "status": "approved", "amount": "120.00", "currency": "CNY" },
  "revision": 2
}
```

> `revision` 不匹配返回 `409 VERSION_CONFLICT`。新建/编辑/归档都会写审计和 outbox，不允许裸 PATCH。

**校验失败**

```json
{
  "error": {
    "code": "ONTOLOGY_INVALID",
    "message": "Schema 校验失败",
    "details": [
      {
        "path": "objectTypes[0].properties[1].apiName",
        "code": "DUPLICATE_API_NAME",
        "message": "属性 apiName 重复: status"
      }
    ],
    "requestId": "req_01J..."
  }
}
```

### 7.5 过滤语法

```json
{
  "status": { "eq": "pending" },
  "amount": { "gte": "100.00" },
  "supplierId": { "in": ["SUP-01", "SUP-02"] },
  "title": { "contains": "RF-10" }
}
```

允许操作符：`eq`、`neq`、`in`、`contains`、`gt`、`gte`、`lt`、`lte`、`isNull`。  
禁止：原始 SQL、任意 JSONPath、正则（P1）。

### 7.6 OpenAPI 要求

- `openapi.yaml` 覆盖所有端点、请求/响应 schema、错误、认证。
- 安全方案：`bearerAuth`（用户 JWT）、`apiKeyAuth`（`Authorization: Bearer odp_...`）、`oidc`（授权码）。
- 所有 schema 用 `$ref` 复用；错误统一引用 `ErrorEnvelope`。
- CI：
  - `openapi-generator` 生成 TypeScript client。
  - `oasdiff` 检查 breaking change。
  - 契约测试验证实现与 spec 一致。
- 前端不得手写 API 类型；使用生成的 client。

---

## 8. MCP 与 Agent 契约

### 8.1 Profile

| Profile | 用途 | 默认 | 权限 |
|---|---|---|---|
| `runtime` | 业务 agent 查询对象、执行动作 | 是 | `ontology:read`、`objects:read`、`actions:execute`、`audit:read` |
| `builder` | FDE/建模 agent 编辑 draft、校验、diff | 否 | 上述 + `ontology:write_draft`、`data:import` |

- 一个 API Key 只能绑定一个 profile。
- builder 不能发布；发布必须由客户 owner/admin 在 Web 或 REST 完成。
- profile 在创建 key 时选择，之后不可升级；需要新 key。

### 8.2 Runtime tools

> 动作未声明 `projections.mcp` 时默认启用 MCP tool；`enabled: false` 才关闭。未配置 `toolName` 时默认 `snake_case(apiName)`（如 `ApproveRefund` → `approve_refund`）；冲突则发布校验失败。  
> 动作未声明 `projections.rest` 时默认关闭自定义 REST；显式 `enabled: true` 时，未配置 `path` 则默认 `/actions/{apiName}`；冲突则发布校验失败。

| 工具 | 输入 | 输出 | 副作用 |
|---|---|---|---|
| `list_object_types` | `{}` | 对象类型摘要列表 | 无 |
| `describe_object_type` | `{ objectType }` | 属性、主键、标题键、关系、可用动作 | 无 |
| `query_objects` | `{ objectType, filter?, sort?, limit?, offset? }` | 对象列表 + total | 无 |
| `get_object` | `{ objectType, primaryKey }` | 对象详情 | 无 |
| `list_links` | `{ objectType, primaryKey, linkType, direction?, limit?, offset? }` | 关系列表 | 无 |
| `list_actions` | `{ objectType? }` | 动作摘要列表 + MCP `toolName` | 无 |
| `describe_action` | `{ actionType }` | 参数 schema、条件、权限、审批要求、`toolName` | 无 |
| `<toolName>`（每个 Action Type 一个） | 动作参数（`objectRef` 形状）+ `idempotencyKey` | executionId、status、result | 写对象/审计/outbox，或创建审批 |
| `get_action_execution` | `{ executionId }` | 状态、结果、错误、审批进度 | 无 |
| `list_audit_events` | `{ objectType?, objectId?, limit? }` | 审计摘要 | 无 |

> 不提供通用 `execute_action` 工具。每个动作生成一个 typed tool，输入 schema 直接来自 Action Type，避免 agent 绕过参数校验。动作工具与 REST `POST /actions/{actionType}/execute` 共用同一个 service。  
> 系统数据录入动作（`system:create/update/archive`）不出现在 MCP 工具列表；MCP 只暴露 schema 中定义且 `projections.mcp` 启用的 Action Type。

### 8.3 Builder tools

| 工具 | 输入 | 说明 |
|---|---|---|
| `get_draft` | `{}` | 返回当前 draft schema 和 revision |
| `upsert_object_type` | `{ objectType, expectedRevision }` | 新增/更新对象类型；revision 不匹配返回冲突 |
| `upsert_link_type` | `{ linkType, expectedRevision }` | 新增/更新关系 |
| `upsert_action_type` | `{ actionType, expectedRevision }` | 新增/更新动作 |
| `validate_draft` | `{}` | 返回 errors/warnings |
| `diff_draft` | `{}` | 返回 draft vs published diff |
| `submit_for_review` | `{ summary, requestedPublishAt? }` | 标记“待客户发布”，写审计/通知 |

> `upsert_*` 的 payload 与 `OntologyPack` 中对应原语结构一致；只能写 draft，不能写 published。所有写入必须带 `expectedRevision`。

### 8.4 工具描述规范

每个工具的 description 必须包含：

```text
用途：一句话说明。
何时使用：典型场景。
参数：必填/可选、类型、约束。
副作用：是否会写数据、是否创建审批。
权限：所需 scope。
幂等：是否要求 idempotencyKey。
示例：一个最小可用调用。
```

示例：`approve_refund`（由 `ApproveRefund` 生成）

```json
{
  "name": "approve_refund",
  "description": "审批一个待处理退款。目标退款通过 refund 传入。若动作需要审批，返回 pending_approval，不会立即修改数据。必须提供唯一 idempotencyKey，重试时复用同一个 key。",
  "inputSchema": {
    "type": "object",
    "required": ["refund", "approvedAmount", "idempotencyKey"],
    "properties": {
      "refund": {
        "type": "object",
        "required": ["objectType", "primaryKey"],
        "properties": {
          "objectType": { "const": "Refund" },
          "primaryKey": { "type": "string" }
        }
      },
      "approvedAmount": {
        "type": "string",
        "description": "decimal 字符串，最多 2 位小数"
      },
      "idempotencyKey": { "type": "string", "format": "uuid" }
    }
  }
}
```

### 8.5 Agent 安全规则

- 不允许 agent 传 `tenantId`/`projectId` 覆盖连接上下文。
- 不允许 raw SQL、任意 HTTP、文件系统工具。
- 高风险动作必须走审批；agent 不能调用审批通过/拒绝接口。审批接口只接受人类用户 JWT，API Key/MCP 调用返回 403。
- agent 不能调用手工录入端点；MVP 没有 `data:write` scope，API Key 调用返回 403 `HUMAN_SESSION_REQUIRED`。
- builder 只能写 draft，不能 publish。
- 每个动作工具必须幂等；重复调用返回原 execution。
- 工具调用记录 `mcp.tool_called` 审计，采样率可配置，错误 100% 记录。
- 返回给 agent 的错误必须可操作，不泄露内部堆栈/SQL。
- 对 `limit`、`offset`、`filter` 做上限校验，防止拖库。

### 8.6 `llms.txt`

`GET /llms.txt` 返回 Markdown：

```markdown
# ODP Core

ODP Core is a business ontology platform. Use MCP to discover object types,
query objects, and execute actions.

## Endpoints
- MCP: https://api.example.com/mcp
- OpenAPI: https://api.example.com/openapi.json
- Health: https://api.example.com/healthz

## Auth
Authorization: Bearer <ODP_API_KEY>

## Rules
- Always call list_object_types before querying.
- Always call describe_action before calling its action tool.
- Always send a unique idempotencyKey.
- Never attempt raw SQL.
- Never attempt to bypass approval.
- If status is pending_approval, wait for a human; do not retry with a new key.

## Common flow
1. list_object_types
2. describe_object_type
3. query_objects
4. describe_action
5. call the action tool (e.g. approve_refund)
6. get_action_execution
```

### 8.7 Agent 验收用例

1. Agent 只拿 API Key，能列出对象类型。
2. Agent 能按 `status=pending` 查询退款。
3. Agent 能描述 `ApproveRefund` 并拿到参数 schema 和 `toolName=approve_refund`。
4. Agent 调用 `approve_refund` 执行高风险动作，得到 `pending_approval`。
5. 人工审批后，agent 用 executionId 查到 `succeeded`。
6. 相同 idempotencyKey 重试不产生第二条 execution。
7. 越权 scope 返回 403，且错误含 `SCOPE_REQUIRED`。
8. builder agent 调 publish 工具不存在。
9. 跨租户 key 查询返回 404。
10. Agent 传非法 filter 返回 `INVALID_FILTER`，不执行 SQL。

---

## 9. 架构

### 9.1 组件

```text
                    ┌────────────────────┐
                    │  Next.js Web (SSR) │
                    └─────────┬──────────┘
                              │ HTTPS / HttpOnly cookie
                    ┌─────────▼──────────┐
                    │    FastAPI API     │
                    │  auth / ontology   │
                    │  objects / actions │
                    └───┬───────┬────────┘
                        │       │
          ┌─────────────▼──┐  ┌─▼────────────────┐
          │ PostgreSQL 16  │  │ S3 / MinIO       │
          │ JSONB + queue  │  │ CSV / exports    │
          └───────┬────────┘  └──────────────────┘
                  │
          ┌───────▼────────┐      ┌─────────────────┐
          │ Worker         │      │ MCP Server      │
          │ imports/outbox │      │ runtime/builder │
          └────────────────┘      └────────┬────────┘
                                           │
                                    ┌──────▼──────┐
                                    │ AI Agent    │
                                    └─────────────┘
```

### 9.2 模块化单体

MVP 用一个代码库、三个进程：

- `api`：HTTP API、认证、schema、对象、动作、审批。
- `worker`：CSV 导入、关系物化、outbox、清理任务。
- `mcp`：MCP 协议适配，调用共享 service 层。

共享包：

- `odp_core`：领域模型、校验、规则引擎、权限、CEL。
- `odp_db`：SQLAlchemy models、repositories、migrations。
- `odp_api`：FastAPI routers、schemas。
- `odp_worker`：job handlers。
- `odp_mcp`：tool definitions。

禁止：

- API 与 worker 各自实现业务逻辑。
- MCP 直接写 SQL。
- 前端直接调用数据库。

### 9.3 参考仓库结构

```text
odp/
  apps/
    web/                     # Next.js
      src/app/
      src/components/
      src/lib/api/           # generated client
      e2e/
    api/
      odp_api/
        routers/
        services/
        schemas/
        main.py
    worker/
      odp_worker/
        jobs/
        main.py
    mcp/
      odp_mcp/
        tools/
        main.py
  packages/
    core/                    # Python domain package
      odp_core/
        ontology/
        actions/
        rules/
        permissions/
        cel/
    db/
      odp_db/
        models/
        repositories/
        migrations/
    sdk-ts/                  # generated from OpenAPI
  infra/
    docker-compose.yml
    helm/odp/
    grafana/
    prometheus/
  docs/
    prd.md
    openapi.yaml
    runbook.md
    adr/
  scripts/
    seed.py
    smoke.sh
  Makefile
```


### 9.4 请求与事务边界

**查询**：

```text
HTTP/MCP → auth middleware → tenant context → service → repository → Postgres
```

**动作执行**：

```text
auth → load published schema (cache) → validate params
     → load object → permission → criteria
     → if approval: create execution + approval (commit) → return pending
     → else: BEGIN
             execute rules
             write objects/links
             write audit_events
             write outbox_events
             update execution
           COMMIT
```

**手工录入**：

```text
POST/PATCH/DELETE → auth → idempotency lookup (hit: return original)
                  → load published schema → validate → permission
                  → load object + revision check → system action executor
                  → BEGIN
                      insert/update object, revision + 1
                      write audit_events
                      write outbox_events
                      insert action_execution
                    COMMIT
```

`If-Match` 与当前 `revision` 不一致时在事务开始前返回 `VERSION_CONFLICT`，不写任何数据。

**导入**：

```text
upload → S3 → create import_job → 202
worker: read CSV → validate rows → batch upsert (1000/批)
        → write errors → update job → optional materialize links
```

### 9.5 后台任务

| Job | 触发 | 说明 |
|---|---|---|
| `import_csv` | 上传后 | 解析、校验、批量 upsert |
| `materialize_links` | 导入后/手动 | 根据 reference 属性重建关系 |
| `deliver_outbox` | 定时/通知 | MVP 仅标记 sent；P1 webhook |
| `purge_expired` | 每日 | 过期 key/grant/import 文件 |
| `reindex_objects` | 手动/发布后 | 重建 GIN/trgm 索引（如需要） |
| `export_project` | 手动 | 导出 schema + 对象 JSONL + 审计 CSV |
| `send_email` | 邀请/验证/重置 | 交易邮件；业务通知邮件 P1 |

Job queue 表：

```sql
id uuid primary key,
type text not null,
payload jsonb not null,
status text not null default 'pending',
attempts int not null default 0,
available_at timestamptz not null default now(),
locked_by text,
locked_at timestamptz,
created_at timestamptz not null default now(),
completed_at timestamptz
```

Worker 使用：

```sql
SELECT * FROM job_queue
WHERE status = 'pending' AND available_at <= now()
ORDER BY available_at
FOR UPDATE SKIP LOCKED
LIMIT 1;
```

### 9.6 Schema 缓存

- 已发布 schema 在 API/MCP 进程内缓存，key 为 `project_id + version`。
- 发布后通过 Postgres `LISTEN/NOTIFY` 或短 TTL（30s）失效。
- 动作执行必须校验 schema version 与 execution 记录一致。
- 缓存只缓存已发布版本；draft 不缓存。

### 9.7 多租户

- 共享数据库、共享 schema、`tenant_id` 列。
- 中间件从 JWT/API Key 解析 tenant，写入 request context。
- Repository 基类强制追加 `tenant_id` 条件；禁止裸 `session.query`。
- 所有跨租户测试必须包含：
  - 直接 ID 访问。
  - 列表接口。
  - 对象/动作/审计。
  - MCP 工具。
- RLS 放 P1；MVP 用应用层 + 集成测试 + 代码审查。
- support grant 在 repository 层显式放开一个 `tenant_id`，并写审计。

### 9.8 安全

目标：OWASP ASVS L2；所有端点默认拒绝，显式授权；租户边界是强制不变量。

| 领域 | 措施 |
|---|---|
| 密码 | Argon2id，最小 12 位，登录限流 |
| 会话 | 短期 access token + 旋转 refresh token；HttpOnly/Secure/SameSite |
| CSRF | Cookie 认证的写请求校验 Origin + CSRF token |
| CORS | 仅允许配置的 web origin；API/MCP 使用 Bearer |
| API Key | 只存 hash；前缀可检索；撤销立即生效 |
| 授权 | RBAC + 动作级角色/组；每次请求校验 |
| CEL | 无 I/O、无反射、最大长度 2KB、超时 50ms |
| SQL | 全部参数化；filter 白名单；禁止 raw SQL |
| XSS | React 默认转义；Markdown 白名单 |
| SSRF | P1 webhook 校验 URL，禁止私网 |
| 加密 | TLS；数据库/对象存储静态加密；数据源配置 AES-GCM |
| 秘密 | 环境变量/Secret Manager；不写日志 |
| 依赖 | lockfile、Trivy、license scan、SBOM |
| 审计 | append-only；DB 权限禁止 UPDATE/DELETE |
| 限流 | 登录 10/min/IP；API 600/min/key；MCP 60/min/key；动作执行 10/min/key；导入 5/hour/tenant |

### 9.9 性能

- 目标：单租户 100 万对象；单对象类型 10 万；100 并发用户。
- 查询：JSONB GIN + 常用属性表达式索引（P1 自动建议）。
- 列表：强制 `limit`；禁止无上限导出（导出走异步）。
- 动作：单事务，避免远程调用；outbox 解耦副作用。
- 导入：批量 1000 行，`COPY`/`executemany`；失败行单独记录。
- 缓存：schema、权限组、租户配置。
- 压测：k6；基准数据集 10 万对象。

### 9.10 可观测性

**日志**：JSON 结构化；字段 `timestamp`、`level`、`service`、`requestId`、`traceId`、`tenantId`、`projectId`、`userId`、`route`、`status`、`latencyMs`。禁止记录密码、token、API Key、完整对象数据。

**指标**：

- `http_requests_total{route,status}`
- `http_request_duration_seconds`
- `db_pool_connections`
- `job_queue_depth{type}`
- `action_executions_total{action,status}`
- `action_duration_seconds`
- `approval_pending_age_seconds`
- `import_rows_total{status}`
- `mcp_tool_calls_total{tool,status}`
- `outbox_events_total{status}`

**告警**：

- 5xx > 1%（5 分钟）
- p95 > 1s（10 分钟）
- job queue depth > 100（10 分钟）
- action failure > 5%（10 分钟）
- DB connections > 80%
- backup failed
- outbox dead > 0

**追踪**：OpenTelemetry，API → DB → worker 串联；MCP 调用带 trace。

### 9.11 备份与灾难恢复

- Postgres：每日全量 + WAL 归档，PITR 7 天。
- S3：版本化；生命周期 30 天。
- RPO ≤ 15 分钟；RTO ≤ 1 小时。
- 每季度恢复演练，记录到 runbook。
- 租户导出：schema YAML + 对象 JSONL + 审计 CSV。
- 租户删除：30 天软删除后硬删除；删除前强制导出。

---

## 10. 部署与运维

### 10.1 本地开发

```bash
cp .env.example .env
docker compose up -d postgres minio
make migrate
make seed
make dev        # api + worker + mcp + web
```

服务：

| 服务 | 端口 |
|---|---|
| web | 3000 |
| api | 8000 |
| mcp | 8001 |
| postgres | 5432 |
| minio | 9000 / 9001 |
| mailhog | 8025 |

`make seed` 导入零售模板、演示租户、演示对象、演示动作。

### 10.2 SaaS 部署

- Kubernetes + Helm chart。
- 组件：`web`、`api`、`worker`、`mcp`、`migrate` Job。
- 依赖：托管 PostgreSQL 16、S3、Ingress、cert-manager、External Secrets、Prometheus/Grafana。
- HPA：api 按 CPU/请求数；worker 按队列深度。
- PDB：api/mcp 至少 1 个可用。
- NetworkPolicy：只允许 ingress → web/api/mcp；api/worker → postgres/S3。
- 滚动更新；数据库迁移向后兼容。
- 单区域 MVP；多区域 P1。

### 10.3 环境变量

```text
APP_ENV=production
PUBLIC_WEB_URL=https://app.example.com
PUBLIC_API_URL=https://api.example.com
MCP_PUBLIC_URL=https://api.example.com/mcp

DATABASE_URL=postgresql+psycopg://...
JWT_SECRET=...
JWT_ACCESS_TTL=900
JWT_REFRESH_TTL=2592000
ENCRYPTION_KEY=...

S3_ENDPOINT=...
S3_BUCKET=...
S3_ACCESS_KEY=...
S3_SECRET_KEY=...

OIDC_ISSUER=
OIDC_CLIENT_ID=
OIDC_CLIENT_SECRET=
OIDC_REDIRECT_URI=

SMTP_HOST=
SMTP_PORT=587
SMTP_USER=
SMTP_PASSWORD=
SMTP_FROM=no-reply@example.com

OTEL_EXPORTER_OTLP_ENDPOINT=
SENTRY_DSN=
LOG_LEVEL=info

FEATURE_OVERLAY=false
FEATURE_POSTGRES_CONNECTOR=false
FEATURE_WEBHOOKS=false
FEATURE_MULTI_STEP_APPROVAL=false
```

### 10.4 CI/CD

**PR 检查**：

- Python：`ruff`、`mypy`、`pytest`（unit + integration，Testcontainers Postgres）。
- Web：`eslint`、`tsc`、`vitest`、Playwright（关键流程）。
- Schema：`python schema/validate.py`、JSON Schema 测试。
- API：OpenAPI lint + `oasdiff` breaking change。
- 安全：Trivy、依赖审计、secret scan。
- 迁移：在空库和带数据库上各跑一次。

**构建**：

- 多阶段 Dockerfile；非 root 用户。
- 多架构镜像；SBOM；cosign 签名。
- 镜像 tag：git sha + semver。

**部署**：

- merge to main → staging 自动部署。
- tag → prod 手动批准。
- 部署前跑 migrate Job。
- 部署后 smoke test：
  - `/healthz`
  - 登录
  - 读取 schema
  - 执行一个测试动作
- 失败自动回滚镜像；迁移按 expand/contract 策略。

### 10.5 迁移策略

- 只增不删：先加列/表，再双写/回填，最后删旧列（下一个版本）。
- 禁止在业务高峰跑大表 DDL；使用在线索引。
- 每个迁移必须有 `up`/`down` 或在 runbook 说明不可逆原因。
- 迁移前自动备份。
- 发布前检查 `alembic heads` 唯一。

### 10.6 Runbook 必须覆盖

1. 服务不可用。
2. 数据库连接耗尽。
3. 队列积压。
4. 动作失败率升高。
5. 导入任务卡住。
6. 租户数据泄露疑似事件。
7. API Key 泄露。
8. 备份恢复。
9. 版本回滚。
10. 证书过期。

每个 runbook 包含：症状、影响、诊断命令、缓解、根因、后续。

### 10.7 SLO

| SLI | SLO |
|---|---|
| API 可用性 | 99.5% / 月 |
| API p95 | ≤ 500 ms |
| 动作 p95 | ≤ 800 ms |
| 导入成功率 | ≥ 99%（不含用户数据错误） |
| MCP 可用性 | 99.5% / 月 |
| 审计写入成功率 | 100%（动作事务内） |

---

## 11. 实施计划

### 11.1 里程碑

| 里程碑 | 内容 | 验收 |
|---|---|---|
| M0 | 仓库、CI、Docker Compose、迁移、健康检查 | `make dev` 可启动；CI 绿 |
| M1 | 认证、租户、成员、项目、Onboarding | 注册→建项目→邀请成员 E2E |
| M2 | 本体设计器、校验、diff、发布、版本 | 创建对象/关系/动作→发布 v1 |
| M3 | CSV 导入、对象浏览器、关系物化 | 导入 1 万行→查询→详情 |
| M4 | 动作运行时、系统数据录入、审计、outbox、幂等 | 手工新建/编辑 + 执行动作→审计→重试幂等 |
| M5 | 审批、审批箱、高风险自批限制 | 提交→审批→执行→拒绝路径 |
| M6 | REST OpenAPI、API Key、MCP runtime | MCP 查询/执行端到端 |
| M7 | MCP builder、FDE support、llms.txt | Agent 建 draft→客户发布 |
| M8 | Helm、监控、备份、压测、启动检查 | staging 部署 + 恢复演练 |

> 每个里程碑 1–2 周；M0–M4 是核心闭环，M5–M8 是产品化。

### 11.2 Coding agent 任务拆分

**Phase 1：骨架**

1. 初始化 monorepo、Python/TS 工具链、lint、test。
2. Docker Compose：postgres、minio、mailhog、api、worker、mcp、web。
3. SQLAlchemy 基类、Alembic、租户上下文、错误中间件、requestId。
4. 健康检查、结构化日志、OTel 初始化。
5. CI pipeline。

**Phase 2：认证与租户**

1. users/identities/sessions/invitations/tenants/memberships/groups/projects 表 + 迁移。
2. 注册/登录/refresh/logout/邮箱验证/重置密码；Argon2id；JWT。
3. RBAC 依赖；租户隔离测试。
4. 成员邀请、角色变更、组。
5. Onboarding UI。

**Phase 3：Schema**

1. 复用 `schema/odp-ontology-pack.schema.json`。
2. draft/published 版本表、索引表。
3. JSON Schema + 语义校验器（Python）。
4. diff 算法；破坏性变更检查。
5. 发布事务；缓存失效。
6. 设计器 UI：对象/属性/关系/动作。
7. 导出/导入 YAML。

**Phase 4：数据**

1. data_sources/import_jobs/objects/object_links 表；objects 带 `revision`。
2. CSV 上传到 S3；字段映射；预览。
3. 异步导入 worker；批量 upsert；错误报告。
4. 对象列表/详情/筛选/排序/分页 API。
5. 对象浏览器 UI（只读；手工录入入口在 Phase 5 接入）。
6. 关系物化 job。

**Phase 5：动作与手工录入**

1. action_executions/approvals/votes/audit/outbox 表。
2. 系统数据录入 action：create/update/archive；参数由 schema 生成。
3. 手工录入 API + 动态表单 UI + 乐观锁 + high/critical 权限收紧。
4. CEL 沙箱；参数校验；对象解析；权限。
5. 声明式规则执行器。
6. 事务 + 审计 + outbox。
7. 幂等键唯一约束与重试。
8. 动作表单 UI。
9. 审批箱 UI。

**Phase 6：API/MCP**

1. OpenAPI 3.1；生成 TS client。
2. API Key 创建/撤销/scope。
3. MCP runtime tools。
4. `llms.txt`、测试控制台。
5. MCP builder tools + 乐观锁 revision。
6. FDE support grant。

**Phase 7：产品化**

1. Helm chart、HPA、PDB、NetworkPolicy。
2. Prometheus/Grafana、告警。
3. 备份/恢复脚本、演练。
4. k6 压测；索引优化。
5. 安全扫描、渗透测试清单。
6. 文档、runbook、demo 脚本。

### 11.3 Definition of Done

每个功能必须满足：

- 有用户故事和验收标准。
- API 有 OpenAPI 定义和契约测试。
- 有 unit + integration 测试；关键路径有 E2E。
- 有租户隔离测试。
- 有错误处理、结构化错误码、requestId。
- 有审计（若涉及写操作）。
- 有权限检查。
- 有 loading/empty/error UI 状态。
- 有日志/指标（关键路径）。
- 有迁移（若涉及 DB）且可回滚/说明。
- 有文档/ADR（若偏离 PRD）。
- 没有 `TODO` 留在关键路径。

### 11.4 测试策略

| 层 | 工具 | 覆盖 |
|---|---|---|
| Unit | pytest / vitest | 校验器、CEL、规则、权限、diff、系统数据录入 |
| Integration | pytest + Testcontainers | API + Postgres、事务、幂等、乐观锁、租户隔离 |
| Contract | schemathesis / openapi 校验 | 请求/响应与 OpenAPI 一致 |
| E2E | Playwright | onboarding、建模、手工录入、导入、动作、审批 |
| MCP | MCP client SDK | 工具发现、调用、错误、幂等 |
| Performance | k6 | 10 万对象查询、动作并发、导入 |
| Security | ZAP baseline、Trivy、secret scan | OWASP 基础、依赖、秘密 |
| Restore | 脚本 | 备份恢复到新库并跑 smoke |

### 11.5 验收矩阵


| # | 场景 | 期望 |
|---|---|---|
| 1 | 注册→创建租户→项目 | 自动 owner；进入 onboarding |
| 2 | 邀请 viewer | viewer 只能读 |
| 3 | 创建 Object Type + Property | draft 保存；apiName 唯一 |
| 4 | 删除被引用属性 | 校验失败，指出引用 |
| 5 | 发布 v1 | published；索引更新；审计 |
| 6 | 有实例时改主键 | 发布被阻止 |
| 7 | CSV 导入 1 万行 | 成功/部分成功；错误报告 |
| 8 | 对象列表筛选/排序 | 只返回当前租户/项目 |
| 9 | 执行低风险动作 | succeeded；对象变更；审计 |
| 10 | 执行高风险动作 | pending_approval；对象不变 |
| 11 | 审批通过 | 只执行一次；succeeded |
| 12 | 审批拒绝 | rejected；对象不变 |
| 13 | 自批高风险 | 403 |
| 14 | 相同幂等键重试 | 返回原 execution |
| 15 | 无权限执行 | 403 |
| 16 | 跨租户直接 ID 访问 | 404 |
| 17 | API Key scope 不足 | 403 |
| 18 | MCP 查询/执行 | 与 REST 语义一致 |
| 19 | builder MCP 发布 | 工具不存在/403 |
| 20 | support grant 过期 | 立即拒绝 |
| 21 | 发布回滚 | 新 draft 内容正确 |
| 22 | 导出/导入 round-trip | schema 等价 |
| 23 | 备份恢复 | 数据完整；smoke 通过 |
| 24 | 压测 10 万对象 | p95 ≤ 300 ms |
| 25 | 手工新建对象 | 列表/详情可见；审计/outbox 写入 |
| 26 | 两人并发编辑同一对象 | 后保存者 409 `VERSION_CONFLICT`，不覆盖 |
| 27 | viewer 访问新建/编辑 | 按钮不可见；API 403 |
| 28 | MCP 工具列表 | 不出现 `system:create/update/archive` 工具 |
| 29 | API Key 调用手工录入端点 | 403 `HUMAN_SESSION_REQUIRED` |
| 30 | 修改 `projections.form: false` 属性 | 422，字段未写入 |
| 31 | operator 手工编辑 high/critical 对象 | 表单无入口；API 403 |
| 32 | `form: false` 必填属性无 default | 发布校验失败 |
| 33 | 手工录入相同幂等键重试 | 返回原对象/执行，不重复审计 |

### 11.6 v0.2 产品化路线（用户视角补齐，2026-11-19）

> 本节是 §2.5 评审的详细展开，也是下一阶段执行计划的唯一优先级来源。原则：**先让客户自己走通，再补治理闭环，最后做规模化与商业化。**

#### 11.6.1 能力缺口矩阵

> **状态校正（2026-11-25）**：下表是 2026-11-19 的历史快照，保留原貌以便追溯，但**不得再作为排期依据**。
>
> - **已交付**：A1–A7（产品壳，§9.67/§9.74）；B1–B3（CSV UI/任务/对象导出，§9.68/§9.72）、B4–B6（项目租户导出/归档恢复/审计保留，§9.94–§9.96）；C1–C5（审计中心/审批 2.0/影响预览/补偿，§9.70/§9.75–§9.79）、C6（审计保留策略，§9.96）；D1/D3/D5（类型详情/schema 导出入口/FDE 提案，§9.84/§9.85）；E1–E2、E4–E6（开发者控制台/限流/模型运营，§9.69/§9.92/§9.86–§9.87）；F1–F2、F4–F5（身份时区/监控备份，§9.73/§9.92–§9.93）。E3 的 `llms.txt` 主体已修正，仍漏列 `semantic_search`，待补。
> - **未完成**：D2（发布影响分析/blast radius）、D4（Overlay/另存模板）、F6 的行级权限与 markings（字段级脱敏已完成）。三项均已转入 §11.7 R4。
> - **新增功能缺口**（属性语义、函数层、可配置应用、自动化等）见 §5.17 与 §11.7，基线复审见 [`docs/palantir-parity-review-2026-11-25.md`](docs/palantir-parity-review-2026-11-25.md)。

**A. 入口、导航与工作台**

| # | 用户场景 | 现状（2026-11-19 取证） | 缺口与用户影响 | 优先级 | 规模 |
|---|---|---|---|---|---|
| A1 | 登录后回到自己的工作台 | 登录成功默认跳 `/onboarding`；`/w/{tenant}`、`/w/{tenant}/p/{project}` 均 404 | 老用户每次都被当成新用户；设置页面包屑“租户名”点回 404 | P0 | M |
| A2 | 一眼看到待办与最近活动 | 无租户/项目首页；审批、失败动作只能逐页去找 | 用户不知道“现在该做什么”；演示开场无落脚点 | P0 | M |
| A3 | 在租户/项目间切换 | 顶部只有 Ontology 页签，无租户/项目切换器（§5.3 明确要求） | 多项目客户靠手改 URL；项目发现成本高 | P0 | S |
| A4 | 全局搜索对象/动作/页面 | 只有单对象类型内搜索 | 不知道对象属于哪个类型时无法查找 | P1 | M |
| A5 | 收到审批/失败通知 | 无通知表、无铃铛/徽标；审批超时只靠 worker 静默取消 | 审批积压、动作失败不可见（§5.16 MVP 要求） | P0 | M |
| A6 | 首次进入看到可信的产品首页 | 根 `/` 仍是 E1 里程碑页（“E1 in progress”、PRD v0.1） | 投资人/客户第一印象与真实能力严重不符 | P0 | S |
| A7 | 生产模式不出现开发文案 | Ontology 头部固定显示 DEV MODE、无登录说明，页脚固定 Development context（**P0-8 已修复：徽标/描述/页脚按认证开关与 API 运行时信息渲染**） | 登录/生产环境显得未完成，也泄露实现细节 | P0 | S |

**B. 数据进入与离开**

| # | 用户场景 | 现状 | 缺口与影响 | 优先级 | 规模 |
|---|---|---|---|---|---|
| B1 | 上传 CSV 建对象 | 后端 preview/import/jobs/errors 端点齐全；Web 无入口，数据页只提示“使用 REST 端点” | §5.7 的核心 MVP 能力不可自助；FDE 交付依赖 curl | P0 | M |
| B2 | 查看导入任务与错误行 | 只有 API；无任务列表/进度/错误 CSV 下载页面 | 导入失败后用户无法定位与重试 | P0 | S |
| B3 | 导出对象列表 | 无 CSV/JSON 导出 | 业务用户无法离线分析/交接；审计抽查困难 | P0 | S |
| B4 | 导出整个项目/租户 | §3.2 权限表承诺“导出项目”；无 UI/端点 | 客户离场、备份、合规交接缺出口 | P1 | M |
| B5 | 恢复误删对象 | 仅软删除，无恢复端点/UI（§13.2 开放问题 3） | 误操作只能靠 DBA；运营风险 | P1 | S |
| B6 | 数据保留与清理策略 | 固定保留；无租户级配置 | 合规客户无法按合同约定保留/删除 | P2 | M |

**C. 治理、审计与动作闭环**

| # | 用户场景 | 现状 | 缺口与影响 | 优先级 | 规模 |
|---|---|---|---|---|---|
| C1 | 审计员按时间/人/类型查审计并导出 | 只有对象详情最近 50 条；无租户级审计 API/UI/导出 | `auditor` 角色没有可用入口；企业审计故事不成立 | P0 | M |
| C2 | 多级/串行审批 | 支持 `approval.stages[]` 有序级别、逐级 quorum/超时/通知/审计（§9.75）；升级/委托仍待 P1-1b | 采购/财务等双人复核场景已可配置；代理/升级仍缺失 | P1 | L |
| C3 | 审批提醒/升级 | 待办/结果/阶段通知 + 70% 临期提醒 + 90% 管理员升级 + 100% 自动取消 + 审批委托（§9.76/§9.77） | 漏看与休假转交均已覆盖 | P1 | M |
| C4 | 执行前看真实影响 | `POST .../test` 返回对象字段级 before/after、关系变化、副作用 topic/幂等键与风险提示；Web 动作启动器展示「影响预览」（§9.78） | 补偿发起 UI 仍待 P1-2b | P1 | M |
| C5 | 撤销一次错误执行 | 执行详情展示补偿资格与发起按钮，填原因后走既有补偿端点并跳转补偿执行；服务端二次校验窗口/重复（§9.79） | 已闭环 | P1 | S |
| C6 | 审计保留与不可篡改证明 | append-only + 触发器已有；无保留策略 UI/导出校验 | 合规审计需要人工查库 | P1 | M |

**D. 建模、发布与协作**

| # | 用户场景 | 现状 | 缺口与影响 | 优先级 | 规模 |
|---|---|---|---|---|---|
| D1 | 查看对象/动作类型的完整说明与引用 | 已交付：类型详情/引用页（§9.84） | 字段多时难阅读；改动前不知道谁在用 | P1（已交付） | M |
| D2 | 发布前看影响分析 | 有校验/diff/实例破坏性检查；无“受影响对象/动作/接口”汇总 | 发布决策依赖经验 | P1 | M |
| D3 | 导出/导入 schema | 已交付：开发者控制台/schema 导出入口（§9.69/§9.84） | 交付/备份不方便 | P1（已交付） | S |
| D4 | 保存自定义模板 / Overlay | 仍只有内置模板 | 多客户复制交付靠手工 | §11.7 R4 | L |
| D5 | FDE 提交“待客户发布”提案 | 已交付：提案 + 变更摘要 + 批准/驳回（§9.85） | 旅程 B 第 5 步断裂，客户不知道改了什么 | P1（已交付） | M |

**E. 开发者、Agent 与 AI 运营**

| # | 用户场景 | 现状 | 缺口与影响 | 优先级 | 规模 |
|---|---|---|---|---|---|
| E1 | 在页面创建/撤销 API Key | 只有 API；Settings 无入口 | 开发者无法自助接入；旅程 A 第 11 步断裂 | P0 | M |
| E2 | 复制 MCP 配置并在线试工具 | 无开发者控制台；OpenAPI/schema 导出/MCP 测试台/`llms.txt` 入口均缺 | Agent 接入成本高，演示只能靠 curl | P0 | M |
| E3 | 让 LLM 正确发现能力 | 已交付：`llms.txt` 含读/写工具、认证说明与 `semantic_search`（2026-12-05 补齐；以 `tools/list` 为准） | Agent 可按文档发现语义检索工具 | P0（已交付） | S |
| E4 | 限制/观察 API、MCP、动作配额 | 仅登录失败限流；§5.13 的 60/10 req/min 未实现 | 公开 Agent 场景有滥用与成本风险 | P1 | M |
| E5 | 配置模型、查看 token/成本 | 只有 project model-config API；Copilot 内部读取；无设置页/用量页 | 客户无法切换模型、无法解释 AI 成本 | P1 | M |
| E6 | 控制 Agent 自主度与预算 | schema 有 `maxLevel` 展示；无运行时预算/降级 | “AI 自动执行”无法安全放量 | P1 | L |

**F. 身份、企业与运维**

| # | 用户场景 | 现状 | 缺口与影响 | 优先级 | 规模 |
|---|---|---|---|---|---|
| F1 | 开启 MFA | 无 TOTP/恢复码 | 企业安全问卷第一道门槛 | P0（已交付 2026-11-21，§9.73） | M |
| F2 | 修改密码 / 绑定 OIDC | 只有邮件重置；OIDC bind API 无 UI；账号页仅姓名/会话 | 用户无法自助管理登录方式 | P0（已交付 2026-11-21，§9.73） | S |
| F3 | 企业 SSO / SCIM | 已交付（2026-11-24，§9.89–§9.91） | 采购阻断已解除 | P1（已交付） | L |
| F4 | 时间按租户时区展示 | `formatDateTime` 固定 UTC；租户 timezone/locale 已存储 | 跨时区客户看到错误“今天/昨天” | P0（已交付 2026-11-21，§9.73） | S |
| F5 | 监控、告警、备份、SLO | 已交付：`/metrics` + 告警规则 + 备份/恢复演练（§9.92–§9.93） | SLA 证据链已具备 | P1（已交付） | L |
| F6 | 字段级/行级权限 | 字段级脱敏已交付（§9.89）；行级权限与 classification/markings 仍缺 | 企业对象级授权评审做不了 | §11.7 R4 | M |

#### 11.6.2 P0 批次（先做，目标：客户可无 curl 走通）

| 批次 | 交付 | 验收 |
|---|---|---|
| P0-1 产品壳 | 租户首页（待审批/最近动作/项目卡片）、项目首页（概览/快捷入口）、租户/项目切换器、面包屑修复、登录后智能落点、根 `/` 产品首页 | 任意面包屑不出现 404；老用户登录 1 次点击回到上次项目；首页可见待审批数 |
| P0-2 CSV 导入 | 上传 → 对象类型 → 映射 → 10 行预览 → insert/upsert → 异步任务 → 进度/错误 CSV；任务列表 | 1 万行导入 ≤5 分钟；错误行号与原文件一致；全程不离开 Web |
| P0-3 开发者控制台 | API Key 创建/列表/撤销（一次性明文）、OpenAPI 下载、schema 导出、MCP 配置片段、工具测试台、`llms.txt` 链接与内容修正 | 新用户 5 分钟内创建 key 并在测试台调用 `query_objects`；撤销 1 秒内生效 |
| P0-4 审计中心 | 租户级审计 API（时间/类型/actor/resource 过滤 + 分页）、审计页、before/after、CSV 导出、`auditor` 只读门 | auditor 可筛选最近 24h 并导出；跨租户 404；导出包含当前筛选 |
| P0-5 通知 v1 | 通知表/服务 + 审批待办、审批结果、动作失败、同步失败事件；铃铛/徽标/已读；不做邮件 | 提交高风险动作后审批人 3 秒内看到徽标；失败动作 1 分钟内可见 |
| P0-6 数据出口 | 对象列表按当前筛选导出 CSV；导入错误 CSV 复用同一套下载 | 导出列与当前列配置一致；大数据量走流式响应 |
| P0-7 身份与时区基线 | 修改密码、OIDC 绑定 UI、TOTP MFA、租户时区展示统一改造 | 开启 MFA 后登录需验证码；所有页面时间按租户时区显示 |
| P0-8 文案与环境状态 | 开发横幅仅在 dev 模式显示；生产显示真实认证状态与版本；清理 E1 文案 | `AUTH_ENFORCE=1` 下无 DEV MODE/无登录文案 |

> **进度（2026-11-22）**：P0-1 已交付（租户/项目工作台、切换器、登录落点、根产品首页、面包屑；截图 34/35）。P0-2 已交付（`/ontology/imports` 向导 + 任务列表/详情 + 进度/错误 CSV/取消；截图 36/37，live 验证 preview→create→partial→errors.csv→cancel）。P0-3 已交付（Settings · 开发者：API Key 创建/列表/撤销、MCP 配置、工具测试台、OpenAPI/本体导出；MCP 补齐 API Key 认证，撤销即时 401；截图 38/39）。P0-4 已交付（租户级审计 API + Settings · 审计：时间/类型/actor/resource/项目过滤、分页/facets、before/after、按当前筛选导出 CSV、auditor 只读门；跨租户 404；截图 40/41）。P0-5 已交付（notifications 表 + 迁移 0024、六类事件写入、审批人/发起人收件解析、列表/未读/标记已读 API、WorkspaceBar 铃铛徽标 + 通知中心；live 造三类通知后徽标 3；截图 42/43）。P0-6 已交付（对象列表 `/export.csv` 按当前搜索/筛选/排序/列配置流式导出，BFF 对 CSV 流式透传，导入错误 CSV/审计导出复用同一下载通道；live 2 万行/1.9 MB/3.8 s；截图 44；§9.72）。P0-7 已交付（自助改密码、TOTP MFA 挑战+恢复码、OIDC 绑定 UI、租户时区贯通 Web 时间展示；截图 45；§9.73）。P0-8 已交付（`/healthz`/`/version` 增加 `environment`、运行时状态探测、顶栏真实认证/版本徽标、Ontology 与 designer/editor 条件文案、Settings「环境与版本」面板、清理内部编号；`AUTH_ENFORCE=1` live 校验无 DEV MODE/无登录文案；截图 46/47；§9.74）。**P0 批次 8/8 全部完成。**

#### 11.6.3 P1 批次（治理闭环与企业采购）

1. **审批 2.0**：多级/串行审批、审批人升级/委托、与应用内通知联动。
2. **动作安全**：dry-run 影响预览（规则 + 副作用 + 影响对象/关系）、补偿操作 UI、执行详情 before/after 强化。
3. **集成可靠性**：Webhook 投递日志/重试/死信页、全局 outbox/DLQ 页、同步失败通知。
4. **搜索与类型页**：跨对象类型全局搜索、对象类型/动作类型详情与引用页、schema 导出入口。
5. **FDE 交付**：草稿“提交待客户发布”提案 + 变更摘要 + 客户批准/驳回。
6. **AI 运营**：模型配置页、token/成本用量、Agent 预算与自动降级、评测结果页。
7. **企业身份**：SSO/SAML、SCIM、字段级脱敏。
8. **运维基线**：Prometheus/Grafana、告警规则、自动备份与恢复演练、API/MCP 限流。
9. **数据治理**：归档对象恢复、项目/租户导出、审计保留策略。

> **进度（2026-11-24）**：§11.6.3 第 1–9 项已全部收口，P1 批次完成。第 1–7 项见截图 48–68（§9.75–§9.91）；第 8 项运维基线为 **P1-8a 限流与指标**（截图 69；§9.92）+ **P1-8b 备份恢复演练与告警**（§9.93）；第 9 项数据治理为 **P1-9a 归档对象恢复**（截图 70；§9.94）、**P1-9b 项目/租户导出**（截图 71；§9.95，迁移 0033）与 **P1-9c 审计保留策略**（截图 72；§9.96，迁移 0034）。全量 732 passed，OpenAPI 160 paths / 195 operations。原 P2 商业化批次（§11.6.4）尚未开始；功能性缺口已按 FDE 辅助建模与落地运营目标重排为 §11.7 的 R1–R4。

#### 11.6.4 P2 批次（规模化/商业化）

> 2026-11-25 校正：只保留商业化与非功能性项；原列在此处的功能项已转入 §11.7（Overlay/行级权限 → R4，定时动作/自动化 → R3，字段级脱敏已交付）。

- 计费/用量配额、自定义域名、多区域部署。
- Helm/HA、容量规划、灾备。
- 英文 i18n、移动端适配、无障碍。
- 实时协同编辑（仍按 §2.3 非目标审慎评估）。

#### 11.6.5 顺序与依赖

```text
P0-1 产品壳 ──┬─> P0-5 通知（首页/徽标复用）
              ├─> P0-4 审计中心（导航与权限壳复用）
              └─> P0-3 开发者控制台（Settings/导航复用）
P0-2 CSV 导入 ──> P0-6 数据出口（任务/文件基础设施复用）
P0-7 身份与时区 ──> P1-7 企业身份
P1-2 动作安全 ──> P1-1 审批 2.0（影响预览是审批前置）
P1-3 集成可靠性 ──> P1-8 运维基线（告警复用）
```

#### 11.6.6 产品级验收口径

1. 新用户 **15 分钟**内完成：注册 → 验证 → 建项目 → 发布 → 导入 100 行 CSV → 执行一个动作，全程不写 curl。
2. 回访用户登录后落到工作台，**1 次点击**回到上次项目；任意面包屑无 404。
3. `auditor` 能按时间/actor/事件类型筛选并导出最近 24h 审计。
4. 开发者能在页面创建 key、复制 MCP 配置并在测试台调用工具；撤销后 1 秒内失败。
5. 审批待办、审批结果、动作失败、同步失败均有应用内通知。
6. 对象列表可按当前筛选导出 CSV；导入错误报告可下载。
7. 所有页面时间按租户时区展示；生产模式无开发文案。
8. 开启 MFA 的账号登录必须二次验证；修改密码/OIDC 绑定可自助完成。

### 11.7 v0.3 功能路线（FDE 辅助建模与落地运营，2026-11-25）

> 本节取代 §11.6.4 中功能性条目的排期，是 P0/P1 收口后的**唯一功能开发优先级来源**。目标口径为 **FDE 主导建模与落地运营**（§1.4 第 9 条）：客户不自建、不拖拽配置；不投入傻瓜化自助搭建器。需求细节见 §5.17；缺口基线见 [`docs/palantir-parity-review-2026-11-25.md`](docs/palantir-parity-review-2026-11-25.md)。非功能与商业化项仍按 §11.6.4。

#### 11.7.1 批次与验收

| 批次 | 名称 | 交付（对应 §5.17） | 验收口径 | 规模 |
|---|---|---|---|---|
| R1 | 语义深度 | Value Type、属性元数据、派生属性 v2（跨 link/可筛选聚合）、link properties、type group | FDE 不写运行时代码即可建出 20+ 对象类型的真实客户域；派生字段可直接用于筛选/图表/导出 | L |
| R2 | 业务逻辑 | 受限函数层、function-backed actions、staged writes、自定义聚合 | 一个可单测可发布的动作表达"跨对象汇总 + 阈值 + 多对象原子编辑" | L |
| R3 | FDE 视图与自动化交付 | 配置即代码的 Object View/Inbox 模板、基础组件与事件、FDE 定义的自动化、最小 scenario what-if | FDE 用版本化配置生成客户收件箱与阈值自动动作；客户只使用日常界面；运行有历史与审计 | L |
| R4 | 信任与规模 | 对象级策略/markings、分支与影响分析、OSDK、数据质量与实体解析、时序/事件、Overlay 与另存模板 | 对象级授权评审可完成；变更有 blast radius 报告；生成 SDK 可接入；FDE 可沉淀可升级模板 | XL |

#### 11.7.2 顺序与依赖

```text
R1 语义深度 ──> R2 业务逻辑 ──> R3 自助应用与自动化 ──> R4 信任与规模
     └──────────────┬──────────────────────────────┘
                    └─> R4 的对象级策略依赖 R1 的分类/属性元数据
R1/R2 可复用既有：schema 发布与版本（§5.5）、action runtime（§5.9）、审计/幂等（§4.6/§4.9）
R3 可复用既有：对象集与聚合（§5.8）、审批（§5.10）、通知（§5.16）、影响预览（§9.78）
R4 可复用既有：FDE 提案（§9.85）、发布提案/版本、审计导出（§5.11）
```

#### 11.7.3 产品级验收口径（新增）

1. FDE 在 **2 小时**内、不写运行时代码，把客户给出的 20+ 对象类型与关系建成可发布本体，且业务规则不依赖源系统预计算。
2. FDE 用一份可版本化配置生成客户专属收件箱与一条"条件→动作"自动化；客户侧无需也不提供自助搭建/规则编辑入口。
3. 任一 schema 变更在发布前能看到受影响的对象属性、动作、视图、同步映射与自动化清单。
4. 函数/自动化触发的写操作与人工操作共享同一套幂等、revision、审批与审计语义；高风险动作不得因自动化而绕过审批。
5. R1–R4 每批交付都必须同步更新 PRD/手册/进度文件，并按 §11.3 Definition of Done 执行。

#### 11.7.4 待拍板决策

1. 是否接受引入**受限函数层**（建议：接受，明确无网络/无文件/超时/确定性/版本化/单测）。
2. 视图与自动化的交付形态：确认全部走 schema/代码/模板（配置即代码），不建面向客户的拖拽搭建器与规则编辑器（按用户口径：不需要傻瓜化）。
3. 自动化触发动作的审批边界（建议：高风险仍需人工审批，低风险例外显式配置并写审计）。
4. 对象级权限与 markings 是否进入 v0.3（建议：至少对象级策略进入 R4）。
5. Value Type 是否做 Palantir 语法兼容（建议：只借鉴概念，不做兼容层，遵循 §1.4 第 8 条）。

### 11.8 复审后批次（v0.4，2026-11-29）

> 基线见 [`docs/ontology-platform-parity-review-2026-11-29.md`](docs/ontology-platform-parity-review-2026-11-29.md)。按"功能优先、非功能置后"口径，从完整本体平台差距中先关闭客户可直接感知的两项。

| 批次 | 交付 | 验收口径 | 状态 |
|---|---|---|---|
| N1 | 对象附件 Web 闭环 | 质检照片/图纸/证书可在对象详情上传、预览、下载、删除；角色门与审计齐全 | ✅ 2026-11-29，截图 80 |
| N2 | 本体分支/delta 合并 + 动作通用 revert | FDE 可从已发布版本拉分支、独立编辑、三方合并并处理冲突；误执行可依据执行前快照生成受审计的新 revert 执行 | ✅ 2026-11-29，截图 81/82 |
| N3 | 语义运行时补全 | 接口实现契约在发布时校验；接口对象集/实现者查询可用；typeGroups 导航可见；属性元数据驱动显示格式化 | ✅ 2026-11-30，截图 83/84 |
| N4 | 实时与连接器 | CDC changelog 折叠为当前状态；文件 glob 与对象存储 HTTP CSV/JSONL；质量写入门禁（block/quarantine）与隔离区复核 | ✅ 2026-11-30，截图 85 |
| N5 | AI 应用层 | token 级流式、Agent 会话重命名/归档/运行历史、Evals 实验快照与跨版本对比、文本附件分块检索 | ✅ 2026-12-01，截图 86/87/88 |
| S1 | 制造业质量事故闭环 | `QualityIncident` + 立案/隔离/复检放行/关闭动作链，调查上下文 + 时间线 + 证据 + 6 步闭环状态，审批与 outbox 副作用齐全 | ✅ 2026-12-02，截图 89 |
| S2 | 供应链风险响应闭环 | `SupplyRiskIncident` + 立案/加急/换源/关闭动作链，Scorecard 本体查询证据，影响链与 5 步闭环状态，审批与 outbox 副作用齐全 | ✅ 2026-12-03，截图 90 |
| S3 | 设备预测性维护闭环 | `EquipmentRisk` + 识别/排程/完成/OEE 验证动作链，已发布 `GetMachineOee` 查询证据，停机与维修时间线，审批与 outbox 副作用齐全 | ✅ 2026-12-03，截图 91 |
| S4 | 订单履约风险闭环 | `FulfillmentRisk` + 识别/生产加急/客户承诺/关闭动作链，已发布 `GetSalesOrderFulfillment` 查询证据，履约时间线与审批/通知 outbox | ✅ 2026-12-04，截图 92 |

- S4 明确不做：真实 CRM 客户通知通道、订单级库存预留重分配、自动承诺日期优化算法（当前由人工确认）。
- S3 明确不做：真实振动/温度传感器时序数据、外部预测模型、维修排产优化与技师班次冲突校验（当前由人工确认）。
- S2 明确不做：真实台风/外部事件源接入、真实 ERP/CRM 写回连接、替代供方自动资格评分（当前由 FDE/采购确认）。
- S1 明确不做：OCR 质检照片自动判读、8D/CAPA 正式单据、与 MES 的真实写回连接（用 mock webhook/outbox 演示）。
- N2 原明确不做：protected resources 与发布提案的分支联动（✅ 2026-12-07 已补）、staged writes 的读己之写（✅ 2026-12-07 已补）；**仍未做**：单元格级 markings（当前为对象/属性级）、外部副作用撤回。
- N3 明确不做：接口继承与接口级动作约束、属性格式表达式的任意代码执行、typeGroups 的 overlay patch。
- N4 明确不做：真实流式索引（Flink/Kafka）、SAP/Salesforce 原生连接器、跨记录 `unique` 规则的自动判定。
- N5 明确不做：OCR/VLM 文档抽取（需外部模型）、Agent Builder/Manager、真实提供方的 LLM-as-judge 回归评测。
- **阶段 C 五轮：接口错误文案双语（2026-12-18）**：`odp_core.i18n` 协商 `Accept-Language`（zh/en）并翻译已收录的稳定错误码，错误响应带 `X-Locale`，动态消息保持原文。无新端点，OpenAPI 256/304。Web 全量界面本地化未在此轮范围。
- **阶段 C 四轮：多区域清单贯通（2026-12-18）**：`deploy/private/values.yaml` 的 `region` 渲染为容器 `ODP_DATA_REGION`、工作负载标签 `odp.core/region` 与注解 `odp.core/data-region`；渲染器校验小写 slug。多区域由不同集群分别渲染，平台不跨区域复制数据。无新端点，OpenAPI 256/304。
- **阶段 C 三轮：数据驻留与导出护栏（2026-12-18）**：`tenants.data_region` / `residency_override`（迁移 0049）+ `ODP_DATA_REGION` 部署区域；owner/admin 通过 `GET/PUT /tenants/{id}/data-residency` 配置并写审计。项目/租户导出在区域不一致且无 override 时返回 409 `DATA_RESIDENCY_VIOLATION`；未配置区域不启用。只做配置与拦截，不跨区域搬运数据。新增 2 个 REST 操作。OpenAPI 256/304。
- **阶段 C 次轮：自定义域名（2026-12-18）**：`tenant_domains`（迁移 0048）+ 服务提供 owner/admin 登记、一次性 token、管理员确认 TXT 的两步验证与审计；平台不主动发起 DNS/HTTP 请求。verified 域名用于把通知/审批的相对链接升级为绝对链接，未配置时行为不变。新增 3 个 REST 操作。OpenAPI 255/302。
- **阶段 C 首轮：用量计量与配额（2026-12-18）**：`usage_quotas`/`usage_counters`（迁移 0047）+ `UsageService` 提供按租户自然月配额与四项指标计量；对象写入/动作执行/语义检索/API 请求在写入前检查，超限 429 `USAGE_QUOTA_EXCEEDED`，`enforcement=false` 只计量不拦截。未配置配额时零计数写入、行为不变；幂等重放不重复计数。新增 3 个 REST 操作与配额变更审计。OpenAPI 253/299。
- **D11 受限 Python 子集函数沙箱（2026-12-17）**：`restricted_python` 用 AST 白名单解释器实现确定性表达式（无 eval/exec，拒绝导入/属性/循环/推导式/I/O，节点/深度/求值预算与有限性检查）；`functions.language` 支持 `python-restricted`，审计记录 language/runtimeVersion，制造包含示例函数。写操作仍走动作契约，未放宽任意代码边界。无新端点，OpenAPI 251/296。
- **阶段 B API 安全响应头加固（2026-12-17）**：`SecurityHeadersMiddleware` 对所有响应（含错误/CORS 预检）统一注入 nosniff / DENY framing / Referrer-Policy / Permissions-Policy / 受限 CSP；production 追加 HSTS。会话与 OIDC flow cookie 已核实 HttpOnly + SameSite=Lax + 生产 Secure。无新端点，OpenAPI 251/296。
- **D10 跨外部 app/pipeline 配置全局分支（2026-12-16，阶段 D 十轮）**：`external_configs`（迁移 0046）+ 服务登记 app/pipeline 结构化 JSON 配置；分支创建/更新自动快照外部配置，`plan_external_resources` 按 `externalApps`/`pipelines` 标记 added/removed/conflict，`global-plan`/`merge-plan` 同步返回 `externalResources`；review 端点写审计，不自动写回。新增 4 个 REST 操作。OpenAPI 251/296。
- **D8 对象历史视图 / 快照回放（2026-12-16，阶段 D 八轮）**：`ObjectHistoryService` 从对象审计的 before/after 快照按 revision 重建只读时间线，支持按 revision/时间点取快照、与当前态字段级 diff、JSON/CSV 导出；历史数据复用字段脱敏与对象级 CBAC，无写入路径。新增 3 个 REST 操作与对象详情面板（截图 100）。OpenAPI 248/292。
- **D7 细粒度资源版本（2026-12-16，阶段 D 七轮）**：`ResourceVersionService` 为视图/函数/自动化提供跨版本历史、字段级 diff 与单资产回滚；回滚只替换 draft 中目标资源、递增 revision、写 `schema.resource_rollback_started` 审计并保证乐观并发。新增 3 个 REST 操作。OpenAPI 245/289。
- **D6 Object View 评论 / inline edit（2026-12-15，阶段 D 六轮）**：`object_comments`（迁移 0045）+ 服务提供异步评论、`@显示名` 同租户提及、通知/审计与按对象计数；`ObjectInlineEditService` 仅接受 FDE 发布的单条 `modifyObject` 动作，委托 `ActionService.execute` 复用校验/权限/审批/幂等/审计，无裸 PATCH。新增 4 个 REST 操作、Web 详情面板（截图 99）、制造包 `EditDefectDescription` 动作。OpenAPI 242/286。
- **阶段 B 升级与回滚演练（2026-12-14）**：`ops.upgrade_drill` + `make upgrade-drill` 仅在独立 scratch 库运行并拒绝源库，seed 一个对象后执行 down → up → down → up，逐步比对 tenant/project/object/ontology version 计数并校验版本回到 head；Runbook 第 12 节固化镜像 rollout undo 与受控数据库 downgrade 窗口步骤。scratch 实测 1/1/1/2 全程不变、6 项检查 PASS。无新端点，OpenAPI 239/282。
- **阶段 B 长稳与容量基线（2026-12-14）**：`ops.soak` 提供只读读混合的 p50/p95/max、首/尾窗口漂移、错误率与 RSS 增长门禁（≤1.5 / ≤1% / ≤128 MiB），`scripts/soak_check.py` 按 slug 解析项目并归档 JSON；配合既有 `benchmark_d5` 的 100k 容量门禁。demo 实测 Defect 120 次：list p95 26 ms、keyword 49 ms、count 12 ms、漂移 1.119、错误 0、RSS +1.7 MiB，PASS。无新端点，OpenAPI 239/282。
- **阶段 B 安全加固 / D9 多跳 markings 自动继承（2026-12-14）**：`spec.markingPropagations` 由 FDE 显式声明对象类型与 2–5 跳 link 链，发布校验链首尾相接；读取时折叠末端分类/单元格标记回起点并按最严格口径收敛，覆盖详情/列表/链接/派生关联值/导出/语义检索出口，未声明时行为不变。单测 + PG 两跳端到端验证。无新端点，OpenAPI 239/282。
- **D5 通用 JDBC/OData 连接器（2026-12-14，阶段 D 五轮）**：`protocol_connectors` 提供 JDBC（懒加载驱动）/ OData v4（主机白名单）/ mock 三类通用协议适配器；表/实体白名单、平台生成参数化语句，无裸 SQL、无任意 URL、无新裸写通道。集成中心扩展连接类型（迁移 0044）并复用剖析/映射/增量同步/血缘；动作 side effect 与 outbox 扩展 `jdbc`/`odata` 写回，沿用审批/幂等/DLQ/重放。PG 端到端覆盖剖析→映射→增量→血缘→写回。无新端点，OpenAPI 239/282。
- **D4 混合检索 + 概念语义层（2026-12-13，阶段 D 四轮）**：`spec.semanticConcepts` 由 FDE 配置业务词条/同义词并发布校验；检索 `mode=vector|hybrid|bm25`，hybrid 用概念扩展 + 归一化 RRF 融合 pgvector 与 tsvector/BM25，对象策略下推 SQL、CBAC 在排序/分页前生效，命中带业务概念、信号与对象引用；Copilot `semantic_search` 默认 hybrid。Golden 评测 `scripts/semantic_eval.py`：demo 纯向量 recall@5=0、混合 0.917。无新端点，OpenAPI 239/282。
- **D3 派生属性 search-around（2026-12-13，阶段 D 三轮）**：`derived.linkRefs` 声明一跳关联对象字段别名，表达式支持 `alias.property` 数值引用；详情/筛选/排序/分面/聚合/导出与物化刷新共用口径，发布时校验链接/字段/方向。全量 925 passed，无新端点，OpenAPI 239/282。
- **D2 Action Log 作为本体对象（2026-12-12，阶段 D 次轮）**：只读投影 `ActionExecutionLog` + `ActionLogTarget` 关系，支持对象化筛选/排序/分组聚合与一跳到目标对象；敏感 `errorCode` 按 CBAC 脱敏；新增 4 个 API 与 Web「Ontology · 行动分析」页（截图 98）。OpenAPI 239 路径 / 282 操作，全量 923 passed。
- **D1 AI 辅助建模（2026-12-12，阶段 D 首轮）**：新增 FDE 侧 DDL/表结构 → 本体草稿的确定性提取器与 `assist/suggest` / `assist/apply` 端点，生成对象/属性/外键关系建议并经 draft 审核后写入（不自动发布），Web「Ontology · AI 建模」页支持粘贴 DDL、查看建议与写入草稿。OpenAPI 235 路径 / 278 操作，全量 921 passed。
- **Global Branching（2026-12-11，阶段 A 十轮）**：新增跨资源分支审阅 `GET .../branches/{branchId}/global-plan` 与 `plan_global_resources`，覆盖对象/动作/查询/视图/自动化/探索面板/实体解析/保护资源/多源视图，逐集合标记 added/removed/applied/conflict；merge-plan 同步返回 `globalResources`。边界：跨的是本体包内定义的资源，外部 app/pipeline 的行业配置仍需按 FDE 配置即代码另行纳入。OpenAPI 233 路径 / 276 操作，全量 907 passed。
- **OSDK 正式分发（2026-12-11，阶段 A 九轮）**：SDK 包升级为 registry-ready（TS 带 build/prepublishOnly/dist 配置，Python 带 readme/py.typed），新增版本固定 `version` 参数、`GET /sdk/versions`、`GET /sdk/distribution`（sha256/安装命令）与 `GET/POST /sdk/subscriptions`（审计化版本订阅）。平台不代为上传 npm/PyPI。OpenAPI 232 路径 / 275 操作，全量 903 passed。
- **Object Explorer pivot（2026-12-11，阶段 A 八轮）**：pack 新增 `spec.explorerPivots`（rows / columns / metric / filter），生成可解释的双维度交叉表；Web 探索页渲染 pivot 表格（截图 96），新增 `GET .../explorer/pivots/{name}`。OpenAPI 229 路径 / 271 操作，全量 902 passed。
- **实体解析置信度模型（2026-12-11，阶段 A 五轮）**：`entityResolution` 新增 `confidenceWeights`（逐字段权重）与 `sourcePriorityBonus`，置信度改为加权字段一致度 + 来源优先级加分（封顶 1.0），`find_duplicates` 返回 `confidenceDetails` 逐字段解释；自动合并门槛仍由 `confidenceThreshold` 控制。全量 901 passed。
- **staged writes 预览 + 多源黄金记录写回（2026-12-10，阶段 A 四轮）**：只读预览按规则顺序模拟 `$staged`，显示字段级 before/after 且不落库；多源视图新增 `POST .../write-back`（owner/admin），按 matchKeys 更新/创建目标对象并走既有校验/审计/幂等。OpenAPI 228 路径 / 270 操作，全量 901 passed。
- **语义索引增量重建（2026-12-10，阶段 A 三轮）**：单对象写入投递 `semantic_index_object` job（按项目+类型+主键合并），worker 只更新或移除该对象向量；CSV/同步/发布继续使用整类型 `semantic_reindex`。全量 900 passed。
- **外部副作用撤回 + API Key builder scope（2026-12-10，阶段 A 次轮）**：补偿执行成功与通用 revert 都会为每个已声明副作用生成 `<topic>.withdraw` outbox 事件（原事件 id、`op: withdraw`、幂等键，失败走 DLQ/重放）；API Key 新增 `ontology:write` scope 映射 builder 角色，可用于 MCP builder profile 但不能发布。全量 899 passed。
- **CBAC 传播与单元格级标记（2026-12-10，阶段 A 首轮）**：对象数据新增保留键 `_cellMarkings` / `_cellClassification`，按字段执行分类与标记；关联对象在 `list_links` 与跨关系派生聚合前按主体验证并过滤，语义索引排除敏感/标记字段与单元格标记值，MCP/语义搜索结果按同一规则脱敏；修正 `derived.aggregate.linkType` 的 schema 类型。全量 895 passed。
- **完整三轮彩排验收（2026-12-09）**：`demo_rehearsal.py --rounds 3 --json` 含断网/重启演练，110/110 通过，四场景三轮均 100% 闭环；彩排韧性修复（reset 重试、replay 失败不崩溃）。功能路线与演示可重复性均收口。
- **Object Explorer 图表（2026-12-09，补齐 §5.17.3 R3 最后一项）**：pack 新增 `spec.explorerCharts` / `spec.explorerComparisons`，生成条形/折线/饼图与对象集比较面板，复用对象聚合与对象列表口径（含行级策略与分类标记）；Web「Ontology · 探索」页自动生成（截图 95），3 个 API 端点。OpenAPI 227 路径 / 269 操作，全量 894 passed。需求审计中的主体功能缺口至此全部关闭。
- **markings/CBAC 与多源视图（2026-12-09，补齐 §5.17.4 R4 子能力）**：对象/属性支持 classification 与 markings，按许可等级和组成员关系在对象服务全读路径（列表/详情/搜索/导出/审计/MCP）统一隐藏或脱敏；新增 `spec.multiSourceViews` 与只读合并 API（按来源优先级取黄金记录）。OpenAPI 224 路径 / 266 操作，全量 891 passed。
- **完整 OSDK 包（2026-12-07，补齐 R4 OSDK 子能力）**：新增 `GET /sdk/package` 下载版本绑定 ZIP（manifest + README + 可安装 TS/Python 项目骨架），生成代码补 `listLinks` / `runQuery` 与项目 UUID 构造；Ontology 概览页加下载按钮（截图 94）。OpenAPI 222 路径 / 264 操作，全量 885 passed。
- **受保护资源 + 分支提案联动（2026-12-07，补齐 N2 遗留治理项）**：pack 新增 `spec.protectedResources`（对象/动作/查询/视图/自动化 + 角色/组 + 人数门槛）；分支合并与提案批准都检测受保护变更，须先由指定审批人留痕（`protected-review` 端点，按分支 revision / 提案 id 计数）方可继续。OpenAPI 221 路径 / 263 操作，全量 884 passed。
- **真正 staged writes（2026-12-07，补齐 §5.17.2 R2 子能力）**：函数规则改为按声明顺序在执行时展开；对象写入进入暂存区，后续函数可用 `$staged.<对象类型>.<主键>.<字段>` 读己之写，全部编辑仍共用同一事务、审批、幂等与审计。全量 880 passed。
- **语义索引自动重建（2026-12-07）**：对象写入、归档恢复、动作执行、CSV 导入、同步完成与本体发布均投递 `semantic_reindex` job（按项目+对象类型合并），worker 用当前状态重建向量索引；手动 reindex 端点保留。全量 879 passed。
- **实体解析自动裁决（2026-12-07，补齐 §5.17.4 R4 子能力）**：`entityResolution` 新增 `sourcePriority` / `confidenceFields` / `confidenceThreshold` / `goldenFields` / `autoMerge`；`find_duplicates` 返回 suggestedSurvivor、confidence、goldenRecord，`merge` 支持来源优先级选 survivor 与黄金记录回填，`auto-merge` 端点 + worker 巡检批量裁决并写审计。OpenAPI 219 路径 / 261 操作，全量 878 passed。
- **值级语义与物化派生（2026-12-06，补齐 §5.17.1 R1 子能力）**：`valueType` 的 `precision` 与 `date`/`timestamp` ISO 语义在写入时执行（`VALUE_TYPE_PRECISION/DATE_INVALID/TIMESTAMP_INVALID`）；`derived.materialized: true` 的值写入对象数据并可筛选/聚合/导出，表达式型每次写入重算、跨关系聚合型由 `POST /ontology/derived/refresh` 显式刷新并写审计。OpenAPI 218 路径 / 260 操作，全量 875 passed。
- **FDE 自动化交付闭环（2026-12-05，补齐 §5.17.3 R3）**：`spec.automations` 支持阈值/筛选/时间窗/数据集刷新/组合条件，动作/函数/通知/回退效果，暂停静默与手动执行；4 个管理端点 + Web「Ontology · 自动化」页（截图 93），演示包加入关键缺陷通知规则并刷新快照。`llms.txt` 补齐 `semantic_search`。OpenAPI 217 路径 / 259 操作，全量 870 passed。
- **四场景串联演示与自动彩排（2026-12-05）**：`docs/demo-walkthrough.md` 改为 20 分钟 S1–S4 闭环 + 三项失败场景脚本；`scripts/demo_rehearsal.py` 增加四场景页面、调查证据与动作链闭环检查（独立审批人 subject），修复 `--outage-exclusion` 未生效；证据本体查询超时放宽到 60s。实跑一轮 35/35 通过、四场景均 100% 闭环，演示库重拍为无运行时事故对象的干净基线；无新页面/端点，截图保持 92。
- N1–N5 与客户场景 S1/S2/S3/S4 已完成；四个客户场景均达 100% 可演示闭环，并已串联为可一键复位的 20 分钟演示与自动彩排，后续扩展以客户实际场景驱动，详见复审文档 §5 与 §6 开放问题。

### 11.9 当前完成度与剩余边界（2026-12-09）

**结论**：按 §11.7 的「功能优先」口径，主体功能缺口已全部关闭。证据：P0/P1 全批、R1–R4、N1–N5、S1–S4 均已交付；OpenAPI 227 路径 / 269 操作；手册 95 张截图；全量 894 passed；`demo_rehearsal.py --rounds 3 --json` 含断网/重启演练 110/110 通过，四场景三轮均 100% 闭环。

#### A. 明确不做（产品边界，不算缺口）

| 方向 | 不做的内容 | 原因/替代 |
|---|---|---|
| 低代码搭建 | 面向客户的拖拽搭建器、完整 Workshop/Slate/Quiver 画布、BI 报表 | FDE-led 口径：用 schema/配置即代码生成客户日常界面，客户不自建 |
| 分析 | Map/Gantt/流程挖掘、图算法 | 用现有 Object Explorer 的图表/对象集比较/配置化 pivot + 本体图谱替代 |
| Agent | Agent Builder/Manager、Chatbot Studio、逻辑编排式 LLM 配置 | 用受限 MCP builder profile + Copilot 工具轨迹替代 |
| 文档 | OCR/VLM 文档抽取 | 文本附件分块检索可用；PDF/图片返回 `DOCUMENT_EXTRACTION_UNSUPPORTED` |
| 运维/连接器 | 真实流式索引（Flink/Kafka）、SAP/Salesforce 原生连接器 | CSV/REST/PG 连接器 + outbox/Webhook 已覆盖演示与首批客户 |
| 协同/生态 | Marketplace、实时协同编辑、项目级自定义角色 | 通过租户/项目/组与本体版本治理，不引入客户自助角色体系 |
| 通知 | 业务通知邮件通道 | 站内通知中心 + Webhook outbox；邮件网关属基础设施项 |

#### B. 按用户口径延后（非功能与商业化，不计入功能缺口）

计费/用量配额、自定义域名、多区域与数据驻留、Helm/HA、容量规划与灾备、英文 i18n、移动端适配、无障碍。详见 §11.6.4 与复审文档 §0。

#### C. 已交付能力的已知实现边界（需知晓，不等于未完成）

| 能力 | 边界 | 文档/端点依据 |
|---|---|---|
| staged writes | ~~预览不支持暂存引用~~ ✅ 2026-12-10 已补：只读预览按规则顺序模拟 `$staged` 并显示字段级 before/after；预览仍不落库 | §11.8「staged writes 预览 + 多源黄金记录写回」、手册 05 |
| 多源视图 | ~~只读合并、结果不持久化~~ ✅ 2026-12-10 已补：`POST .../write-back` 受治理回写黄金记录；实体解析自动裁决仍负责去重后的软归档 | §11.8「staged writes 预览 + 多源黄金记录写回」、手册 03 |
| 语义索引 | ~~不是逐对象增量~~ ✅ 2026-12-10 已补：单对象写入用 `semantic_index_object` 增量 upsert/删除；批量导入/同步/发布仍整类型重建 | §11.8「语义索引增量重建」、手册 09 |
| 实体解析 | ~~简单字段一致性比例~~ ✅ 2026-12-11 已补：可解释的加权字段一致度 + 来源优先级加分；仍非统计学习模型，`autoMerge` 需显式开启 | §11.8「实体解析置信度模型」、手册 07 |
| 值类型 | `precision/scale/min/max` 与日期/时间戳在写入时执行；`unit`/`displayFormat` 为展示元数据，不改变存储值 | §11.8「值级语义与物化派生」、手册 03 |
| 派生属性 | 表达式型可筛选/排序/分面/聚合/导出；跨关系聚合型物化后需 `POST /ontology/derived/refresh` 显式刷新 | 手册 03「派生属性」 |
| MCP builder profile | ~~API Key 没有 builder scope~~ ✅ 2026-12-10 已补：`ontology:write` scope 映射 builder 角色，可读写草稿并提交发布提案，仍不能发布 | §5.13 交付状态、手册 09 |
| Object Explorer | ~~不是自由 pivot 交叉表~~ ✅ 2026-12-11 已补：`spec.explorerPivots` 配置化双维度交叉表；边界：维度/指标由 FDE 预先声明，非客户自助拖拽 | §11.8「Object Explorer pivot」、手册 06 |
| OSDK | ~~不提供订阅安装通道~~ ✅ 2026-12-11 已补：registry-ready 包 + 版本固定 + distribution manifest + 审计化订阅；边界：平台不代为上传 npm/PyPI，凭据与发布流水线在客户侧 | §11.8「OSDK 正式分发」、手册 09 |
| markings/CBAC | ~~单元格级标记、沿关联对象/AI 输出的传播继承仍未做~~ ✅ 2026-12-10 已补：对象数据 `_cellMarkings` / `_cellClassification` 逐字段执行；关联对象在链接列表与跨关系聚合前过滤，语义索引排除敏感字段与单元格标记值，搜索结果按主体验证；剩余：沿多跳关系继承的自动传播策略（需显式声明） | §11.8「CBAC 传播与单元格级标记」、手册 03/04/09 |
| 分支治理 | ~~Global Branching 仍未做~~ ✅ 2026-12-11 已补：跨本体包内 object/action/query/view/automation/分析面板/解析/保护资源/多源视图的分支审阅与冲突标记；✅ 2026-12-16 扩展到外部 app/pipeline 配置即代码资产的分支审阅与留痕 | §11.8「Global Branching」、D10、手册 03 |
| 外部副作用 | ~~外部系统副作用自动撤回仍未做~~ ✅ 2026-12-10 已补：补偿/revert 生成 `<topic>.withdraw` 事件（幂等）；边界：外部消费方必须实现 withdraw 操作，平台不保证对端业务已执行的外部动作可物理撤销 | §11.8「外部副作用撤回 + API Key builder scope」、手册 05 |

若未来继续向「完整对标 Palantir」推进，剩余的结构性工作是 **跨外部 app/pipeline 行业配置的全局分支**（当前 Global Branching 覆盖本体包内资源）与 **CBAC 沿多跳关联的自动继承策略**；二者均不在当前确认的功能优先范围内。

### 11.10 下一阶段路线（2026-12-10 起：先私有化生产可用，再 SaaS 化）

用户口径：**先完成 §11.9 C 组已知实现边界的完善，确保单客户生产级私有化部署可用，然后再拓展产品边界到 SaaS 化。** 在此之前不再新增面向广谱客户的产品功能。

| 阶段 | 目标 | 范围 | 退出条件 |
|---|---|---|---|
| **A. 已知边界完善** | 消除 §11.9 C 组中影响生产可用性的限制 | 按优先级逐轮：① CBAC 沿关联对象/AI 工具输出传播 + 单元格级标记（✅ 2026-12-10）；② 外部副作用自动撤回/补偿（✅ 2026-12-10）；③ API Key 的 `ontology:write_draft` builder scope（✅ 2026-12-10）；④ 语义索引增量重建（✅ 2026-12-10）；⑤ staged writes 只读预览（✅ 2026-12-10）；⑥ 多源视图黄金记录写回（✅ 2026-12-10）；⑦ 实体解析置信度模型（✅ 2026-12-11）；⑧ Object Explorer pivot（✅ 2026-12-11）；⑨ OSDK 正式分发通道（✅ 2026-12-11）；⑩ Global Branching（✅ 2026-12-11）。纯产品深度项（⑧–⑩）排在私有化必需项之后 | 每项有实现、PG/API 测试、手册与 §11.9 C 组状态更新 |
| **B. 单客户私有化生产可用** | 可交付、可运维、可恢复、可观测 | K8s 清单渲染 + HA 基线（✅ 2026-12-11）、备份/恢复演练（✅ 2026-12-11）；容量规划、Prometheus/Grafana 监控与告警路由（✅ 2026-12-11）、SLO/Runbook（✅ 2026-12-11）、生产认证与安全加固（多跳 markings 自动继承 ✅ 2026-12-14；API 安全响应头 + 生产 HSTS ✅ 2026-12-17）、升级与回滚手册（演练 ✅ 2026-12-14）、长稳（soak）与容量基线（✅ 2026-12-14） | 在私有化目标环境完成一次完整部署→恢复→升级→回滚演练；监控告警可用；Runbook 覆盖 10 个运维场景；三轮彩排仍全绿 |
| **C. SaaS 化** | 多租户规模化与商业化 | 计费/用量配额（计量基础 ✅ 2026-12-18）、自定义域名（✅ 2026-12-18）、多区域与数据驻留（配置/导出护栏 + K8s 清单贯通 ✅ 2026-12-18）、英文 i18n（API 错误文案双语 ✅ 2026-12-18；Web 全量本地化待排期）、移动端、无障碍、Marketplace/生态 | A/B 已完成，按此顺序推进 |

阶段 A 优先级说明：①–④直接影响单客户生产环境的**安全合规、误操作恢复、自动化身份与检索性能**，先做；⑤–⑦提升一致性体验；⑧–⑩属产品深度扩展，可在私有化验收后按客户需求启动。

### 11.11 Palantir 功能性特性再对照与阶段 D 需求规划（2026-12-12）

> 口径：本节只讨论**功能性特性**（用户可感知的建模、数据、分析、动作、治理、AI、应用交付能力）。HA、备份、监控、性能、容量、灾备、i18n、移动端、部署形态等属于阶段 B/C，不在此处重复。§11.9 的「主体功能缺口全部关闭」是针对最初功能优先审计；本节是面向 Palantir 完整平台特性的一次更深对照，二者不矛盾。

#### A. 功能性对照摘要

| 域 | 已交付（✅） | 部分/未交付（◐/✗） | 明确不做（⛔） |
|---|---|---|---|
| Ontology | 对象/关系/动作/属性/接口/共享属性/查询类型、draft/diff/版本/回滚、Value Type 写入校验、属性元数据、派生属性（含跨 link 聚合与物化）、link properties、type groups、接口契约与实现者、对象视图、附件 | 派生属性 search-around（引用单个关联对象字段）✗；跨类型对象集组合 ◐；时序插值/降采样 ◐；AI 辅助建模 ✗ | Interface 继承/接口级动作约束、geopoint/地图/Gantt/流程挖掘、RDF/JSON-LD 兼容层 |
| 数据集成 | 连接器框架 + PG/REST/CSV/通用 JDBC/OData、剖析/映射/增量/调度/血缘、文件 glob/对象存储 CSV/JSONL、CDC、质量门禁与隔离区、实体解析（加权置信度/自动裁决/黄金记录/写回） | 对象历史快照回放 ✅ 2026-12-16 | SAP/Salesforce 原生连接器、Flink/Kafka 流式索引、跨记录 unique 自动判定 |
| 分析应用 | 对象浏览器、保存视图、全局搜索、Explorer 图表/对象集比较/pivot、配置即代码 Object View/Inbox、scenario what-if、控制塔/质量/供应链/订单 360 + S1–S4 闭环 | Object View 评论/版本 ✅（评论 + @提及 + 动作契约行内编辑）；版本仍复用本体版本 | Workshop/Slate/Quiver 搭建器、BI 报表、面向客户的拖拽规则编辑器 |
| 动作与治理 | Action 契约/事务/幂等/审批/审计/outbox、CEL 函数与 staged writes、补偿/revert/`<topic>.withdraw`、Automations 全效果、dry-run、对象级策略 + 单元格标记 + CBAC 传播、Global Branching + 受保护资源 + blast radius | Action Log 作为本体对象类型 ✅；inline edit ✅ 2026-12-15（经动作契约）；多跳 markings 自动继承 ✅ 2026-12-14；跨外部 app/pipeline 分支 ✅ 2026-12-16；受限 Python 沙箱 ✅ 2026-12-17（AST 白名单子集，非任意代码） | 任意代码/自定义容器、项目级自定义角色 |
| AI | 模型网关 + token 预算/护栏、MCP runtime/builder、Copilot 工具循环/引用/提案/SSE、pgvector 增量语义索引、文档分块检索、Evals golden/实验对比、混合检索（BM25 + 向量）+ FDE 概念词条 + golden 检索评测 | 语义层概念/指标 RAG ✅（概念词条/同义词 + 混合检索）；真实 LLM-as-judge ✗（批次明确不做） | Agent Builder/Manager、Chatbot Studio、AIP Logic、OCR/VLM 抽取 |
| 交付/协作 | OpenAPI/REST/开发者控制台、API Key scope、OSDK registry-ready 包与版本订阅、FDE support grant/提案、租户/成员/组/角色、OIDC/SAML/SCIM/MFA、通知中心、审计保留 | 业务通知邮件通道（基础设施项） | Marketplace、实时协同编辑、多租户计费/域名/多区域 |

#### B. 下一阶段功能候选（单一客户可完整交付）

| # | 候选 | 用户价值 | 边界 | 规模 | 验收口径 |
|---|---|---|---|---|---|
| D1 | AI 辅助建模（FDE 侧）✅ 2026-12-12 | 从 DDL/表结构/CSV 表头生成本体草稿与属性/映射建议，压缩 FDE 建模时间 | 不做 OCR/VLM；产出可 diff/review 的 draft，不自动发布；建议可逐条覆盖；写审计 | M | 20 表 DDL 生成通过 schema 校验的可发布草稿；PK/title/link/映射建议准确率 ≥80%；逐条可 diff/撤销 |
| D2 | Action Log 作为本体对象类型 ✅ 2026-12-12 | 执行历史一等公民，可查询/作图/异常语料/评测集 | 只读投影 + 指向目标对象的 link；不产生新写入口；沿用审计与 CBAC | M | Explorer 可按类型/结果/时间/actor 查询与作图，一跳到目标对象；敏感字段脱敏 |
| D3 | 派生属性 search-around ✅ 2026-12-13 | 引用单个关联对象字段（如订单.客户名），不再源系统预计算 | 一跳、只读、深度/步数门禁；不引入任意代码 | M | 同一派生字段在列表筛选/排序/分面/聚合/导出与详情一致；超限发布被拒；无裸 SQL |
| D4 | 混合检索 + 概念/指标语义层 ✅ 2026-12-13 | Copilot 回答更准，能命中业务概念而非字面向量 | BM25(tsvector/中文 bigram) + 向量融合；FDE 配置概念词条；不做外部模型训练 | M | golden eval 上相对纯向量有可测提升；结果带对象引用；检索出口按 CBAC 过滤 |
| D5 | 通用 JDBC/OData 连接器 ✅ 2026-12-14 | 私有化客户接入真实 Oracle/SQL Server/SAP OData 等系统 | 仅通用协议适配器；不含 SAP/Salesforce 原生语义连接器与流式；复用映射/增量/血缘/写回 | L | 完成剖析→映射→增量同步→血缘→写回闭环；失败可见可重试；不新开裸写通道 |
| D6 | Object View 评论 / inline edit ✅ 2026-12-15 | 业务用户在收件箱与列表内快速留痕/改字段 | 异步评论、非实时协同；inline edit 必须经动作契约，禁止裸 PATCH | S | 评论可 @人、按对象聚合、写审计；inline edit 与表单共用校验/权限/幂等 |
| D7 | 细粒度资源版本（视图/函数/自动化）✅ 2026-12-16 | 单独回滚某个配置资产，不必回滚整本体 | 与 Global Branching/本体版本互补，不重复 | M | 各资产有版本列表/diff/单独回滚；回滚写审计且不破坏本体发布版本 |
| D8 | 对象历史视图 / 快照回放 ✅ 2026-12-16 | 合规与质量追溯「当时的对象长什么样」 | 基于 revision + 审计，只读；不引入时序库 | L | 按时间点查看历史态并与当前 diff；可导出；不产生写路径 |
| D9 | 沿多跳关系 markings 自动继承 ✅ 2026-12-14 | 补齐 CBAC 最后治理边界 | 需显式声明传播策略；不改变已交付单跳/单元格规则 | M | 声明后跨 2+ 关系的对象/派生/AI 输出按标记收敛；未声明时行为不变 |
| D10 | 跨外部 app/pipeline 配置全局分支 ✅ 2026-12-16 | 把 Global Branching 扩展到本体包外 FDE 配置资产 | 仅配置即代码资产；与包内分支互补 | L | 外部配置变更在分支审阅中标记 added/removed/conflict 并留痕 |
| D11 | 受限 Python 子集函数沙箱 ✅ 2026-12-17 | 突破 CEL 表达力天花板而不引入任意代码 | WASM/隔离进程、无网络/文件/进程、确定性/超时/版本化/单测 | L | 同一动作可用受限 Python 表达并通过现有单测/发布/审计/幂等；越界能力被阻断 |

#### C. 阶段 D 推荐范围（按单一客户可完整交付优先级）

1. **D1 AI 辅助建模** — 唯一具乘数效应的 FDE 产能杠杆，完全复用模型网关/MCP builder/schema 校验，零新基础设施。
2. **D2 Action Log 作为对象** — 列在 UI 逆向「最值得抄 7 项」且至今未做；把已交付动作运行时/审计变成可分析资产，与 Evals/Explorer 咬合；纯只读投影。
3. **D3 派生属性 search-around** — 语义表达力最后一块具体拼图；规模 M、边界清晰，直接强化「不预计算即可忠实建模」主张。
4. **D4 混合检索 + 概念/指标语义层 ✅ 2026-12-13** — 客户可感知的 Copilot 质量提升；复用增量索引与 tsvector，不触碰被排除的 Agent Builder/OCR。
5. **D5 通用 JDBC/OData 连接器 ✅ 2026-12-14** — 私有化客户接入真系统的最高价值项；刻意限定通用协议，避开明确排除的原生连接器与流式。

已完成：D6（2026-12-15）、D7/D8/D10（2026-12-16）、D11（2026-12-17，AST 白名单受限子集，不放宽任意代码边界）、D9（并入阶段 B 安全加固，2026-12-14）。阶段 D 候选全部收口。

#### D. 明确排除（不计入阶段 D）

- 非功能/稳定性：HA、备份、监控、性能、容量、灾备、长稳、安全加固（阶段 B）。
- SaaS/商业化：计费、域名、多区域、数据驻留、i18n、移动端、Marketplace（阶段 C）。
- 产品边界/傻瓜化：客户拖拽搭建器、Workshop/Slate、BI 报表、客户自助规则编辑器、Agent Builder/Manager、实时协同、OCR/VLM、流式索引、原生 SAP/Salesforce 连接器、图算法、RDF/JSON-LD 兼容层。
- 批次拍板不做：Interface 继承、跨记录 unique 自动判定、真实 LLM-as-judge。

### 11.12 竞争复审与下一批候选（2026-12）

- 新增 [`docs/ontology-competitive-review-2026-12.md`](./docs/ontology-competitive-review-2026-12.md)：在既有 Palantir 对照之外，补充 2026-12-16/17 发布的 **Databricks Unity Ontology**（内建 Unity Catalog 的受治理上下文层、Ontology Manager GA、MCP 双向知识回流、开放格式与配置即代码）与 **NVIDIA Auto-Ontology**（Build/Answer/Evaluate/Exchange 四个开源工具包、schema→草稿→专家认证、schema-only 对照评测、Ossie 交换）。
- 结论：ODP 在“动作事务 / 审批 / 写回 / CBAC / 版本与分支 / 私有化交付”上领先；主要缺口在“agent 知识回流、本体即代码 API、RDF/OWL/Ossie 交换、本体健康度、仅 schema vs 有本体的对照评测”。
- 候选路线 **E1–E6**（知识回流与审阅 → 开放交换 → 健康度 → 对照评测 → 自动生成 → 外部 agent 网关）**已全部完成（2026-12）**，全量 1028 passed，OpenAPI 265/315，迁移头 0051_agent_gateway。不追低代码搭建器、图算法、GPU 分析栈、lakehouse 重引擎与 Marketplace。
- **剩余特性排序**：见 [`docs/remaining-feature-prioritization.md`](./docs/remaining-feature-prioritization.md)；建议 P0 = 无障碍合规 / 移动端适配 / 跨类型对象集组合，P1 = 时序插值 / Web i18n / 地理甘特流程挖掘，P2 = 完整 RDF/OWL / Marketplace；排除清单维持不变。
- **排除项逐项理由**：见 [`docs/exclusion-rationale.md`](./docs/exclusion-rationale.md)，按产品定位/治理确定性/部署成本/商业方向四类标准解释，并给出重新评估门槛。
- **E1 交付**：`knowledgePages`（draft/certified）+ `ontology_feedback`（迁移 0050）+ MCP `ontology_search`/`ontology_submit_feedback`/`ontology_create_page` + 4 个 REST 操作；draft 不进运行时，认证后经 draft→publish 生效。OpenAPI 259/308。
- **E2 交付**：`OntologyExchangeService` 导出 Ossie 兼容 YAML / RDF-OWL Turtle 子集，导入只写 draft 并写审计；2 个 REST 操作。OpenAPI 261/310。
- **E3 交付**：`OntologyHealthService` 从审计/反馈派生使用量、逐页统计与四类缺口建议；`GET /projects/{id}/ontology-health`。OpenAPI 262/311。
- **E4 交付**：`OntologyEvalService` + 示例套件 + CLI + `POST /projects/{id}/ontology-eval`，固定问题/库/模型口径下对比 schema-only 与本体检索证据命中，报告改进/退化。OpenAPI 263/312。
- **E5 交付**：`OntologyAssistService.suggest` 接受 queryHistory/mappingHints，生成带 evidence 的概念/指标定义草稿；不自动发布。OpenAPI 不变。
- **E6 交付**：`agent_gateway_clients`（迁移 0051）+ `AgentGatewayService`，一次性 secret、工具白名单、只读调用、审计与按工具用量；3 个 REST 操作。OpenAPI 265/315。

---

## 12. 风险与缓解

| 风险 | 影响 | 缓解 |
|---|---|---|
| 范围膨胀成低代码平台 | 延期、失焦 | 严格按 MVP 表；P1 进 backlog |
| JSONB 查询性能 | 大租户变慢 | 强制分页、GIN、表达式索引、P1 物化视图 |
| CEL 沙箱漏洞 | RCE/数据泄露 | 无 I/O、长度/时间限制、代码审查、模糊测试 |
| 跨租户泄露 | 致命 | repository 强制 tenant、集成测试、RLS P1 |
| Schema 破坏性变更 | 数据损坏 | 发布前检查、禁止有实例时破坏、备份 |
| 审批并发 | 重复执行 | 行锁 + 状态机 + 唯一约束 |
| MCP 被滥用 | 数据拖取/误操作 | scope、限流、审批、审计、无 raw SQL |
| 手工录入绕过业务规则 | 数据不一致 | `form: false` 隐藏动作管理字段、high/critical 收紧权限、系统 action + 统一审计 |
| 导入脏数据 | 业务错误 | 预览、类型校验、错误报告、upsert 审计 |
| SaaS 运维复杂 | 不稳定 | 模块化单体、托管 PG、Helm、SLO、runbook |
| Palantir IP 风险 | 法务 | 只借鉴公开原语；自有 UI；不复制代码/文案；FTO 审查 |
| Agent 误用高风险动作 | 业务损失 | 审批、风险等级、agent 不能审批、幂等 |

---

## 13. 决策与开放问题

### 13.1 已拍板

- 自助注册：MVP 支持邮箱注册，同时保留邀请；企业关闭自助注册的开关放 P1。
- Overlay：历史决策为「MVP 只做模板克隆」；L1/L2 Overlay 与另存模板现转入 §11.7 R4（2026-11-25 校正）。
- 数据入口：手工表单 + CSV 都必须在 MVP 可用。

### 13.2 开放问题

1. 模板中的占位角色如何绑定？MVP 用“发布前 warning + 管理员手动映射”，是否需要强制阻断？
2. ~~审批 quorum 是否 MVP 就支持 N>1？~~ **已解决**：多级/串行审批与 UI 已交付（§9.75–§9.77）。
3. ~~对象软删除后是否允许恢复？~~ **已解决**：恢复 API/Web 已交付（§9.94）。
4. ~~审计保留 365 天是否满足首批客户？~~ **已解决**：默认 365 天 + 租户级策略/法律保全已交付（§9.96）；具体合同天数仍需商务确认。
5. ~~是否需要在 MVP 提供 webhook？~~ **已解决**：订阅/签名/投递/DLQ 已交付（§9.82–§9.83）。
6. 是否允许 builder 直接执行动作？当前允许；若客户要求职责分离，可在 P1 加策略。
7. 多语言：当前中文优先、i18n-ready；英文 UI 放 P1。
8. 数据驻留/私有化部署：MVP 单区域 SaaS；私有化用同一 Helm chart，P1 支持。
9. 计费：MVP 手动合同；P1 接 Stripe/用量计费。
10. 手工录入默认 `operator+` 可新建/编辑、归档仅 owner/admin；是否需要项目级/对象级收窄？P1。

---

## 14. 附录

### A. 术语

| 术语 | 含义 |
|---|---|
| Ontology | 对象、属性、关系、动作、约束的集合 |
| Object Type | 业务对象类型，如 Order、Supplier |
| Link Type | 对象之间的关系类型 |
| Action Type | 可执行动作的契约 |
| System Action | 平台按 Object Type 生成的数据录入动作（create/update/archive） |
| Revision | 对象或 draft 的单调递增版本号，用于乐观锁 |
| form projection | `projections.form`，控制属性是否出现在生成的手工录入表单 |
| Draft | 未发布的 schema 版本 |
| Published | 已发布、不可变的 schema 版本 |
| Overlay | 在基础 schema 上做租户扩展（§11.7 R4） |
| Support Grant | 客户授权 FDE 限时访问 |
| Outbox | 事务内写事件、事务后投递的模式 |
| CEL | Common Expression Language |
| MCP | Model Context Protocol |
| TTFO | Time to First Ontology |

### B. 示例 schema

完整示例见：

- `schema/examples/retail-supply-chain.pack.yaml`
- `schema/examples/acme-retail.overlay.yaml`（P1 overlay 参考）

最小片段：

```yaml
apiVersion: odp/v1alpha1
kind: OntologyPack
metadata:
  name: supplier-approval
  version: 0.1.0
  layer: L1
  tenant: "*"
spec:
  objectTypes:
    - apiName: Supplier
      displayName: 供应商
      pluralDisplayName: 供应商
      status: active
      primaryKey: supplierId
      titleKey: name
      properties:
        - apiName: supplierId
          displayName: 供应商 ID
          dataType: { type: string }
          required: true
          unique: true
        - apiName: name
          displayName: 名称
          dataType: { type: string }
          required: true
        - apiName: riskTier
          displayName: 风险等级
          dataType:
            type: enum
            values: [low, medium, high]
          required: true
  actionTypes:
    - apiName: ApproveSupplier
      displayName: 审批供应商
      status: active
      parameters:
        - name: supplier
          displayName: 供应商
          dataType:
            type: objectRef
            objectType: Supplier
          required: true
        - name: comment
          displayName: 审批意见
          dataType: { type: string }
          required: true
      rules:
        - type: modifyObject
          object: "$supplier"
          assignments:
            riskTier: low
      permissions:
        execute:
          roles: [admin]
      governance:
        riskTier: high
        autonomy:
          maxLevel: L3
          requiresHumanApproval: true
          approval:
            roles: [admin]
            quorum: 1
      audit:
        enabled: true
```

### C. 错误码

| Code | HTTP | 说明 |
|---|---|---|
| `AUTH_REQUIRED` | 401 | 未登录 |
| `AUTH_INVALID` | 401 | token 无效/过期 |
| `EMAIL_ALREADY_EXISTS` | 409 | 邮箱已注册 |
| `EMAIL_NOT_VERIFIED` | 403 | 邮箱未验证 |
| `INVITE_INVALID` | 422 | 邀请无效/过期 |
| `FORBIDDEN` | 403 | 无权限 |
| `SCOPE_REQUIRED` | 403 | API Key scope 不足 |
| `HUMAN_SESSION_REQUIRED` | 403 | 该端点只接受人类 JWT（如手工录入、审批） |
| `SELF_APPROVAL_FORBIDDEN` | 403 | 高风险自批 |
| `TENANT_NOT_FOUND` | 404 | 租户不存在/无权 |
| `PROJECT_NOT_FOUND` | 404 | 项目不存在/无权 |
| `OBJECT_TYPE_NOT_FOUND` | 404 | 对象类型不存在 |
| `OBJECT_NOT_FOUND` | 404 | 对象不存在 |
| `OBJECT_ALREADY_EXISTS` | 409 | 主键重复 |
| `OBJECT_VALIDATION_FAILED` | 422 | 手工录入字段校验失败 |
| `ACTION_NOT_FOUND` | 404 | 动作不存在 |
| `ONTOLOGY_INVALID` | 422 | schema 校验失败 |
| `ONTOLOGY_NOT_PUBLISHED` | 409 | 项目无已发布 schema |
| `VERSION_CONFLICT` | 409 | 并发发布/草稿 revision/对象 revision 冲突 |
| `ACTION_VALIDATION_FAILED` | 422 | 参数校验失败 |
| `ACTION_CRITERION_FAILED` | 422 | 提交条件失败 |
| `ACTION_PERMISSION_DENIED` | 403 | 动作执行权限不足 |
| `ACTION_ALREADY_EXECUTED` | 409 | 幂等键已用于不同请求 |
| `ACTION_RULE_NOT_SUPPORTED` | 422 | 规则原语不支持 |
| `APPROVAL_NOT_PENDING` | 409 | 审批状态不允许操作 |
| `IMPORT_INVALID_ROW` | 422 | 导入行错误 |
| `IMPORT_TOO_LARGE` | 413 | 文件/行数超限 |
| `INVALID_FILTER` | 400 | 筛选字段/操作符非法 |
| `RATE_LIMITED` | 429 | 限流 |
| `INTERNAL_ERROR` | 500 | 未预期错误 |

### D. 种子数据

`make seed` 创建：

- 租户：`Acme Retail`（slug `acme`）
- 用户：`owner@acme.test` / `builder@acme.test` / `operator@acme.test`
- 项目：`Retail Supply Chain`
- Schema：来自 `retail-supply-chain.pack.yaml`
- 对象：
  - 10 个 Supplier
  - 20 个 SKU
  - 50 个 Order
  - 20 个 Shipment
  - 30 个 Refund
- 动作：
  - `ApproveRefund`（高风险，需审批）
  - `ShipOrder`（中风险，无需审批）
- 审计：预置几条示例事件
- API Key：`odp_demo_...`（仅本地）

### E. Coding agent 规则

1. 先读本 PRD、`schema/odp-ontology-pack.schema.json`、`schema/README.md`。
2. 按里程碑实现，不一次性铺满所有模块。
3. 不发明 API；以本 PRD 的端点表和 OpenAPI 为准。
4. 所有 DB 查询必须带 `tenant_id`；禁止裸查询。
5. 所有写操作必须有权限检查 + 审计 + 事务。
6. 所有动作必须幂等；MCP 与 REST 共用 service。
7. 所有错误必须结构化；不泄露堆栈/SQL。
8. 所有新表必须有迁移、索引、租户列。
9. 所有 UI 页面必须有 loading/empty/error 状态。
10. 所有依赖必须 license 审查；禁止 AGPL。
11. 不复制 Palantir UI/文案/资产；使用自有设计。
12. 偏离 PRD 必须写 `docs/adr/NNN-*.md`。
13. 每个里程碑结束跑：unit + integration + E2E + OpenAPI diff + schema validate。
14. 提交前跑 `make check`；CI 必须绿。
15. 关键路径不允许 `TODO`、`pass`、mock 数据。
16. 手工录入/编辑必须走 `system:create/update/archive` executor，不允许在路由里直接 `UPDATE objects`；表单由 schema 生成。

### F. 上线检查清单

**产品**

- [ ] 自助注册与邀请制都可用
- [ ] 模板安装可用
- [ ] 手工新建/编辑/归档通过
- [ ] 动态表单覆盖 MVP 数据类型
- [ ] `projections.form: false` 字段不可手工写入
- [ ] high/critical 对象手工编辑仅 builder+
- [ ] 并发编辑返回 409，不覆盖数据
- [ ] CSV 导入 10 万行通过
- [ ] 手工录入与 CSV 数据在同一对象表/审计中
- [ ] 对象浏览器筛选/分页通过
- [ ] 动作执行/审批/拒绝/幂等通过
- [ ] 手工录入幂等通过
- [ ] FDE support grant 过期/撤销通过
- [ ] MCP runtime/builder 通过
- [ ] 审计导出通过

**安全**

- [ ] 跨租户测试全绿
- [ ] API Key 撤销即时生效
- [ ] 高风险动作不能自批
- [ ] API Key 不能调手工录入/审批端点
- [ ] CEL 沙箱测试通过
- [ ] 依赖/镜像扫描无高危
- [ ] 秘密未入库/入日志
- [ ] 备份加密

**运维**

- [ ] staging 部署成功
- [ ] 迁移可回滚/有说明
- [ ] Grafana 面板可用
- [ ] 告警路由到 on-call
- [ ] 备份恢复演练通过
- [ ] Runbook 覆盖 10 个场景
- [ ] SLO 监控上线

**交付**

- [ ] demo 脚本可重复
- [ ] 客户 onboarding 文档
- [ ] API/MCP 文档
- [ ] 支持 grant 操作手册
- [ ] 数据导出/删除流程
- [ ] 已知限制清单

---

## 15. 结论

ODP Core v0.1 的产品边界可以用一句话概括：

> **用一份 schema，把业务对象、录入表单、关系、动作、审批、审计和 agent 工具同时生成出来；先让一个客户在 30 分钟内跑通，再谈平台化。**

MVP 的核心不是功能多，而是闭环完整：

- 建模能发布。
- 数据能手工录入，也能批量导入。
- 对象能查询。
- 动作能执行。
- 风险能审批。
- 行为能审计。
- Agent 能调用。
- SaaS 能部署和恢复。

只要这八件事稳定，后续的 overlay、连接器、工作流、自主度阶梯才有意义。

