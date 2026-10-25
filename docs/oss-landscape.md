# 开源本体平台调研（GitHub Landscape）

> 调研日期：2026-10-20  
> 方法：GitHub Search API + 重点仓库 README 核对  
> 目的：判断是否存在可复用/可借鉴的开源本体平台，以及各自适配我们方案的哪一层

---

## 0. 结论先行

**没有可以直接拿来当"Palantir Foundry 开源替代"的成熟项目。** 但 2026 年出现了一批"各切一片"的项目，正好对应我们方案的分层，其中四个值得重点看：

| 项目                              |    星数 | License                              | 一句话                                           | 对我们的价值                       |
| ------------------------------- | ----: | ------------------------------------ | --------------------------------------------- | ---------------------------- |
| **syzygyhack/open-foundry**     |   123 | Apache-2.0                           | schema 编译成 GraphQL/REST + 授权 + 动作管线 + 版本 + 审计 | **架构最接近"能力契约层"**，强烈建议做 spike |
| **alibaba/UnifiedModel**        |   431 | NOASSERTION（README 标 Apache-2.0，需核实） | 企业语义运行时，model pack + SPL + MCP                | **最值得评估的语义层底座**，且与团队背景同源     |
| **ModernRelay/omnigraph**       | 1,459 | MIT                                  | 对象存储原生图库，typed ontology + 分支 + 三方合并           | **overlay/分支/晋升机制的最佳参考**     |
| **fabio-rovai/open-ontologies** | 1,129 | MIT                                  | 本体变更的 plan / blast radius / apply / 审计证明      | **L1 变更治理与晋升评审的最佳参考**        |

一个重要的验证信号：**open-foundry 的技术栈是 PostgreSQL + Apache AGE + OpenFGA + GraphQL**，和我们在方案里选的组合几乎完全一致。说明这条路线不是孤例，但也说明"语义层"正在被开源追平——**壁垒仍然在控制面、L1 内容和交付方法**。

**可靠性速览（详见第 7 节）**：UModel 组织背书最强（Alibaba），但版本最早（v0.6）且 roadmap 不透明；open-foundry 架构最接近，但实质是单维护者（top1 贡献 99.7%）；omnigraph 很活跃，但作为存储引擎退出成本高；open-ontologies 适合做变更评审工具，不适合做底座。**结论：没有一个项目可以直接作为核心底座长期依赖。**

---

## 1. 分层地图

### A. 最接近"完整本体平台"的尝试

| 项目                           |    星数 | License     | 定位                                | 成熟度                   | 备注                                  |
| ---------------------------- | ----: | ----------- | --------------------------------- | --------------------- | ----------------------------------- |
| syzygyhack/open-foundry      |   123 | Apache-2.0  | 本体 schema → 治理系统（API、授权、动作、版本、审计） | pre-1.0，2026-02 创建，活跃 | 最接近我们的"语义层 + 动作层"；单维护者风险            |
| objectstack-ai/objectstack   |    74 | Apache-2.0  | "本体即软件"，AI 写、运行时跑、agent 操作        | 极早期                   | 概念最激进，值得关注                          |
| gura105/operational-ontology |   190 | MIT         | Operational Ontology 模式的最小参考实现    | 参考实现                  | 适合团队学习概念，不适合生产                      |
| HelixDB/helix-foundry        | 1,625 | Apache-2.0  | 本地优先的数据工作台，自动建议互联本体               | 2026-10-07 创建，极新      | 偏探索/分析，不是控制面；星数增长快但太新               |
| hashintel/hash               | 1,680 | NOASSERTION | 自构建知识图谱 / world model，agent 维护    | 公司产品开源 monorepo       | 理念接近，但不是干净的开源底座                     |
| fabio-rovai/open-ontologies  | 1,129 | MIT         | 本体变更的计划、影响半径、审计证明                 | 2026-03 创建，活跃         | 形式化方法（OWL/SHACL/SPARQL/Lean），变更治理很强 |

### B. 语义层 / 企业模型

| 项目                            |     星数 | License          | 定位                         | 对我们的价值                    |
| ----------------------------- | -----: | ---------------- | -------------------------- | ------------------------- |
| alibaba/UnifiedModel          |    431 | NOASSERTION（需核实） | 企业语义运行时：对象、数据集、拓扑、SPL、MCP  | 语义层 + agent gateway 的最佳候选 |
| ontop/ontop                   |    984 | Apache-2.0       | 关系库虚拟化为 RDF 知识图谱（R2RML）    | "数据不搬家"的成熟参考              |
| microsoft/Ontology-Playground |  2,915 | MIT              | 可视化本体编辑器 + 本体目录，导出 RDF/XML | L1 建模 UX 与本体目录的参考         |
| cube-js/cube                  | 21,039 | NOASSERTION      | 分析型语义层（BI/AI）              | 只适合分析，不适合操作型本体            |
| tencentmusic/supersonic       |  5,134 | NOASSERTION      | AI + BI 语义层                | 分析向，参考指标建模                |

### C. 图存储 / 版本与分支

| 项目                    |    星数 | License    | 定位                                           | 对我们的价值                                |
| --------------------- | ----: | ---------- | -------------------------------------------- | ------------------------------------- |
| ModernRelay/omnigraph | 1,459 | MIT        | 对象存储原生图库，typed ontology，git-style 分支/合并/时间旅行 | overlay + 晋升机制的参考；但年轻、138 open issues |
| apache/age            | 4,904 | Apache-2.0 | PostgreSQL 图扩展（Cypher）                       | 低成本图查询方案，适合先上                         |
| Neo4j / Memgraph      |     — | GPL / BSL  | 成熟图库                                         | 许可证不适合嵌入商业平台，慎用                       |

### D. 元数据 / 上下文 / 血缘

| 项目                         |     星数 | License    | 定位                                   | 对我们的价值                |
| -------------------------- | -----: | ---------- | ------------------------------------ | --------------------- |
| datahub-project/datahub    | 12,866 | Apache-2.0 | 数据与 AI 的 context platform            | 目录、血缘、术语表；不要当本体       |
| open-metadata/OpenMetadata | 15,520 | Apache-2.0 | "Open Context Layer for Data and AI" | 同上，UI 更完整             |
| apache/atlas               |  2,155 | Apache-2.0 | 元数据管理与治理，类型系统 + 血缘                   | 类型系统设计可参考；偏 Hadoop 生态 |
| apache/gravitino           |  3,255 | Apache-2.0 | 联邦元数据湖                               | 多源元数据联邦参考             |

### E. Agent 记忆 / 知识图谱（新兴）

| 项目                 |     星数 | License    | 定位                              | 对我们的价值               |
| ------------------ | -----: | ---------- | ------------------------------- | -------------------- |
| getzep/graphiti    | 32,049 | Apache-2.0 | 给 agent 的实时知识图谱（时序）             | 非结构化知识的图谱化参考         |
| microsoft/graphrag | 36,388 | MIT        | 图 RAG                           | 文档 → 图的参考，不是业务本体     |
| topoteretes/cognee | 32,554 | Apache-2.0 | Agent 长期记忆平台                    | 记忆层参考，不是系统 of record |
| xerrors/Yuxi       |  7,436 | MIT        | 多租户知识智能体平台（RAG + KG + MCP + 权限） | 国内同类产品的功能参考          |

### F. 成熟构建块（直接用）

| 项目                    |      星数 | License     | 用途                         |
| --------------------- | ------: | ----------- | -------------------------- |
| openfga/openfga       |   6,005 | Apache-2.0  | 关系型授权（Zanzibar），层级与对象级权限   |
| open-policy-agent/opa |       — | Apache-2.0  | 策略即代码，确定性规则                |
| temporalio/temporal   |       — | MIT         | 持久化工作流、补偿、定时器              |
| hasura/graphql-engine |  32,133 | Apache-2.0  | 快速 GraphQL + 细粒度权限（可选原型工具） |
| eclipse-ditto/ditto   |     939 | EPL-2.0     | 数字孪生框架（IoT/制造场景参考）         |
| langgenius/dify       | 158,942 | NOASSERTION | Agent 工作流平台（不是本体平台）        |

---

## 2. 重点项目深度点评

### 2.1 open-foundry：架构最接近，但太早期

它的 README 写得很清楚：用 schema 定义对象类型和动作类型，编译成 GraphQL/REST API、授权模型、事务化动作管线、版本历史和审计轨迹，且 enforcement 是内建的。

这和我们的"动作即契约"几乎同构：

```graphql
type BorrowBook @actionType(permission: "can_borrow") {
  book: Book! @param
  member: Member! @param
}
```

```yaml
action: BorrowBook
preconditions:
  - expr: "book.status == 'AVAILABLE'"
effects:
  - type: updateObject
    set: { status: "ON_LOAN" }
  - type: createLink
    linkType: "BorrowedBy"
```

**优点**

- 技术栈与我们的选型高度重合：PostgreSQL、Apache AGE、OpenFGA、GraphQL。
- 已经解决了 schema → API → 授权 → 动作 → 审计的编译链。
- Apache-2.0，可商用。

**风险**

- pre-1.0，2026-02 创建，123 星，单维护者风险。
- 没有多租户 overlay、L1 晋升、控制面（评测、影子、自主度、回滚）。
- 没有独立安全审计。

**建议**

不要直接把它当底座，但值得做 2 周 spike：用我们的 3 个真实动作去表达，评估 schema 表达力、扩展点、fork 成本。如果表达力足够，可以考虑 fork 后补多租户和控制面；如果不够，就只吸收它的设计。

### 2.2 Alibaba UnifiedModel：最值得评估的语义层底座

UModel 的定位是"vendor-neutral semantic runtime for enterprise AI, data governance, and operational intelligence"：

- 用 model pack 定义企业对象、操作对象、数据集、链接、存储、拓扑。
- 通过 SPL（`.umodel`、`.entity`、`.topo`）查询。
- 通过 AgentGateway 和 MCP 接 agent。
- 有本地 Web UI、REST、CLI、SDK。

**为什么值得看**

- 与团队的阿里中台背景同源，沟通和二次开发成本低。
- 已经处理了"对象 + 数据集 + 拓扑 + MCP"的组合，接近我们 L0/L1 的形态。
- Apache-2.0 徽章（但 GitHub 元数据是 NOASSERTION，**必须核实 LICENSE 文件**）。

**风险**

- 2026-05 创建，431 星，22 open issues，路线不受我们控制。
- 更偏"语义运行时 / AIOps / CMDB"，不是完整的动作 + 控制面。
- License 元数据不一致，商用前必须法务确认。

**建议**

做 2 周 spike：跑 quickstart，建一个零售/供应链 model pack，接 MCP，验证三件事——L1/L2 分层是否支持、权限是否够细、动作写回是否可行。如果语义层够用，就用它省掉 L0 的自研；控制面和 L1 内容仍然自己做。

### 2.3 omnigraph：分支/合并模型最值得借鉴

它的核心不是"又一个图库"，而是**给长周期 agent 设计的共享世界模型**：

- typed ontology，写入时强制约束。
- git-style 分支：每个 agent/任务一个分支，三方合并，时间旅行。
- 图 + 向量 + 全文检索统一在一个运行时。
- Cedar 策略即代码。

这正好对应我们的"租户 overlay + 不 fork + 晋升合并"问题。**分支 + 三方合并**是比"fork 本体"更优雅的机制。

**风险**

- 2026-04 创建，1,459 星，138 open issues，Rust，早期。
- 引入它意味着引入一个新的图存储，和"先用 Postgres"的原则冲突。

**建议**

先借鉴模型，不引入依赖。用 Postgres 的版本表 + overlay 实现一个简化版的分支/合并；等 overlay 复杂到 Postgres 撑不住，再评估 omnigraph。

### 2.4 open-ontologies：变更治理的最佳参考

它的主张是：**改生产本体之前，先看到所有后果，再给审计员一个不依赖信任的证明。**

流程大概是：plan → blast radius → apply → proof。技术上偏形式化（OWL、SHACL、SPARQL、Lean、Isabelle），提供 MCP server，单二进制 Rust。

这正是我们"晋升管道"缺的那一环：L1 变更不能靠拍脑袋，要有影响分析、回滚方案和可复核的证据。

**风险**

- 形式化方法门槛高，和我们的对象/动作模型不一定完全对齐。
- 早期项目，1.1k 星，单维护者。

**建议**

不一定集成，但一定要把它的"plan → blast radius → apply → proof"流程抄进 L1 变更评审。如果它的 CLI 好用，可以作为 L1 发布前的检查工具。

### 2.5 Helix Foundry / Hash / ObjectStack：看方向，不押注

- **Helix Foundry**：本地优先，连接 SaaS 工具后自动建议一个互联本体。适合做"L1 冷启动"的灵感——新客户接入时，先自动建议本体，再人工确认。
- **Hash**：自构建知识图谱/world model，agent 维护。理念最接近"活的本体"，但 license 是 NOASSERTION，且是公司产品开源，不适合当底座。
- **ObjectStack**："本体即软件"，AI 写、运行时跑、agent 操作。极早期，但方向值得跟踪。

### 2.6 元数据平台：只做目录，不做本体

DataHub 和 OpenMetadata 都在往"AI 的 context layer"转，但它们的核心仍是**读多写少的元数据目录**：表、字段、血缘、术语表、所有权。

它们适合做：

- 技术血缘和影响分析。
- 数据资产目录。
- 术语表与业务词汇的对齐。

不适合做：

- 带前置条件、幂等、补偿、审计的业务动作。
- 租户 overlay 与 L1 晋升。
- 控制面。

**建议**：如果客户强依赖 catalog UI，选一个集成；否则 Phase 1 不上，避免把本体做成目录。

---

## 3. 与我们方案的对照

| 我们的层            | 开源覆盖度    | 最接近的项目                            | 结论                    |
| --------------- | -------- | --------------------------------- | --------------------- |
| L0 元模型          | 部分       | open-foundry、UModel、omnigraph     | 可借鉴/评估，不必从零写          |
| L1 行业本体         | **无**    | 无                                 | **必须自研，这是壁垒**         |
| L2 overlay / 版本 | 部分       | omnigraph 分支、open-ontologies 变更治理 | 借鉴模型，先用 Postgres 简化实现 |
| 动作层             | 部分       | open-foundry、Hasura               | open-foundry 最接近      |
| 控制层             | **几乎没有** | 零件：OPA、OpenFGA、Temporal、Langfuse  | **必须自研**              |
| 异常 / 评测         | **无**    | 无                                 | **必须自研**              |
| 元数据 / 血缘        | 成熟       | DataHub、OpenMetadata、Atlas        | 直接用                   |
| Agent 接口        | 成熟       | MCP、UModel AgentGateway           | 直接用                   |
| 图存储             | 成熟       | Apache AGE、Neo4j                  | 先用 Postgres/AGE       |


**一句话**：开源能覆盖"语义层的一半 + 全部基础设施"，但覆盖不了"控制面 + L1 内容 + 异常语料"。这三样恰好是我们说的壁垒。

---

## 4. 三个可选策略

### 方案 A：自研为主，开源做参考（推荐）

- 底座：Postgres + Apache AGE + OpenFGA + OPA + Temporal + MCP。
- 自研：L0 元模型、L1 内容、动作层、控制面、晋升管道。
- 参考：open-foundry 的动作模型、omnigraph 的分支合并、open-ontologies 的变更证明、UModel 的 model pack 设计。
- 优点：核心 IP 自主，路线可控，license 干净。
- 缺点：L0 自研工作量大，需要 3–6 个月。

### 方案 B：以 UModel 为语义层底座

- 用 UModel 做 L0/L1 的运行时，补控制面和 L1 内容。
- 优点：省掉 L0，MCP-ready，团队背景匹配。
- 缺点：license 需核实，项目年轻，路线不受控。
- 适合：想抢时间窗口、且能接受"语义层不完全自主"。

### 方案 C：fork open-foundry

- fork 它的 schema→action→authz→audit 编译链，补多租户、L1 晋升、控制面。
- 优点：架构最接近，Apache-2.0，起点高。
- 缺点：pre-1.0，单维护者，fork 后维护成本高。
- 适合：团队工程能力强、愿意长期维护一个 fork。

**我的建议**：**A 为主，B/C 各做 2 周 spike，不直接押注。** 语义层是壁垒，不能把核心 IP 建立在别人的 pre-1.0 项目上；但可以用 2 周把这些项目"能用的部分"看清楚，避免重复造轮子。

---

## 5. 两周技术 Spike 清单

| # | 项目                     | 要验证什么                                             | 产出                 |
| - | ---------------------- | ------------------------------------------------- | ------------------ |
| 1 | open-foundry           | 用我们的 3 个真实动作（退款审批、对账、供应商准入）表达，看前置条件/幂等/补偿/多租户是否够用 | 表达力评估 + fork 成本估算  |
| 2 | UModel                 | 建一个零售/供应链 model pack，接 MCP，验证 L1/L2 分层、权限、动作写回    | 可用性评估 + license 结论 |
| 3 | omnigraph              | 建一个小图，试 branch/merge/time travel，看能否承载租户 overlay  | 分支模型对比报告           |
| 4 | open-ontologies        | 对一个本体做一次 change plan，看 blast radius 和 proof 是否可读  | 变更评审流程草案           |
| 5 | DataHub / OpenMetadata | 只验证目录 + 血缘集成成本                                    | 是否 Phase 1 引入的结论   |

**Spike 的退出标准**：每个项目给出一页结论——"用 / 不用 / 只借鉴"，并附证据（跑通的 demo、卡住的点、license 结论）。

---

## 6. 风险与注意事项

### 6.1 License

- **必须核实**：UModel、Hash、Dify、Cube 的 GitHub 元数据是 NOASSERTION，README 徽章可能与实际 LICENSE 不一致。
- **避免嵌入**：AGPL、SSPL、BSL、Elastic License 类项目；能独立部署就独立部署。
- **EPL-2.0**（Eclipse Ditto）是弱 copyleft，作为独立服务一般可用，但仍需法务确认。
- 建立 SBOM 和许可证扫描，作为发布门禁。

### 6.2 成熟度

- 最相关的几个项目（open-foundry、UModel、omnigraph、open-ontologies、Helix Foundry）都是 2026 年创建的，普遍 pre-1.0。
- 不要把平台底座押在单一早期项目上；用适配层隔离，保留替换能力。
- 重点看：维护者数量、issue 响应速度、发布节奏、是否有商业实体支持。

### 6.3 竞争信号

- **Microsoft Fabric IQ + Ontology Playground**：微软把 ontology 作为一等概念，说明语义层正在被大厂标准化。
- **Palantir AIP + Ontology**：仍是标杆，闭源。
- **Alibaba UModel**：国内最接近的语义运行时，且开源。
- 结论：语义层的窗口正在收窄，**控制面 + 垂直 L1 + 交付方法**才是能守住的差异。

### 6.4 不要做的事

1. 不要把某个开源项目直接当"我们的平台"去卖。
2. 不要为了用图库而用图库。
3. 不要让元数据目录变成业务本体。
4. 不要在 license 未核实前做商业承诺。
5. 不要同时押注三个早期项目；选一个 spike 深入，其余只借鉴。

---

## 7. 开源可靠性评估（组织与个人）

### 7.1 为什么不能看星数

Helix Foundry 6 天 1,625 星，open-foundry 5 个月 123 星。星数衡量的是注意力，不是维护能力。真正决定"会不会被放弃"的是四件事：**谁在维护、几个人在维护、有没有持续交付、有没有钱**。

### 7.2 评估框架

五个维度，各 0–5 分：

| 维度       |  权重 | 5 分                                         | 1 分            |
| -------- | --: | ------------------------------------------- | -------------- |
| 组织背书     | 25% | 基金会 / 大厂                                    | 纯个人            |
| 维护者结构    | 25% | ≥10 人且 top1 <40%                            | 1 人或 top1 >95% |
| 交付节奏     | 20% | 30 天内有 release，14 天内有 commit                | 180 天无更新       |
| 治理透明度    | 15% | LICENSE + CONTRIBUTING + SECURITY + roadmap | 什么都没有          |
| 资金 / 商业化 | 15% | 明确商业实体 / 基金会                                | 无              |

**另设一个独立轴：退出成本**——代码规模、语言、依赖深度、数据格式锁定、license 是否允许 fork。可靠性再高，如果退出成本也高，就必须加适配层；可靠性低且退出成本高，直接避免。

**一票否决项**：核心运行时依赖中，出现以下任一项即不采用——单维护者、根目录无 LICENSE、许可证与商用不兼容、180 天无 commit。

### 7.3 评分卡

数据截至 2026-10-20，基于 GitHub API 采样（contributors 前 100、commits 前 100、releases 前 10、issues 前 30）。

| 项目                          | 组织 | Bus factor | 节奏 | 治理 | 资金 |     总分 | 等级 | 退出成本 |
| --------------------------- | -: | ---------: | -: | -: | -: | -----: | -- | ---- |
| alibaba/UnifiedModel        |  5 |          3 |  5 |  3 |  5 | **21** | A  | 中高   |
| ModernRelay/omnigraph       |  4 |          3 |  4 |  4 |  4 | **19** | B  | 高    |
| hashintel/hash              |  4 |          4 |  4 |  1 |  4 | **17** | B  | 高    |
| fabio-rovai/open-ontologies |  2 |          1 |  5 |  4 |  3 | **15** | B- | 低    |
| syzygyhack/open-foundry     |  2 |          1 |  4 |  4 |  2 | **13** | C  | 低中   |
| HelixDB/helix-foundry       |  3 |          3 |  2 |  2 |  3 | **13** | C  | 中    |

> 分数是决策辅助，不是精确评级。任何单项为 1 时，应按一票否决处理。

### 7.4 逐项结论

**alibaba/UnifiedModel（A，21 分）— 最值得评估，但不能深度绑定**

- 组织：Alibaba，21k followers，544 repos，2012 年至今。
- 维护：6 位贡献者，top1 64.2%，top3 95.4%；4.9 commits/周；最新 release v0.6.0（7 天前）。
- License：实际 LICENSE 文件是标准 Apache-2.0（GitHub 元数据 NOASSERTION 是识别问题）。
- 风险：v0.6 早期；issue 里"关于 UModel 的后续演进计划"无人回复；有 OOM 稳定性问题未关闭。路线可能偏向 AIOps/CMDB，而不是我们的业务本体。
- 结论：**可以做 2 周 spike，用适配层引入；不要把它当唯一底座。**

**ModernRelay/omnigraph（B，19 分）— 活跃，但退出成本高**

- 组织：ModernRelay，2025 年成立，有商业网站。
- 维护：16 位贡献者，top1 53.3%；连续 edge release；68 commits/周（近 10 天样本）。
- 风险：无 semver，全是 edge tag；2026-04 创建；138 open issues；Rust + Lance 存储，fork 成本高。
- 结论：**只借鉴分支 / 合并模型，不引入存储引擎。**

**hashintel/hash（B，17 分）— 团队强，但 license 阻断**

- 组织：hashintel，2016 年，65 位贡献者，top1 19.6%（bot），团队活跃。
- 风险：根目录没有 LICENSE（404），GitHub 元数据 NOASSERTION，monorepo 逐包授权；作为商业底座法律风险高。
- 结论：**观察，不采用。**

**fabio-rovai/open-ontologies（B-，15 分）— 适合做工具，不适合做底座**

- 组织：个人 + Tesseract Academy/Semantics，有商业实体。
- 维护：8 位贡献者，top1 92.8%；25.6 commits/周；最新 release v2.0.1（21 天前）。
- 风险：单维护者；形式化方法门槛高；与对象 / 动作模型不一定对齐。
- 结论：**用它的"变更计划 + 影响分析 + 审计证明"流程，不做核心运行时。**

**syzygyhack/open-foundry（C，13 分）— 架构最像，但人太少**

- 组织：个人账号，2025-12 创建，7 followers，5 repos。
- 维护：2 位贡献者，top1 99.7%；9 个 release，最新 v0.3.0（42 天前）；6.1 commits/周；最近修了一个 HIGH/CRITICAL CVE。
- 风险：实质单维护者；pre-1.0；没有多租户 / 控制面；单点放弃风险极高。
- 结论：**做 spike、抄设计；如果 fork，必须指定内部 maintainer 并做好长期维护预算。**

**HelixDB/helix-foundry（C，13 分）— 数据不足**

- 组织：HelixDB，2024 年，177 followers。
- 维护：8 位贡献者，但仓库 2026-10-07 才创建；无 release；6 天 50 commits。
- 风险：无法判断持续性；偏本地数据工作台，不是控制面。
- 结论：**观察名单，不采用。**

### 7.5 成熟基础设施：可以直接用

这些不属于"本体平台"，但作为底座组件可靠性足够：

| 类别   | 项目            | 背书                         | 结论            |
| ---- | ------------- | -------------------------- | ------------- |
| 授权   | OpenFGA       | Okta/Auth0，Apache-2.0      | 直接用           |
| 策略   | OPA           | CNCF graduated，Apache-2.0  | 直接用           |
| 工作流  | Temporal      | Temporal Technologies，MIT  | 直接用           |
| 图查询  | Apache AGE    | ASF，Apache-2.0             | 直接用           |
| 元数据  | DataHub       | Apache-2.0，Acryl Data      | 可直接用（只做目录）    |
| 元数据  | OpenMetadata  | Apache-2.0，Collate         | 可直接用（只做目录）    |
| 元数据  | Apache Atlas  | ASF，Apache-2.0             | 可用，偏 Hadoop   |
| 数字孪生 | Eclipse Ditto | Eclipse Foundation，EPL-2.0 | 制造 / IoT 场景可用 |

**仍需注意**：Cube、Dify 的 GitHub 元数据是 NOASSERTION，商用前逐文件核实；Hasura 核心 Apache-2.0，但产品路线有商业考量。

### 7.6 决策矩阵

```
                    退出成本低                 退出成本高
可靠性高      直接采用                   采用 + 适配层 + 季度评估
              OPA/OpenFGA/Temporal       UModel（候选）
可靠性低      参考 / spike / 可 fork      避免
              open-foundry/open-ontologies hash / omnigraph（暂缓）
```

### 7.7 依赖任何开源项目的工程护栏

1. **适配层**：领域代码不直接 import 上游 API，全部走我们的接口。
2. **版本锁定**：lockfile + 镜像 digest；升级走 PR 和回归。
3. **数据可导出**：本体 / model pack 必须能导出为中性格式（YAML/JSON/RDF）。
4. **Fork 就绪**：能从源码构建、跑通测试、保留 patch 分支。
5. **许可证与 CVE 扫描**：进 CI，作为发布门禁。
6. **季度健康检查**：commit、release、bus factor、issue 响应。
7. **双供应商**：关键层至少评估一个替代方案。
8. **商业支持**：有商业实体就谈支持合同；没有就预算内部 ownership。

### 7.8 尽调清单（任何新依赖都跑一遍）

- [ ] 实际 LICENSE 文件，不看 GitHub 徽章
- [ ] 根目录是否有 LICENSE；monorepo 是否逐包授权
- [ ] 最近 90 天 commit / release
- [ ] top1 / top3 贡献者占比
- [ ] 组织类型、资金、商业实体
- [ ] 抽样 20 个 issue 的首次响应时间与关闭率
- [ ] roadmap 是否公开、是否与我们的方向一致
- [ ] 代码规模、语言、依赖深度 → fork 成本
- [ ] 数据 / 协议锁定：能否导出、是否有标准格式
- [ ] SECURITY.md、CVE 历史、依赖扫描

---

## 8. 参考链接

- open-foundry：<https://github.com/syzygyhack/open-foundry>
- UModel：<https://github.com/alibaba/UnifiedModel>
- omnigraph：<https://github.com/ModernRelay/omnigraph>
- open-ontologies：<https://github.com/fabio-rovai/open-ontologies>
- Helix Foundry：<https://github.com/HelixDB/helix-foundry>
- Hash：<https://github.com/hashintel/hash>
- ObjectStack：<https://github.com/objectstack-ai/objectstack>
- Operational Ontology 参考实现：<https://github.com/gura105/operational-ontology>
- Ontop：<https://github.com/ontop/ontop>
- Microsoft Ontology Playground：<https://github.com/microsoft/Ontology-Playground>
- DataHub：<https://github.com/datahub-project/datahub>
- OpenMetadata：<https://github.com/open-metadata/OpenMetadata>
- Apache Atlas：<https://github.com/apache/atlas>
- Apache AGE：<https://github.com/apache/age>
- OpenFGA：<https://github.com/openfga/openfga>
- Graphiti：<https://github.com/getzep/graphiti>
- GraphRAG：<https://github.com/microsoft/graphrag>
- Eclipse Ditto：<https://github.com/eclipse-ditto/ditto>
