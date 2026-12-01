# 本体平台完整度复审（2026-11-29）

> **范围**：功能优先，非功能性需求（性能、容量、HA/灾备、安全加固、i18n、移动端、无障碍、计费/多区域/Helm）统一置后，仅在末节归类列出。
> **基线**：HEAD `c134218`（attachments 轮次），全量 **791 passed**，OpenAPI **180 paths / 217 operations**，迁移头 `0036_object_attachments`。
> **权威 PRD**：仓库根 [`odp-prd.md`](../odp-prd.md)；历史复审：[`palantir-parity-review-2026-11-25.md`](./palantir-parity-review-2026-11-25.md)（当时 R1–R4 尚未开始）、[`palantir-gap-and-demo-roadmap.md`](./palantir-gap-and-demo-roadmap.md)（D0 时的 35% 快照，已过期）。
> **基准来源**：Palantir 官方文档（Foundry/AIP ontology、object/link types、value types、interfaces、derived properties、action types、functions、automate、approvals、object explorer/views、Workshop、Vertex、Map、Machinery、Dynamic Scheduling、OSDK、AIP Logic/Chatbot Studio/Evals/Document Intelligence、data connection/CDC/streaming/data expectations/lineage、global branching、devops）+ 行业对本体平台的通用理解。

---

## 0. 结论先行

1. **对照"FDE 主导建模与落地运营"这一实际产品目标**：ODP 已形成完整可用的闭环——语义建模、类型化数据、动作与审批、集成与写回、AI、企业身份、运维、FDE 交付工具（视图/自动化/Overlay/影响分析/质量/实体解析）。v0.3 R1–R4 全部完成，上轮复审指出的三项核心缺口（语义表达力、可执行函数、FDE 可复用交付）已经关闭。

2. **对照"完整本体平台"的功能标准**：N1–N5 已全部完成。复审时列出的 6 类缺口中，附件前端、分支/revert、语义运行时、实时与连接器、AI 应用层均已关闭；剩余为更长期的工程化深化（跨版本提案联动、真实流式索引、SAP 原生连接器、Agent Builder/Manager 等），按用户口径属于后续产品边界。
   - ~~**附件/媒体的前端闭环**（后端已具备 API，Web 侧无法上传/预览）~~ **已于 N1 关闭（2026-11-29）**；
   - ~~**本体分支与 delta 合并**（单 draft + 发布提案，无 branch/merge）~~ **已于 N2 关闭（三方合并 + 冲突策略 + FDE 工作台）**；
   - ~~**动作的通用撤销/回滚**（缺通用 revert）~~ **已于 N2 关闭（执行前快照 + revision 守卫 + 新执行追溯）**；
   - ~~**Interfaces 多态与 type group 运行时**（schema 已声明，无运行时行为）~~ **已于 N3 关闭（接口契约校验 + 实现者索引/对象集 + 分组导航）**；
   - ~~**实时数据面**（CDC / streaming / 流式索引）与企业连接器矩阵（SAP/Salesforce/文件系统等）~~ **已于 N4 关闭（CDC 折叠 + CSV glob + HTTP CSV/JSONL 对象存储；真实流式索引与 SAP 连接器仍未做）**；
   - ~~**AI 应用层深化**（Document Intelligence、Agent Builder/Manager、Chatbot Studio、token 级流式、Evals 的工程化对比）~~ **已于 N5 关闭（token 流式 + 会话管理 + Evals 实验对比 + 文档分块检索）**；Agent Builder/Manager 仍未做。

3. **Palantir 的核心差异不在原语，而在"闭环+"**：跨 object/action/app/pipeline 的 Global Branching、ACID staged writes + revert、行/列控制在下游产物（导出、OSDK、LLM payload）的**标记传播**、以及把 LLM 非确定性当一等工程问题（Evals + 可观测）。ODP 已具备强闭环，但这三处仍是结构性差距。

4. **明确不追**：Workshop/Slate 级低代码搭建器、Quiver BI 画布、完整数据工程（Spark/Iceberg/Trino/Flink）、图数据库/图算法、Marketplace 交易、实时协同编辑、任意用户代码/容器。这些是产品边界，不是遗漏。

---

## 1. 现状盘点（代码取证）

| 维度 | 实测 | 说明 |
|---|---|---|
| API | 180 paths / 217 ops / 37 tags / 41 个含路由文件 | 另有 2 个不进 schema 的 `/metrics` 端点 |
| 服务层 | 39 个 `*_service.py` | 覆盖身份、本体、对象、动作、集成、AI、治理、交付工具 |
| 本体 schema | 16 个 spec 集合 / 20 种 dataType | 其中 typeGroups、interfaces、defaults/projections 部分仅 schema 层生效 |
| Web | 61 个 `page.tsx`，56 个 force-dynamic | 全部服务端组件，交互由 client components + server actions 提供 |
| Worker | 6 个队列 handler + 7 个周期巡检 | import/link/purge/sync/export × 2 + outbox/webhook/审批 SLA/授权过期/保留/自动化/同步调度 |
| 数据模型 | 54 张 ORM 表，迁移头 `0036` | 含 0033 导出、0034 审计保留、0035 link properties、0036 附件 |
| 测试 | 791 passed | 全量 Python 回归 |
| 手册 | 10 章 + 78 张截图 | 每轮开发后强制同步（PROGRESS 第 0 节） |

---

## 2. 六层能力对照（功能性）

图例：✅ 已具备并可运行 · ◐ 部分具备 · ✗ 缺失 · **加粗**为本次复审重点缺口。

### 2.1 语义层（semantic）

| 能力 | Palantir / 行业基准 | ODP 现状 | 判定 |
|---|---|---|---|
| Object / Link / Property 类型 | 对象/关系/属性类型、主键与标题键、基数、FK/join | ObjectTypeIndex / LinkTypeIndex / 关系物化与遍历，全部运行时执行 | ✅ |
| Value Type / 属性元数据 | 可复用语义类型 + 校验约束 + 版本 + 权限 | `valueTypes`（min/max/scale 写入执行）、`required`/`editOnly`/formatting/classification | ◐ 单位、货币、displayFormat 为展示元数据，未做值级语义校验 |
| 派生属性 | 跨 link 聚合、引用关联对象、算术/日期表达式 | 读时 CEL + 可查询算术子集（筛选/排序/分面/聚合/导出）+ `derived.aggregate` 跨关系聚合 | ◐ 不支持引用单个关联对象字段（"search around"式 derived）；不支持 materialized |
| Interface / 多态 | 抽象形状 + 多实现 + 继承 + 接口对象集/动作 | `interfaces` 仅 schema/校验/diff/overlay | **✗** |
| Object Set / 查询 | 搜索、筛选、排序、聚合、pivot、比较、保存 | object-sets + /aggregate + /facets + /search + facets UI + 跨类型全局搜索 | ◐ 缺对象集比较、pivot 导航（一跳关联浏览有 links API，但无 Explorer 式 pivot UI） |
| 类型分组 | type groups 组织 20+ 类型 | `typeGroups` 仅 schema/校验/diff/模板 | **◐/✗** Web 导航未分组 |
| Media / 附件 | Media Reference + media sets + 预览/转换 | `attachment` dataType 浅校验；`object_attachments` + 4 REST 端点 + 审计 | **✗** Web 上传/列表/预览缺失（后端已具备） |
| 时序 / 地理时序 | 时序属性、传感器对象、插值、告警 | `timeseries` 属性 + 范围查询 + 关联对象事件时间线 | ◐ 无插值/降采样/时序告警；`geopoint` 仅浅校验、无地图 |
| 动态安全 | 对象/属性/单元格策略、markings、restricted view | `objectPolicies` 行级过滤 + `sensitive`/`classification` 字段掩码 + 角色/组 | ◐ 无 markings 传播、无单元格级策略、无 restricted view |

### 2.2 动作层（kinetic）

| 能力 | Palantir / 行业基准 | ODP 现状 | 判定 |
|---|---|---|---|
| Action Type / 事务 / 幂等 | 单事务多对象编辑、参数、提交条件、权限、审计 | 规则引擎 + 单事务 + Idempotency-Key + revision + 审计 + outbox | ✅ |
| Function-backed actions | TS/Python 任意逻辑、staged writes、批处理 | 受限 CEL 命名函数 + function 规则展开为原始编辑（同事务） | ◐ 沙箱安全但表达力有限；无真正 staged writes（读己之写） |
| 副作用 / 写回 | 平台通知、Webhook、ERP 写回、触发构建 | outbox + HMAC Webhook + DLQ/重放 + PostgreSQL writeback + 补偿 | ✅ |
| 撤销 / 回滚 | 提交后立即 revert（仅最近编辑，副作用不回滚） | 补偿动作 + 归档对象恢复；无通用 revert | **✗** |
| 审批 / 人工网关 | 多级串行、升级、委托、staged review | approval 2.0（阶段/quorum/SLA/委托）+ 审批箱 + 自动化触发仍需人工 | ✅ |
| Automations | 时间/对象集/数据集条件 → action/function/通知，fallback、暂停、历史 | `spec.automations` + worker 巡检 + 当日幂等 + 审计 | ◐ 仅 action 效果与两类条件；无 dataset 条件/通知效果/fallback/暂停管理 |
| Action log as object | 执行记录可作为对象查询/作图 | 执行日志 API + 详情页；未暴露为本体对象类型 | ◐ |
| 批量执行 / inline edits | 批量动作、表单内联编辑 | batch execute + 对象列表多选批量；无 inline edit | ◐ |

### 2.3 应用层（application）

| 能力 | Palantir / 行业基准 | ODP 现状 | 判定 |
|---|---|---|---|
| Object Explorer | 关键词转筛选、图表、pivot、比较、批量写回、保存探索、SQL 分析 | 对象列表 + 搜索/分面/保存视图 + 批量动作 + 导出 + 全局搜索 + KPI | ◐ 无 chart、对象集比较、pivot 式关联浏览 UI |
| Object Views | 标准/配置视图、版本、分支、评论 | `objectViews` 配置即代码 + 通用渲染页（table/inbox） | ◐ 无版本/分支/评论、无面板式视图 |
| Workshop 类搭建器 | no-code 页面、~70 widgets、变量/事件、跨应用 | 5 个固定业务页 + FDE 配置视图 | ◐ 产品有意不做完整搭建器；但 widget 组合能力缺位意味着客户差异化页面仍需改代码 |
| Graph / Map / Timeline | Vertex 图 + 地图 + 时间线 + 场景 | `/ontology/map` 是本体关系图；事件时间线 API | ◐ 无地理地图、甘特/排产、流程挖掘 |
| OSDK / 自定义应用 | 生成 TS/Python/Java SDK、订阅/WebSocket、React bindings、开发者控制台 | `GET /sdk` 生成纯文本 TS/Python 客户端；API Key + MCP | ◐ 无正式包、无订阅、无 SDK Web 下载入口 |
| 通知中心 | 应用内 + 邮件 | 应用内通知 + 邮件仅交易类 | ◐ 业务通知无邮件通道 |

### 2.4 AI 层（AIP）

| 能力 | Palantir / 行业基准 | ODP 现状 | 判定 |
|---|---|---|---|
| Agent 工具循环 / MCP | Ontology MCP + Agent Builder/Manager/SDK | MCP 服务 + 工具注册表 + Copilot 侧栏 + SSE + 护栏 + 提案审批 | ◐ runtime 强，缺 builder/manager 的工程化 |
| RAG / 检索 | 文档 + 语义层 + 混合检索 + query augmentation | pgvector 语义对象检索 + 关键词搜索 + 引用 | ◐ 无文档分块/混合检索；自动重建索引缺位 |
| Evals | 评估套件、实验、结果数据集、指标看板、跨版本对比 | 确定性 golden eval（5–6 用例）+ 结果页 | ◐ 无实验管理/结果数据集/跨版本对比 |
| Logic / Chatbot Studio / Docs | no-code LLM 函数、可部署机器人、OCR/VLM 文档抽取 | 无对应实现 | **✗** |
| 模型运营 | 多供应商/BYO/自托管、容量管理、token 预算与降级 | 模型配置 + 用量 + 预算降级 + 审计 | ◐ 单网关/单模型为主，无容量治理 |
| 流式 | token 级流式 | turn 级 SSE（工具片段 + 文本） | ◐ |

### 2.5 数据接入层

| 能力 | Palantir / 行业基准 | ODP 现状 | 判定 |
|---|---|---|---|
| 连接器矩阵 | 文件/对象存储、JDBC/数仓、ERP/CRM、Kafka/Kinesis/MQTT、地理、NoSQL | PostgreSQL / REST / CSV 三类 | ◐ connector 抽象已有，矩阵窄 |
| CDC / 流式 | changelog 解析、当前视图、streaming sync、Flink | 全量/增量 watermark 同步，无 CDC 与流式 | **✗** |
| 数据质量 | Data Expectations、构建门禁、Data Health | 剖析指标 + `qualityRules` 只读评估（required/enum/regex/range/unique） | ◐ 无写入门禁/quarantine/构建阻断 |
| 实体解析 | 匹配/黄金记录/置信度/裁决 | `entityResolutions` matchKeys 分组 + owner/admin 归档合并 + 审计 | ◐ 无自动 survivorship/置信度 |
| 血缘 / 写回 | 数据集/列级血缘、影响分析、物化写回 | 血缘页 + 全局 outbox/DLQ + Webhook + PostgreSQL writeback | ✅/◐ |

### 2.6 工程化层

| 能力 | Palantir / 行业基准 | ODP 现状 | 判定 |
|---|---|---|---|
| 分支 / 提案 / 合并 | Global Branching、ontology 分支、冲突/rebase、审批策略 | 单 draft + 发布提案（快照/摘要/批准驳回）+ diff + impact + Overlay | **✗** 无分支与 delta merge |
| 版本与回滚 | 函数语义版本、模块版本、Object View 版本、导入导出 | 本体版本 + 回滚 + 导入导出 + Overlay | ◐ 细粒度资源版本缺失 |
| 影响分析 | PR 级数据集/代码/标记影响 | `GET /ontology/impact` 列出受影响动作/视图/自动化/同步 | ◐ 无 PR 级、无标记变更影响 |
| Dev→test→prod 提升 | spaces 环境隔离、release channels、升级 | 单环境发布（draft→published）+ 导出快照 | ◐ |
| 审计 / 生命周期 | SIEM 导出、保留/删除策略 | append-only 审计 + CSV 导出 + retention/legal hold + 全操作审计 | ✅ |

---

## 3. 功能缺口优先级（按"客户真实可用"排序）

### P0 — 直接影响交付闭环/演示可信度

| # | 缺口 | 为什么重要 | 现状 |
|---|---|---|---|
| ~~G1~~ | ~~**附件 Web 闭环与预览**~~ | 质检照片、图纸、供应商证书是制造/质量场景的证据 | **✅ N1 已关闭（Web 上传/预览/下载/删除 + 角色门 + 审计）** |
| ~~G2~~ | ~~**本体分支与 delta 合并**~~ | FDE 与客户并发修改、受保护资源评审、模板升级合并都依赖分支 | **✅ N2 已关闭（分支快照 + 三方合并 + 冲突策略）** |
| ~~G3~~ | ~~**动作通用 revert**~~ | 误执行后的即时撤销是高风险运营动作的安全底线 | **✅ N2 已关闭（执行前快照 revert + revision 守卫 + force）** |
| ~~G4~~ | ~~**Interfaces / typeGroups 运行时**~~ | schema 声明无法被使用；20+ 类型的客户域难以组织 | **✅ N3 已关闭（契约校验 + 实现者索引 + 分组导航 + 显示格式化）** |

### P1 — 决定平台能力上限（FDE 交付深度）

| # | 缺口 | 说明 |
|---|---|---|
| G5 | 实时数据面：CDC / streaming / 流式索引 | 设备与订单状态需要近实时；当前只有批量/增量 watermark |
| G6 | 企业连接器矩阵：SAP/Salesforce/文件系统/对象存储 | 真正接入客户系统时的高频需求 |
| G7 | 数据质量写入门禁与隔离区 | 当前只读评估，脏数据可继续写入 |
| G8 | 实体解析自动裁决（survivorship/置信度） | 当前只按 matchKeys 分组、人工合并 |
| ~~G9~~ | ~~AI 应用层：Document Intelligence、Agent Builder/Manager、Chatbot Studio、token 流式、Evals 实验管理~~ | 从"可用的 Copilot"到"可交付的 AI 工作流" | **✅ N5 部分关闭（token 流式/文档分块检索/Evals 实验对比/会话管理；Builder/Manager 未做）** |
| G10 | 完整 OSDK 包/订阅/Web SDK 下载 | 客户自建前端的接入成本 |
| G11 | Object Explorer 式图表/pivot/对象集比较、Object View 版本与评论 | 业务用户自助分析体验 |

### P2 — 工程化深化（功能但更像平台化）

- Action log as object、inline edit、automation 的 dataset 条件/通知效果/fallback/暂停管理；
- Map/Gantt/流程挖掘/场景模拟；
- 单元格级权限与 markings 传播；
- Dev→test→prod 提升与依赖版本管理。

### 非功能性需求（明确置后）

性能/规模（物化宽表、列存、分页下推、100 万+对象）、HA/灾备、i18n、移动端、无障碍、计费/配额、自定义域名、多区域、Helm/HA、SSO 之外的安全加固。

---

## 4. 与 2026-11-25 复审的对照

| 上轮缺口 | 当前状态 |
|---|---|
| 语义表达力（属性/关系元数据、派生） | ✅ R1 完成：valueTypes、editOnly/formatting、派生可查询、跨 link 聚合、link properties、typeGroups（schema） |
| 可执行业务逻辑 | ✅ R2 完成：命名 CEL 函数、function-backed actions/staged edits、自定义聚合 |
| FDE 可复用视图与自动化 | ✅ R3 完成：objectViews 配置与渲染页、automations、scenario what-if |
| 信任与规模（上轮 R4 规划） | ✅ R4 完成：impact、objectPolicies、OSDK、quality、entity resolution、timeseries、timeline、Overlay、maskedFields |
| 附件/媒体 | ✅ 后端 0036 + API + **N1 Web 界面（上传/缩略图/图片与 PDF 预览/下载/删除）** |

---

## 5. 建议的后续批次（仅功能）

1. ~~**N1 附件与媒体闭环**~~ **已完成（2026-11-29）**：Web 上传/列表/下载/删除 + 图片/PDF 预览 + 角色门 + 审计；手册同步。截图 80「对象附件面板」已用 headless Chrome 实拍（PO-00800 详情页）。
2. ~~**N2 分支与撤销**~~ **已完成（2026-11-29）**：本体分支/delta merge/冲突检测 + 动作 revert；截图 81/82。protected resources 与提案评审联动仍未做。
3. ~~**N3 语义运行时补全**~~ **已完成（2026-11-30）**：接口契约校验、接口对象集/实现者查询、typeGroups 导航、属性显示格式化；截图 83/84。接口动作约束仍未做。
4. ~~**N4 实时与连接器**~~ **已完成（2026-11-30）**：CDC changelog 折叠 + CSV glob/HTTP CSV/JSONL + 质量写入门禁与隔离区；截图 85。
5. ~~**N5 AI 应用层**~~ **已完成（2026-12-01）**：token 流式、会话管理、Evals 实验对比、文档分块检索；截图 86/87/88。

每批沿用现有硬性约定：实现 → 验证 → **同步手册** → 更新 PRD/PROGRESS → 提交推送。

---

## 6. 风险与开放问题

1. **边界问题**：完整 Workshop/Quiver 级搭建器是否永远不追？若客户差异化页面持续增加，FDE 改代码的成本会超过自建低代码层的维护成本，需要在 N1/N3 后重新评估。
2. **沙箱函数的天花板**：CEL 安全但表达力有限；复杂规则仍可能逼出"任意代码"需求（PRD 明确非目标）。是否需要受限 Python 子集（WASM/隔离进程）是产品决策。
3. **安全传播**：Palantir 文档明确指出行/列控制在导出与 LLM payload 中需 markings/CBAC；ODP 的 objectPolicies 与字段掩码目前在 service 层统一执行，但生成的 OSDK 代码与 LLM 输出是否携带标记仍需设计。
4. **实体解析的行业标准**：公开 Palantir 文档未找到独立 Entity Resolution 产品页；ODP 的实现属于行业通用能力而非严格对标，需按客户实际多源场景验证。
5. **非功能债**：测试规模已增至 846，表与端点持续增长；建议在下一阶段安排一轮架构与依赖清理（属工程项，不占功能路线）。

---

## 7. 一句话判断

**ODP 已经是"FDE 可用的本体平台"。** 经 N1–N5 后，复审中列出的功能性缺口均已关闭到可接受范围；继续扩展应优先按客户实际场景驱动，而非追逐 Palantir 全量能力。
