# 距离 Palantir 还有多远：能力盘点、演示路线与制造业案例

> 状态：规划稿（2026-10-31 初稿；**2026-11-19 更新：D1–D9 与 §0.1 现状表已过时**）
> 目标读者：产品、架构、交付、前端/后端/数据工程
> 关联文档：`odp-prd.md`（工作副本，功能契约最新版；`docs/odp-prd.md` 为旧跟踪副本）、`docs/PROGRESS.md`（执行顺序）、
> `palantir-l0-basic-plan.md` 与 `palantir-ui-reverse.md`（用户提供的参考稿，未纳入仓库）
>
> **2026-11-19 更新说明**：第 4 节的 D1–D9 路线已全部交付（D1–D8 演示闭环、D9 认证/多租户），
> §2 的能力差距矩阵与 §0.1 的百分比是 10 月底的快照，阅读时请以 `docs/PROGRESS.md` 与
> `odp-prd.md` §11.6 为准。当前阶段的差距已从「运行时闭环」转为「产品壳与最后一公里」，
> 见文末 **§10 v0.2 产品化补齐计划**。
>
> 结论先行：**我们不需要、也不应该做 Palantir 的全量克隆。** 要拿到“可完整给客户演示”的状态，
> 缺的不是更多 schema 字段，而是把「数据接入 → 本体映射 → 对象索引 → 动作写回 → AI 调用」
> 这条闭环打通。当前闭环只完成了中间一段（本体 + 动作），两端都还是断的。
> （2026-11-19 注：该结论指的是 10 月底状态；两端现已打通，剩余断点在产品化入口与治理可见性。）

---

## 0. 一页纸结论

### 0.1 当前位置

| 层 | 现状 | 判断 |
|---|---|---|
| 本体元模型 | Object/Link/Action/Interface/SharedProperty/Query/Backing/Projections 的 schema 已存在；草稿、校验、diff、发布、版本、回滚、模板可用 | **强**（约 70%） |
| 动作运行时 | 参数校验、CEL、声明式规则、事务、幂等、审计、outbox 写入、审批、执行日志 | **较强**（约 60%） |
| 对象数据 | JSONB 对象表、revision、软删除、手工表单、CSV 导入、关系表、列表筛选 | **中**（约 40%） |
| 数据接入 | PostgreSQL/REST/CSV 连接器、数据集剖析/质量指标、字段映射、增量同步、调度/重试、血缘已可用；缺 CDC、分页 REST、SFTP/对象存储与质量规则执行 | **中**（约 55%） |
| 对象索引/查询 | JSONB + GIN + ILIKE；已具备文本属性搜索、相关度排序、单类型保存对象集、聚合与标量分面、pgvector 语义对象检索（hash-384/OpenAI）；仍缺物化宽表、跨类型对象集、tsvector/中文分词 | **中高**（约 70%） |
| 动作写回 | outbox 只写不投递；没有外部系统适配器、重试/DLQ、补偿 | **弱**（约 20%） |
| AI | 模型网关、Agent 工具循环、MCP 读写工具、提案审批、护栏与 6 个 golden 评测、语义对象检索（RAG v1）、SSE turn 级流式已可用；缺 token 级流式、真实模型端到端评测与自动重建索引 | **中高**（约 65%） |
| 治理 | 角色粗粒度、审计可写可查；classification/sensitive 未执行、无对象级权限、无分支/提案 | **弱**（约 25%） |
| 应用体验 | 设计器、对象浏览器、动作表单、执行日志、图谱、运营控制塔 v1、订单 360 v1、质量调查工作台 v1、供应链风险板 v1、Copilot 侧栏 v1；缺同步/血缘页 | **中**（约 75%） |
| 多租户/认证 | 明确延后；`AUTH_MODE=dev` 仅本地 | **暂不需要**（演示可用 dev） |

> 百分比是主观估计，用于排序，不作为对外承诺。

### 0.2 三条最重要的判断

1. **本体不是“建模页面”，而是“数据 + 身份 + 关系 + 写路径 + 治理”的组合。**
   我们已经有“形状”，缺的是每个 Object Type 背后的数据集、字段映射、刷新状态和写回绑定。
2. **Palantir 的护城河在闭环，不在原语。**
   单看 object/link/action，我们已经接近；但客户演示时真正震撼的是“ERP 里的订单、MES 里的工单、
   CRM 里的客户、HRM 里的人，在同一个对象视图里被串起来，AI 基于它给出建议并安全执行”。
3. **演示不需要 Palantir 的规模，但需要它的“因果链”。**
   演示数据可以只有几十万行，但必须能回答：这条数据从哪来、多久没更新、谁改过、
   AI 为什么这么建议、执行后写回了哪个系统、失败了怎么重试。

### 0.3 建议的终点（Demo Complete）

在 **D8** 达成：

- 4 个模拟业务系统（ERP/MES/CRM/HRM）→ 自动同步 → 20+ 对象类型、30+ 关系、12 个动作。
- 2–3 个 AI 场景可演示：交付承诺、质量根因、供应链风险。
- AI 的读操作有引用，写操作必须走 Action + 审批 + 审计 + 写回。
- 一条命令重置演示数据；20 分钟脚本可重复执行。
- 多租户、SSO、API Key、计费、Helm 等产品化能力**不在演示范围内**，演示后进入 D9。

---

## 1. 评估基准：Palantir 本体平台的四层闭环

把 Palantir Foundry 拆成四个互相咬合的循环，比逐页对比 UI 更有意义：

```
① 数据接入循环
   Source → Connection → Raw/Staging Dataset → Pipeline/Transform → Clean Dataset
        → 调度、增量、血缘、质量、权限

② 本体循环
   Dataset → Object Type (backing + property mapping + PK/title)
        → Link Type (FK / join) → Action Type (rules/criteria/side effects)
        → Object Storage/Index → 查询/对象集

③ 应用循环
   Object View / Explorer / Workshop / OSDK / MCP
        → 人机界面、API、agent 工具

④ AI 循环
   LLM + Ontology Tools + Retrieval + Evals + Guardrails
        → 建议/归因/生成 → 只能通过 Action 写回
```

四层之上还有两层横切能力：

- **治理**：markings、classification、行/列级权限、用途授权、审计、保留、出口控制。
- **工程**：分支/提案、依赖图、影响分析、版本/升级、监控、成本、部署。

**我们的现状**：② 的中后段较强，① 几乎没有，③ 只有只读页面，④ 为零。
所以路线必须**先补 ①，再把 ② 补成“数据绑定版”，然后才做 ③/④**。反过来先做 AI，会得到
一个“会说话但不知道企业发生了什么”的 demo。

---

## 2. 能力差距矩阵

图例：✅ 已有；◐ 部分；✗ 缺失。优先级：**P0** = 演示必需；**P1** = 演示加分/产品化前；**P2** = 暂不做。

### 2.1 本体建模与配置

| 能力 | Palantir 对应 | 现状 | 差距 | 优先级 |
|---|---|---|---|---|
| Object Type 基本结构 | Object Type | ✅ apiName/PK/title/properties/status/interface/backing 声明 | 无 | — |
| Property 类型系统 | Property / Value Type | ◐ 基础类型 + enum/array/struct/objectRef/shared | 单位、精度、时区、货币、附件、时间序列、geopoint 未执行 | P1 |
| 属性来源映射 | Property mapping | ✗ schema 只有声明，没有列/表达式映射 | 无法把数据列变成属性 | **P0** |
| 派生属性 | Derived property | ✗ | 无法表达“按 BOM 汇总成本”“OEE” | P1 |
| Link Type | Link Type | ◐ 方向/基数/FK/join 声明；实例表可用 | 链接属性、来源、时间窗、反向外键自动推导不足 | P1 |
| Interface | Interface | ◐ 属性契约、对象实现校验 | 接口动作、接口对象集、接口级权限缺失 | P2 |
| Shared Property | Shared Property Type | ✅ | 无 | — |
| Action Type | Action Type | ✅ 参数/规则/条件/副作用/权限/治理 | 缺函数规则、外部写回、补偿、dry-run、批量 | **P0/P1** |
| Query Type / Function | Query / Function | ✅ 可声明、参与 diff、只读 SQL 运行时（项目视图/白名单/超时/行数限制） | Python/TS 执行、函数规则 | P1 |
| Object Set | Object Set | ◐ 列表筛选、属性搜索、聚合、单类型保存对象集/运行/CRUD、标量分面 | 跨类型集合、共享权限、多值/区间分面 | P1 |
| Backing / 数据集 | Dataset / Virtual Table / Stream | ◐ schema 有 `backing` | **没有真实数据集、刷新、物化** | **P0** |
| 类型分组/领域 | Type Group | ✗ | 20+ 对象时导航会失控 | P1 |
| 默认系统动作生成 | Generated actions | ◐ 系统录入语义已内置 | 未作为可查看/可定制的 ActionType 暴露 | P1 |
| 模型分支/提案 | Branch / Proposal | ✗ 只有单 draft | 无评审、无影响范围、无按 delta 合并 | P1 |
| Overlay / 行业包升级 | Marketplace / Model Pack | ◐ 模板安装一次 | 无 L2 overlay、无升级/迁移 | P1 |
| 依赖图/影响分析 | Blast radius | ◐ diff + 发布校验 | 无“改这个字段影响哪些动作/页面/同步” | P1 |
| AI 辅助建模 | AIP-assisted modeling | ✗ | 从 DDL/文档生成 pack、建议映射 | P2 |
| 模型导出 | Export | ✅ YAML/JSON | RDF/JSON-LD 未做 | P2 |

### 2.2 数据接入、映射与集成

| 能力 | Palantir 对应 | 现状 | 差距 | 优先级 |
|---|---|---|---|---|
| 连接器框架 | Data Connection | ✅ | connection/dataset/测试连接/凭据脱敏已可用 | **P0** |
| 关系库连接器 | PostgreSQL/Oracle/SQL Server | ✅ PostgreSQL | Oracle/SQL Server 后续 | **P0** |
| REST/JSON 连接器 | REST API source | ✅ GET | 分页、POST 查询、OAuth 刷新后续 | **P0** |
| 文件/SFTP 连接器 | File source | ◐ 本地 CSV | 无 SFTP/对象存储、目录监听、增量文件 | P1 |
| 企业应用连接器 | SAP/Oracle/Salesforce/Workday | ✗ | 演示用模拟 schema；真实连接器后续 | P1 |
| 数据集/字段剖析 | Dataset profiling | ✅ | 类型、空值率、基数、样例、主键建议 | **P0** |
| 对象/属性映射 | Ontology mapping | ✅ | 字段→属性、枚举、默认值、出向链接 | **P0** |
| 主键/外键推导 | Key mapping | ◐ 主键建议 | 外键仍由映射人工声明 | **P0** |
| 全量/增量同步 | Batch / Incremental | ✅ 批量 | watermark、tombstone、幂等 upsert；CDC 后续 | **P0** |
| 调度与重试 | Schedules | ✅ | 手动/小时/每日、单飞、失败重试 | **P0** |
| 实体解析/去重 | Entity resolution | ✗ | 供应商/客户多源合并、黄金记录 | P1 |
| 多源冲突策略 | Source priority | ✗ | 按属性优先级/最后写入/人工裁决 | P1 |
| 数据质量 | Data health | ◐ 剖析指标 | 必填/类型/枚举/唯一/引用完整性规则与隔离区后续 | **P0** |
| 血缘 | Lineage | ✅ | connection→dataset→object→action；外部目标由 D4 写回衔接 | **P0** |
| 写回外部系统 | Writeback | ✗ outbox 只写入库 | 适配器、签名、重试、DLQ、补偿 | **P0** |
| 流式/Kafka | Streaming | ✗ | 演示不需要，P2 | P2 |
| CDC/Debezium | CDC | ✗ | P1 再做 | P1 |

### 2.3 对象存储、查询与索引

| 能力 | Palantir 对应 | 现状 | 差距 | 优先级 |
|---|---|---|---|---|
| 对象当前态 | Object Storage | ✅ JSONB + revision + 软删 | 无宽表/列存，复杂聚合弱 | — |
| 唯一/软删/幂等 | — | ✅ | 无 | — |
| 物化索引 | OSv2 index | ✗ | 列表/关系查询主要靠 JSONB GIN | P1 |
| 对象集与聚合 | Object Set | ◐ 数值/时间/文本聚合与 group by；单类型保存视图；文本属性搜索；标量属性分面；内置指标目录 | 跨类型集合、可配置 KPI 模板、共享权限、多值/区间分面 | P1 |
| 全文/模糊检索 | Search | ◐ title/PK ILIKE + pg_trgm 可选 | 无中文分词、属性级搜索、排序相关性 | P1 |
| 语义检索 | Vector property / RAG | ◐ pgvector 语义对象检索 v1（hash-384/OpenAI，手动 reindex） | 对象写入/发布自动重建索引、真实模型端到端评测、语义层（概念/指标）RAG | P1 |
| 历史/时间旅行 | Dataset transactions | ◐ 对象 revision + 审计 | 无对象历史视图、无快照回放 | P2 |
| 附件/媒体 | Media reference | ✗ schema 有类型 | 无对象存储、无预览 | P2 |
| 时间序列/geotime | Time series | ✗ | 制造业传感器需要 | P2 |
| 大数据量 | OSv2 | ✗ 目标 <100 万对象 | 演示可接受；产品化再换列存/Trino | P2 |

### 2.4 动作、函数与写回

| 能力 | Palantir 对应 | 现状 | 差距 | 优先级 |
|---|---|---|---|---|
| 参数/条件/规则 | Action Type | ✅ | 每个动作最多一个 objectRef | — |
| 事务/回滚/幂等 | Action runtime | ✅ | 无 | — |
| 审批/quorum | Approvals | ✅ 运行时 | 无审批箱 UI、无超时升级 | P1 |
| outbox 投递 | Side effects | ✅ consumer + event/webhook/postgres 适配器 + 重试/DLQ/重放 + 补偿 + 外部确认 | — | **P0** |
| 外部写回绑定 | Writeback | ✅ PostgreSQL insert/update/upsert/CALL + webhook；连接、字段、幂等键 | REST 响应映射模板、补偿 | **P0** |
| 补偿动作 | Compensation | ◐ schema 有声明 | 无执行、无窗口校验 | P1 |
| 函数规则 | Function rule | ◐ schema 可声明 | 无运行时；发布时应明确拒绝 | P1 |
| Query/Function | Query Type | ◐ 只读 SQL 运行时（struct/object set） | Python/TS 未执行；无函数规则 | P1 |
| dry-run/影响预览 | Action preview | ◐ test 只校验参数/条件 | 不展示将改哪些对象、写回什么 | P1 |
| 批量动作 | Bulk actions | ✗ | 演示可选 | P2 |
| 定时/触发动作 | Automations | ✗ | 质量告警、补货建议需要 | P2 |
| 动作日志 | Action Log | ✅ execution 日志 + 详情 | 缺“作为对象类型”的查询/图表 | P1 |

### 2.5 AI 能力

| 能力 | Palantir 对应 | 现状 | 差距 | 优先级 |
|---|---|---|---|---|
| 模型网关 | AIP model catalog | ✓ OpenAI-compatible + 确定性 mock；项目级配置、`secretRef`、成本/重试/telemetry | 多供应商配额与密钥轮换 | **P0** |
| 工具注册 | Ontology tools | ✓ MCP 读/写工具 | 动作投影 + 幂等键 + 提案；builder profile/scope 待补 | **P0** |
| Agent 运行时 | Agent Studio | ✓ 规划、工具调用、引用、提案、对话持久化、telemetry、SSE turn 级流式 | token 级流式（需网关流式 API）、异步长任务 | **P0** |
| RAG/检索 | AIP retrieval | ◐ 对象 embedding 检索（pgvector，手动 reindex）；权限过滤 + 引用可用 | 文档/语义层 embedding、自动重建、真实模型评测 | P1 |
| 写操作审批 | Human-in-the-loop | ✓ MCP 提案→审批→执行 | 审批箱 UI 与高风险自批限制待补 | **P0** |
| MCP runtime | Ontology MCP | ✓ `/mcp` + 发现 + `llms.txt` | API Key/scope/限流随 D9 | **P0** |
| 评测 | AIP Evals | ✓ v1：5 个制造业 golden + 5 个 CI 场景，确定性 mock，`make agent-eval` | 扩展场景、工具调用准确率统计、真实模型回归 | P1 |
| 可观测 | Langfuse/OTel | ◐ 每次模型调用持久化 token/成本/延迟/错误 | OTel/Langfuse trace、聚合看板 | P1 |
| 护栏 | Guardrails | ✓ v1：禁 raw SQL/任意 HTTP、prompt injection、自批/绕过审批、工具输出隔离 | PII 脱敏、语义分类器、token 预算硬限制 | **P0** |
| 自动化 agent | Automations | ✗ | 定时巡检、异常触发 | P2 |

### 2.6 应用与体验

| 能力 | Palantir 对应 | 现状 | 差距 | 优先级 |
|---|---|---|---|---|
| 本体设计器 | Ontology Manager | ✅ 表单 + YAML + diff | 无映射/数据集/权限/影响分析页 | P1（映射页 P0） |
| 对象浏览器 | Object Explorer | ✅ 列表/筛选/详情/关系/审计 | 无保存视图、聚合、跨对象探索 | P1 |
| 对象 360 | Object View | ◐ 详情页 | 缺跨系统时间线、KPI、AI 摘要 | P1 |
| 运营控制塔 | Workshop/Quiver 替代 | ✗ | OTIF、在制品、设备、质量 | **P0** |
| 质量调查工作台 | Investigation | ✓ | 缺陷聚合、根因假设、隔离动作 | **P0** |
| 供应链风险板 | — | ✓ | 供应商延迟 → PO → BOM/库存 → 生产订单 → 客户订单；有界影响链样本 | **P0** |
| Copilot 侧栏 | AIP Threads | ✓ | 业务页对话 + SSE 流式 turn（逐工具 chip、assistant 实时文本）+ 审批提案卡；缺历史 trace 回放与 token 级流式 | **P0** |
| 审批箱 | Action inbox | ✗ | E5 范围，演示可先用执行详情 | P1 |
| 同步/血缘管理页 | Data Connection/Compass | ✗ | 连接、运行、错误、血缘 | **P0** |
| 通知/收件箱 | Notifications | ✗ | 审批提醒、同步失败 | P1 |
| 移动端 | — | ✗ | P2 | P2 |

### 2.7 治理、安全与运维

| 能力 | Palantir 对应 | 现状 | 差距 | 优先级 |
|---|---|---|---|---|
| 认证/多租户 | Control Panel | ✗（延后） | 演示用 dev；产品化再做 | D9 |
| 角色权限 | RBAC | ◐ 租户角色枚举 | 组权限未落地（原 E4）；无对象/属性级 | P1 |
| classification/sensitive | Markings | ◐ schema 有字段 | 查询/导出/日志未强制 | P1 |
| 审计 | Audit | ✅ 不可变审计 + API | 无审计 UI/导出 | P1 |
| 数据保留/删除 | Retention | ◐ 导入 7 天清理 | 对象/审计保留策略 | P2 |
| 分支/提案 | Branching | ✗ | 变更评审 | P1 |
| 监控/指标 | Apollo | ◐ health/log | 无 Prometheus/OTel、同步/agent 指标 | P1 |
| 部署 | Apollo/Helm | ◐ Compose + CI | 无 Helm 实际验证、无备份演练 | P2 |
| 性能/规模 | OSv2 | ◐ 已完成 10 万对象基线（列表 p95 41.8–42.8ms、聚合 p95 254–418ms） | 本机无 pg_trgm，模糊搜索约 530–690ms；更大规模需列存/Trino | P2 |

---

## 3. “距离”怎么定义

### 3.1 Demo Parity（客户演示）

目标：**让客户在 20 分钟内看到自己的业务被串起来，并看到 AI 安全地改变现实系统。**

需要的不是 100 个功能，而是 6 个“必须为真”：

1. 数据是“活”的：至少 4 个系统、增量同步、失败可见、血缘可查。
2. 模型是“有底”的：20+ 对象、30+ 关系、每个对象有数据来源和映射。
3. 写路径是“闭环”的：动作改本体 + 写回源系统 + 审计 + 幂等。
4. AI 是“有据”的：回答引用对象、建议基于数据、写操作必须审批。
5. 体验是“任务导向”的：控制塔/调查台/Copilot，而不是只有建模器。
6. 演示是“可重复”的：一键 reset、固定数据、无手工 SQL。

按这个标准，当前大约完成 **35%**；主要缺口集中在 D1–D4。

### 3.2 Production Parity（可对外售卖）

Demo 之后还要补：认证/多租户、对象/行/列级权限、API Key、审计导出、SSO/SCIM、
高可用、备份恢复、容量/成本、连接器矩阵、合规、SLA。这是 D9 之后的事，
不在本轮承诺内。

### 3.3 明确不追的 Palantir 能力

- Workshop 式低代码页面搭建器、Slate 自定义前端、Quiver BI 画布。
- Foundry 级数据工程（Spark/Iceberg/Trino/Pipeline Builder 全量）。
- 图数据库与图算法（对象关系用 PostgreSQL 足够，深链再评估 AGE）。
- Marketplace 交易、移动端原生 App、实时协同编辑。
- 任意用户代码执行/容器。

这些不是“不会”，而是**不能用它们拖慢演示闭环**。

---

## 4. 演示路线 D1–D9

### 4.1 顺序与理由

```
D1 本体数据绑定 ──► D2 集成中心 ──► D3 制造业包+模拟系统
                                        │
                                        ▼
D4 写回与 outbox 投递 ──► D5 运行时 v2（查询/对象集/检索）
                                        │
                                        ▼
D6 AI 运行时 ──► D7 演示应用 ──► D8 演示硬化/脚本
                                        │
                                        ▼
D9 认证/多租户/产品化（原 E4）
```

理由：

- **先 D1 再 D2**：没有“对象←数据集”的映射模型，连接器同步出来的数据无处安放。
- **D3 与 D2 可部分并行**：制造业 pack 可以先定义目标模型，模拟系统按 pack 造数据。
- **D4 在 D6 前**：AI 的动作如果没有外部写回， demo 会停在“改了平台里的数据”，冲击力减半。
- **D5 在 D6 前**：Agent 需要查询函数、聚合和检索，否则只能做单对象问答。
- **D9 放最后**：多租户/认证不影响单客户演示；提前做会消耗 2–3 个迭代。

### 4.2 里程碑与任务

#### D0：差距盘点与演示定义（本次）

- [x] 能力矩阵、路线图、制造业案例、演示脚本。
- 产出：本文件 + `docs/PROGRESS.md` 顺序调整。
- 验收：团队能据此排期；D1 的范围无需再讨论。

#### D1：本体数据绑定（Ontology ↔ Dataset）

- [ ] 迁移 `0006_datasets_and_mappings`：
  - `connections`（类型、配置、密钥引用、状态）
  - `datasets`（项目、来源、物理引用、主键、watermark、行数、新鲜度、状态）
  - `dataset_columns`（名称、类型、可空、样例、分类）
  - `object_mappings`（对象类型、数据集、同步模式、冲突策略、tombstone、过滤条件）
  - `property_mappings`（属性、列/表达式、转换、单位、枚举映射、默认值）
  - `link_mappings`（关系、FK/join、方向）
  - `sync_runs` / `sync_errors`
- [ ] 映射校验：PK/title 必须映射；required 必须有映射或默认值；类型兼容；enum/单位可转换；链接 FK 类型一致。
- [ ] `backing` 从“声明”变成“可执行”：对象发布前必须绑定完整映射（或显式 virtual/derived）。
- [ ] 对象同步服务：按主键 upsert、hash 跳过未变、revision、tombstone、幂等重放、错误行隔离。
- [ ] 设计器新增 Mapping 页：字段映射表、样例预览、同步状态、映射问题列表。
- [ ] 验收：定义 `WorkOrder` → 绑定模拟 MES 表 → 同步 1,000 行 → 对象浏览器可见 → 重复同步不产生重复/无谓 revision。

#### D2：集成中心 v1

- [x] 连接器接口与实现：PostgreSQL、REST/JSON（GET）、CSV/文件；连接测试；只读凭据。
- [x] CSV/文件补充：`basePath` 安全边界、分隔符/编码、相对路径校验。
- [ ] REST 补充：分页、POST 查询与令牌刷新。
- [x] 数据集剖析：列类型、空值率、基数、样例、主键建议。
- [x] 同步任务：全量/增量（watermark）、批量、重试、tombstone、行级错误。
- [ ] 断点续跑与 DLQ。
- [x] 调度：复用 `job_queue`，支持手动/每小时/每日；运行历史与错误详情。
- [ ] 数据质量规则：必填/类型/枚举/唯一/引用完整性；错误行隔离与下载。
- [x] 血缘：connection → dataset → object type → action；Web 可查（外部目标由 D4 写回衔接）。
- [x] 验收：两个 PostgreSQL schema（模拟 ERP/MES）→ 定时增量同步 → 失败注入后重试成功 → 血缘页面能追到源表。

#### D3：制造业本体包 + 模拟系统

- [x] 新增 `schema/examples/discrete-manufacturing.pack.yaml`：31 个对象、48 个关系、12 个动作、5 个 Shared Types、4 个 Interfaces、4 个 Query Types；注册为内置模板 `discrete-manufacturing`，语义校验、安装与发布测试通过（D3-T1）。
- [x] 4 个模拟源（D3-T2）：
  - `erp`：客户、销售订单、物料、BOM、库存、采购、供应商、生产订单（13 表）。
  - `mes`：工单、工序、设备、停机、报工、质量测量（10 表）。
  - `crm`：客户、商机、服务工单、安装底座（4 表）。
  - `hrm`：员工、班次、技能、资质（5 表）。
- [x] 确定性数据生成器（固定 seed）：3 工厂、50 产品、300 物料、40 供应商、2,000 销售订单、5,000 生产订单、20,000 工单、50 设备、300 员工、12 个月缺陷/维修历史（D3-T2）。
- [x] 映射配置 YAML + 一键导入；演示租户/项目 seed（D3-T3）：31 张表、269 个属性、48 条关系；`make demo-seed` 创建 4 个 CSV 连接、31 个数据集与对象映射，导入 210,474 个对象和 364,187 条关系，重复执行幂等。
- [x] 验收：`make demo-seed` 后，从销售订单可一路点到工单、设备、批次、缺陷、员工资质（CUS/SO/SOL/PRO/WO/WC/MCH/RPT/BAT/QI/DEF/EMP/ESK/SKL/CERT/SHF 全链路连通）。

#### D4：写回与 outbox 投递

- [x] outbox consumer：投递状态、重试（指数退避）、最大次数、DLQ、手工重放。
- [x] 适配器：`rest`（JSON/HMAC）、`postgres`（insert/update/upsert/CALL）、`mock`（演示用 MES/ERP 端点）。
- [x] Action 写回绑定：目标系统、操作、字段映射、幂等键透传；响应映射模板待补。
- [x] 补偿：`governance.compensation` 可执行；窗口校验；补偿也走审计/日志。
- [x] 投递响应持久化：HTTP 状态/响应体、PostgreSQL 影响行数、耗时；执行详情可查看外部确认。
- [x] 执行详情展示：本体写入、outbox、外部确认/失败原因。
- [x] 验收：`ReleaseProductionOrder` 同时更新本体 + 调 MES mock + 写 ERP 表；重试不重复；断网后进入 DLQ 并可重放；补偿动作复用普通执行链路并受窗口约束。

#### D5：运行时 v2（查询、对象集、检索）

- [x] Query Type 执行：内联参数化 SQL（只读事务、查询视图白名单、禁用关键字/函数、绑定参数校验、超时/行数限制）；输出 struct/object set；契约/列表/运行 API。
- [x] 派生属性：CEL 表达式、声明顺序链式引用、读时计算、发布校验、读写与查询边界（SQL/物化派生留待后续）。
- [x] 对象聚合：count/sum/avg/min/max、单/多属性 group by、复用对象筛选、聚合 API、派生字段拒绝。
- [x] Object Set：单对象类型保存筛选/排序/列与运行、CRUD、ETag/revision、Web 已保存视图（跨对象集合留待后续）。
- [x] 搜索 v1：标题/主键/文本属性大小写不敏感匹配、通配符转义、相关度排序（精确 → 前缀 → 包含 → 属性）、显式排序覆盖、pg_trgm 标题/主键索引。
- [x] 分面：最多 3 个标量属性计数、复用搜索/筛选、空值省略、计数倒序/值升序稳定排序、分面 API 与 Web 分面面板。
- [ ] 搜索 v2：tsvector/中文分词、搜索范围配置。
- [x] 语义检索 v1：`object_embeddings` + pgvector、mock/OpenAI provider、`semantic_search` MCP 工具与 REST、agent citations、评测案例；手动 reindex 后可用。
- [ ] 语义检索 v2：写入/发布自动重建索引、真实模型端到端评测。
- [ ] 扩展分面：多值/区间/跨类型分面与权限裁剪。
- [x] KPI 视图：订单按时交付率、OEE、缺陷率、库存可用率、供应商满足率；项目隔离、可用性/无数据处理、API 与 Web 指标页。
- [ ] KPI 增强：时间窗口/趋势、目标配置、正式 OTIF/OEE/库存周转口径。
- [x] 性能：10 万对象列表 p95 41.8–42.8ms（< 300ms）；聚合 p95 254–418ms（< 1s）；基准脚本 `make bench`（搜索约 530–690ms，本机无 pg_trgm）。
- [ ] 验收：Copilot 可直接调用“某产线本周 OEE”“某客户所有逾期订单”等查询。

#### D6：AI 运行时

- [x] 模型网关：OpenAI-compatible + 本地模型；项目级配置；密钥引用 `secretRef`（`OPENAI_*`/`ODP_MODEL_*` 环境变量或部署密钥，不存明文）；token/成本/延迟记录；超时与重试。
- [x] 工具注册 v1：对象/关系/动作契约 → JSON Schema 只读工具；按项目已发布 schema 动态生成。
- [x] 动作工具 v1：`projections.mcp` 动作 → 写工具；必填幂等键、复用 ActionService 审批/规则/写回/审计；`proposal` 返回待审批提案；`mcp.tool_called` 审计。
- [x] Agent 运行时 v1：规划 → 工具调用 → 引用 → 提案 → 等待审批；线程/消息/运行/模型调用持久化；工具轨迹与 usage。
- [x] Agent 流式输出 v1：SSE turn 级事件（run_started/step_started/tool_result/citations/assistant_message/run_completed，失败发 run_failed），开流前 fail-fast 校验，客户端断开 turn 仍完成并落库。
- [ ] token 级流式（需模型网关流式 API）、异步长任务。
- [x] RAG v1：对象 embedding 检索（pgvector，mock/OpenAI provider）；权限过滤；引用带对象 ID；手动 reindex。
- [ ] RAG v2：写入/发布自动重建索引、真实模型端到端评测。
- [x] MCP runtime v1：Streamable HTTP `/mcp`（无状态 JSON-RPC：initialize/ping/tools/list/tools/call）、runtime 只读 profile、复用同一 service、`llms.txt` 与 `/api/v1/projects/{id}/mcp/tools`。
- [x] MCP 动作工具：动作投影 `toolName`、必填幂等键、提案 → 审批 → 执行复用 ActionService、`mcp.tool_called` 审计。
- [ ] MCP builder profile 与 API Key/scope/速率限制（API Key 随 D9）。
- [x] 护栏 v1：仅注册工具（禁 raw SQL/任意 HTTP）、步数上限、请求超时、高危动作强制审批、Agent 无审批工具。
- [x] 护栏 v2：用户消息 prompt injection/raw SQL/任意 HTTP/自批检测；工具输出指令隔离；阻断审计 `agent.guardrail_blocked`。
- [ ] 护栏增强：PII 脱敏；语义分类器；token 预算硬限制。
- [x] 评测 v1：5 个制造业 golden 问题（`WorkOrder`/`Supplier`/`Customer`/`SalesOrder`/`QualityInspection`）+ 5 个 CI 场景（含注入/raw SQL/自批），确定性 mock，默认清理，`make agent-eval`。
- [ ] 评测增强：扩到 10 个制造业场景、工具调用准确率统计、真实模型回归与 CI 阈值。
- [x] 验收：5 个 golden 问题回答正确且引用可点；agent 提案 → 审批 → 写回成功；注入攻击被拒（T2/T3/T4 联合验证）。

#### D7：演示应用

- [x] 运营控制塔：OTIF、在制品、设备状态、缺陷率、库存风险与供应商风险；KPI + 聚合 + 对象下钻；无趋势/实时推送。
- [x] 订单 360：销售订单 → 客户/订单行/产品/BOM → 库存 → 采购/供应商 → 生产订单/工单/设备 → 质量检验；跨系统时间线、风险清单与全链路下钻；无趋势/实时推送。
- [x] 质量调查工作台：缺陷聚合、按设备/批次/班次/资质切片、根因假设、隔离/维修动作；最近 300 条检验窗口，无时间范围筛选。
- [x] 供应链风险板：供应商延迟 → PO → 生产订单 → 客户订单影响链。
- [x] Copilot 侧栏：对话、工具轨迹、对象引用、动作提案与人工审批链接；业务页挂载与建议提示；已接入 API SSE 流式端点（乐观气泡、逐工具 chip、assistant 实时文本、完成后权威重建）。
- [ ] 同步/血缘页：连接、运行、错误、数据新鲜度。
- [ ] 验收：业务用户不打开设计器也能完成 3 条任务流。

#### D8：演示硬化与脚本

- [x] 固定演示数据 + 一键 reset（<2 分钟，实测 13.5s 快照恢复；`make demo-reset`，无匹配快照自动回退全量重建 ~9 分钟；reset 重建项目 UUID，脚本/集成必须用 slug 引用）。
- [x] 20 分钟脚本 + 失败场景（同步失败、写回失败、审批拒绝）：`docs/demo-walkthrough.md` 20 分钟时间轴与彩排协议（每轮之间 `make demo-reset`）；`make demo-scenarios args=sync-fail|sync-fix|writeback-fail|writeback-fix|approval-reject|status`（同步失败 basePath 注入、写回失败 dead-letter + UI replay、审批拒绝在审批箱/执行详情点按钮，API 等价调用仍保留；dev 模式同 principal 自批被服务端拒绝）；2026-12-05 脚本已串联 S1–S4 四场景闭环。
- [x] 性能回归（`make bench` 阈值门禁全过：list p95=47.8ms < 300，aggregate p95=457.0ms < 1000，其余趋势项见 PROGRESS §9.32）、错误页（项目级 error.tsx + 品牌化 404 live 验证）、空状态（D7 页面已内置 {`emptyObjects`/`EmptyState`/partial-failure} 模式，无需补齐）。
- [x] Docker Compose demo profile（`--profile demo` 的 `demo-seed` one-shot + 平台栈；普通 `up` 行为不变）；README 增补演示手册入口（命令表、slug 规则、compose 一键、彩排规则），配合 `docs/demo-walkthrough.md`。
- [x] 验收：连续 3 次完整彩排无手工修数据；断网/重启后状态一致。`scripts/demo_rehearsal.py`（`make demo-rehearsal`）3 轮 --json 全绿（25+23+23 项检查，存档 `artifacts/d8-rehearsal-3-rounds.json`）；额外做驱动外四服务重启后重跑一轮彩排全绿。**D8 里程碑完成。** 2026-12-05 起 `make demo-rehearsal` 增加四场景调查/闭环检查，单轮 35 项全绿、四场景均 100% 闭环；`--outage-exclusion` 已生效。2026-12-09 最终验收：含断网演练的 3 轮 `--json` 共 **110/110 全绿**（38+36+36，四场景三轮均 100% 闭环），存档 `artifacts/demo-rehearsal-final-3-rounds.json`；reset 重试与 replay 韧性修复完成。**功能路线与演示可重复性均收口。**

#### D9：产品化（原 E4 及以后）

- 认证、注册、OIDC、邀请、成员/组、租户隔离、审计导出、API Key、SSO/SCIM、
  Helm/备份/监控/压测、计费。详见 `docs/PROGRESS.md` 第 8 节。

---

## 5. 如何配置“完整”的本体模型

“完整”不是字段多，而是四层都闭合：

### 5.1 完整性四层标准

| 层 | 必须回答的问题 | 对应产物 |
|---|---|---|
| 语义层 | 这是什么？身份是什么？和谁有关系？允许什么动作？ | Object/Link/Action/Interface/Shared/Query |
| 数据层 | 数据从哪来？字段怎么映射？多久刷新？失败怎么办？ | Connection/Dataset/Mapping/SyncRun/Quality |
| 治理层 | 谁能读/写？敏感字段如何保护？变更谁批？ | Permission/Classification/Audit/Approval |
| 运营层 | 改了什么？影响谁？怎么回滚？怎么观测？ | Diff/Blast radius/Lineage/Monitor |

一个 Object Type 只有同时具备「PK + title + 属性映射 + 数据新鲜度 + 权限 + 动作」，
才算“可运营”；否则只是一个表单。

### 5.2 配置流程（建议做成七步向导）

1. **选领域与行业包**：manufacturing / retail / blank；确定 type groups（生产、质量、供应链、客户、人力）。
2. **注册数据源**：连接、测试、选表/接口、剖析列。
3. **生成对象类型**：从表结构建议 PK/title/属性；人工确认；选择 backing 模式（dataset/virtual/derived）。
4. **配置映射**：列→属性、类型转换、枚举、单位、默认值、PII 分类；主键/水位线；样例预览。
5. **配置关系**：FK 自动建议；M:N 选择 join 表；链接属性（来源、置信度、有效期）。
6. **配置动作**：生成 create/update/archive；领域动作（发布工单、隔离批次、催货）；参数/规则/条件/权限/审批/写回/补偿。
7. **配置查询与视图**：Query Type、派生属性、对象集、搜索字段、默认列表列。
8. **校验与发布**：schema + 语义 + 映射 + 数据样例 + 依赖影响；diff 评审；发布并构建索引。
9. **运营**：新鲜度、质量、失败、血缘、审计；变更走分支/提案。

### 5.3 需要新增的模型能力（建议 schema 扩展）

当前 `backing` 只有 `kind/ref/objectStorage/refresh`，不足以描述映射。建议增加：

```yaml
objectTypes:
  - apiName: WorkOrder
    displayName: 工单
    primaryKey: workOrderId
    titleKey: workOrderNo
    backing:
      kind: dataset
      ref: dataset://mes/work_order
      objectStorage: v2
      refresh: { mode: incremental, schedule: "*/5 * * * *" }
    mapping:
      key: { column: wo_id }
      watermark: { column: updated_at }
      tombstone: { column: is_deleted }
      properties:
        workOrderId: { column: wo_id }
        workOrderNo: { column: wo_no }
        status:
          column: status_code
          transform: { kind: enum, mapping: { "10": planned, "20": released, "30": in_progress, "40": done } }
        plannedStart: { column: planned_start, transform: { kind: timestamp, timezone: Asia/Shanghai } }
        actualMinutes:
          expression: "actual_end - actual_start"
          transform: { kind: duration_minutes }
        materialCost:
          expression: "SELECT SUM(qty * unit_price) FROM erp.po_line WHERE wo_id = :workOrderId"
          materialized: true
    links:
      - linkType: WorkOrder_Operation
        foreignKey: { fromProperty: workOrderId, toProperty: workOrderId }
    actions: [ReleaseWorkOrder, RescheduleWorkOrder, ReportCompletion]
```

Action 的写回建议：

```yaml
actionTypes:
  - apiName: ReleaseWorkOrder
    writeback:
      - target: mes
        operation: create_work_order
        mapping:
          workOrderNo: "$workOrder.workOrderNo"
          productId: "$workOrder.productId"
          quantity: "$workOrder.quantity"
          plannedStart: "$workOrder.plannedStart"
        idempotencyKey: "$action.id"
        onFailure: retry
    governance:
      riskTier: high
      autonomy: { requiresHumanApproval: true, approval: { roles: [production-manager], quorum: 1, timeout: PT8H } }
```

> 这些字段不是照抄 Palantir，而是把“数据绑定 + 写回”显式化，保证 API/MCP/UI 都能读到同一份配置。

### 5.4 发布门禁（新增）

在现有 schema + 语义校验之外，增加：

- 每个 active Object Type 必须有 backing 和完整映射（virtual/derived 需显式声明）。
- PK/title 必须映射；required 属性必须有映射或合法默认值。
- 映射类型必须兼容（不允许字符串静默变整数）；枚举必须全覆盖或有 fallback。
- Link 的 FK 类型必须一致；M:N 必须有 join dataset。
- Action 的 objectRef 必须映射；写回目标必须存在且通过连接测试。
- 高风险动作必须有审批、审计、补偿声明（可延后执行，但声明必须存在）。
- 发布前跑一次“样例数据干跑”：取 10 行数据做映射，错误则阻断。
- 发布生成依赖图与影响范围；被页面/Agent 引用的对象变更需要提示。

---

## 6. 如何把业务系统映射进本体

### 6.1 目标架构

```
ERP (SAP/用友/金蝶)   MES (Opcenter/自研)   CRM (Salesforce/Dynamics)   HRM (Workday/SAP HCM)
        │                     │                       │                        │
        └──────────────┬──────┴───────────┬───────────┴────────────┬───────────┘
                       ▼                  ▼                        ▼
                 Connector          Connector                 Connector
             (JDBC/REST/CSV)     (JDBC/REST)               (REST/OData)
                       │                  │                        │
                       └──────────► Staging / Raw Dataset ◄────────┘
                                          │
                                   Mapping / Transform
                              （字段、枚举、单位、实体解析）
                                          │
                                   Object Sync (upsert)
                                          │
                             Ontology Objects + Links + Index
                                          │
                     ┌────────────────────┼────────────────────┐
                     ▼                    ▼                    ▼
                 Web / API            Query/Function        AI Agent / MCP
                                          │
                                     Action Runtime
                                          │
                                    Outbox → Writeback
                                          │
                             ERP/MES/CRM/HRM（写回 + 确认）
```

关键原则：

- **源系统是事实源，本体是业务视图，不是第二套主数据。** 能回写就回写，不能回写就明确“只读镜像”。
- **同步与写回分离。** 读用连接器/增量；写用 Action → outbox → adapter，绝不直接 UPDATE 源库。
- **每个字段有来源。** 属性级血缘，冲突可解释。
- **失败是一等状态。** 同步失败、映射错误、写回失败都要可见、可重试、可隔离。

### 6.2 集成元数据模型

| 实体 | 关键字段 | 作用 |
|---|---|---|
| Connection | id, type, config, secret_ref, status, last_tested_at | 数据源/写入目标 |
| Dataset | id, connection_id, name, kind, physical_ref, schema, pk, watermark, status | 一张表/接口/文件 |
| DatasetColumn | name, type, nullable, null_count, distinct_count, is_primary_key, sample, classification | 列剖析与质量指标 |
| ObjectMapping | object_type, dataset_id, mode, conflict_policy, tombstone, filter | 对象↔数据集 |
| PropertyMapping | property, column/expression, transform, unit, enum_map, default | 属性↔列 |
| LinkMapping | link_type, fk/join, from/to, direction | 关系↔键 |
| SyncRun | mapping_id, mode, watermark, counts, status, error | 同步运行 |
| SyncError | run_id, row, column, code, raw_value | 行级错误 |
| WritebackBinding | action_type, target, operation, mapping, idempotency | 动作→外部系统 |
| DeliveryEvent | outbox_event_id, attempt, status, response, next_retry_at | 投递状态 |
| LineageEdge | from_node, to_node, kind | 血缘 |

### 6.3 映射规则（最容易踩坑的地方）

| 问题 | 建议 |
|---|---|
| 主键不稳定（ERP 内部 ID vs 业务单号） | 优先业务单号；内部 ID 作为 `sourceId`；主键一旦发布不可变 |
| 枚举编码不一致（10/20/30 vs A/B/C） | 显式 enum map；未知值进 `unmapped` 并告警，不静默丢弃 |
| 单位/币种 | 映射时统一到 SI/CNY；保留原值与原单位；金额用 decimal 字符串 |
| 时区 | 源系统本地时间 → UTC 存储；对象属性保留 `timezone` 元数据 |
| 多源同一实体 | 按税务号/域/名称+地址做实体解析；黄金记录 + 来源优先级 |
| 多源同一属性 | 属性级 source priority；冲突进人工队列；保留 before/after |
| 删除 | 源系统软删/硬删 → tombstone 列或同步比对；对象软删，不物理删 |
| 历史 | 源系统只给当前态 → 本体保留 revision/审计；需要历史则接 CDC/快照 |
| 大字段/附件 | 对象只存引用；附件进对象存储；不塞 JSONB |
| PII | 源头分类；映射到 `classification`；日志/导出脱敏 |
| 跨系统关联 | 先落业务键（订单号、工单号、批次号），再做 FK；不要依赖内部自增 ID |
| 失败重试 | 行级隔离；幂等 upsert；水位线只在整批成功后推进 |

### 6.4 同步语义

- **首次全量**：分页读取 → 批量 upsert → 记录行数/耗时/错误 → 推进水位线。
- **增量**：`updated_at > watermark` 或自增 ID；重叠窗口（如 5 分钟）防漏；幂等去重。
- **变更检测**：内容 hash；未变不升 revision、不写审计，避免噪音。
- **删除**：tombstone 或全量比对；软删对象；关系级联软删。
- **并发**：每个 mapping 一把 advisory lock；同一对象类型串行；不同 mapping 并行。
- **失败**：单行错误进 `sync_errors`，整批可 partial；水位线不前进；重试幂等。
- **可观测**：每次运行有 counts（read/insert/update/skip/error）、耗时、新鲜度、错误 Top N。

### 6.5 写回语义

- Action 成功提交本体后写 outbox；**不在事务里直接调外部系统**。
- 消费者按 `delivery` 适配器投递；携带 `idempotencyKey = action.id + binding`。
- 外部系统必须支持幂等或提供“查询后写”；否则做去重表。
- 成功 → `delivered`；可重试错误 → 指数退避；永久错误 → DLQ + 人工。
- 部分成功（多目标）要分别记录；补偿动作按 `compensation.action` 执行。
- 执行详情展示“本体已写 / 外部待确认 / 外部失败”，避免假成功。

### 6.6 分阶段连接器策略

| 阶段 | 连接器 | 说明 |
|---|---|---|
| 演示 | PostgreSQL、REST/JSON、CSV | 模拟 ERP/MES/CRM/HRM；覆盖 80% 映射问题 |
| 首批客户 | Oracle、SQL Server、SAP OData、Salesforce REST、Workday REST | 只读同步 + 少量写回 |
| 规模化 | Kafka/CDC、SFTP、对象存储、SaaS 连接器 | 增量/流式；按客户优先级 |

> 不要一开始做 20 个连接器。先把“连接→数据集→映射→同步→血缘”跑通，连接器只是插件。

---

## 7. 制造业演示案例：远航精密制造

### 7.1 公司与痛点

**远航精密制造（虚构）**：离散制造，生产工业泵与阀门，3 个工厂，1,200 人，按订单 + 备货混合。

典型痛点：

- 销售承诺靠 Excel + 电话：不知道库存、采购在途、产线能力，OTIF 只有 78%。
- 质量问题靠人查：缺陷、批次、设备、班次、人员资质散在 4 个系统，根因定位 2–3 天。
- 供应商延迟无法量化影响：不知道哪些客户订单会被拖累。
- 设备维护是事后维修：非计划停机占 12%。
- 员工技能/资质与排产脱节：关键工序缺持证人员。

### 7.2 演示系统与数据

| 系统 | 模拟内容 | 关键表 |
|---|---|---|
| ERP | 客户、销售订单、物料、BOM、库存、采购、供应商、生产订单 | `customer`, `sales_order`, `sales_order_line`, `material`, `bom_item`, `inventory_lot`, `purchase_order`, `po_line`, `supplier`, `production_order` |
| MES | 工单、工序、设备、报工、停机、质量测量 | `work_order`, `operation`, `machine`, `machine_event`, `production_confirmation`, `quality_measurement` |
| CRM | 客户、商机、服务工单、安装底座 | `account`, `opportunity`, `service_ticket`, `installed_asset` |
| HRM | 员工、班次、技能、资质 | `employee`, `shift_assignment`, `skill`, `certification` |

数据规模（演示）：

- 3 plants、6 lines、50 work centers、50 machines。
- 50 products、300 materials、40 suppliers。
- 2,000 sales orders（12 个月）、5,000 production orders、20,000 work orders。
- 300 employees、120 certifications、12 个月缺陷/维修/停机历史。
- 约 30–50 万行，PostgreSQL 单机足够。

### 7.3 目标本体

#### 对象类型（24 个核心）

| 领域 | 对象 | 主键 | 关键属性 | 来源 |
|---|---|---|---|---|
| 产品 | Product | productId | name, category, revision, standardCost, unit | ERP/PLM |
| 产品 | BOMItem | bomItemId | productId, materialId, quantity, unit, scrapRate | ERP |
| 物料 | Material | materialId | name, type, unit, safetyStock, standardCost | ERP |
| 供应链 | Supplier | supplierId | name, riskTier, leadTimeDays, onTimeRate | ERP + 外部风险 |
| 供应链 | PurchaseOrder | poId | supplierId, status, promisedDate, totalAmount | ERP |
| 供应链 | PurchaseOrderLine | lineId | poId, materialId, quantity, receivedQty, unitPrice | ERP |
| 库存 | InventoryLot | lotId | materialId, plantId, quantity, status, qualityStatus, expiryDate | ERP/WMS |
| 库存 | Warehouse | warehouseId | plantId, name, location | ERP/WMS |
| 销售 | Customer | customerId | name, segment, region, creditLimit | CRM/ERP |
| 销售 | SalesOrder | orderId | customerId, status, requestedDate, promisedDate, priority, totalAmount | ERP |
| 销售 | SalesOrderLine | lineId | orderId, productId, quantity, unitPrice, dueDate | ERP |
| 销售 | Shipment | shipmentId | orderId, status, carrier, eta, trackingNo | ERP/TMS |
| 生产 | Plant | plantId | name, location, timezone | ERP |
| 生产 | ProductionLine | lineId | plantId, name, capacityPerShift | MES |
| 生产 | WorkCenter | workCenterId | lineId, name, capacityHoursPerDay, costRate | MES |
| 生产 | Machine | machineId | workCenterId, name, model, status, oee, lastMaintenanceAt | MES |
| 生产 | Tool | toolId | name, status, calibrationDueAt | MES |
| 生产 | ProductionOrder | productionOrderId | productId, plantId, quantity, status, plannedStart, plannedEnd, erpOrderNo | ERP |
| 生产 | WorkOrder | workOrderId | productionOrderId, workCenterId, machineId, status, plannedStart, plannedEnd, actualStart, actualEnd | MES |
| 生产 | Operation | operationId | workOrderId, sequence, name, standardMinutes, status | MES |
| 人力 | Employee | employeeId | name, plantId, role, shiftPattern, status | HRM |
| 人力 | Shift | shiftId | plantId, name, startTime, endTime | HRM |
| 人力 | Skill | skillId | name, category | HRM |
| 人力 | Certification | certificationId | employeeId, skillId, level, expiresAt, status | HRM |
| 质量 | QualityInspection | inspectionId | workOrderId, lotId, result, defectCode, measuredValue, inspectedAt | MES/QMS |
| 质量 | Defect | defectId | inspectionId, defectType, severity, rootCauseCode, status | QMS/MES |
| 维护 | MaintenanceOrder | maintenanceOrderId | machineId, type, status, plannedAt, completedAt, downtimeMinutes | EAM/MES |
| 服务 | ServiceTicket | ticketId | customerId, productId, severity, status, reportedAt, resolution | CRM |

> 演示可先落 20 个，其余作为 P1；关键是覆盖「客户订单 → 生产 → 质量 → 人力 → 供应」的链路。

#### 关系（30+，核心 12 条）

- `Product → BOMItem → Material`
- `Supplier → PurchaseOrder → PurchaseOrderLine → Material`
- `Material → InventoryLot → Warehouse`
- `Customer → SalesOrder → SalesOrderLine → Product`
- `SalesOrder → Shipment`
- `Product → ProductionOrder → WorkOrder → Operation`
- `WorkCenter → Machine`；`WorkCenter → WorkOrder`
- `WorkOrder → InventoryLot`（消耗）；`WorkOrder → QualityInspection → Defect`
- `Defect → Machine / Employee / Shift / InventoryLot`
- `Employee → Certification → Skill`
- `Machine → MaintenanceOrder`
- `Customer → ServiceTicket → Product`

#### 动作（12 个，演示用 8 个）

| 动作 | 目标 | 关键规则 | 审批 | 写回 |
|---|---|---|---|---|
| ReleaseProductionOrder | ProductionOrder | 校验 BOM 完整、物料可用、无质量冻结；生成 WorkOrder | 否 | ERP/MES |
| RescheduleWorkOrder | WorkOrder | 校验设备可用、人员资质、班次 | 否 | MES |
| AssignOperator | WorkOrder | 校验资质有效期与班次 | 否 | MES/HRM |
| ReportProductionCompletion | WorkOrder | 生成 InventoryLot、更新 ProductionOrder | 否 | MES/ERP |
| HoldInventoryLot | InventoryLot | 质量冻结；通知受影响订单 | **是（质量经理）** | ERP/QMS |
| ReleaseInventoryLot | InventoryLot | 复核结果、审批 | **是** | ERP/QMS |
| ExpeditePurchaseOrder | PurchaseOrder | 金额阈值；供应商确认 | **是（>50 万）** | ERP |
| CreateMaintenanceOrder | Machine | 停机/预测触发；排产窗口 | 否 | EAM/MES |
| ReallocateInventory | InventoryLot | 跨订单分配；优先级 | **是** | ERP |
| UpdatePromiseDate | SalesOrder | 影响客户承诺；通知 | **是** | ERP/CRM |
| CloseServiceTicket | ServiceTicket | 关联根因/缺陷/产品版本 | 否 | CRM |
| ApproveDeviation | QualityInspection | 高风险偏差；双人审批 | **是（quorum 2）** | QMS |

### 7.4 字段映射示例

| 本体属性 | ERP 源 | MES 源 | CRM 源 | HRM 源 | 转换 |
|---|---|---|---|---|---|
| SalesOrder.orderId | `sales_order.order_no` | — | — | — | trim/upper |
| SalesOrder.customerId | `sales_order.customer_no` | — | `account.account_no` | — | 实体解析（税号优先） |
| SalesOrder.promisedDate | `sales_order.promise_date` | — | — | — | 本地时区→UTC |
| SalesOrder.status | `sales_order.status_code` | — | — | — | enum map（10→open, 20→released…） |
| SalesOrderLine.productId | `sales_order_line.material_no` | — | — | — | 物料主数据映射 |
| WorkOrder.workOrderId | `production_order.wo_ref` | `work_order.wo_id` | — | — | 以 MES 为准 |
| WorkOrder.machineId | — | `work_order.machine_id` | — | — | 外键 |
| WorkOrder.status | — | `work_order.status` | — | — | enum map |
| WorkOrder.plannedStart | — | `work_order.planned_start` | — | — | timestamp + TZ |
| Defect.defectType | — | `quality_measurement.defect_code` | — | — | 码表 |
| Employee.employeeId | — | — | — | `employee.emp_no` | 主键 |
| Certification.expiresAt | — | — | — | `certification.expiry_date` | date |
| ServiceTicket.ticketId | — | — | `case.case_no` | — | 主键 |
| Supplier.onTimeRate | `supplier.otd_rate` | — | — | — | decimal 0–1 |

映射配置建议以 YAML 管理（可进 Git、可 review、可测试）：

```yaml
objectMappings:
  - objectType: WorkOrder
    dataset: mes.work_order
    key: { column: wo_id }
    watermark: { column: updated_at }
    tombstone: { column: is_deleted }
    properties:
      workOrderId: { column: wo_id }
      workOrderNo: { column: wo_no }
      status: { column: status, transform: { kind: enum, mapping: { planned: planned, released: released, running: in_progress, done: completed } } }
      plannedStart: { column: planned_start, transform: { kind: timestamp, timezone: Asia/Shanghai } }
      machineId: { column: machine_id }
    links:
      - linkType: WorkOrder_Machine
        foreignKey: { fromProperty: machineId, toProperty: machineId }
```

### 7.5 AI 新业务场景

#### 场景 A：交付承诺 Copilot（Order Promise）

**用户问题**：“SO-2026-1042 能不能提前两周交付？会影响哪些订单？”

**Agent 步骤**：

1. 查销售订单、行、产品、BOM、库存、在途 PO、生产订单、工单、工作中心能力。
2. 识别约束：缺料、产线冲突、关键设备维护、资质缺口。
3. 给出 2–3 个方案（催货、库存重分配、调整排产），标注影响与风险。
4. 提案动作：`ExpeditePurchaseOrder`、`ReallocateInventory`、`RescheduleWorkOrder`、`UpdatePromiseDate`。
5. 用户审批 → 执行 → 写回 ERP/MES → 显示执行与外部确认。
6. 回答必须引用对象 ID（订单、PO、工单、设备）。

**价值**：承诺周期从 2 天 → 10 分钟；OTIF +8–12%。

#### 场景 B：质量根因调查（Quality Investigation）

**触发**：某产线缺陷率从 1.2% 升到 4.8%。

**Agent 步骤**：

1. 聚合缺陷：按设备、批次、班次、操作员、资质、供应商物料。
2. 发现相关性：M-07 设备 + 批次 L-2231 + B 班 + 2 名操作员缺少新版本认证。
3. 检索维修记录、参数漂移、来料检验。
4. 提出根因假设（带证据与置信度）与验证步骤。
5. 提案：`HoldInventoryLot`、`CreateMaintenanceOrder`、`ApproveDeviation`（如需放行）。
6. 审批后写回 ERP/QMS/MES；生成调查记录。

**价值**：根因定位 2–3 天 → 2 小时；减少召回范围。

#### 场景 C：供应链风险（Supply Risk）

**触发**：某供应商所在区域台风，PO 预计延迟 10 天。

**Agent 步骤**：

1. 找受影响 PO、物料、库存、生产订单、客户订单。
2. 计算缺口与影响金额、违约风险。
3. 建议替代供应商/替代物料/库存重分配/客户改期。
4. 提案动作并走审批；写回 ERP/CRM。

**价值**：影响分析从 1 天 → 5 分钟；减少停线与违约。

#### 场景 D（加分）：预测性维护与排产

- 设备振动/温度/停机历史 → 故障风险 → `CreateMaintenanceOrder`，并避开关键订单窗口。
- 技能矩阵 + 资质到期 + 班次 → 排产冲突预警。

#### AI 安全边界

- Agent 只能调用注册工具；**不能 raw SQL、不能任意 HTTP、不能直接改表**。
- 读操作按权限过滤；写操作只生成提案，必须人工审批；高风险动作强制双人。
- 所有工具调用、引用、提案、审批、执行写审计/trace。
- Prompt injection 防护：外部文本不进入系统提示；工具参数白名单；输出结构化。

### 7.6 20 分钟演示脚本

> 当前可执行版本以 [`docs/demo-walkthrough.md`](./demo-walkthrough.md) 为准（2026-12-05 起串联 S1–S4 四场景闭环 + 三项失败演练）。下表是早期规划草案，仅作历史对照。

| 时间 | 画面 | 讲解点 |
|---|---|---|
| 0–2 min | 运营控制塔 | OTIF、在制、设备、缺陷、库存风险；数据来自 4 个系统 |
| 2–5 min | 订单 360（SO-00851） | 订单→BOM→库存→PO→工单→设备；跨系统时间线与风险清单 |
| 5–9 min | Copilot 提问“能否提前两周？” | 引用、约束、方案、影响；提案 3 个动作 |
| 9–11 min | 审批 + 执行 | 审批、写回 ERP/MES、执行日志、外部确认 |
| 11–15 min | 质量调查 | 缺陷切片、根因假设、隔离批次、维修工单 |
| 15–18 min | 供应链风险 | 台风影响链、替代方案、客户改期 |
| 18–20 min | 模型与治理 | 对象/关系/动作、映射、血缘、审计、评测结果 |

### 7.7 演示技术架构

```
docker compose（demo profile）
  ├─ postgres（ODP + 4 个模拟 schema）
  ├─ api（FastAPI）
  ├─ worker（同步/outbox/agent job）
  ├─ web（Next.js）
  ├─ ai-gateway（OpenAI-compatible 代理；可接本地模型）
  └─ mock-mes / mock-erp-writeback（轻量 FastAPI，记录写回）
```

- 不引入 Kafka/Temporal/Iceberg/Trino；用 PostgreSQL 队列 + 定时任务。
- 向量检索用 pgvector；中文检索先用 pg_trgm/simple，必要时 zhparser。
- 演示数据固定 seed；`make demo-reset` 重建 schema 与数据。
- 外部系统用模拟器，但接口形状按真实系统设计，后续可替换。

### 7.8 演示成功指标

| 指标 | 目标 |
|---|---|
| 数据新鲜度 | 增量同步 < 5 分钟 |
| 对象规模 | 30–50 万行，列表 p95 < 300ms |
| 跨系统追溯 | 订单→工单→设备→缺陷→人员 ≤ 3 次点击 |
| Copilot 引用准确率 | 10 个 golden 问题 ≥ 90% |
| 动作安全 | 100% 写操作经审批/审计；0 次直写源库 |
| 写回可靠性 | 重试幂等；失败可见；DLQ 可重放 |
| 演示可重复性 | reset < 2 分钟；连续 3 次彩排无手工修数据 |

---

## 8. 风险与边界

| 风险 | 应对 |
|---|---|
| 连接器范围失控 | 演示只做 PostgreSQL/REST/CSV；真实连接器按客户排期 |
| 映射语义太复杂 | 先支持列映射+枚举+单位+时间；表达式/实体解析后置 |
| JSONB 性能 | 演示规模够用；D5 加物化/宽表；产品化再评估列存 |
| AI 幻觉/越权 | 工具白名单、引用、审批、评测、trace；禁止 raw SQL |
| 演示数据不真实 | 用行业码表/真实比例；请业务顾问 review |
| 多租户延后导致返工 | 所有表继续带 tenant/project；权限边界不改；D9 只替换认证依赖 |
| 范围再次膨胀 | 以 D8 演示脚本为唯一验收；不进入脚本的能力一律 P2 |

---

## 9. 下一步：D1 的具体起点

1. 定稿 `backing/mapping` schema 扩展（本文件 5.3）。
2. 迁移 `0006_datasets_and_mappings` + 模型 + 校验。
3. 用 `mes.work_order` 做第一条端到端：连接 → 数据集 → 映射 → 同步 → 对象浏览。
4. 把映射问题做成结构化错误（路径、列、原因、修复建议）。
5. 验收后提交，再进入 D2 连接器与调度。

> 一句话：**先把一条真实数据链跑通，再复制到 20 个对象。** 这比先堆 30 个页面更接近可演示的产品。

---

## 10. v0.2 产品化补齐计划（2026-11-19 评审）

> 本节取代 §9「下一步」作为当前执行起点。完整缺口矩阵、批次拆分与验收口径见 `odp-prd.md` §11.6；执行顺序与勾选见 `docs/PROGRESS.md` §12。

### 10.1 判断变化

10 月底的差距是「运行时闭环缺两端」（数据接入、动作写回）。D1–D9 交付后：

| 维度 | 2026-10-31 | 2026-11-19 |
|---|---|---|
| 数据接入 | 缺连接器/映射 | PostgreSQL/REST/CSV + 剖析 + 增量 + 调度 + 血缘已可用 |
| 动作写回 | outbox 只写不投递 | Webhook 扇出 + HMAC 投递 + 重试已可用 |
| 治理/审计 | 只有可写可查 | 角色门 + support grant + 审批超时 + 审计事件 |
| 产品壳 | 无 | **仍是断点**：租户/项目首页 404、无切换器、无通知、无审计中心 |
| 最后一公里 | 无 | **仍是断点**：CSV 导入无 UI、API Key 无 UI、无导出、时区未应用 |

结论：**下一阶段的瓶颈不是能力，而是可发现性与自助完成率。** 客户无法只靠 Web 走通旅程 A（自助建模 → 导入 → 动作），仍需 curl 或 FDE 介入。

### 10.2 v0.2 目标

让客户在 **15 分钟内**、**不写一行 curl** 完成：

```text
注册 → 验证邮箱 → 建项目 → 装模板/发布 → CSV 导入 100 行
→ 浏览/筛选对象 → 执行一个动作 → 审批人收到通知并批准 → 审计可查
```

### 10.3 P0 批次（阻断自助使用）

| 批次 | 交付 | 为什么现在做 |
|---|---|---|
| P0-1 产品壳 | 租户首页、项目首页、切换器、面包屑、登录落点、根首页 | 所有后续页面都挂在壳上；不先做会重复返工 |
| P0-2 CSV 导入 UI | 上传→映射→预览→导入→任务/错误 | 后端已齐，只差页面；FDE 交付最大痛点 |
| P0-3 开发者控制台 | API Key UI、OpenAPI/schema 导出、MCP 配置与测试台、`llms.txt` 修正 | 旅程 A 第 11 步与 Agent 接入的硬门槛 |
| P0-4 审计中心 | 租户级审计查询/详情/导出 + auditor 门 | 企业采购与合规演示的必需项 |
| P0-5 通知 v1 | 审批待办/结果、动作失败、同步失败 | 没有通知，审批箱等于靠人盯 |
| P0-6 数据出口 | 对象列表按筛选导出 CSV | 业务用户离场/交接的基本诉求 |
| P0-7 身份与时区 | 改密、OIDC 绑定、TOTP MFA、租户时区 | 企业安全问卷与跨时区正确性 |
| P0-8 文案与环境 | 生产不显示 DEV MODE/E1 文案 | 演示可信度，成本极低 |

### 10.4 P1 批次（治理闭环与企业采购）

审批 2.0（多级/串行）· dry-run 影响预览 · 补偿发起 UI · Webhook 投递日志/DLQ · 全局搜索 · 类型详情/引用页 · FDE 待发布提案 · 模型配置/用量 · API/MCP 限流 · SSO/SAML/SCIM · 监控告警/备份自动化。

### 10.5 P2 批次（规模化/商业化）

Overlay · 自定义模板 · 计费/配额 · 自定义域名/多区域 · 字段级权限 · Helm/HA · 英文 i18n/移动端。

### 10.6 与原路线的关系

- §4 D1–D9 不再作为执行计划，保留为历史与验收记录。
- §2 差距矩阵保留为 10 月底快照；新增能力以 `PROGRESS.md` §9 交付记录为准。
- 「明确不追的 Palantir 能力」（§3.3）继续有效；但 §2 的 2026-10 差距矩阵已过期，**当前功能缺口基线以 [`palantir-parity-review-2026-11-25.md`](./palantir-parity-review-2026-11-25.md) 为准**，Overlay/行级权限转入 PRD §11.7 R4，自动化转入 R3。
