# 本体平台竞争复审：Palantir / NVIDIA / Databricks 与 ODP 产品优化方案（2026-12）

> **范围**：功能性平台能力对照 + 面向单客户私有化 FDE 交付的产品优化方案。非功能项（HA、备份、监控、容量、灾备）已在阶段 B 收口，不在本文重复。
> **基线**：HEAD `9c26151`，全量 **1009 passed**，OpenAPI **256 paths / 304 operations**，迁移头 `0049_data_residency`，截图 1–100，阶段 A/B、D1–D11、阶段 C 前五轮已交付。
> **资料来源**：
> - Palantir：既有 [`ontology-platform-parity-review-2026-11-29.md`](./ontology-platform-parity-review-2026-11-29.md) 与 [`palantir-gap-and-demo-roadmap.md`](./palantir-gap-and-demo-roadmap.md)（官方文档 + 行业理解）。
> - NVIDIA：[Ground Agents in Business Context with NVIDIA Auto-Ontology](https://developer.nvidia.com/blog/ground-agents-in-business-context-with-nvidia-auto-ontology/)（2026-12-17）及所引 GitHub 仓库 `NVIDIA/auto-ontology`、`auto-ontology-eval`、`agent-knowledge-foundation-examples`、`apache/ossie-converters`。
> - Databricks：[Introducing Unity Ontology: the open, governed context layer for enterprise AI](https://www.databricks.com/blog/introducing-unity-ontology-open-governed-context-layer-enterprise-ai)（2026-12-16）及产品页 / Ontology Manager / MCP / Ontology Management API / Unity Catalog OSS ontology 分支。
> **注意**：两篇发布均在 2026-12-16/17，属最新一手资料；本文对其能力描述以发布稿为准，未实测产品。

---

## 0. 结论先行

1. **三家把“本体”往两个方向推**：Palantir 继续把本体当作**运营闭环的执行 substrate**（对象/动作/治理/应用/AI 一体）；Databricks 把本体收进 **Unity Catalog，做成所有 agent 共享的“受治理上下文层”**；NVIDIA 把本体做成 **开源、可移植的“agent 知识基础”工具包**（Auto-Ontology 的 Build/Answer/Evaluate/Exchange），强调从数据库 schema 自动生成草稿、专家认证、与 schema-only 基线对比评测、以及跨系统交换。
2. **ODP 的定位与它们都不完全重合**：我们不是 lakehouse 语义层，也不是通用 AI 上下文层，而是 **FDE 主导、私有化交付的制造业/运营本体平台**——强在“对象 + 动作契约 + 审批/审计/幂等 + 写回 + CBAC + 可重复交付工具”；这恰好是 Databricks/NVIDIA 发布稿里相对薄弱的一环（它们重点讲“ agent 读上下文与回写知识”，不展开业务执行的审批/事务/副作用闭环）。
3. **最值得学的三件事**（都能在现有边界内落地）：
   - **Agent 把学到的东西回写本体**（Databricks `ontology_submit_feedback` / `ontology_create_page`）→ 我们的本体目前只被 agent 读，不会被 agent 改进。
   - **本体即代码 + 开放格式交换**（Databricks Ontology Management API / RDF·OWL·OKF·Ossie；NVIDIA Ossie YAML）→ 我们只有 YAML/JSON 的 pack 导出，无开放标准互操作。
   - **“有本体 vs 仅 schema”的量化评测**（NVIDIA eval toolkit 对比两种设置并定位改善/退化问题）→ 我们有 golden eval 与 hybrid recall，但尚未把“本体贡献”做成可复用评测产品。
4. **不追**：完整低代码搭建器、图数据库/图算法、GPU 加速分析栈、lakehouse 重引擎、Marketplace 交易、任意代码执行。这些与单客户私有化 FDE 交付目标不符。

---

## 1. 三家定位与架构对照

| 维度 | Palantir Foundry/AIP | Databricks Unity Ontology（2026-12-16） | NVIDIA Auto-Ontology（2026-12-17） | ODP 现状 |
|---|---|---|---|---|
| 本体定位 | 运营应用与 AI 的统一语义 substrate | 建在 Unity Catalog 里的企业上下文层，所有 agent 共享 | 开源、可移植的 agent 知识基础工具包，四个工具包可独立采用 | FDE 主导的私有化运营本体平台 |
| 核心原语 | Object/Link/Action/Interface/Derived/Function | Domains / Pages / Metric Views / Ontology Snippets | Business concepts + 到表/列的映射 + 关系/指标/血缘/认证状态 | Object/Link/Action/Query/View/Automation + semanticConcepts + markingPropagations |
| 知识来源 | FDE/用户建模 + 数据绑定 | 大部分从数据与使用情况**自动学习**，团队治理关键概念 | 从 schema、键、元数据、查询历史**生成草稿**，专家测试/编辑/认证 | DDL→本体草稿（D1）+ FDE YAML/表单 + 映射配置；无查询历史驱动 |
| 治理 | 对象级策略、markings、分支、审批 | 与数据同一 catalog：域/标签/权限一致；Snippets 继承源资产权限；OntoRank 优先级 | 专家认证状态 + source traceability；交换时保留定义 | 对象/单元格/多跳 CBAC、策略下推、Global Branching、受保护资源、审计 |
| Agent 接口 | AIP Logic/Chatbot/工具循环 | Unity Ontology MCP：`ontology_search` / `ontology_submit_feedback` / `ontology_create_page`；Management API | MCP 或 REST；agent 检索定义、生成 SQL、返回 SQL 与步骤 | MCP runtime（对象/动作/语义检索）+ Copilot 工具循环/提案/SSE |
| 知识回流 | 有限（用户反馈/评估集） | **一等能力**：agent 反馈、贡献新 Page（draft→专家审阅发布） | 反馈循环：用户/专家审阅答案后编辑与认证定义 | 对象评论（D6）、Evals 实验；**本体本身不被 agent 改进** |
| 评测 | Evals golden/实验对比 | 引用健康度、对话引用数、知识缺口洞察 | 开源 eval：同一模型/库/问题，对比 schema-only vs ontology，报告改善/退化问题 | golden eval + hybrid recall eval；无“仅 schema vs 有本体”A/B 产品化 |
| 开放/可移植 | OSDK、schema 导出 | RDF/OWL/OKF/Ossie 导入导出；UC OSS 分支开源 | Ossie YAML + converter；开源仓库 | pack YAML/JSON 导出、OSDK registry-ready；无 RDF/OWL/Ossie |
| 执行闭环 | Action 事务/审批/写回/自动化强 | 侧重上下文与 agent，不展开业务执行审批/事务 | 侧重分析问答与 SQL，执行靠外部工具 | **强项**：动作事务/审批/幂等/补偿/outbox/DLQ/写回/自动化 |
| 部署形态 | SaaS/私有化 Foundry | 云 lakehouse + OSS catalog | 开源工具包 + GPU 生态 | 模块化单体 + K8s 私有化 + 演示库一键复位 |

---

## 2. 三家要点拆解（对 ODP 有直接启发的部分）

### 2.1 NVIDIA Auto-Ontology：四个工具包

| 工具包 | 发布稿要点 | 对 ODP 的启发 |
|---|---|---|
| **Build** | 从 schema、键、元数据、查询历史生成本体草稿；专家测试、细化、认证；概念映射到表/列，记录关系、计算、血缘、认证状态 | 我们的 D1 只吃 DDL；应把**查询历史/映射/审计**纳入草稿生成，并记录认证状态 |
| **Answer** | MCP/REST 暴露上下文；agent 取定义→生成并执行 SQL→返回答案 + SQL + 步骤；可接 NVIDIA Kumo 做预测 | 我们的 Copilot 已有引用与工具轨迹；可把“定义 + SQL/查询引用”作为标准证据格式 |
| **Evaluate** | 同一模型/库/问题/执行设置，跑 schema-only 与 ontology-grounded 两次；执行生成 SQL 与参考 SQL 对比结果；报告改善/退化问题 | 把现有 golden eval 升级为**可复用 A/B 评测产品**，输出“哪些问题被本体修好/弄坏” |
| **Exchange** | Ossie YAML 交换；converter 支持独立映射文件或单文件嵌入 | 我们应至少支持一种开放格式的导出/导入，避免客户语义资产锁定 |

发布稿还给出公开基准（BIRD-Interact、BEAVER），Auto-Ontology + Claude Opus 5.5 在 BEAVER Setting 0 执行准确率 14.1%（第一），并明确“schema-only 对比要在自己的库和问题集上做”。这印证了我们的判断：**评测必须内置对照组，不能只报绝对分**。

### 2.2 Databricks Unity Ontology：受治理的上下文层

- **内建在 Unity Catalog**：Domains / Pages / Metric Views / Snippets 与表、文档、AI 资产共用域、标签、权限；Snippets 继承源资产权限；用户失去源资产访问，agent 立即失去相应上下文。→ 与我们“CBAC 沿关系传播、策略下推、AI 出口按主体过滤”同向，但我们是对象/字段级，未覆盖“上下文资产”这一层。
- **OntoRank**：在 learned 与 governed 知识间评估权威性，治理定义优先，同时选最相关的上下文。→ 我们的 hybrid RRF 负责检索排序，尚无“权威性/认证状态”参与排序。
- **Ontology Manager GA**：域视图、agent 辅助创作、草稿审阅队列、健康指标（多少对话引用本体、高频知识、贡献者）、洞察（建议创建哪些域/资产）、源管理。→ 我们缺**本体的运营控制台**（知识健康度与缺口建议）。
- **MCP 双向**：`ontology_search` 取上下文、`ontology_submit_feedback` 反馈、`ontology_create_page` 让 agent 贡献 draft Page，由领域专家审阅发布。→ 我们缺“agent 回写本体”的受治理通道（对象评论不等于本体知识回流）。
- **开放与配置即代码**：Ontology Management API（Python SDK 示例创建 draft Page）、RDF/OWL/OKF/Ossie、UC OSS 分支开源。→ 我们的 pack 是 YAML 配置即代码，但无开放标准交换与独立 Page/概念 API。
- **Unity Search / Gateway**：索引用源权限，Gateway 管 MCP 连接、审计、运行时护栏。→ 我们有 MCP runtime 与审计，但外部 agent 接入的“网关式治理与成本可视化”仍可加强。

### 2.3 与 Palantir 的差异（延续既有结论）

Palantir 的结构性优势仍是：跨 object/action/app/pipeline 的 Global Branching、ACID staged writes + revert、标记在下游产物（导出/OSDK/LLM payload）的传播、把 LLM 非确定性当工程问题。我们在 D3（search-around）、D7（资源版本）、D9（多跳 markings）、D8（历史快照）、D10（外部配置分支）之后已大幅缩小差距；新两家发布没有削弱这一判断，反而说明**“受治理的上下文层 + agent 双向”是行业共同方向**。

---

## 3. ODP 差距矩阵（相对三家的“功能性”对照）

图例：✅ 已具备并可运行 · ◐ 部分具备 · ✗ 缺失。

| 能力 | NVIDIA | Databricks | ODP | 判定与说明 |
|---|---|---|---|---|
| 本体元模型（对象/关系/属性/动作） | ◐ 概念+映射 | ◐ Domains/Pages/Metric | ✅ | ODP 更完整，且有事务/审批/写回 |
| 从 schema/DDL 自动生成草稿 | ✅ | ✅ 自动学习 | ◐ | D1 仅 DDL，未用查询历史/映射/使用痕迹 |
| 业务概念/指标词条 | ✅ | ✅ Metric Views | ✅ | semanticConcepts + 混合检索；缺“认证状态/权威性排序” |
| 派生属性 search-around | ✗ | ◐ | ✅ | D3 已交付，领先两家发布稿 |
| 受限函数/确定性表达 | ✗（外部 SQL） | ◐ SQL 指标 | ✅ | CEL + AST 白名单 Python 子集（D11） |
| 受治理的 agent 检索（MCP） | ✅ | ✅ | ✅ | MCP runtime + CBAC 出口 + 引用 |
| **Agent 回写本体（反馈/贡献草稿）** | ✅ 专家认证循环 | ✅ feedback/create_page | ✗ | **首要缺口** |
| 草稿审阅队列 / 知识发布流 | ✅ | ✅ | ◐ | 有 FDE 提案/版本/分支，但无“知识草稿”对象 |
| 本体即代码 API | ✅ CLI/REST | ✅ Management API | ◐ | pack YAML + 版本 API；无独立 Page/概念 CRUD API |
| 开放格式交换（RDF/OWL/Ossie） | ✅ Ossie | ✅ RDF/OWL/OKF/Ossie | ✗ | 仅 YAML/JSON |
| “仅 schema vs 有本体”评测 | ✅ 开源 eval | ◐ 引用健康度 | ✗ | 有 golden/hybrid eval，无内置对照组产品 |
| 本体健康度/知识缺口洞察 | ✗ | ✅ Manager 指标 | ✗ | 可从审计/引用/Evals 推导，尚未产品化 |
| 上下文权限继承源资产 | ◐ 认证状态 | ✅ Catalog 内继承 | ✅ | 多跳 markings 传播 + 策略下推（更细粒度） |
| 动作事务/审批/幂等/写回 | ✗ | ✗ | ✅ | ODP 明显领先 |
| 历史快照/单资产版本/外部配置分支 | ✗ | ◐ | ✅ | D8/D7/D10 领先 |
| 私有化可交付性（K8s/备份/演练） | ✗ 工具包 | ◐ 云 + OSS | ✅ | 阶段 B 已收口 |

**总判断**：ODP 在“执行与治理闭环”上领先，在“知识层的自动构建、回流、开放交换、运营指标与对照评测”上落后。后者正是两家 2026-12 发布的主旋律。

---

## 4. 产品优化方案

### 4.1 设计原则（延续既定产品边界）

- **FDE 主导**：知识草稿由 agent/系统生成，但必须经审阅/认证后才进入发布版本；不提供客户拖拽搭建器。
- **不引入任意代码**：所有新表达仍走 CEL / AST 白名单子集 / 声明式配置。
- **复用既有闭环**：草稿、提案、分支、审批、审计、CBAC、Evals、MCP 都已存在，优先复用而非新建。
- **私有化优先**：交换格式、导入导出、评测均可在离线环境运行，不依赖外部 SaaS。

### 4.2 路线（建议按 E1→E6 推进，每项均可独立验收）

#### E1 — Agent 知识回流与本体草稿审阅（最高优先）

- 新增“本体知识草稿”资源：如 `spec.knowledgePages`（apiName、displayName、body、synonyms、source、status=draft/certified、certifiedBy、sourceRefs），进入 pack 版本与 diff/分支审阅。
- MCP 新增受治理工具：`ontology_search`（复用 hybrid 检索 + CBAC）、`ontology_submit_feedback`（写审计与知识引用计数）、`ontology_create_page`（只写 draft，触发 FDE 审阅提案，不自动发布）。
- 复用 FDE 待发布提案与 Global Branching：草稿变更在分支审阅中标记 added/removed/conflict；认证需 owner/admin 或领域受托人。
- **验收**：Copilot 一次会话可检索定义、提交反馈、生成 draft Page；draft 不进入运行时本体；审阅发布后 agent 下一次检索返回认证定义；全过程有审计。

#### E2 — 本体即代码 API 与开放格式交换

- 为 `knowledgePages` / `semanticConcepts` 提供独立 REST CRUD（draft → publish 与 pack 版本联动），支持从 source-controlled 文件批量导入。
- 实现导出器：ODP pack → **Ossie YAML**（含分层 mapping 文档）与轻量 **RDF/OWL Turtle**（对象/概念/同义词/关系的子集）；导入器支持从 Ossie YAML/RDF 生成 draft（不直接发布）。
- **验收**：导出文件可被 converter 读取；导入生成 draft 且通过 schema/语义校验；不破坏现有 YAML pack。

#### E3 — 本体健康度与知识缺口洞察

- 基于已有审计（Copilot 引用、`function.called`、semantic search `matchedConcepts`、Evals 结果）计算：引用次数 Top 知识、零引用知识、对话/问题覆盖率、按域的贡献者、失败问题中反复出现的概念。
- 提供 `GET /projects/{id}/ontology-health` 与 Web「本体健康」页（FDE 视角），输出“建议创建/认证哪些概念”的排序列表。
- **验收**：制造演示库跑一轮 Copilot golden 后能看到引用计数与至少一条缺口建议；数据全部来自审计/引用，不新增写入口。

#### E4 — “仅 schema vs 有本体”A/B 评测产品化

- 扩展 golden eval：同一问题集跑两次（schema-only baseline vs 带 semanticConcepts/knowledgePages），记录答案/查询引用、生成 SQL 或工具轨迹、是否与参考一致；报告改善/退化问题清单。
- 复用现有 `scripts/semantic_eval.py` 与 agent golden，新增 `scripts/ontology_eval.py` 与报告 JSON；阈值可配门禁。
- **验收**：在演示库上能复现“有本体组准确率/引用命中高于 baseline”，并列出改善与退化问题各至少一组；对照组固定模型/库/问题。

#### E5 — 从 schema + 查询历史 + 映射自动生成草稿

- 扩展 D1 assist：输入数据库 DDL、既有 mapping、查询历史（从审计/保存视图/查询类型使用记录抽取），输出对象/属性/link 建议 + 业务概念与同义词建议 + 指标定义建议，并附来源证据。
- 生成结果进入 draft 与审阅队列，不自动发布；专家认证状态写入知识资源。
- **验收**：20 张表 DDL + 查询历史生成可发布草稿，概念建议准确率 ≥80%（延续 D1 口径），每条建议可 diff/撤销。

#### E6 — 外部 agent 接入网关与成本/权限可视

- 把现有 MCP runtime 的治理能力外显：受控连接注册、按主体/租户的 ontology context 权限、运行时护栏、调用审计与 token/用量统计（复用阶段 C 的 UsageService）。
- **验收**：外部 agent 通过 MCP 拿到上下文；越权概念被过滤；用量与调用轨迹可查；不开放裸 HTTP 外联。

### 4.3 优先级与依赖

```
E1（回流+审阅） ──> E3（健康度） ──> E4（对照评测）
      │
      └──> E2（开放交换） ──> E5（自动生成）
E6 可并行（复用 E1 的 MCP 工具）
```

建议顺序：E1 → E2 → E3 → E4 → E5 → E6。理由：先把“知识回流但受治理”这一最大缺口补上；开放交换随后，避免自定义知识格式锁定；健康度与评测依赖已有回流数据；自动生成依赖认证状态；网关最后集中外显。

### 4.4 不追清单（继续保持）

低代码页面搭建器（Workshop/Slate）、BI 画布（Quiver）、图数据库/图算法、GPU 分析栈（cuGraph/cuOpt/Kumo 类）、lakehouse 重引擎、Marketplace 交易、任意用户代码、实时协同编辑。

---

## 5. 风险与验证口径

| 风险 | 缓解 |
|---|---|
| Agent 贡献知识污染本体 | 只写 draft；owner/admin/领域受托人审阅认证；审计与分支 diff 全留痕 |
| 开放格式导入导致 schema 漂移 | 导入只生成 draft，必须通过 pack schema + 语义校验；不直接改运行时 |
| 评测“有本体更好”不可复现 | 固定模型/库/问题/执行设置；保留 schema-only 与 ontology 两组原始输出与 SQL/工具轨迹 |
| 知识健康度指标被误读 | 明确口径（引用≠正确），与 golden eval 的准确率并列展示 |
| 外部 agent 越权访问上下文 | 复用 CBAC + 策略下推 + MCP 工具权限 + 审计；默认拒绝 |

**总体验证口径**：每轮仍按“实现 → 全量 pytest → schema/alembic → 手册与 PRD/PROGRESS 同步 → 提交推送 → 服务停止端口清空”执行；演示侧以三轮彩排 108/108 + 断网演练为回归门禁。

---

## 6. 与既有文档的关系

- 本文是对 [`ontology-platform-parity-review-2026-11-29.md`](./ontology-platform-parity-review-2026-11-29.md) 的**增量复审**，不是替代；Palantir 部分结论仍有效。
- Optimization 路线 E1–E6 **已于 2026-12 全部交付**（知识回流与审阅、开放交换、健康度、对照评测、自动草稿、外部 agent 网关）；详见 `odp-prd.md` §11.12 与 `docs/PROGRESS.md`。未追清单保持不变。
