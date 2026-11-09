# 制造业演示 Walkthrough：20 分钟脚本与失败场景（D8-T2）

> 面向演示者的一页脚本。目标：**20 分钟内让观众看到客户的业务被本体串起来，并看到 AI 安全地改变现实系统、失败被平台可见地处理。**
> 配套命令：`make demo-reset`（彩排间一键复位，实测 <20s）、`make demo-scenarios args=<scenario>`（失败场景注入/恢复）。

---

## 0. 开场前检查（演示前 5 分钟，不进 20 分钟）

```bash
make demo-reset                      # 13–18s，重置到确定性演示态
make demo-scenarios args=status     # 两个故障点都应是 inactive、无 dead outbox、runs 全 succeeded
```

服务：api :8000 / mcp :8001 / worker / web :3000，全部健康（`/healthz` 200）。
浏览器打开登录态（dev 模式）：`http://localhost:3000/w/acme/p/manufacturing-demo`。

**铁律**：reset 会重建 tenant/project 的库内 UUID——任何脚本或集成必须用 **slug**（`acme` / `manufacturing-demo`）引用，禁止硬编码项目 UUID；业务行主键（SO-00851、PO-00005 等）是确定性的，可直接口播。

---

## 1. 时间轴总览（20 分钟）

| 分钟 | 场景 | 页面 / 入口 | 讲述重点 |
| ---- | ---- | ---- | ---- |
| 0–3  | 控制塔总览 | `control-tower` | 数据是"活"的：4 系统增量同步、KPI、血缘 |
| 3–8  | 交付承诺（AI 场景①） | `orders/SO-00851` + Copilot | AI 有据：引用对象、建议基于数据 |
| 8–12 | 质量根因（AI 场景②） | `quality` + 语义检索 | AI 有据：语义搜索（embedding）+ 调查工作台 |
| 12–15 | 供应链风险（AI 场景③） | `supply-risk` | 高风险供应商 + 待审批采购单 |
| 15–17 | **失败场景①：同步失败** | `ontology/integrations` | 失败可见、run 详情含原因、修复即恢复 |
| 17–18.5 | **失败场景②：写回失败** | `orders/*` → `actions/executions` | outbox 死信可见、一键重投、幂等 |
| 18.5–20 | **失败场景③：审批拒绝** | Copilot / `actions/executions` | 写操作必须人批、agent 不能自批、拒绝零写入 |
| （收尾） | 复位 | `make demo-reset` | 演示可重复承诺 |

---

## 2. 分步脚本

### 0–3 分钟：控制塔总览

进入 `/control-tower`，口播：
"四个业务系统（ERP/MES/CRM/HRM）的数据正在同步进同一个本体；2 万+ 生产工单、16 万条业务行都在这里。"
- 展示 KPI 卡片与对象计数（工作中心 50、机器 50、产品 800、销售订单 8000、生产订单 20000、质检 6000）。
- 下钻一个对象到详情，指出 **来源数据集与血缘**（"每个对象都能回答'数据从哪来'"）。

### 3–8 分钟：交付承诺（AI 场景①）

进入 `orders`，打开 **SO-00851**：
1. 在对象页点开每个"可执行的下一步"按钮，展示**动作即契约**（表单、预览、幂等 key）。
2. 在 Copilot 侧栏输入：

   > 查询最近5个 WorkOrder

   指出流式回答里：**工具调用 chip**（`query_objects`）、**5 条引用**（可点开对象）、推理步骤可见。
3. 接着问：

   > SO-00851 能承诺交期吗？

   展示 Copilot 基于 BOM/库存/产能链路给出判断并**引用对象实例**。

### 8–12 分钟：质量根因（AI 场景②）

进入 `quality`：
- 打开一件缺陷调查，展示缺陷→工单→机器→物料的对象链。
- 在 Copilot 输入：

  > 用语义搜索找和"轴承异响"相关的质检缺陷

  （命中 `semantic_search` 工具 + 5 条 Defect 引用；平台对该类建了向量索引。）

### 12–15 分钟：供应链风险

进入 `supply-risk`：
- 展示高风险供应商计数、待审批采购单、风险明细表。
- 打开一家高风险供应商详情 → 关联采购单。
- 口播："这一切都是对象关系，AI 和页面共享同一个本体，不是各自造副本。"

### 15–17 分钟：失败场景①——同步失败（`make demo-scenarios args=sync-fail`）

在终端执行（ MES 源 50 行工作中心，失败立现）：

```bash
make demo-scenarios args=sync-fail        # 仅注入；演示者稍后在 UI 点同步
# 或带 --trigger：脚本直接触发并当场打印失败
make demo-scenarios args='sync-fail --trigger'
```

在 `/ontology/integrations` 页：
1. 找到 **WorkCenter demo sync** 映射 → 点 **同步**。
2. 口播："失败立即呈现：run 状态 failed、错误原因 `CSV basePath does not exist`，平台不会让人猜。"（若带 `--trigger`，终端已打印同样的 run。）
3. 打开失败的 run 记录页展示 error 字段；然后修复：

```bash
make demo-scenarios args='sync-fix --trigger'   # 恢复路径 + 立即证明同步成功
```

   口播："运维动作即演示数据恢复，不需要任何手工 SQL。"

### 17–18.5 分钟：失败场景②——写回失败（dead-letter）

```bash
make demo-scenarios args=writeback-fail      # 把 ERP 写回表改名（模拟 ERP 端故障）
```

然后回 `orders`（或 Copilot）执行 **Release production order** 动作（如 PRO-00019）：
1. 完成后进入 `/ontology/actions/executions/<id>` 详情页。
2. 展示 **外部写回 / outbox** 区块：`postgres.erp_production_order_release` 事件 **dead**（尝试次数 1，错误原因可见），同时 event/webhook 副作用正常送达——口播："业务本体已提交，ERP 写回失败被隔离到死信，不会无声丢失。"
3. 一键恢复并重投：

```bash
make demo-scenarios args=writeback-fix       # 表改回
```

   在 execution 详情页点 **重放**（OutboxReplayButton）→ 稍候刷新：事件 `succeeded`，`writeback.erp_production_order_release` 表新增该订单一行（幂等列保证重投不重复）。

### 18.5–20 分钟：失败场景③——审批拒绝（人工否决）

- 在 Copilot 或对象页对一张**待审批**采购单（如 PO-00005）运行 `ApprovePurchaseOrder`。
- Copilot 得到**审批提案**（proposal chip），强调："agent 无法自己批准提案——审批者必须是人类。"
- 用审批人身份调用拒绝（演示器终端，dev 模式）：

```bash
P=<projectId>            # 以 slug 解析；dev 模式下直接用下方 dev context
E=<executionId>
curl -s -X POST http://127.0.0.1:8000/api/v1/projects/$P/action-executions/$E/reject \
  -H 'content-type: application/json' \
  -d '{"comment":"供应商交期未核实，退回复核"}'
```

- 刷新 `/ontology/actions/executions/<id>`：状态 **rejected**、审批意见可见。
- 口播："被拒绝的执行**没有做任何业务写入、没有任何外部写回**——审计里保留完整的提案-拒绝链。"

### 收尾

```bash
make demo-reset          # 或者保留现场继续问答；下轮彩排前复位即可
```

---

## 3. 彩排协议（验收：连续 3 次无手工修数据）

> 自动化等价物：`make demo-rehearsal`（`scripts/demo_rehearsal.py`）。它以真实服务在场为前提，
> 一命令完成"复位 → 页面/健康 → agent goldens → Copilot SSE 回合 → 三项失败演练 → 干净态 → 复位"，
> 首轮附加 worker 暂停(SIGSTOP)/恢复(SIGCONT)断网演练；任何一项失败退出码非零。验收实测：
> 3 轮 `--json` 全绿（25+23+23 项检查）+ 四服务重启后重跑一轮全绿。

1. 每轮彩排之间：**只跑 `make demo-reset`**，不得手工改库/改 CSV。
2. 每轮彩排结尾复位一次，使下一轮从同一快照开始。
3. 断网/重启演练：杀掉 api/worker 后重启服务，重放脚本第 17–18.5 分钟段（同步失败与死信重试都依赖 worker 恢复后的投递循环，重启即是叙事的一部分）。
4. 三轮彩排均应满足：
   - `make demo-scenarios args=status` 在开场与结束时都是干净态；
   - 三个 AI 场景的回答均带 ≥1 引用；
   - 两个故障场景都能注入并复现失败、恢复后自动回到正常。

## 4. 已知注意点

- **reset 换 UUID**：脚本用 slug（本页所有命令均不依赖项目 UUID）。
- **审批 UI**：approve/reject 的界面按钮暂未接入（执行详情页只读展示审批状态）；演示拒绝走上面的 API 调用。若要在 UI 内闭环，补一个审批操作按钮即可（可列入 D8-T4）。
- **打断恢复**：任何一步失败，直接 `make demo-reset` 回到干净态重新进入相应分钟段。
- **数据确定性**：CSV 由 `odp_db.demo_manufacturing` 以固定锚点生成；不做运行时时间戳写入（rehearsal 时间只出现在审计记录）。
