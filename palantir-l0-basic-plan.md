# ODP L0 基础方案（v0.1）

> 状态：设计稿。先定边界和原则，再落 schema。
>
> 配套草案：
>
> - `schema/odp-ontology-pack.schema.json`
> - `schema/odp-ontology-overlay.schema.json`
> - `schema/examples/retail-supply-chain.pack.yaml`
> - `schema/examples/acme-retail.overlay.yaml`
> - `schema/validate.py`
> - `schema/README.md`
>
> 当前状态：两份 schema 和两份示例均已通过 JSON Schema + 语义校验（2026-10-25）。

---

## 0. 目标与非目标

### 0.1 目标

定义一套稳定的 **L0 元模型**，让三件事成立：

1. **L1 行业包**可以复用：对象、关系、动作、接口、共享属性有统一语法。
2. **L2 租户扩展**可以叠加：用 overlay 加字段、加动作、收紧规则，不复制整包。
3. **L3 流程规则**可以挂载：动作契约不变，流程编排在控制面完成。

最终让同一份定义同时投影为：

- MCP tool
- REST endpoint
- 审批/填写表单
- 审计事件
- 类型化 SDK

### 0.2 非目标

- 不做 Workshop 式低代码应用搭建器。
- 不做通用图数据库。
- 不把 Palantir 的内部实现当标准。
- 不在 L0 里放具体行业字段、阈值、审批链。
- 不在第一阶段做完整的可视化建模 UI。

---

## 1. 设计原则

1. **Palantir-shaped, not Palantir-compatible**  
   采用 object / link / action / interface 的语法，但不复制其内部 schema、界面和商标。
2. **核心小，扩展清**  
   L0 只保留跨行业稳定的原语；自主度、审批、补偿、预算等放到 `governance` 扩展。
3. **Schema as code**  
   YAML 编写，JSON Schema 校验，Git 评审，CLI 应用。UI 只是可视化层。
4. **一份契约，多种投影**  
   `ActionType` 是唯一写入入口，生成 MCP tool、REST、表单、审计事件、SDK。
5. **Overlay, not fork**  
   L1 只沉淀“语法”；L2/L3 用 patch 叠加，不复制整包，不维护分支副本。
6. **稳定标识**  
   `apiName` 是对外契约；内部 `rid` 不暴露给客户和 agent。
7. **可导出**  
   YAML/JSON 是源，RDF/JSON-LD 是导出。迁移能力是差异化，不是附加功能。
8. **提交时安全**  
   权限、校验、审批在 action 提交路径上，不靠 UI 隐藏。
9. **异常是一等对象**  
   失败、拒绝、超时、人工接管都进 action log / exception object，自动成为评测语料。
10. **先关系型，后图**  
    L0 不要求图数据库。PostgreSQL + Iceberg + Trino 足够；只有深链遍历成为瓶颈时才引入 AGE/Neo4j。

---

## 2. 分层与职责

| 层           | 内容            | 谁维护      | 是否可执行 | 例子                            |
| ----------- | ------------- | -------- | ----- | ----------------------------- |
| **L0**      | 元模型、校验规则、投影规则 | 平台团队     | —     | ObjectType、ActionType         |
| **L1**      | 行业参考本体        | 行业内容团队   | 可实例化  | Retail: Order、Supplier、Refund |
| **L2**      | 租户扩展          | FDE / 客户 | 可执行   | Acme: riskScore、CFO 审批        |
| **L3**      | 流程/规则         | FDE / 客户 | 可执行   | 退款审批 Temporal 流程              |
| **Runtime** | 对象实例、动作日志     | 平台       | 执行    | order#123、refund#456          |

**边界**：

- L0 不是 pack，是 schema。
- L1/L2/L3 都是 pack 或 overlay。
- L1 不包含客户阈值、审批链、专有规则。
- L1 可以定义动作的“形状”（参数、规则类型、副作用类型），但角色名/阈值/审批链只是占位符，必须在 L2 绑定。
- L2 不能改变 L1 的主键、标题键、必填字段语义。
- L3 不重新定义对象，只编排动作和规则。

---

## 3. 核心模型

### 3.1 Manifest

```yaml
apiVersion: odp/v1alpha1
kind: OntologyPack
metadata:
  name: retail-supply-chain
  version: 0.1.0
  layer: L1
  tenant: "*"
  industry: retail
spec:
  objectTypes: []
  linkTypes: []
  actionTypes: []
```

`kind` 有两种：

- `OntologyPack`：完整定义，L1 或租户自包含包。
- `OntologyOverlay`：对已有 pack 的 patch，L2/L3。

### 3.2 ObjectType

最小必填：

- `apiName`：PascalCase，稳定契约。
- `displayName` / `pluralDisplayName`。
- `primaryKey`：属性名，决定对象身份。
- `titleKey`：属性名，决定列表/搜索/关系预览的显示值。
- `properties`：至少一个。
- `status`：`active` / `experimental` / `deprecated` / `endorsed`。

可选：

- `backing`：数据集、虚拟表、流、派生。
- `interfaces`：实现的接口。
- `projections`：MCP/REST/SDK 暴露方式。
- `governance`：风险级别、默认自主度。

**不变量**：

- `primaryKey` 必须存在于 `properties`。
- `titleKey` 必须存在于 `properties`。
- `primaryKey` 在 `active` 后不可变；改主键等于改身份。
- 一个属性只能有一个 `primaryKey`。

### 3.3 Property

关键字段：

- `apiName`：camelCase。
- `displayName`。
- `dataType`：见下。
- `required`：是否每个对象都必须有值。
- `unique`：是否全局唯一。
- `sensitive`：是否敏感。
- `classification`：`public` / `internal` / `confidential` / `restricted`。
- `validation`：CEL 表达式或正则。
- `projections`：是否出现在表单、表格、搜索、MCP。

`dataType` 支持：

- 基础：`string`、`integer`、`long`、`double`、`decimal`、`boolean`、`date`、`timestamp`、`time`、`duration`、`json`、`geopoint`、`attachment`。
- 引用：`objectRef`、`objectSet`。
- 组合：`array`、`struct`、`enum`、`shared`。

### 3.4 LinkType

关键字段：

- `apiName`。
- `from` / `to`：ObjectType 的 `apiName`。
- `cardinality`：`one_to_one`、`one_to_many`、`many_to_one`、`many_to_many`。
- `foreignKey`：1:1 / 1:N / N:1 的外键映射。
- `join`：M:N 的连接数据集。
- `status`。

**不变量**：

- `from` / `to` 必须存在。
- `many_to_many` 必须有 `join`。
- 其他基数必须有 `foreignKey`。
- 删除 LinkType 前必须做依赖检查。

### 3.5 Interface 与 SharedPropertyType

**Interface**：对象类型的形状契约，支持多态。

```yaml
- apiName: Approvable
  displayName: Approvable
  properties:
    - apiName: status
      displayName: Status
      dataType: { type: string }
```

**SharedPropertyType**：可复用的属性定义，例如 Money、Address、AuditStamp。

```yaml
- apiName: Money
  displayName: Money
  dataType:
    type: struct
    fields:
      amount: { type: decimal, precision: 18, scale: 2 }
      currency: { type: string }
```

### 3.6 ActionType

ActionType 是六段式契约：

```yaml
- apiName: ApproveRefund
  parameters: []          # 输入 schema → 表单/API/MCP
  rules: []               # 确定性写操作
  submissionCriteria: []  # 提交前校验/策略
  sideEffects: []         # 外部副作用
  permissions: {}         # 谁能执行
  governance: {}          # 风险、自主度、审批、补偿
```

**执行顺序**：

1. 认证与授权（OpenFGA / OPA）。
2. 参数 schema 校验。
3. 提交条件（CEL / OPA）。
4. 规则执行（事务）。
5. 写 outbox / 副作用。
6. 追加 action log。
7. 返回结果与 idempotency key。

**规则类型**：

- `createObject`
- `modifyObject`
- `deleteObject`
- `createLink`
- `deleteLink`
- `function`（复杂逻辑，落到 Temporal / 函数运行时）

**表达式约定**：

- `$<param>`：引用参数。
- `$<param>.<property>`：引用对象属性。
- `$now`：动作开始时间。
- `$uuid`：本次动作作用域内稳定的 UUID。
- `$action.id`：动作执行 ID，重试保持不变。
- `$user.id` / `$user.groups`：当前主体。

**L1 动作是参考契约，不是客户策略**：

- L1 定义“动作长什么样”：参数、规则类型、副作用类型、审计要求。
- L1 里的 `finance-approver`、`cfo`、金额阈值、审批链都是占位符/示例，不是生产策略。
- L2 负责绑定真实角色、阈值、审批链、通知模板。
- 校验器可以把 L1 动作标记为 template，L2 必须显式 binding 后才能在生产启用。

### 3.7 Governance（ODP 扩展）

```yaml
governance:
  riskTier: high
  autonomy:
    maxLevel: L3
    requiresHumanApproval: true
    approval:
      roles: [finance-approver]
      quorum: 1
      timeout: PT24H
  reversible: true
  compensation:
    action: ReverseRefund
    window: PT24H
    mode: manual
  budget:
    maxCostUsd: 0.5
    maxDuration: PT30S
  dryRun: false
```

这部分不是 Palantir 的原语，是 ODP 的控制面扩展。放在 L0 里是为了让动作契约完整；后续可以拆成独立的 `ActionPolicy`。

### 3.8 Projections

全局投影：

```yaml
projections:
  mcp:
    enabled: true
    server: odp
  rest:
    enabled: true
    basePath: /api/v1
  sdk:
    enabled: true
    languages: [typescript, python, java]
```

动作投影：

```yaml
projections:
  mcp:
    enabled: true
    toolName: approve_refund
    scopes: [refund:write]
  rest:
    enabled: true
    method: POST
    path: /refunds/{refundId}/approve
    scopes: [refund:write]
  form:
    enabled: true
    layout: two_column
    submitLabel: Approve refund
```

**约束**：

- 一个动作一个 MCP tool，不暴露裸 SQL。
- MCP tool 的输入 schema 必须和 ActionType 参数一致。
- REST path 参数必须能在参数里找到。
- 表单不手写，由参数生成。

### 3.9 QueryType

只读查询，不产生写操作。

```yaml
- apiName: GetRefundSummary
  inputs:
    - name: refundId
      displayName: Refund ID
      dataType: { type: string }
      required: true
  output:
    type: struct
    fields:
      refundId: { type: string }
      status: { type: string }
  implementation:
    language: sql
    ref: queries/get_refund_summary.sql
```

### 3.10 多租户与集团层级（v0.1 先留接口）

v0.1 的 `metadata.tenant` 是最小隔离单元，可以是集团、子公司或部门。集团—子公司层级不塞进 L0 原语，而是放在控制面：

```yaml
metadata:
  tenant: acme-cn-retail
  tenantPath: acme/cn/retail
  scope: subsidiary          # group | subsidiary | department
```

**解析顺序**：

```
L1 行业包 → 集团 L2 → 子公司 L2 → L3 流程
```

**规则**：

- 子租户默认继承集团 overlay；可以显式 opt-out。
- 跨子公司协同必须显式授权，不隐式共享。
- 权限用 OpenFGA 关系元组表达：`(tenant, parent, member)`、`(user, can_execute, action)`。
- `CommandSession`（类似双 11 集中调度）属于控制面，不在 L0 schema；通过 `governance.approval` 和 session ID 关联。

> v0.1 schema 只落 `tenant`；`tenantPath` / `scope` 作为 v0.2 的兼容字段加入，避免第一版过度设计。

---

## 4. 动作契约：从 schema 到运行时

### 4.1 一份定义，五种产物

```
ActionType
  ├─ MCP tool        （agent 入口）
  ├─ REST endpoint   （系统集成）
  ├─ Form            （人工审批/填写）
  ├─ Audit event     （审计/评测）
  └─ SDK method      （应用开发）
```

### 4.2 幂等

- 客户端传 `Idempotency-Key`。
- 服务端存 `(tenant, actionType, key)`。
- `$action.id` 在重试中保持不变。
- 副作用走 outbox，消费端按 `idempotencyKey` 去重。

### 4.3 规则三分法

| 类型  | 引擎        | 例子           |
| --- | --------- | ------------ |
| 确定性 | CEL / OPA | 金额上限、状态机、角色  |
| 过程性 | Temporal  | 多级审批、超时升级、补偿 |
| 判断性 | Agent     | 异常归因、建议下一步   |

**原则**：Agent 不直接写对象；Agent 只能调用 ActionType。判断性逻辑必须被包在可审计的动作里。

### 4.4 补偿

- `reversible: true` 的动作必须有 `compensation.action`。
- 补偿动作本身也是 ActionType，不能是隐藏脚本。
- 补偿窗口、自动/手动模式写进 `governance.compensation`。
- 补偿执行也走 action log。

---

## 5. Overlay 与版本

### 5.1 Pack 版本

- Semver：`MAJOR.MINOR.PATCH`。
- MAJOR：破坏性变更（删字段、改主键、改动作参数）。
- MINOR：向后兼容新增（加可选字段、加动作）。
- PATCH：文档、约束收紧（不破坏现有数据）。

### 5.2 Overlay 结构

```yaml
apiVersion: odp/v1alpha1
kind: OntologyOverlay
metadata:
  name: acme-retail
  version: 0.1.0
  layer: L2
  tenant: acme
  extends:
    - pack: retail-supply-chain
      version: "^0.1.0"
spec:
  patches:
    - op: add
      target: { kind: ObjectType, apiName: Order, path: properties }
      value: { ... }
```

**Patch 语义**：

- `add`：新增属性、动作、关系、条件。
- `replace`：替换某个字段或数组。
- `remove`：删除可选扩展；不能删除 L1 必填字段。
- `target` 用 `kind + apiName + path` 定位，不用 JSON Pointer 直接暴露内部结构。

### 5.3 变更流程

```
plan → validate → diff → blast radius → approval → apply → proof
```

- `plan`：解析 pack + overlay，生成最终模型。
- `diff`：字段级变更。
- `blast radius`：受影响的对象、动作、MCP tool、下游应用。
- `approval`：L1 由内容委员会；L2 由租户管理员；L3 由流程 owner。
- `proof`：应用后生成校验报告和快照。

### 5.4 冲突规则

- L2 不能删除 L1 的必填字段。
- L2 不能改 L1 的 `primaryKey` / `titleKey`。
- L2 可以加可选字段。
- L2 可以收紧提交条件，不能放宽权限。
- L2 可以加动作，不能覆盖 L1 动作的执行语义；只能通过 `replace` 明确声明并审批。
- L3 不能改对象 schema，只能编排动作。

### 5.5 晋升

- 同一个 L2 patch 在多个租户重复出现 → 提议晋升到 L1。
- 指标：`delta晋升率`、`L1覆盖率`、`TTFA`、`边际交付成本`。
- 晋升不是自动的，需要内容委员会评审。

---

## 6. 存储与运行时映射

| 关注点      | 选型                       | 用途                          |
| -------- | ------------------------ | --------------------------- |
| Registry | PostgreSQL               | pack、版本、overlay、change plan |
| 对象当前态    | PostgreSQL               | 事务、行级权限、幂等                  |
| 历史/分析    | Iceberg                  | 不可变历史、回放、评测                 |
| 跨源查询     | Trino                    | 联邦查询、分析                     |
| 事件       | Kafka + outbox           | 副作用、CDC、集成                  |
| 工作流      | Temporal                 | 长流程、超时、补偿                   |
| 策略       | OPA / CEL                | 提交条件、权限                     |
| 授权       | OpenFGA                  | 关系型权限                       |
| 身份       | Keycloak                 | OIDC / SSO                  |
| 可观测      | OpenTelemetry + Langfuse | trace、agent 评测              |
| MCP      | MCP server               | tool 投影                     |
| 图        | 可选 AGE/Neo4j             | 深链遍历，非默认                    |

### 6.1 表草图

```
ontology_pack(id, name, version, layer, tenant, status, manifest_json)
object_type(pack_id, api_name, primary_key, title_key, status, spec_json)
property(pack_id, object_type_api_name, api_name, data_type_json, flags_json)
link_type(pack_id, api_name, from_type, to_type, cardinality, join_json)
action_type(pack_id, api_name, status, permissions_json, governance_json)
action_parameter(action_type_id, name, data_type_json, required, default_json)
action_rule(action_type_id, ordinal, rule_type, rule_json)
submission_criterion(action_type_id, ordinal, engine, expression, message)
side_effect(action_type_id, ordinal, effect_type, config_json)
overlay(id, pack_id, tenant, layer, patches_json, status)
change_plan(id, overlay_id, diff_json, blast_radius_json, status)
action_log(id, tenant, action_type, actor, idempotency_key, input_json, result_json, created_at)
```


**注意**：`manifest_json` 是源，关系表是索引。不要只存 JSON，否则无法做依赖分析和权限查询。

---

## 7. 工具链

### 7.1 CLI

```bash
odp validate schema/examples/retail-supply-chain.pack.yaml
odp plan --pack retail-supply-chain --tenant acme
odp diff --from v0.1.0 --to v0.2.0
odp apply --plan plan.json
odp export --format yaml|json|rdf
odp generate --target mcp|rest|sdk|form
```

### 7.2 CI 门禁

- JSON Schema 校验通过。
- 所有引用存在（object/link/action/interface）。
- `primaryKey` / `titleKey` 存在。
- 动作规则的 object/link 引用有效。
- 高风险动作必须有 `governance` 和 `audit`。
- 每个动作必须有权限定义。
- L2 不能删除 L1 必填字段。
- 破坏性变更必须有 change plan 和审批。

### 7.3 语义 lint

JSON Schema 管结构，lint 管语义：

- API 命名规范（ObjectType PascalCase，Property camelCase）。
- 主键不可变。
- 多对多必须有 join。
- 动作参数里的 objectRef 必须存在。
- 提交条件引用的参数必须存在。
- MCP tool 名称唯一。
- REST path 不冲突。

---

## 8. 实施路径

| 阶段      | 时间    | 产出                                     | 验收                |
| ------- | ----- | -------------------------------------- | ----------------- |
| Phase 0 | 1 周   | schema + examples + validator          | `odp validate` 通过 |
| Phase 1 | 2–3 周 | registry + action runtime + action log | 动作可执行、可审计         |
| Phase 2 | 2 周   | MCP/REST/SDK 生成 + OPA/OpenFGA          | agent 可调用动作       |
| Phase 3 | 2–3 周 | overlay + plan + blast radius          | L2 加字段不 fork      |
| Phase 4 | 3–4 周 | 控制面：审批、评测、回滚                           | 高风险动作可管           |
| Phase 5 | 持续    | L1 retail pack + 租户 overlay            | 3 个租户复用           |

**并行**：用 UModel / open-foundry 做 2 周 spike，验证 schema 表达力；不阻塞主线。

---

## 9. 验收标准

用零售/供应链场景做第一版验收：

- 6 个 ObjectType：Order、Supplier、SKU、Shipment、Refund、RefundDecision。
- 6 个 LinkType，包含 1 个多对多。
- 5 个 ActionType：ApproveRefund、RejectRefund、ReverseRefund、AssignSupplier、UpdateShipmentStatus。
- 1 个 Interface：Approvable。
- 1 个 QueryType：GetRefundSummary。
- 1 个 L2 overlay：Acme 加 riskScore、收紧退款审批、加通知。
- 1 个 MCP tool、1 个 REST endpoint、1 个表单。
- 动作执行后：对象状态、action log、outbox 事件三者一致。
- 幂等重试不重复写。
- 权限拒绝返回结构化错误。
- 补偿动作可执行。
- L2 加字段 < 30 分钟；回滚 < 5 分钟。
- YAML → JSON → YAML 往返不丢信息。

---

## 10. 风险与取舍

| 风险          | 取舍                                              |
| ----------- | ----------------------------------------------- |
| Schema 过度设计 | 第一版只覆盖 6 个对象、5 个动作；其余用扩展字段                      |
| YAML 太复杂    | 用 `apiName` 定位，不用 JSON Pointer；提供模板和 IDE schema |
| Overlay 冲突  | 稳定选择器 + 版本范围 + 语义 diff                          |
| MCP tool 爆炸 | 按领域分组，allowlist，scope 控制                        |
| 多租户隔离       | 每行 `tenant_id`，OpenFGA，pack scope               |
| 图查询性能       | 先 PostgreSQL/Iceberg/Trino；深链再上 AGE             |
| 治理字段膨胀      | `governance` 作为扩展，后续可拆独立 schema                 |
| Palantir 专利 | 商业化前做 FTO；不复制具体实现                               |

---

## 11. 开放问题

1. `governance` 放在 L0，还是独立的 `ActionPolicy`？
2. `compensation` 是动作引用，还是 Temporal workflow？
3. `Interface` 是否支持动作（interface actions）？
4. `ObjectSet` 是否作为一等类型，还是只作为查询结果？
5. `ValueType` 是否要从 `dataType` 里独立出来？
6. L3 的 `ProcessPack` schema 怎么定义？Temporal workflow 如何引用 ActionType？
7. 多租户 pack 解析的优先级和冲突规则？
8. 动作契约版本化后，如何不破坏已生成的 MCP client？

---

## 12. 下一步

1. 用 `schema/examples/retail-supply-chain.pack.yaml` 跑 `odp validate`。
2. 把 `odp-solution.md` 里的 L0 章节和本方案做一次 diff。
3. 选一个真实客户动作（退款审批 / 对账 / 供应商准入）做端到端 spike。
4. 再决定 UModel / open-foundry 是“参考”还是“底座”。
