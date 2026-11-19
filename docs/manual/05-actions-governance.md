# 05 · 动作与治理

动作（Action）是业务在平台上发生的方式。本章覆盖动作目录、预览执行、审批箱、副作用写回、补偿与执行日志。

## 动作目录

**Ontology · 动作**：按目标对象分组的全部已发布动作。每个动作可展开查看参数、提交条件、规则、副作用与治理配置——**这些配置在发布时就已定死，运行时不可绕过**：

![动作目录](./images/11-actions-catalog.png)

## 预览 → 执行

在对象详情页（或动作目录）发起动作：

1. **预览**：填参数 → 平台返回将执行的规则、命中的提交条件校验、副作用清单与警告，不落任何数据。
2. **提交**：带幂等键提交，进入状态机：`pending` → `running` → `succeeded/failed`，或高风险动作进入 `pending_approval`。

## 批量执行（对象批量动作）

针对**带 objectRef 参数的动作**，可以一次对多个对象执行同一动作（PRD §2.2 P1）。Web 端在对象浏览器勾选多行即可操作（见 [04 · 批量动作](./04-object-data.md#批量动作)），也可以用 API：

```bash
curl -X POST "http://localhost:8000/api/v1/projects/{project_id}/actions/UpdateShipmentStatus/batch" \
  -H "Authorization: Bearer $ACCESS_TOKEN" -H "Idempotency-Key: batch-2026-001" \
  -H "Content-Type: application/json" \
  -d '{"primaryKeys": ["SH-1", "SH-2"], "parameters": {"status": "in_transit"}}'
# → {"total": 2, "succeeded": 2, "failed": 0, "executions": [...], "failures": []}
```

- 每个对象生成**独立执行记录**（各自的审批、审计、幂等键、副作用），共享参数只填一次。
- 同一 `Idempotency-Key` 重放返回原结果，不会重复执行；单个对象失败不会中断批次，`failures` 逐项列出 `primaryKey` / `code` / `message`。
- 最多 50 个对象、去重；动作必须是针对单一对象的动作（全局动作不支持批量）。

## 审批箱：人工治理网关

高风险动作提交后不会立即执行，而是进入**审批箱**等待人工决策：

![审批箱](./images/13-approvals-inbox.png)

- 每张卡片展示：动作、目标对象、申请人、**风险等级 badge**、所需角色/组、**超时窗口与预计到期时间**、**法定人数进度条**、已投摘要（如「已投 alice✓」）。
- 决策支持填写审批意见；达到 quorum 后动作自动继续执行，拒绝则终止（零业务写入）。
- 审批箱支持**分页**（`?limit=&offset=`，底部「上一页/下一页」，显示「第 X–Y 条，共 Z 条」）。

### 超时窗口与自动取消

本体声明的 `approval.timeout`（ISO-8601 duration，如 `PT24H`）会显示在审批卡片与执行详情上，并结合审批创建时间换算出**预计到期时间**；超过窗口的待审批项会显示红色**「已超时」**badge：

![审批超时可见性](./images/23-approval-inbox-timeout.png)

**超时自动取消（§9.57）**：后台 worker 每 30 秒扫描一次超时的待审批项，到点自动取消——执行与审批状态变为**已取消**，写入一条 system 审计事件（标记 `auto: true`，备注超时窗口），收件箱随即清空，不能再投票：

![超时自动取消](./images/29-approval-timeout-cancelled.png)

- 取消由系统执行，审计里可与人手取消区分（actor = system）。
- 业务规则不因超时运行——目标对象数据保持原状，由管理员决定后续处理。
- 扫描间隔可在部署配置里调整（`APPROVAL_SWEEP_INTERVAL`，默认 30 秒）。

### 高风险动作禁止自批

申请人不能批准自己的高风险动作。当风险等级为 `high`/`critical` 且申请人就是当前审批人时，界面直接呈现 `SELF_APPROVAL_FORBIDDEN` 禁用态并说明原因；即使绕过界面直接调 API，服务层也返回 **403 SELF_APPROVAL_FORBIDDEN**：

```mermaid
flowchart TD
    A[发起动作] --> B{权限校验<br/>角色/组}
    B -->|无权限| R1[403 FORBIDDEN]
    B -->|通过| C{需要人工审批?}
    C -->|否| D[立即执行规则]
    C -->|是| E[进入审批箱 pending_approval]
    E --> F{决策者是谁?}
    F -->|申请人本人且风险 high/critical| R2[SELF_APPROVAL_FORBIDDEN<br/>界面禁用 + API 403]
    F -->|有权限的其他成员| G{批准或拒绝}
    G -->|批准达 quorum| D
    G -->|拒绝| R3[rejected<br/>零业务写入]
    D --> H[审计事件]
    D --> I[副作用 outbox<br/>可靠投递外部系统]
    I -->|失败可重试| I
    I -->|投递耗尽| J[死信 dead<br/>页面可重放]
```

## 执行详情与外部写回

**Ontology · 执行日志** 列出全部执行记录，支持按状态/动作/执行人/目标/日期筛选：

![执行日志](./images/12-executions.png)

点开任一条进入执行详情：

![执行详情](./images/14-execution-approval.png)

- **提交参数 / 执行结果**：完整留痕。
- **审批面板**：审批状态、进度、风险等级、超时窗口与预计到期、**投票明细**（每位投票人、通过/拒绝、意见、时间）、决策按钮（待审批时）：

![审批投票明细](./images/24-approval-detail-votes.png)

- **外部写回 / outbox**：副作用投递状态机（pending → succeeded/dead）、状态码/响应体/耗时、**页面内重放**失败投递。
- **审计事件**：该执行关联的全部审计记录 ID，append-only。

## 补偿（Compensation）

声明了 `governance.compensation` 的动作失败后可在窗口期内发起补偿：指定原因、走同样的审计与状态机，把业务对象恢复到合理状态。

## 治理速查

| 治理项 | 配置位置 | 运行时行为 |
| --- | --- | --- |
| 谁能执行 | `permissions.execute.roles/groups` | 无权限 403 FORBIDDEN |
| 谁能审批 | `governance.autonomy.approval.roles/groups` | 不在角色/组无法决策 |
| 风险等级 | `governance.riskTier` | high/critical 强制审批 + 禁自批 |
| 法定人数 | `approval.quorum` | 未达票数不执行；每票记录投票人/决定/意见，详情页可见 |
| 超时 | `approval.timeout` | 显示窗口与预计到期，超时项标「已超时」；**worker 每 30s 扫描自动取消**（system 审计事件） |
| 写回外部 | `effects[].delivery` | outbox 重试 + 死信重放 |
| 补偿 | `governance.compensation` | 窗口期内可恢复 |

下一章：[06 业务应用](./06-business-apps.md)。
