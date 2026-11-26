# Palantir 对照复审：FDE 辅助交付与落地运营的功能缺口

> 日期：2026-11-25  
> 范围：**仅功能性能力**。性能/容量、HA/多区域、i18n/移动端/无障碍、可观测与安全加固等非功能因素不计入本复审；它们已在 P1-8 或明确列为后续工程项。  
> 权威 PRD：仓库根目录 [`odp-prd.md`](../odp-prd.md)（`docs/odp-prd.md` 为历史快照）。  
> 相关既有文档：[`palantir-gap-and-demo-roadmap.md`](./palantir-gap-and-demo-roadmap.md)（2026-10/11 差距盘点）、[`palantir-ui-reverse.md`](./palantir-ui-reverse.md)、[`palantir-l0-basic-plan.md`](./palantir-l0-basic-plan.md)。

---

## 0. 结论先行

1. **FDE 带客户演示/交付维度：已经可用。** P0 8/8、P1 9/9 全部收口，闭环完整：建模 → 数据接入 → 对象查询 → 动作 → 审批 → 审计 → 写回 → AI → 运维。
2. **在 FDE 主导建模与落地运营的目标下，还差三层功能**（按用户 2026-11-25 口径：客户不自主生成，不做傻瓜化自助搭建）：
   - **语义表达力**：属性/关系元数据与派生能力不足以忠实表达客户业务；
   - **可执行业务逻辑**：只有声明式 CEL，没有 Functions 层，复杂规则顶到天花板；
   - **FDE 可复用的视图与自动化交付**：缺少以 schema/代码/模板形式生成客户专属视图与自动化的能力；客户侧只使用日常操作界面，不要求客户自行配置。
3. Palantir 官方对 Ontology 的定义是 **semantic（objects / properties / links）+ kinetic（actions / functions / dynamic security）**。ODP 的 semantic 骨架与 action 治理已经较强，但 **functions 与 dynamic security（对象级策略/markings）两半基本缺失**。
4. 现有 PRD/规划的状态描述已经过期（§11.6.1 缺口矩阵仍是 2026-11-19 快照），且 Overlay、自动化、SAML/SCIM 等条目在不同章节互相矛盾；本次一并校正，并把上述功能缺口按优先级增补为 §11.7 的 v0.3 路线。

---

## 1. 参考基准与方法

### 1.1 Palantir 官方资料（本次直接查阅）

| 主题 | 来源 | 关键事实 |
|---|---|---|
| Ontology 定义 | <https://palantir.com/docs/foundry/ontology/overview/> | "semantic elements (objects, properties, links) and kinetic elements (actions, functions, dynamic security)"；目标是组织级 digital twin 与规模化决策 |
| Object/Link 类型 | 同站侧栏 | Value Type、property 元数据（formatting / conditional formatting / edit-only / required / base types / reducers / derived）、Struct 主字段、Link properties、typeclasses / render hints / statuses、Type Group |
| Action Type | <https://palantir.com/docs/foundry/action-types/overview/> | 一次事务改多个对象；参数默认值/下拉过滤/分区/附件、**function-backed actions**、batched execution、submission criteria、side effects（通知/webhook）、inline edits、undo/revert、action metrics/log |
| Functions | <https://palantir.com/docs/foundry/functions/overview/> | 服务端隔离执行 TS/Python，一等支持读属性、遍历 link、做 Ontology edits；staged writes、自定义聚合、外部 API enrichment、流式、版本化/监控/单测 |
| Interfaces | <https://palantir.com/docs/foundry/interfaces/interface-overview/> | 对象类型多态：interface link types、interface action constraints、extend |
| Workshop | <https://palantir.com/docs/foundry/workshop/overview/> | 以 Object 层为构建块的应用搭建：layout / widget / variable / event / permissions、发布与版本、跨应用交互；典型模式是 Inbox 与 Common Operational Picture |
| Automate | <https://palantir.com/docs/foundry/automate/overview/> | 条件（时间/对象集/数据集/流）→ 效果（Action / Function / Logic / 通知 / fallback），重试、暂停/静默、执行历史 |
| AIP | <https://palantir.com/docs/foundry/aip/overview/> | Agent Builder / Manager / SDK、Chatbot Studio、AIP Logic、AIP Evals、Threads、Document Intelligence；强调审计、解释与评测 |

### 1.2 行业通用理解

制造业/供应链本体平台的通用判据不只是"能建对象类型"，而是：

- 对象属性可表达**单位、精度、货币、派生公式、可编辑性**，并能从关联对象聚合；
- 关系带**属性与来源**，能表达时间窗与多源冲突；
- 业务规则有**代码级扩展点**（函数/脚本），但必须在沙箱与审计内；
- 业务用户有**自己那张屏幕**（收件箱、调查台、驾驶舱），而不是让工程师改前端；
-  recurring 决策由**规则自动触发**，人只处理例外；
- 治理是**对象/行级策略 + classification**，不是只有角色和字段脱敏。

### 1.3 评估口径（两档"可用"）

| 档位 | 定义 | ODP 当前判断 |
|---|---|---|
| **Demo / FDE-led Parity** | 有 FDE 参与，按固定剧本把客户业务串起来并安全执行 | **已达到** |
| **FDE-led Production Parity**（本轮目标） | FDE 用 schema/代码/模板把客户业务域建模、生成专属视图与自动化并交付；客户只使用日常操作界面，不自建、不拖拽配置 | **未达到**，缺口见 §4 |
| ~~Self-service Production Parity~~ | 客户自助建模/自助搭页面/自助配规则 | **明确不做**（用户口径：不需要傻瓜化） |

---

## 2. 当前状态快照（2026-11-25）

| 维度 | 已具备 | 尚未具备 |
|---|---|---|
| 本体建模 | Object/Link/Action/SharedProperty/Query/Interface/Projection schema，YAML + 表单设计器、校验/diff/发布/版本/回滚、模板、FDE 提案 | Value Type、属性元数据、link properties、type group、真分支/合并、影响范围分析 |
| 对象数据 | JSONB + revision + 软删/恢复、手工表单、CSV 导入、搜索/分面/保存视图/聚合、读时 CEL 派生属性、pgvector 语义检索 | 跨 link 派生、可筛选/聚合的派生、物化宽表、时序/事件、实体解析、数据质量规则 |
| 动作运行时 | 参数/CEL 规则/提交条件/事务/幂等/审计/outbox、审批 2.0、影响预览、补偿、批量、webhook + DLQ | Functions、function-backed actions、staged writes、通用 revert、参数默认值/下拉过滤/分区/附件 |
| AI | MCP 工具、Agent runtime/SSE、提案审批、护栏、golden 评测、模型配置/预算/降级 | Agent Builder/Manager、文档智能、真实模型回归评测、token 级流式 |
| 应用 | 固定控制塔/指标/质量/风险/订单 360、对象浏览器、只读图谱、Copilot 侧栏 | 可配置 Object View / Inbox / 工作台搭建、scenario what-if、地图/甘特/流程挖掘 |
| 自动化 | worker 内建审批 SLA/过期授权/同步调度/保留清理 | 用户定义的"条件→动作/函数/通知"业务自动化 |
| 治理 | 租户角色/组、高风险写收紧、字段脱敏、append-only 审计 + 保留策略、SSO/SAML/SCIM | 对象/行级策略、markings/classification 执行、多源对象 MDO |
| 开发者接入 | REST 160 paths/195 ops、MCP、OpenAPI、API Key、工具测试台 | 生成的类型化 SDK（OSDK） |

---

## 3. 对照矩阵

图例：✅ 已有　◐ 部分　✗ 缺失。

| Palantir 层 | 能力 | ODP | 说明 |
|---|---|---|---|
| 语义 | Object Type / Property / Link Type | ✅ | 基本结构可用 |
| 语义 | Value Type / 单位 / 格式化 / 条件格式 / required / edit-only / reducers | ✗ | 属性表达力不足，客户需要预计算 |
| 语义 | Derived property（跨关联对象、可筛选/聚合） | ◐ | 有读时 CEL，但不可筛选/分面/聚合、不能跨 link |
| 语义 | Link properties / 时间窗 / 自动反向 | ◐ | 只有物化边与方向/基数 |
| 语义 | Interface 多态（接口对象集/动作） | ◐ | schema 有声明，运行时未执行 |
| 语义 | Type Group / 领域导航 | ✗ | 对象类型多了以后导航失控 |
| 动态 | Action Type / 审批 / 副作用 / 补偿 / 影响预览 | ✅ | 治理闭环是 ODP 强项 |
| 动态 | Function-backed actions / staged writes / undo-revert | ✗ | 复杂逻辑无法表达 |
| 动态 | 参数默认值/下拉过滤/分区/附件/action log as object | ◐ | 基础参数与批量已有 |
| 应用 | Object Explorer / 保存视图 / 聚合 | ✅ | 已有 |
| 应用 | 可配置 Object Views / Inbox / COP | ◐ | 5 个业务页写死；需要 FDE 可代码生成的视图模板（不做客户拖拽搭建器） |
| 应用 | Scenario / 事件时序 / 地图 / 排产 | ✗ | 规划类场景缺失 |
| 自动化 | 条件→效果、重试、暂停、历史 | ✗ | 只有系统内建 sweep |
| AI | 工具循环 / 引用 / 提案 / 护栏 / 评测 | ✅/◐ | runtime 强，builder/eval 体系弱 |
| 治理 | 角色/字段脱敏/审计/保留 | ✅ | 已交付 |
| 治理 | 对象级策略 / markings / MDO | ✗ | 企业治理受限 |
| 工程 | 分支/提案/影响分析 | ◐ | 单 draft + 发布提案 + diff，无分支与 blast radius |
| 工程 | OSDK / 类型化 SDK | ✗ | 只有 REST + MCP |

---

## 4. 功能缺口清单

### 4.1 P0：阻断 FDE 完整交付与运营

| # | 缺口 | 用户影响 | PRD 现状 |
|---|---|---|---|
| G1 | **属性语义与元数据**：Value Type、单位/精度/货币/时区、值格式与条件格式、required/edit-only、reducers；派生属性升级为可筛选/分面/聚合并支持跨 link 聚合 | 客户无法忠实建模；"订单总额=行项目之和""逾期天数""按 BOM 汇总成本"要在源系统预先算好 | 派生属性已有但受限；元数据无规划 |
| G2 | **受限函数层**：沙箱确定性函数 + function-backed actions + staged writes + 自定义聚合 | 复杂业务规则、外部 enrichment、多对象原子编辑表达不了，本体退化成展示层 | §0.3/§2.3 明确不做"任意代码"——需拍板中间档 |
| G3 | **FDE 代码生成的视图模板**：以 schema/配置定义 Object View / Inbox / Triage / COP（分区、属性、link 面板、动作、筛选、事件），可随本体版本发布、可沉淀为模板 | 客户专属收件箱/调查台目前只能改前端代码；FDE 交付无法复用 | §2.3 继续排除低代码搭建器；本项走配置即代码，不做客户拖拽 UI |
| G4 | **FDE 定义的自动化**：以配置/代码声明条件（对象集/时间/属性阈值）→ 效果（Action / Function / 通知 / fallback），含重试/暂停/历史与审批边界 | 平台只会"查和手动执行"，不会"持续运营" | §11.6.4 放 P2 且带保留意见；本复审建议前移，形态为 FDE 配置而非客户规则 UI |

### 4.2 P1：信任与规模化

| # | 缺口 | 说明 |
|---|---|---|
| G5 | 对象/行级策略与 markings/classification 执行 | 字段脱敏不等于对象级授权；多源对象 MDO 缺失 |
| G6 | 真分支/按 delta 合并/影响范围（blast radius） | 现在只有单 draft + 发布提案 + diff |
| G7 | Scenario what-if、事件/时间序列、地图/排产 | 供应链排产与预测维护需要；PRD 目前非目标 |
| G8 | 数据质量规则与实体解析 | 有剖析无强制规则/隔离区，无多源黄金记录 |
| G9 | 生成的类型化 SDK（OSDK） | 客户应用接入缺少一等公民 |

### 4.3 P2：行业有、但继续不追

SAP/Salesforce/Workday 等企业连接器矩阵、CDC、SFTP/对象存储、完整数据准备管道、文档智能、Marketplace/模板交易、图算法、富媒体附件。

---

## 5. PRD / 规划评审发现

1. **状态过期**：§11.6.1 是 2026-11-19 快照，其中 A1–A7、B1–B6、C1–C6、D1/D3/D5、E1–E6、F1–F5 等绝大多数已交付，仍写作"缺口"。继续照它排期会重复开发。
2. **内部矛盾**：Overlay 在 §2.2/§13.1 是 P1、§11.6.4 是 P2；SAML/SCIM 在 §11.6.1 F3 标 P2 却已交付；Webhook 标 P1 也已交付。
3. **成功标准只测"快"不测"深"**：§11.6.6 只验证 15 分钟走通固定剧本，没有"客户能否不靠 FDE 建出自己的本体"的度量。
4. **"任意代码"一刀切封顶**：安全边界合理，但缺一个中间档（受限、沙箱、确定性、版本化、可单测的函数层）。
5. **P2 混装功能性与非功能性项**：Overlay/对象级权限/自动化是功能；Helm/HA、多区域、i18n/移动端是非功能。应分开管理。
6. **"不做低代码页面搭建"写得过宽**：不应连带排除 FDE 用的配置即代码视图模板；两者不是一回事（前者是客户拖拽搭建器，后者是交付工程资产）。
7. **文档权威源不清**：`docs/odp-prd.md` 是旧快照，实际以仓库根 `odp-prd.md` 为准，需在文档索引中写明。

---

## 6. 建议路线（v0.3，按 FDE 辅助建模与落地运营目标）

| 批次 | 能力 | 关键交付 | 验收口径 |
|---|---|---|---|
| **R1 语义深度** | G1 | Value Type 与属性元数据、link properties、type group、跨 link 派生、派生可筛选/聚合 | FDE 能在不预计算的情况下，用 YAML/设计器建出 20+ 对象类型的客户域模型；派生字段可被列表筛选与图表使用 |
| **R2 业务逻辑** | G2 | 沙箱受限函数（无网络/无文件/超时/确定性）、function-backed actions、staged writes、自定义聚合 | 客户能把"按 BOM 汇总成本 + 阈值判断 + 多对象一次编辑"表达为一个可单测、可发布的动作 |
| **R3 FDE 视图与自动化交付** | G3/G4 | 以 schema/代码定义 Object View/Inbox 模板、条件→效果自动化（配置即代码）、scenario what-if（最小） | FDE 用一份可版本化的配置生成客户专属收件箱与阈值自动动作；客户侧只使用，不自建、不拖拽配置 |
| **R4 信任与规模** | G5–G9 | 对象级策略/markings、分支/影响分析、OSDK、数据质量与实体解析、时序/事件、L1/L2 Overlay 与另存模板 | 企业客户可完成对象级授权评审；建模改动前能看到受影响动作/页面/同步；客户前端用生成 SDK 接入；FDE 可把客户定制沉淀为可升级模板 |

依赖关系：`R1 → R2 → R3`（语义是逻辑与界面的基础）；`R4` 可与 `R2/R3` 并行但对象级权限需晚于 R1 的属性分类。

---

## 7. 待拍板决策

1. 是否接受引入**受限函数层**（建议接受；明确无任意代码、无网络、无文件、超时与审计）。
2. **视图与自动化的交付形态**：确认全部走 schema/代码/模板（配置即代码），不建面向客户的拖拽搭建器（按用户口径：不需要傻瓜化）。
3. 自动化的**执行身份与审批边界**：自动触发的动作是否仍需人工审批（建议高风险仍需，低风险可例外并写审计）。
4. 对象级权限与 markings 是否进入 v0.3，还是继续留到商业化阶段（建议至少对象级策略进入 R4）。
5. R1 的 Value Type 是否需要兼容 Palantir 语法（建议只借鉴概念，不做兼容层）。

---

## 8. 与既有文档的关系

- 本文取代 [`palantir-gap-and-demo-roadmap.md`](./palantir-gap-and-demo-roadmap.md) §2 的 2026-10 差距矩阵作为**当前功能缺口基线**；该文档保留为历史与演示验收记录。
- 本文的功能条目已增补为 [`../odp-prd.md`](../odp-prd.md) §5.17（功能需求）与 §11.7（v0.3 计划）；状态校正落在 §2.2 / §2.3 / §11.6.1 / §11.6.4 / §13。
- 执行进度以 [`PROGRESS.md`](./PROGRESS.md) 为唯一交接文件。
