# 制造业演示 Walkthrough：四场景闭环 + 失败场景（20 分钟）

> 面向演示者的一页脚本。目标：**20 分钟内让观众看到业务被本体串起来，AI 的回答有据，写操作受治理，失败被平台可见地处理。**
> 四个客户场景（S1 质量事故、S2 供应链风险、S3 预测性维护、S4 订单履约）都按同一模式：调查页 → 受治理动作链 → 审批 → 写回/通知 → 证据与闭环状态。
> 配套命令：`make demo-reset`（一键复位）、`make demo-rehearsal`（自动彩排）、`make demo-scenarios args=<scenario>`（失败注入/恢复）。

---

## 0. 开场前检查（演示前 5 分钟，不进 20 分钟）

```bash
make demo-reset                      # 13–20s，重置到确定性演示态
make demo-scenarios args=status     # 两个故障点 inactive、无 dead outbox、runs 全 succeeded
```

服务：api :8000 / mcp :8001 / worker / web :3000，全部健康（`/healthz` 200）。
浏览器打开登录态（dev 模式）：`http://localhost:3000/w/acme/p/manufacturing-demo`。

**铁律**：reset 会重建 tenant/project 的库内 UUID——脚本与命令必须用 **slug**（`acme` / `manufacturing-demo`）引用，禁止硬编码项目 UUID；业务主键（`QI-00001`、`PO-00005`、`MCH-00001`、`SO-01992`）是确定性的，可直接口播。

---

## 1. 时间轴总览（20 分钟）

| 分钟 | 场景 | 页面 / 入口 | 讲述重点 |
| ---- | ---- | ---- | ---- |
| 0–2 | 控制塔总览 | `control-tower` | 数据是"活"的：4 系统增量同步、KPI、血缘 |
| 2–6 | **S1 质量事故闭环** | `quality` → `quality/incidents?inspection=QI-00001` | 缺陷→批次→工单→设备；立案→隔离→复检放行→关闭，审批与证据 |
| 6–9.5 | **S2 供应链风险响应** | `supply-risk` → `supply-risk/incidents?purchaseOrder=PO-00005` | 延迟 PO→物料/库存→客户订单；记分卡证据→加急→承诺→关闭 |
| 9.5–12.5 | **S3 设备预测性维护** | `control-tower` 设备面板 → `maintenance?machine=MCH-00001` | 停机/OEE 证据→风险识别→排程→维修完成→OEE 验证关闭 |
| 12.5–15 | **S4 订单履约闭环** | `orders/SO-01992` → `orders/fulfillment?salesOrder=SO-01992` | 履约查询→生产加急（审批）→客户承诺更新→风险关闭 |
| 15–17 | 失败场景①：同步失败 | `ontology/integrations` | 失败可见、原因明确、修复即恢复 |
| 17–18.5 | 失败场景②：写回失败 | `actions/executions` | outbox 死信可见、一键重投、幂等 |
| 18.5–20 | 失败场景③：审批拒绝 | `actions/approvals` / 详情页 | 写操作必须人批、agent 不能自批、拒绝零写入 |
| （收尾） | 复位 | `make demo-reset` | 演示可重复承诺 |

---

## 2. 分步脚本

### 0–2 分钟：控制塔总览

进入 `/control-tower`，口播："四个系统（ERP/MES/CRM/HRM）同步进同一本体；每张 KPI 都能下钻到对象。"
- 展示 KPI 与对象计数（工作中心 15、机器 50、产品 50、销售订单 2000、生产订单 5000、质检 20000）。
- 从「设备状态」下钻到预测性维护闭环页（S3 入口），点出"对象关系不是页面各自的副本"。

### 2–6 分钟：S1 质量事故闭环

1. 进入 `quality`：看缺陷聚合、根因假设与隔离候选批次。
2. 从顶栏「事故闭环」进入 `quality/incidents?inspection=QI-00001`（追踪锚点：失败检验 + critical 缺陷 + 已放行批次）。
3. 口播："一条失败检验把缺陷、批次、工单、机器串成证据链；闭环步骤来自动作执行历史，不是当前对象状态。"
4. 依次演示引导动作：**立案并关联证据 → 发起隔离（admin 审批）→ 记录复检并放行（admin 审批）→ 关闭事故**。
   - 审批人不能自批：用另一浏览器身份或在执行详情点「批准」（审批按钮已接入 UI）。
   - 每步看预览的字段级 before/after、审批要求与副作用；完成后状态从 33% 走到 100%。
5. 在 Copilot 输入 `用语义搜索找和"表面划伤相关的缺陷"`，展示工具调用与 Defect 引用——同一本体同时服务页面与 AI。
6. 演示同义词命中业务概念：输入 `刮擦`，`semantic_search` 默认 `hybrid`，返回里 `matchedConcepts=surfaceScratchConcept` 并给出 Defect 引用。现场跑 `uv run python scripts/semantic_eval.py` 对比：纯向量 recall@5 = 0，混合检索显著更高（示例约 0.917，含概念扩展）——证明命中业务概念而非字面向量。

### 6–9.5 分钟：S2 供应链风险响应

1. 进入 `supply-risk`：看逾期未清 PO、高风险供应商与影响链（供应商 → PO → BOM/库存 → 生产 → 客户订单），强调窗口是有界样本。
2. 顶栏「风险响应闭环」进入 `supply-risk/incidents?purchaseOrder=PO-00005`。
3. 展示已发布 `GetSupplierQualityScorecard` 的采购单数、未清 PO、满足率、缺陷率；口播："证据来自本体查询，不是前端自己算的数字。"
4. 依次演示：**风险立案 → 加急交付（admin 审批）→ 切换供方（admin 审批）→ 关闭风险**。每一步写事件/Webhook outbox，可在执行详情查看。
5. 强调"审批不会自动改期，但解除采购执行阻塞；真正的交期调整是受治理的动作"。

### 9.5–12.5 分钟：S3 设备预测性维护

1. 进入 `maintenance?machine=MCH-00001`：看 OEE 四要素、停机分钟与维修工单。
2. 口播："没有传感器也能先用已有停机与 OEE 信号做预测性维护；本体查询 `GetMachineOee` 是唯一口径。"
3. 依次演示：**生成风险信号 → 安排维修（admin 审批 + 通知）→ 标记完成 → OEE 验证关闭**。
4. 验证 `oeeAfter` 写回风险对象、闭环 100%，并展示 event/notification outbox。

### 12.5–15 分钟：S4 订单履约闭环

1. 打开 `orders/SO-01992` 的订单 360，展示客户、BOM/库存、采购、生产、质检与跨系统时间线 + Copilot 引用。
2. 顶栏「履约风险闭环」进入 `orders/fulfillment?salesOrder=SO-01992`：展示 `GetSalesOrderFulfillment` 的生产订单/工单/批次/缺陷计数。
3. 依次演示：**履约风险识别 → 生产加急（admin 审批）→ 客户承诺更新（通知 outbox）→ 风险关闭**。
4. 口播："四个场景共用同一套动作治理、审批、审计、outbox 与闭环状态，不是四套定制页面。"

### 15–17 分钟：失败场景①——同步失败

```bash
make demo-scenarios args='sync-fail --trigger'
```

在 `/ontology/integrations` 展示失败 run 与 `CSV basePath does not exist` 原因，然后：

```bash
make demo-scenarios args='sync-fix --trigger'
```

口播："失败可见、原因明确、恢复不靠手工 SQL。"

### 17–18.5 分钟：失败场景②——写回失败

```bash
make demo-scenarios args=writeback-fail
```

执行 **Release production order**（如 PRO-00019），进入执行详情看 `postgres.erp_production_order_release` 事件 **dead**（原因可见，其他副作用正常）。恢复并重投：

```bash
make demo-scenarios args=writeback-fix
```

在执行详情点「重放」→ 事件 `succeeded`，写回表幂等不重复。

### 18.5–20 分钟：失败场景③——审批拒绝

对一张待审批 PO（如 PO-00005）执行 `ApprovePurchaseOrder`；Copilot 产生提案 chip，强调 agent 不能自批。
在审批箱或执行详情点「拒绝」并填理由；刷新详情：`rejected`、零业务写入、审计保留提案-拒绝链。

### 收尾

```bash
make demo-reset
```

---

## 3. 彩排协议（验收：连续 3 次无手工修数据）

> 自动化等价物：`make demo-rehearsal`（`scripts/demo_rehearsal.py`）。一命令完成
> "复位 → 页面/健康（含四场景页）→ 四场景调查上下文 → 四场景动作链闭环 → agent goldens → Copilot SSE → 三项失败演练 → 干净态 → 复位"。
> --json 输出机器可读摘要，任一项失败退出码非零。

1. 每轮之间**只跑 `make demo-reset`**，不手工改库/改 CSV。
2. 三轮均应：四场景调查页 HTTP 200、调查端点返回关键字段、四场景动作链均达 100% 闭环。
3. 断网/重启演练：暂停 worker 后投递写回，恢复后证明事件存活且幂等重投。
4. 三个 AI 场景（Copilot、质量语义检索、供应链记分卡/OEE 本体查询）均带对象引用或本体查询证据。

---

## 4. 已知注意点

- **reset 换 UUID**：脚本只依赖 slug；业务主键是确定性锚点。
- **审批 UI 已接入**：审批箱与执行详情都有批准/拒绝按钮（早期文档中"只读展示"的说法已过时）。
- **四场景是运行时对象**：`QualityIncident` / `SupplyRiskIncident` / `EquipmentRisk` / `FulfillmentRisk` 由动作创建，不在 CSV 映射里；reset 后需要重新执行动作链。
- **演示锚点**：QI-00001 / PO-00005 / MCH-00001 / SO-01992；SO-01992 的生产订单仍开放，适合加急演示。
- **打断恢复**：任何一步失败，`make demo-reset` 后从对应分钟段重进。

---

## 5. 功能附录：D1–D10 可选演示（不占 20 分钟主线）

主线跑完后，如客户对某项能力追问，按 slug（`acme` / `manufacturing-demo`）进入，不要硬编码 UUID。

| 功能 | 演示入口 | 现场证据/口径 |
| --- | --- | --- |
| D1 AI 辅助建模 | `/w/acme/p/manufacturing-demo/ontology/assist` | 粘贴 DDL → 建议 → 写入 draft；不自动发布（截图 97） |
| D2 Action Log 本体对象 | `/w/acme/p/manufacturing-demo/ontology/action-log-explorer` | 执行日志按对象查询/聚合，一跳到目标对象；敏感字段脱敏（截图 98） |
| D3 派生属性 search-around | `/w/acme/p/manufacturing-demo/ontology/explorer` | `supplier.leadTimeDays * 2` 一类派生列可直接筛选/排序/分面/聚合；发布时校验一跳链接 |
| D4 混合检索 + 概念层 | 运行 `uv run python scripts/semantic_eval.py` | 报告 `recall@5`：纯向量 0、混合检索约 0.917；`matchedConcepts` 命中业务词条 |
| D5 通用 JDBC/OData | `GET /api/v1/tenants/{id}/connections` + 分支/同步页 | `driver: mock` + `fixture` 可离线演示剖析→映射→增量→血缘→写回；真实 JDBC 需私有节点驱动 jar |
| D6 评论 / 行内编辑 | 任一对象详情，如 `/w/acme/p/manufacturing-demo/ontology/data/Defect/DEF-00005` | `@显示名` 提及写入通知与审计；Description 保存走 `EditDefectDescription` 动作，无裸 PATCH（截图 99） |
| D7 细粒度资源版本 | `GET /api/v1/projects/{id}/resource-versions/automations/refundWatch`（制造包可用 `criticalDefectNotification`） | 版本列表 + diff + 单资产回滚到 draft，其他配置与对象数据不变，写审计 |
| D8 对象历史回放 | 同一对象详情「历史快照与回放」面板 | 按 revision 回放当时值并与当前 diff；可导出 CSV；全程只读（截图 100） |
| D10 外部配置全局分支 | `GET/POST /api/v1/projects/{id}/external-configs`、`GET .../branches/{branchId}/external-plan` | app/pipeline 配置在分支审阅中标记 added/removed/conflict，`POST .../external-plan/review` 留痕 |

演示前确认已跑 `make demo-reset`；D4 评测脚本直接读演示库，无需启动 Web。D10 若现场创建外部配置，演示结束用 `make demo-reset` 复位。
