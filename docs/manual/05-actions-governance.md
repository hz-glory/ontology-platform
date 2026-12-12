# 05 · 动作与治理

动作（Action）是业务在平台上发生的方式。本章覆盖动作目录、预览执行、审批箱、副作用写回、补偿与执行日志。

## 动作目录

**Ontology · 动作**：按目标对象分组的全部已发布动作。每个动作可展开查看参数、提交条件、规则、副作用与治理配置——**这些配置在发布时就已定死，运行时不可绕过**：

![动作目录](./images/11-actions-catalog.png)

## 预览 → 执行

在对象详情页（或动作目录）发起动作：

1. **预览 / 校验**：填参数 → 平台校验参数与提交条件，并返回**影响预览**：将修改/新建/归档哪些对象（字段级 before → after、revision 变化）、关系变化、副作用 topic/投递方式/幂等键及风险提示。整个过程只读，不写对象、审计或 outbox。
2. **提交**：带幂等键提交，进入状态机：`pending` → `running` → `succeeded/failed`，或高风险动作进入 `pending_approval`。

![动作影响预览](./images/53-action-impact-preview.png)

> 对需要审批的动作，影响预览展示的是**批准之后**会发生的写入；审批阶段本身不会修改业务对象。批量执行同样共享这套规则，但每个对象单独生成执行记录。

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

### 多级串行审批（P1-1a）

审批可以声明为**有序的多级**：本体 `approval.stages` 列出每一级的名称、审批人（角色/组/指定用户）、quorum 与超时窗口。上一级达到 quorum 后自动进入下一级；所有级别通过后才真正执行动作，任一级拒绝立即终止（零业务写入）。单级配置仍按一级审批工作，旧审批单显示为隐式「审批」一级。

![多级串行审批箱](./images/48-serial-approval-stage-one.png)

- 审批卡片与执行详情会显示「第 X/Y 级」badge 和每级状态胶囊（已完成 / 当前 / 等待）。当前级显示其法定人数进度，历史级的投票保留在明细里并标注级别名称。
- 每一级的超时独立计时：进入下一级时重置窗口，worker 按**当前级**窗口自动取消，不会用第一级的到期时间误杀后续级别。
- 阶段推进、投票与拒绝都会写审计事件；阶段推进事件类型为 `action.approval.stage_advanced`，审计里带 `stageIndex` / `stageName` / `stageCount`。
- 新审批人会在进入其级别时收到站内待办通知；通知标题带级别序号，避免把上一级的通过误认为整个流程结束。

![多级审批执行详情](./images/49-serial-approval-stage-two.png)

### SLA 提醒与升级

临近超时（默认经过当前级窗口的 **70%**）时，worker 会给当前审批人发一条 `approval.reminder` 站内提醒；到 **90%** 仍未决策时发 `approval.escalated` 升级通知给租户 owner/admin，并在 100% 时按既有逻辑自动取消。每个级别只提醒/升级一次，进入下一级会重置计时与标记。

审批卡片和执行详情的「审批」区会显示**剩余时间**以及「已提醒」「已升级」badge，悬停可看到具体通知时间；这些标记来自审批单的当前级快照，不会和上一级的通知混淆。

> 说明：`70%` / `90%` 由部署配置 `APPROVAL_REMINDER_RATIO` / `APPROVAL_ESCALATION_RATIO` 控制，默认 `0.7` / `0.9`；worker 扫描间隔仍是 `APPROVAL_SWEEP_INTERVAL`（默认 30 秒）。

![审批 SLA 提醒与升级](./images/50-approval-sla-notices.png)

![审批 SLA 状态详情](./images/51-approval-sla-detail.png)

### 高风险动作禁止自批

申请人不能批准自己的高风险动作（`high`/`critical`）。服务层强制校验，绕过界面直接调 API 也返回 **403 SELF_APPROVAL_FORBIDDEN**；界面不预先猜测当前登录身份，决策后会把服务端的错误与原因显示在按钮下方：

```mermaid
flowchart TD
    A[发起动作] --> B{权限校验<br/>角色/组}
    B -->|无权限| R1[403 FORBIDDEN]
    B -->|通过| C{需要人工审批?}
    C -->|否| D[立即执行规则]
    C -->|是| E[进入审批箱 pending_approval]
    E --> F{决策者是谁?}
    F -->|申请人本人且风险 high/critical| R2[SELF_APPROVAL_FORBIDDEN<br/>API 403 + 界面提示]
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

声明了 `governance.compensation` 的动作成功后可在窗口期内发起补偿：在执行详情的「补偿」面板会展示补偿动作、窗口、到期时间与发起按钮；`manual` 模式要求填写原因（至少 10 字）。提交后调用既有 `POST .../compensate`，服务端重新校验状态/窗口/重复补偿，新补偿执行走同样的审计与状态机，并自动跳转到补偿执行详情；发起人可沿「本执行补偿原执行」链接回溯。

![发起补偿](./images/54-compensation-initiation.png)

窗口已过、执行未成功或已经发起过补偿时，面板会显示不可补偿原因，按钮不会出现——这些规则同时在服务端强制执行，绕过界面直接调 API 也会得到 `COMPENSATION_WINDOW_EXPIRED` / `COMPENSATION_NOT_AVAILABLE` 等稳定错误码。

## 质量写入门禁与隔离区（N4）

`spec.qualityRules` 支持 `enforcement`（`warn` / `block` / `quarantine`，默认 `warn`），把原先只读的质量评估变成真正的写入门禁。规则仍支持 `required`/`enum`/`regex`/`range`/`unique` 五种类型。

- **warn**：仅在质量评估中报告，不阻塞写入（与既有行为兼容）。
- **block**：写入时违反规则返回 `QUALITY_RULE_FAILED`（422），对象不会创建或改版本。统一作用于手工录入、CSV 导入、动作执行与集成同步的 `build_object_data` 校验点。
- **quarantine**：违规载荷写入隔离区而不落库，手工写入返回 `QUALITY_QUARANTINED`（details 含 `quarantineId`）；导入与同步把该行记为 `QUALITY_QUARANTINED` 错误并继续处理其余行。

**隔离区**：Ontology 导航「隔离区」页列出待处理记录、违规详情与原始数据，可修正后「重试写入」（走既有创建/更新语义与幂等键）或「丢弃」；API 为 `GET /api/v1/projects/{id}/quality/quarantine`、`GET .../quarantine/{quarantineId}`、`POST .../retry`、`POST .../discard`。所有隔离/重试/丢弃操作写审计。

![质量隔离区](./images/85-quality-quarantine.png)

## 通用撤销（Revert）

补偿（上一节）要求动作**预先声明**补偿动作；通用撤销则适用于任意成功执行：按审计中的执行前快照，把对象和关系恢复到原执行产生的状态，并生成一条**新的、受审计的** `system:revert` 执行。原执行不被改写，可通过 `revertsExecutionId` / `revertedByExecutionId` 双向追溯。

- **快照来源**：执行产生的 `object.created` / `object.updated` / `object.archived` 审计（含完整 `before` / `after`），以及执行结果中的 `createLink` / `deleteLink` 规则。创建的对象会被归档，被归档的对象会被恢复，被修改的对象恢复原值。
- **Revision 守卫**：只有当对象当前 revision 仍等于原执行产生的 revision 时才可撤销；若之后又被修改，`revert-plan` 会列出冲突，`revert` 返回 `REVERT_REVISION_CONFLICT`。`force=true` 可强制用原值覆盖。
- **边界**：已投递的外部副作用（outbox / Webhook）不会自动撤回；这与补偿语义一致。撤销本身会写对象审计、outbox 与 `action.reverted` 审计。
- **幂等**：`POST .../revert` 需要 `Idempotency-Key`，同键重放返回同一撤销执行；已撤销的执行再次撤销返回 `REVERT_ALREADY_EXISTS`。
- **API**：`GET /api/v1/projects/{id}/action-executions/{executionId}/revert-plan?force=...`（只读预览）、`POST .../{executionId}/revert`（body：`reason`、`force`）。

执行详情页的「撤销」面板会展示可撤销对象/关系数、冲突详情、原因输入与强制开关；撤销完成后跳转到新生成的撤销执行详情。

![执行详情与通用撤销](./images/82-action-revert.png)

## 函数驱动动作与自动化触发

动作规则除了声明式赋值，还可以调用**命名函数**（[03](./03-ontology-modeling.md)）：`{"type": "function", "function": "...", "inputs": {...}}`。函数返回的对象编辑会被展开为已有规则，**与人工提交共用同一事务、角色门、审批、幂等与审计**；高风险动作不会因为由函数或自动化触发而绕过人工审批。

函数规则**按声明顺序在执行时展开**：前一条规则写入的对象值会进入暂存区，后一条函数可通过 `$staged.<对象类型>.<主键>.<字段>` 读到它（例如先写 `reason`，再按 `reason` 决定 `status`）。`$staged.<对象类型>.<主键>` 返回带 `data` 的对象引用。暂存写与数据库写同事务原子提交，任一步失败全部回滚；`createObject` / `modifyObject` / `deleteObject` 都会更新暂存区。只读预览会按规则顺序模拟暂存区，`$staged` 引用可参与预览并显示字段级 before/after；预览不落库、不产生审计与 outbox。

FDE 定义的**自动化**（`spec.automations`）会在条件命中时替你提交动作：例如"状态=pending 的退款自动提交批准"。worker 巡检触发的动作同样走审批状态机，并带当日幂等键 `automation:<规则>:<主键>:<日期>`，每次触发写 `automation.triggered` 审计。客户可在「审批箱」看到这些由系统触发、仍需人工决策的单据。

## 行动日志本体对象（Action Log as Object）

动作执行历史以只读本体对象 `ActionExecutionLog` 暴露：属性包含执行 ID、动作类型、状态、操作者、目标对象、风险等级、时间、耗时与错误码；通过 `ActionLogTarget` 关系一跳到目标对象。它与对象列表共用筛选/排序语法，并支持按字段分组聚合供 Explorer 作图。

- **只读投影**：不产生新的写入口，不复制执行为可编辑业务对象；所有行来自既有执行与审计记录。
- **权限与脱敏**：沿用成员角色门；`errorCode` 带 `confidential` 分类，低许可用户看到 `••••`，owner/admin 可见原值。
- **用途**：异常语料、SLA 分析、Evals 评测集；可在「Ontology · 行动分析」页直接查看状态分布与最近执行。

**API**：`GET /api/v1/projects/{id}/action-logs/contract`、`GET .../action-logs`、`GET .../action-logs/{executionId}`、`POST .../action-logs/aggregate`。

## 治理速查

| 治理项 | 配置位置 | 运行时行为 |
| --- | --- | --- |
| 谁能执行 | `permissions.execute.roles/groups` | 无权限 403 FORBIDDEN |
| 执行前影响 | `POST .../actions/{type}/test` | 返回对象字段级 before/after、关系与副作用；只读不落库 |
| 谁能审批 | `governance.autonomy.approval.roles/groups/users` 或各级 `stages[].roles/groups/users` | 不在角色/组/名单无法决策 |
| 风险等级 | `governance.riskTier` | high/critical 强制审批 + 禁自批 |
| 法定人数 | `approval.quorum` 或各级 `quorum` | 未达票数不进入下一级；每票记录投票人/级别/决定/意见，详情页可见 |
| 串行级别 | `approval.stages[]` | 逐级推进；全部通过才执行，任一级拒绝即终止；每级独立超时 |
| 超时 | `approval.timeout` 或各级 `timeout` | 显示当前级窗口与预计到期，超时项标「已超时」；**worker 每 30s 扫描自动取消**（system 审计事件） |
| SLA 提醒/升级 | `APPROVAL_REMINDER_RATIO` / `APPROVAL_ESCALATION_RATIO` | 70% 提醒当前审批人，90% 升级给 owner/admin，100% 自动取消；每级一次，界面显示剩余时间与状态 badge |
| 站内通知 | `approval.pending` / `.reminder` / `.escalated` / `.approved` / `.rejected` / `.cancelled` | 待办、临期、升级与结果都进通知中心，铃铛汇总未读 |
| 审批委托 | Settings → 我的账号 → 审批委托 | 把审批决策权临时交给同租户 operator+ 成员；代理人出现在审批箱，投票与审计记录被代理人 |
| 写回外部 | `effects[].delivery` | outbox 重试 + 死信重放；补偿或撤销会为每个声明的副作用生成 `<topic>.withdraw` 事件（带原事件 id、`op: withdraw`、幂等键 `withdraw:<原事件id>`），外部消费方需实现撤回操作，失败仍走同一 DLQ/重放路径 |
| 补偿 | `governance.compensation` | 成功执行后在窗口期内可从详情页发起；manual 模式必填原因，服务端二次校验，执行详情显示补偿链 |

下一章：[06 业务应用](./06-business-apps.md)。
