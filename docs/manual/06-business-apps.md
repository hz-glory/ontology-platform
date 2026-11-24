# 06 · 业务应用

业务应用是基于本体直接生成的分析/操作页面——不是为演示硬编码的报表，而是读同一套本体、同一套权限的数据聚合视图。制造业演示包含四个应用与一个 Copilot 助手。

## 运营控制塔

**控制塔**：管理层的一站式运营驾驶舱。KPI（OTIF、OEE、缺陷率、库存可用率、供应商满足率）+ 生产/质量/设备/供应商/库存分面板 + 风险清单下钻：

![运营控制塔](./images/02-control-tower.png)

- 每个 KPI 有可用性与无数据处理说明，避免"沉默的 0"。
- 风险清单每条可下钻到对应的订单/批次/供应商详情。

## 质量调查台

**质量**：缺陷聚合与根因调查。按设备、批次、班次、检验员资质切片，看缺陷分布与完成率，对可疑批次直接发起**隔离/维修动作**（最近 300 条检验窗口）：

![质量调查台](./images/03-quality.png)

## 供应链风险板

**供应风险**：把「供应商延迟」翻译成业务影响链——逾期未清采购单 → 受影响物料/产品 → 生产订单 → 客户订单，含物料需求缺口计算（计划产量 × BOM × 报废率 vs 在库可用）：

![供应链风险板](./images/04-supply-risk.png)

- 供应商延迟排名、近期延迟 PO、待审批 PO 均可直接下钻。
- 影响链是有界样本视图，帮助快速判断"这个延迟影响谁"。

## 订单 360

**订单**：销售订单列表 → 任一订单进入 360 视图：客户、销售代表、订单行、产品与 BOM、库存余额、采购单与供应商、生产工单、工作中心、质量检验、跨系统时间线：

![订单列表](./images/05-orders.png)

![订单 360](./images/06-order-360.png)

一页看完一个订单从接单到交付的全链路，任何一环的风险（延迟 PO、缺库存、质量异常）都在时间线上可见。

## Copilot 助手

业务页（控制塔/质量/供应风险/订单）右下角有 **Copilot 侧栏**，它用本体能力回答问题、也能发起动作：

- **查询类**：调用 `query_objects`/`semantic_search` 等只读工具，答案带**对象引用（citations）**，点击可跳到对象详情。
- **动作类**：识别意图后生成**动作提案**（如「隔离这批异常批次」），提交后进入与人工完全相同的执行/审批状态机——Agent 没有审批工具，不能自批。
- **护栏**：prompt injection、raw SQL、绕过审批的请求会被确定性拦截（`PROMPT_INJECTION_DETECTED` 等），拦截事件写入审计。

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

下一章：[07 集成中心](./07-integrations.md)。
