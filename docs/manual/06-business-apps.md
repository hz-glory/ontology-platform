# 06 · 业务应用

业务应用是基于本体直接生成的分析/操作页面——不是为演示硬编码的报表，而是读同一套本体、同一套权限的数据聚合视图。制造业演示包含控制塔、运营指标、质量调查、供应链风险、订单 360 五个入口与一个 Copilot 助手。

## 运营控制塔

**控制塔**：管理层的一站式运营驾驶舱。KPI（OTIF、OEE、缺陷率、库存可用率、供应商满足率）+ 生产/质量/设备/供应商/库存分面板 + 风险清单下钻：

![运营控制塔](./images/02-control-tower.png)

- 每个 KPI 有可用性与无数据处理说明，避免"沉默的 0"。
- 风险清单每条可下钻到对应的订单/批次/供应商详情。

## 运营指标

业务导航与 Ontology 导航的「指标 / 运营指标」打开**独立的只读 KPI 页**：卡片式展示订单按时交付率、设备综合效率（OEE）、质量缺陷率、库存可用率、供应商订单满足率，并按状态（达标 / 未达标 / 不可用）着色；每张卡片可点来源对象类型下钻到对象列表。

页面下方的「指标口径」表列出每个指标的公式、数据来源对象类型、样本数与目标值，便于在演示/评审时解释数字怎么来。指标直接基于对象数据实时计算，样本为 0 时标记「不可用」而不是显示误导性的 0；演示口径使用近似字段，生产接入应替换为财务/设备系统的正式口径。

![运营指标](./images/73-operational-kpis.png)

**API**：`GET /api/v1/projects/{id}/kpis`、`GET /api/v1/projects/{id}/kpis/{apiName}`。

### 设备预测性维护闭环

控制塔「设备状态」面板进入 **设备预测性维护闭环** 页（默认追踪锚点 `MCH-00001`）：从停机历史与已发布 `GetMachineOee` 查询出发，识别预测风险，按受治理动作排程维修、完成执行并用 OEE 验证关闭，给出 5 步闭环清单（识别 → 证据 → 排程 → 完成 → 验证关闭）。

- **受治理动作链**：`DetectEquipmentRisk` 风险信号 → `SchedulePredictiveMaintenance` 创建预测性工单（admin 审批 + event/notification outbox）→ `CompleteMaintenanceOrder` 完成工单 → `VerifyEquipmentRisk` 写入 `oeeAfter` 并关闭。自审批被服务端拦截。
- **证据**：页面展示 OEE 四要素（可用率/绩效/质量/OEE）、停机时长、维修工单与事件时间线；维修前后使用同一本体查询口径对比。
- 本体新增 `EquipmentRisk` 对象类型与 4 个动作；它是**运行时由动作创建**的对象，不来自 CSV 同步映射。

![设备预测性维护闭环](./images/91-equipment-predictive-maintenance.png)

**API**：`GET /api/v1/projects/{id}/equipment-risks`、`GET .../equipment-risks/investigate?machine=MCH-00001`。

## 质量调查台

**质量**：缺陷聚合与根因调查。按设备、批次、班次、检验员资质切片，看缺陷分布与完成率，对可疑批次直接发起**隔离/维修动作**（最近 300 条检验窗口）：

![质量调查台](./images/03-quality.png)

### 制造业质量事故闭环

质量调查台顶栏的「事故闭环」进入 **质量事故闭环** 页：从一条失败检验（默认制造演示追踪链 `QI-00001`）出发，自动串联缺陷、批次、工单、设备与事故对象，并给出 6 步闭环清单（检测 → 缺陷登记 → 立案 → 隔离 → 复检放行 → 关闭）。

- **受治理动作链**：`OpenQualityIncident` 立案 → `QuarantineBatch` 隔离（admin 审批）→ `ReinspectBatch` 复检放行（admin 审批）→ `CloseQualityIncident` 关闭。每一步都走既有预览 → 审批 → 执行 → 审计 → outbox 副作用路径，自审批被服务端拦截。
- **闭环状态**由动作执行历史判定（而非仅看当前对象状态），因此批次放行后"隔离"步骤仍保持完成；完成后显示 100%。
- **证据与追溯**：页面展示关联对象链、批次事件时间线、附件证据、执行记录与最近审计；所有动作写 `manufacturing.*` 审计事件。
- 本体新增 `QualityIncident` 对象类型与 3 个动作；它是**运行时由动作创建**的对象，不来自 CSV 同步映射。

![质量事故闭环](./images/89-quality-incident-closure.png)

**API**：`GET /api/v1/projects/{id}/quality-incidents`、`GET /api/v1/projects/{id}/quality-incidents/investigate?inspection=QI-00001`。

## 供应链风险板

**供应风险**：把「供应商延迟」翻译成业务影响链——逾期未清采购单 → 受影响物料/产品 → 生产订单 → 客户订单，含物料需求缺口计算（计划产量 × BOM × 报废率 vs 在库可用）：

![供应链风险板](./images/04-supply-risk.png)

- 供应商延迟排名、近期延迟 PO、待审批 PO 均可直接下钻。
- 影响链是有界样本视图，帮助快速判断"这个延迟影响谁"。

### 供应链风险响应闭环

风险板顶栏的「风险响应闭环」进入 **供应链风险响应闭环** 页：从延迟采购单（演示锚点 `PO-00005`）出发，自动串联供应商、采购行、物料、库存、下游生产/客户订单与已发布的 `GetSupplierQualityScorecard`（本体内查询，非前端估算），给出 5 步闭环清单（延迟识别 → 风险立案 → 记分卡证据 → 受治理响应 → 关闭）。

- **受治理动作链**：`OpenSupplyRiskIncident` 立案 → `ExpeditePurchaseOrder` 加急（admin 审批）或 `AssignAlternateSupplier` 换源（admin 审批）→ `CloseSupplyRiskIncident` 关闭。动作分别写 `expectedDate` / `supplierId`，并带 event + webhook outbox 写回副作用；`ApprovePurchaseOrder` 也补齐了 outbox 副作用。
- **闭环状态**由动作执行历史判定：加急改了交期后"延迟识别"仍保持完成；实跑可达 100%。自审批被服务端拦截。
- 页面同时展示影响链对象、记分卡指标、事件时间线、执行与审计记录。

![供应链风险响应闭环](./images/90-supply-risk-incident.png)

**API**：`GET /api/v1/projects/{id}/supply-risk-incidents`、`GET .../supply-risk-incidents/investigate?purchaseOrder=PO-00005`。

## 订单 360

**订单**：销售订单列表 → 任一订单进入 360 视图：客户、销售代表、订单行、产品与 BOM、库存余额、采购单与供应商、生产工单、工作中心、质量检验、跨系统时间线：

![订单列表](./images/05-orders.png)

![订单 360](./images/06-order-360.png)

一页看完一个订单从接单到交付的全链路，任何一环的风险（延迟 PO、缺库存、质量异常）都在时间线上可见。业务导航中的「生产工单」入口直接打开生产工单对象类型的数据页，适合从订单反查车间执行情况。

### 订单履约风险闭环

订单 360 顶栏的「履约风险闭环」进入履约闭环页（演示锚点 `SO-01992`，其生产订单仍开放）：从承诺日期出发，串联生产订单、工单、批次、质量检验与已发布 `GetSalesOrderFulfillment` 本体查询，给出 5 步闭环清单（风险识别 → 证据 → 生产加急 → 客户承诺更新 → 关闭）。

- **受治理动作链**：`DetectFulfillmentRisk` 风险信号 → `ExpediteProductionOrder` 生产加急（admin 审批 + event/notification outbox）→ `ConfirmPromiseToCustomer` 客户承诺更新（通知 outbox）→ `CloseFulfillmentRisk` 关闭。自审批被服务端拦截。
- 闭环状态由执行历史判定；同一页展示履约时间线、下游对象引用与执行审计证据。
- 本体新增 `FulfillmentRisk` 对象类型与 4 个动作；它是**运行时由动作创建**的对象，不来自 CSV 同步映射。

![订单履约风险闭环](./images/92-order-fulfillment-risk.png)

**API**：`GET /api/v1/projects/{id}/fulfillment-risks`、`GET .../fulfillment-risks/investigate?salesOrder=SO-01992`。

## 行动分析

「Ontology · 行动分析」页把动作执行日志当作本体对象展示：状态分布、最近执行与目标对象一跳；查询与聚合口径和对象探索一致，敏感字段按分类标记脱敏。详见 [05](./05-actions-governance.md#行动日志本体对象action-log-as-object)。

![行动分析](./images/98-action-log-explorer.png)

## 对象探索

「Ontology · 探索」页展示 FDE 随本体发布的分析面板：状态分布图、对象集比较表与双维度交叉表（pivot）。客户只读取图表与差异，面板定义来自 `spec.explorerCharts` / `spec.explorerComparisons`（见 [03](./03-ontology-modeling.md#对象探索面板fde)），口径随版本更新；查询与对象列表共用权限、对象级策略与分类标记，不暴露越权字段。

![对象探索面板](./images/95-object-explorer.png)

![对象探索交叉表](./images/96-object-explorer-pivot.png)

**API**：`GET /api/v1/projects/{id}/explorer/panels`、`GET .../explorer/charts/{name}`、`GET .../explorer/compare/{name}`、`GET .../explorer/pivots/{name}`。

## Copilot 助手

业务页（控制塔/运营指标/质量/供应风险/订单）右下角有 **Copilot 侧栏**，它用本体能力回答问题、也能发起动作。点右下角按钮展开后：

1. **会话历史与「新对话」**：侧栏顶部保留当前项目的历史会话，可切回旧对话继续追问，或用「新对话」开一个干净线程；页面上下文（如当前订单）会作为建议提示放在输入框上方。
2. **流式过程可见**：发送问题后逐步显示 `run_started` → 工具调用 → 引用 → 助手回答。模型输出支持 **token 级增量**：网关对 OpenAI 兼容接口使用 `stream=true` 逐 chunk 解析 `delta.content`，mock 提供方按固定窗口模拟 delta；WebSocket 之外的 SSE 流会发出 `token` 事件（`delta` 字段），界面逐字累积，`assistant_message` 最终帧仍以完整文本为准。每条工具轨迹可展开看工具名、状态、耗时与错误码；回答中的**对象引用（citations）**可点击跳到对象详情。
3. **动作提案**：识别意图后生成提案（如「隔离这批异常批次」），点提交后进入与人工完全相同的执行/审批状态机——**Agent 没有审批工具，不能自批**。
4. **护栏**：prompt injection、raw SQL、绕过审批的请求会被确定性拦截（`PROMPT_INJECTION_DETECTED` 等），拦截事件写入审计。

工具来自项目当前已发布本体与启用的动作；先调用 `describe_object_type` / `describe_action` 获取字段与参数表，再调用数据工具。Copilot 与 MCP 共用同一运行时，因此权限和审计完全一致。程序化接口（会话/SSE/运行查询）见 [09](./09-api-and-mcp.md)；语义检索需先建立索引，见同章「语义索引」。

Copilot 的回答质量依赖本体与数据质量；它的一切动作都走第 05 章的治理路径。

## 模型与用量（AI 运营）

每个项目在 **Ontology · 模型与用量** 自助查看和调整 Copilot / Agent 的模型：提供方（mock / OpenAI 兼容）、模型名、Base URL、密钥引用名、超时、最大步骤、最大输出 token、温度、输入/输出单价与启用开关；保存带 If-Match revision，密钥只保存引用名不显示明文。

同页汇总近 30 天的 `model_calls`：调用次数、成功/失败、输入/输出 token、成本 USD、平均延迟，并按 provider/model 分组。这些数据来自每次Agent调用的遥测记录，可与对象审计交叉核对。

![模型配置与 token/成本用量](./images/63-model-operations.png)

**API**：`GET/PUT /api/v1/projects/{id}/model-config`（PUT 带 `If-Match`）、`GET /api/v1/projects/{id}/model-usage?days=30`。

配置还支持成本护栏：`budgetUsd`（窗口预算上限）与 `budgetWindowDays`（默认 30 天）。新一轮 Agent 会话开始前会汇总该窗口的模型调用成本；达到上限时，若设置了 `degradeModel` 则自动切换到降级模型并写 `model.budget_degraded` 审计与 SSE 提示，否则返回 409 `MODEL_BUDGET_EXCEEDED`。

![Agent 预算与自动降级配置](./images/65-agent-budget.png)

## Agent 评测结果

**Ontology · 评测** 页面可一键运行内置 golden 套件（`schema/examples/agent-eval.retail.yaml`）：5 个用例覆盖对象查询工具选择、引用、prompt injection / raw SQL / 自批护栏拦截。服务用确定性 mock 模型跑真实 Agent 工具循环，返回每个用例的通过状态、失败原因、工具名、引用、错误码与耗时；运行产生的会话在响应前清理，不污染项目数据。

![Agent 评测结果](./images/64-agent-eval-results.png)

**API**：`POST /api/v1/projects/{id}/agent/eval/run`。

### 实验历史与跨版本对比（N5）

评测结果不再是一次性的：同页「实验历史与跨版本对比」区可命名并运行实验（内置套件 `retail-supply-chain` 或 `discrete-manufacturing`），每次运行保存**本体版本 + 模型配置快照 + 逐用例结果**，可指定基线后对比。对比列出新增/移除用例，以及从失败变通过（`fixed`）和从通过变失败（`regressed`）的用例。

![实验历史与跨版本对比](./images/86-agent-eval-experiments.png)

**API**：`GET/POST /api/v1/projects/{id}/agent/eval/experiments`、`GET .../experiments/{id}`、`POST .../experiments/{id}/compare`（body `baselineId`）。

### 会话管理（N5）

**Ontology · 会话** 页集中管理 Copilot 会话：重命名、归档（归档后不再出现在 Copilot 侧栏，但历史可追溯）、查看每个会话的运行历史（状态、模型、步数、时间）。会话默认 `active`；归档写 `agent.thread_archived` 审计。

![Agent 会话管理](./images/87-agent-sessions.png)

**API**：`GET /api/v1/projects/{id}/agent/threads?includeArchived=true`、`PATCH .../threads/{id}`（重命名）、`POST .../threads/{id}/archive`、`GET .../threads/{id}/runs`。

### 文档智能（N5）

**Ontology · 文档检索** 页对文本类附件建立分块索引：字符窗口（默认 900 字、重叠 120）切分后写入 `document_chunks`，用与对象语义检索相同的 embedding 提供方生成向量，检索时按余弦相似度返回命中片段、来源文档与字符范围。支持 `text/plain`、`text/csv`、`application/json`；PDF/图片需外部 OCR，返回 `DOCUMENT_EXTRACTION_UNSUPPORTED` 而不是静默产生空索引。对象详情的附件面板对文本附件提供「建索引」按钮。

![文档检索](./images/88-document-search.png)

**API**：`POST /api/v1/projects/{id}/attachments/{attachmentId}/index`、`POST /api/v1/projects/{id}/documents/search`、`GET /api/v1/projects/{id}/documents`。

### 四场景串联演示与自动彩排（FDE）

面向客户的完整 20 分钟演示脚本见 [`docs/demo-walkthrough.md`](../demo-walkthrough.md)：控制塔总览 → S1 质量事故 → S2 供应链风险 → S3 预测性维护 → S4 订单履约 → 三项失败场景 → `make demo-reset` 复位。四个场景页与口播锚点：

| 场景 | 页面 | 锚点 | 本体查询证据 |
| --- | --- | --- | --- |
| S1 质量事故 | `quality/incidents` | `QI-00001` | 缺陷 / 批次 / 工单对象链 |
| S2 供应链风险 | `supply-risk/incidents` | `PO-00005` | `GetSupplierQualityScorecard` |
| S3 预测性维护 | `maintenance` | `MCH-00001` | `GetMachineOee` |
| S4 订单履约 | `orders/fulfillment` | `SO-01992` | `GetSalesOrderFulfillment` |

- **开场前**：`make demo-reset` + `make demo-scenarios args=status`（两个故障点 inactive、无 dead outbox）。所有脚本用租户/项目 **slug** 引用，不硬编码项目 UUID；业务主键是确定性锚点。
- **失败演练**：`make demo-scenarios args='sync-fail --trigger'` → `sync-fix --trigger`（同步失败可见并恢复）；`writeback-fail` → `writeback-fix`（outbox 死信 + 幂等重投）；审批拒绝在审批箱或执行详情页点「拒绝」——**批准/拒绝按钮已接入 UI**（`ApprovalDecisionButtons`），dev 模式下同一 principal 自批会被服务端拒绝，需以不同审批人身份操作。
- **自动彩排**：`make demo-rehearsal`（或 `python scripts/demo_rehearsal.py --rounds 1 --outage-exclusion --json`）一轮覆盖页面/健康、四场景调查证据、四条动作链 100% 闭环、agent 金标、Copilot SSE、三项失败演练、干净态与收尾复位；任一检查失败退出码非零。
- **证据查询口径**：S2/S3/S4 的调查页复用已发布的本体查询作为唯一口径，面向 21 万对象的演示库使用 60 秒查询超时，避免聚合查询超时后误判为"无证据"。

下一章：[07 集成中心](./07-integrations.md)。
