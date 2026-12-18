# 03 · 本体建模

本体（Ontology）是平台的语义层：对象类型、关系类型、动作类型都在这里定义、校验、发布、版本化。

## 入口与总览

工作台 → **Ontology**。概览页展示当前已发布本体的构成（对象类型 / 关系类型 / 动作类型 / 查询 / 共享属性 / 接口）：

![Ontology 总览](./images/07-ontology-hub.png)

新项目还没有已发布本体时，概览页（以及对象/数据/动作/关系/图谱/版本页的空状态）会提供**一键装模板**：选择起始模板 → 安装到草稿并发布 v1，全程无需命令行：

![空状态一键装模板](./images/22-empty-state-bootstrap.png)

## 类型详情与引用

**Ontology · 对象类型** 与 **Ontology · 动作** 列表中的类型名称可点击进入只读详情页：

- 对象类型详情展示主键/标题键、全部属性与约束、引用它的动作类型、连接它的关系类型，以及「浏览对象」入口。
- 动作类型详情展示目标对象、参数、提交条件（CEL）、治理/审批/补偿配置、规则与副作用原文，以及对象引用链接。
- 两个详情页都提供 **Schema 导出**（YAML / JSON），等价于 `GET /api/v1/projects/{id}/ontology/export?format=yaml|json`，便于把当前已发布本体迁移到另一个项目或纳入代码评审。

![对象类型详情](./images/59-object-type-detail.png)

![动作类型详情](./images/60-action-type-detail.png)

## 两种建模方式

### 方式一：YAML 编辑器（推荐给建模者）

**Ontology · 编辑** 打开 YAML draft 编辑器，左侧编辑、右侧校验结果实时更新。整个本体就是一个 YAML pack 文件，便于评审与代码化协作：

![YAML 编辑器](./images/08-ontology-editor.png)

一个动作类型的 YAML 片段（完整示例见 [01 平台概述](./01-platform-overview.md)）：

```yaml
- apiName: QuarantineBatch
  displayName: 隔离批次
  target: { objectType: Batch }
  parameters:
    - name: batch
      dataType: { type: objectRef, objectType: Batch }
      required: true
    - name: reason
      dataType: { type: string }
      required: true
  submissionCriteria:            # 提交条件（CEL 表达式）
    - engine: cel
      expression: "batch.status != 'scrapped' && batch.status != 'consumed'"
      message: 已报废/已消耗的批次不能隔离。
      severity: error
  rules:
    - type: modifyObject
      object: "$batch"
      assignments:
        status: quarantined
        quarantineReason: "$reason"
  permissions:
    execute:
      roles: [operator]
  governance:
    riskTier: high
    autonomy:
      requiresHumanApproval: true
      approval: { roles: [admin], quorum: 1, timeout: PT24H }
```

需要财务复核 + 总监终审时，把 `approval` 换成有序的 `stages`（单级配置完全兼容，仍表示一级审批）：

```yaml
      governance:
        riskTier: high
        autonomy:
          requiresHumanApproval: true
          approval:
            stages:
              - name: 财务复核
                roles: [finance-approver]
                quorum: 1
                timeout: PT24H
              - name: 总监审批
                roles: [finance-director]
                quorum: 1
                timeout: PT12H
```

每一级可声明 `roles` / `groups` / `users`、`quorum` 和 `timeout`；未声明的字段继承顶层 `approval` 配置。上一级达到 quorum 后自动进入下一级，所有级别通过后才执行动作；任一级拒绝即终止。同一审批单内每个投票人在每一级只能投一票，不同级别可以由同一人处理（高风险动作仍禁止申请人自批）。

### 方式二：可视化表单设计器（推荐给业务建模新手）

**Ontology · 设计** 提供对象类型、关系类型、动作类型、共享属性、接口的表单设计器：字段类型下拉、必填开关、CEL 条件编辑、治理配置等都是结构化表单，保存后同样写入 draft。

操作路径：顶部类别页签（对象类型 / 关系类型 / 动作类型 / 共享属性 / 接口）选择要编辑的类别 → 左侧列表选中已有类型或「新建」→ 右侧填写名称、主键/标题键、属性与约束 → 点「保存」写入当前 draft（带 If-Match revision 防并发覆盖）。复杂字段（如 `struct` / `array`、CEL 规则原文）在表单中以 JSON/文本输入，需要精细控制时可点右上角「YAML 编辑器」切换。确认无误后点「保存并发布」会先校验再发布；「重置修改」/「重新加载」可放弃未保存改动。

![本体设计器](./images/75-ontology-designer.png)

## Overlay：客户扩展而不分叉

L1 行业模板发布后，客户差异用 L2/L3 **语义补丁**表达，而不是复制一份完整本体：

```yaml
spec:
  patches:
    - op: add
      target: { kind: ObjectType, apiName: Order, path: properties }
      value: { apiName: riskScore, displayName: 风险分, dataType: { type: double } }
      reason: 客户内部风控字段
      ticket: ACME-1042
```

- `POST /api/v1/projects/{id}/ontology/overlay/plan` 先校验补丁目标，返回步骤清单；
- `POST /api/v1/projects/{id}/ontology/overlay/apply` 把补丁合并到当前 draft（builder+ 可操作），再走正常校验/发布；
- 支持整资源 add/replace/remove、列表字段（如 properties / sideEffects）追加与点分路径字段（如 `governance.autonomy.maxLevel`）替换；
- 模板升级时只需重新应用 L2 overlay，无需手工合并。另存模板可直接用本体 YAML/JSON 导出。

## 值类型与属性元数据（FDE）

FDE 可以在 pack YAML 的 `spec.valueTypes` 声明可复用的值类型，再在属性上以 `valueType` 引用：

```yaml
spec:
  valueTypes:
    - apiName: percent
      displayName: 百分比
      baseType: double
      unit: percent
      minimum: 0
      maximum: 1
      scale: 2
  objectTypes:
    - apiName: Order
      properties:
        - apiName: fulfillmentRate
          displayName: 履约率
          dataType: { type: double }
          valueType: percent
          editOnly: true
          default: 0.0
          valueFormatting: percent
          conditionalFormatting:
            - when: "value < 0.8"
              tone: warning
```

- `baseType` 必须与属性的 `dataType.type` 一致（发布时校验）；`minimum`/`maximum`/`precision`/`scale` 与 `date`/`timestamp` 的 ISO 格式在写入时执行，超限返回字段级 `VALUE_TYPE_MIN/MAX/PRECISION/SCALE/DATE_INVALID/TIMESTAMP_INVALID`。`unit` / `displayFormat` 仍是展示元数据，不改变存储值。
- `editOnly: true` 的属性**不能在新建对象时提供**（返回 `EDIT_ONLY_ON_CREATE`），但允许在后续更新时写入；若同时 `required`，必须声明 `default`。适合"审批后回填"的字段（如 `approvedBy`、`closedAt`）。
- `valueFormatting` / `conditionalFormatting` 只影响展示，不改变存储值或校验结果。
- 值类型随本体版本发布与 diff；FDE 用 YAML 定义即可，无需额外界面。

**单对象关系引用（search-around）**：派生表达式可引用一跳关联对象的字段，不必在源系统预计算。用 `derived.linkRefs` 声明别名与来源，再在表达式中写 `别名.字段`：

```yaml
- apiName: supplierLeadTimeDouble
  displayName: Supplier lead time doubled
  dataType: { type: double }
  derived:
    language: cel
    expression: "supplier.leadTimeDays * 2"
    linkRefs:
      supplier:
        linkType: OrderSupplier
        direction: outgoing
        property: leadTimeDays
```

别名参与发布时的引用检查；表达式在详情、列表筛选/排序、分面、聚合、CSV 导出与物化刷新中口径一致。仅支持一跳与数值源字段，超限发布被拒绝，不使用裸 SQL。

**派生属性（可读也可查）**：`derived.expression` 为 CEL 表达式，在新对象写入时只读。仅由数字字面量、数值属性、更早的派生属性、`+ - * /`、括号与一元负号组成的算术表达式会被编译成 SQL，因此可以直接用于对象列表的**筛选、排序**与 **CSV 导出**（`cols` 显式指定派生列）。使用 `size()` / 函数调用等更复杂语法的表达式仍可读但不可查，筛选/排序/分面/聚合时会返回稳定错误。派生属性也支持标量/区间分面与 `group_by` + count/sum/avg/min/max 聚合；派生数组分面仍不支持。发布时拒绝超过 500 字符或 10 个属性引用的表达式。

**业务概念词条（混合检索语义层）**：FDE 在本体包里声明 `spec.semanticConcepts`，把客户口语/同义词映射到对象类型。混合检索会把命中的概念别名与同义词扩展进 embedding 查询，并把同义词作为词级检索的备选词；无需外部模型训练。

```yaml
spec:
  semanticConcepts:
    - apiName: surfaceScratchConcept
      displayName: 表面划伤
      description: 工件外观表面的划痕、刮擦类缺陷
      objectType: Defect
      property: description
      terms: [表面划伤, 划痕, 刮擦, scratch, D-SURF]
```

发布时校验对象类型/属性存在与别名唯一；同义词至少一项、长度 ≥2。概念只影响检索排序，不产生写入口，不改变对象数据与权限。Copilot 的 `semantic_search` 工具默认使用 `hybrid` 模式；REST 可用 `mode=vector|hybrid|bm25`，响应返回 `matchedConcepts`（命中的业务概念）与每个命中的 `signals`（向量/词级分）。Golden 检索评测见 `scripts/semantic_eval.py`，示例套件 `schema/examples/semantic-eval.discrete-manufacturing.yaml`。

**跨关系聚合**：派生属性也可以用 `derived.aggregate` 从关联对象取值汇总，而不必写 CEL 表达式：

```yaml
derived:
  language: cel
  aggregate:
    linkType: OrderSupplier
    direction: outgoing
    function: avg
    property: leadTimeDays
```

`direction` 为 `outgoing` / `incoming`，`function` 为 `sum` / `avg` / `min` / `max` / `count`，`property` 必须是关联对象类型上的数值属性。详情与列表会自动按页批量读取关联对象并计算；如需在汇总后再加工，可同时写 `expression`（如 `aggregate / 7`），聚合结果以 `aggregate` 变量进入表达式。

**物化派生**：在 `derived` 上声明 `materialized: true` 后，派生值会写入对象数据的同名字段，像普通属性一样参与筛选、排序、分面、聚合与 CSV 导出；调用方不能手工写入该字段。表达式型物化在每次对象写入（手工 / CSV / 同步 / 动作 / MCP）时自动重算；跨关系聚合型物化需在关联对象或链接变化后显式刷新，刷新写 `derived.materialized` 审计并带 before/after。

**API**：值类型随 `GET/PUT .../ontology/draft`、`GET .../ontology/export` 与发布版本一起读写，不单独占端点；物化刷新用 `POST /api/v1/projects/{id}/ontology/derived/refresh?objectType=...&primaryKey=...`（builder+）。

## 业务自动化（FDE）

FDE 可在 pack 的 `spec.automations` 声明"满足条件就提交动作"，随本体版本发布：

```yaml
spec:
  automations:
    - apiName: pendingRefundApproval
      displayName: 待处理退款自动批准
      objectType: Refund
      condition:
        kind: threshold
        property: status
        operator: eq
        value: pending
      effects:
        - type: action
          action: ApproveRefundAutomated
          parameters:
            refund: "$object"
```

`condition.kind` 支持 `threshold`（属性 + 算子 + 值）、`filter`（对象列表筛选语法）、`timeWindow`（`notBefore` / `notAfter` 的 `HH:MM` 窗口）、`datasetRefresh`（数据集最近一次 `succeeded`/`partial` 同步晚于上次自动化触发），以及 `allOf` / `anyOf` 组合；组合条件里不产生对象谓词的窗口/刷新条件只作为门禁。

`effects` 按顺序执行，支持三类效果：

- `action`：提交已发布动作，`$object` 解析为命中对象的 objectRef，`$object.<property>` 解析为字段值，其他参数按字面传递。
- `function`：只读调用已发布受限命名函数，参数解析规则同上。
- `notify`：写站内通知；`recipients` 可填用户 UUID 或角色（`owner` / `admin` / …），省略则项目内可见。

任一效果失败时执行 `fallback` 中声明的效果。worker 周期性巡检；动作幂等键为 `automation:<name>:<主键>:<日期>:<action>`，同一对象同一天同一动作只触发一次。每次触发、失败、回退、跳过、暂停/恢复都写 `automation.*` 审计，记录触发身份（worker 为 `system:automation`，手动执行为操作者）。

规则可声明 `pausedUntil` / `silenceUntil` 做计划性暂停/静默；也可在「Ontology · 自动化」页手动执行、暂停、恢复并查看执行历史——手动执行使用操作者身份且仍走同一审批链路。客户侧不提供规则编辑器，只使用由配置生成的日常界面。

![自动化交付](./images/93-automation-runtime.png)

**API**：`GET /api/v1/projects/{id}/automations` 列出定义与运行时状态、`GET .../automations/{name}/history` 查看审计历史、`POST .../automations/{name}/run` 手动执行、`POST .../automations/{name}/pause?silence=true&until=...` 暂停/静默、`POST .../automations/{name}/resume` 恢复。

## 场景推演（what-if）

FDE/客户可在**不写任何数据**的前提下，对一个筛选后的对象集批量预览同一动作的影响：

**API**：`POST /api/v1/projects/{id}/scenarios/preview`，body 为 `{"objectType", "actionType", "parameters", "filters": ["status:eq:pending"], "limit": 50}`。返回每个命中对象的 `primaryKey` / `title` / `impact`（字段级 before/after、关系变化与副作用），动作的目标对象类型必须与 `objectType` 一致，否则返回 `SCENARIO_TARGET_MISMATCH`。这是只读推演，不产生审计或 outbox，也不做场景合并与持久化。

## 对象视图定义（FDE）

FDE 可以在 pack 的 `spec.objectViews` 声明客户日常使用的视图（如收件箱、台账），随本体版本发布、diff 与模板流转：

```yaml
spec:
  objectViews:
    - apiName: supplierInbox
      displayName: 供应商收件箱
      objectType: Supplier
      kind: inbox
      columns: [supplierId, name, status]
      filters: ["status:eq:active"]
      sort: "name:asc"
      actions: []
      linkTypes: [OrderSupplier]
```

`objectType`、每列属性、引用的动作与关系类型都会在创建/发布时校验（`OBJECT_VIEW_*_NOT_FOUND`）。**API**：`GET /api/v1/projects/{id}/object-views` 列出定义，`GET .../object-views/{name}` 看单个定义。Ontology 导航的「视图」页签会列出这些定义，点开后按配置中的 `filters` / `sort` / `columns` 渲染对象表，标题可下钻到对象详情。演示包的 `supplierInbox` 与 `orderLedger` 是两个可直接查看的例子。

![业务视图列表](./images/78-object-views.png)

![订单台账视图](./images/79-view-inbox.png)

## 命名函数（FDE）

FDE 可以在 pack 的 `spec.functions` 声明带名字、带版本的确定性函数，供动作规则复用：

```yaml
spec:
  functions:
    - apiName: doubleValue
      displayName: 翻倍
      language: cel
      parameters:
        - name: amount
          displayName: 金额
          dataType: { type: double }
      expression: "amount * 2"
```

函数是受限 CEL 表达式：参数必须显式声明，表达式只能引用这些参数，长度与引用数有上限；没有网络/文件/进程访问，也不会递归。发布时检查重名、参数重名与非法引用。

**受限 Python 子集（D11）**：`language: python-restricted` 的函数用 AST 白名单解释器求值，**不是** `eval`/`exec`。只允许算术/比较/布尔运算、条件表达式、字面量与列表/字典/下标，以及 `abs/min/max/round/sum/len/int/float/str/bool/upper/lower/contains/coalesce/clamp` 这些纯函数；导入、属性访问、lambda、推导式、循环、赋值、I/O 与任意方法调用在发布时即被拒绝。求值有节点/深度预算与结果有限性检查，表达式按 SHA-256 生成 `runtimeVersion` 并写入 `function.called` 审计。制造包示例 `defectExposureScore` 可直接调用。边界：它仍只是确定性表达式，不能改数据、不能访问网络/文件/进程，不涉及自定义容器或动态依赖安装。

**API**：`GET /api/v1/projects/{id}/functions` 列出函数契约；`POST /api/v1/projects/{id}/functions/{name}/call` 以 `{"inputs": {...}}` 只读调用，返回计算值与耗时；`POST /api/v1/projects/{id}/functions/{name}/aggregate` 以 `{"objectType", "inputs": {参数: 属性}, "reduce": "sum|avg|min|max|count", "limit"}` 对对象逐行求值后归约（上限 5 万行）。每次调用写 `function.called` 审计（函数版本、输入摘要、状态）。**函数本身不能改数据**；写操作必须走动作执行路径：在动作 `rules` 中声明 `{"type": "function", "function": "...", "inputs": {...}}`，函数返回一个编辑（或编辑数组 / `{edits: [...]}`），平台把它展开为已有的原始规则并在同一事务里执行——校验、唯一性、审计、outbox、幂等与审批语义不变。`inputs` 支持 `$` 令牌（如 `$refund`）；影响预览同样展示展开后的写入。发布时若引用不存在的函数会报 `ACTION_RULE_FUNCTION_NOT_FOUND`。

## 关系实例属性（FDE）

关系类型可以声明自己的属性，用来描述"这条关系本身的业务含义"（如采购关系上的份额、交付窗口）：

```yaml
linkTypes:
  - apiName: OrderSupplier
    from: Order
    to: Supplier
    properties:
      - apiName: allocation
        displayName: 份额
        dataType: { type: double }
        required: true
```

关系属性与对象属性遵循同一套类型/校验规则；发布时检查重复与未知类型。FDE 可用 `PATCH /api/v1/projects/{projectId}/links/{linkId}`（带 `Idempotency-Key`）写入关系属性，operator+ 可操作，写入会记录 `link.updated` 审计。对象详情的关系面板与 `GET .../links/{linkType}` 返回 `data` 字段。未声明属性的关系类型仍接受自由数据，兼容既有本体。

## 类型分组（FDE）

对象类型较多时，可在 pack 的 `spec.typeGroups` 声明业务域分组，便于 FDE 组织本体与导出交付：

```yaml
spec:
  typeGroups:
    - apiName: commerce
      displayName: 商贸域
      objectTypes: [Order, Supplier, Refund]
```

成员必须是已声明的对象类型，否则发布时返回 `TYPE_GROUP_UNKNOWN_OBJECT`。分组随本体 diff、模板合并与 schema 导出一起流转。

**运行时**：已发布分组通过 `GET /api/v1/projects/{id}/type-groups` 与 `GET .../type-groups/{apiName}` 提供；**Ontology · 对象类型**页按分组渲染卡片，未归类的类型单独列出。

![按业务域分组的对象类型目录](./images/84-type-groups.png)

## 接口契约与运行时（FDE）

接口（`spec.interfaces`）定义对象类型必须满足的属性契约。发布时不仅校验接口名存在（`UNKNOWN_INTERFACE`），还校验实现者确实声明了契约属性、类型兼容（`INTERFACE_PROPERTY_TYPE_MISMATCH`；`enum` 满足 `string` 契约）、`required` 一致（`INTERFACE_PROPERTY_REQUIRED_MISMATCH`）、属性不缺失（`INTERFACE_PROPERTY_MISSING`）。

- **接口对象集**：已发布接口写入接口索引（含实现者清单）。`GET /api/v1/projects/{id}/interfaces` 列出接口与实现者，`GET .../interfaces/{apiName}` 看契约详情，`GET .../interfaces/{apiName}/object-types` 取实现者类型及其属性映射。迁移前已发布的版本会自动从已发布 pack 回退推导，无需重建。
- **Web**：Ontology 导航新增「接口」页，展示每个接口的属性契约、实现数量与实现对象类型入口。

![接口与实现](./images/83-interfaces.png)

## 本体图谱

**Ontology · 图谱** 是已发布本体的只读关系图：对象类型是节点、关系类型是连线（实线 from→to，虚线多对多/join）。可以拖动空白处平移、滚轮缩放、点「适应画布」回到全图，顶部搜索框按对象/属性/关系/接口名定位节点。

- 点**节点**查看业务说明、属性列表、相邻对象与关联动作，并可跳到对象类型详情或对象数据页。
- 点**连线**查看方向、基数与连接方式。
- 右侧读图指南列出对象/关系/动作数量与对象清单；底部「关系列表 / 表单设计」可切换到表格式视图或进入设计器。

图谱只读最新已发布本体，不会写入 draft，也不执行任何动作。

![本体图谱](./images/76-ontology-map.png)

## 关系类型目录

**Ontology · 关系** 列出已发布的关系类型及其起止对象类型与基数，是只读目录；要编辑关系请到「设计」页的关系类型页签。它让「对象之间能怎么连」在建模阶段有明确答案，也让新成员快速理解本体结构。

## 时序属性

对象的属性可声明为 `dataType: {type: timeseries, itemType: {type: double}}`，值是一组 `{"at": "ISO 时间戳", "value": 数值}` 点。写入时校验时间戳与数值类型；时序属性不参与普通筛选、分面或派生计算。

**API**：`GET /api/v1/projects/{id}/objects/{type}/{primaryKey}/timeseries/{property}?from=...&to=...&limit=...` 返回按时间排序的点与总数，用于设备/产线读数类场景。

## 对象级策略（行级授权）

FDE 可在 pack 的 `spec.objectPolicies` 声明"哪些角色能看到哪些对象"，随本体版本发布：

```yaml
spec:
  objectPolicies:
    - apiName: draftOrders
      displayName: 只看草稿订单
      objectType: Order
      roles: [owner]
      condition:
        property: status
        operator: eq
        value: draft
```

命中任一当前角色对应策略的对象才会出现在列表、搜索、分面、聚合与导出中；对象详情对越权对象返回 404（不泄露存在性）。未声明策略的对象类型保持原有可见性。这是**行级**授权，与对象属性的 `sensitive` / `classification` **字段级脱敏**互补。条件支持 `eq/neq/gt/gte/lt/lte/contains`，属性与对象类型在发布时校验。

## 分类、标记与 CBAC

对象类型和属性可声明 `classification`（`public` / `internal` / `confidential` / `restricted`）与 `markings`（标记名数组）。读权限按"许可级别 ≥ 对象分类，且用户组覆盖全部标记"执行：owner/admin 拥有全部许可；builder/operator 到 `confidential`，其他成员到 `internal`；组名 `clearance:<level>` 可提升许可上限。

- 对象级分类/标记不满足时，对象在列表、搜索、详情、导出与对象时间线中直接不可见（详情返回 404，不泄露存在性）。
- 属性级分类/标记不满足时，字段保留但值显示为 `••••`，对象级审计中的 before/after 同样脱敏；通过对象服务的所有读路径（含 MCP 对象工具与 Copilot 引用）统一生效。
- **单元格级标记**：对象数据可携带保留键 `_cellMarkings`（`{字段名: [标记]}`）与 `_cellClassification`（`{字段名: 等级}`），按值而非按属性列授权；非管理员看不到这两个保留键，越权字段值显示 `••••`。
- **关联传播**：链接列表在返回前按目标对象的分类/标记过滤，跨关系派生聚合也先过滤不可见关联对象，避免通过汇总值反推受限数据；语义索引不收录敏感或标记字段（包括单元格标记值），语义搜索结果按调用方身份再次校验。
- **多跳关系自动继承（需显式声明）**：FDE 可在包里声明 `spec.markingPropagations`，沿 2–5 跳已发布的关系链把末端对象的分类/标记折叠回起点对象。未声明时行为不变；声明后起点对象在详情、列表、链接列表、派生关联值、CSV 导出与语义检索出口统一按最严格口径收敛（不满足即对调用方不可见）。

```yaml
spec:
  markingPropagations:
    - apiName: orderRefundMarking
      objectType: Order
      links: [OrderRefund, RefundDecisionLink]   # Order → Refund → RefundDecision
      maxHops: 2
```

发布时校验对象类型、每段 link 存在且首尾相接；单位数上限 5。传播只收紧读权限，不产生写入口，也不改变已交付的单跳/单元格规则。这与 `sensitive` 字段脱敏互补：后者是按角色的二元开关，前者是按分类等级与组成员关系的连续授权。

```yaml
spec:
  objectTypes:
    - apiName: SecretOrder
      classification: restricted
      markings: [FINANCE]
      properties:
        - apiName: orderNumber
          dataType: { type: string }
        - apiName: internalNote
          dataType: { type: string }
          classification: confidential
          markings: [LEGAL]
```

单元格标记写在对象数据里（由写入方/FDE 提供）：

```json
{
  "orderId": "O-1",
  "orderNumber": "ORD-1001",
  "_cellMarkings": { "orderNumber": ["FINANCE"] },
  "_cellClassification": { "status": "restricted" }
}
```

## 多源对象视图（黄金记录）

FDE 可在 pack 的 `spec.multiSourceViews` 声明多个来源对象类型如何合并为一个逻辑视图，按 `priority`（小者优先）逐字段取第一个非空值，并用 `matchKeys` 对齐记录：

```yaml
spec:
  multiSourceViews:
    - apiName: customerGolden
      displayName: 客户黄金记录
      objectType: CustomerCrm
      matchKeys: [name]
      sources:
        - { objectType: CustomerCrm, priority: 0, sourceProperty: sourceSystem }
        - { objectType: CustomerErp, priority: 1, sourceProperty: sourceSystem }
```

发布时校验来源类型存在且优先级不重复。该视图只读，返回结果含 `signature`、`source`、`sources` 与合并后的 `data`；每个来源仍经过对象级分类/标记与字段脱敏后再参与合并。

合并结果可受治理地**回写**为黄金记录：`POST .../multi-source-views/{name}/write-back`（owner/admin）按 `matchKeys` 找到目标对象并更新/创建，走对象写入的校验、revision、审计与幂等路径；目标类型不允许的字段和主键字段不会写入。返回 `created` / `updated` / `skipped` / `errors`。

**API**：`GET /api/v1/projects/{id}/multi-source-views`、`GET .../multi-source-views/{name}/records?limit=50`、`POST .../multi-source-views/{name}/write-back`。

## 对象探索面板（FDE）

FDE 可在 pack 中声明只读分析面板，随本体版本发布并在「Ontology · 探索」页自动生成，无需拖拽搭建器：

```yaml
spec:
  explorerCharts:
    - apiName: salesOrderStatus
      displayName: 销售订单状态分布
      objectType: SalesOrder
      kind: bar
      groupBy: status
      metric: { function: count }
  explorerComparisons:
    - apiName: orderPipeline
      displayName: 草稿订单 vs 已确认订单
      objectType: SalesOrder
      left: "status:eq:draft"
      right: "status:eq:confirmed"
      fields: [status, orderNumber]
  explorerPivots:
    - apiName: defectByCodeSeverity
      displayName: 缺陷代码 × 严重度
      objectType: Defect
      rows: defectCode
      columns: severity
      metric: { function: count }
```

图表支持 `bar` / `line` / `pie`，`count` / `sum` / `avg` / `min` / `max` 指标与可选 `filter`，复用对象聚合的字段/派生列口径；比较面板对两个筛选对象集按主键比对，列出新增、移除与字段变更。`explorerPivots` 用 `rows` / `columns` 两个属性做交叉表，返回 `rowKeys` / `columnKeys` / `cells`（单元格值为聚合指标）。发布时校验对象类型、分组/比较/交叉字段存在，非 `count` 指标必须指定数值属性。所有查询走对象服务，行级策略与分类标记同样生效。

**API**：`GET /api/v1/projects/{id}/explorer/panels`、`GET .../explorer/charts/{name}`、`GET .../explorer/compare/{name}`、`GET .../explorer/pivots/{name}`。

## 发布前影响分析

发布前可调用 `GET /api/v1/projects/{id}/ontology/impact`，对比当前 draft 与最新已发布版本，得到：

- 变更的对象类型及其属性（新增/删除/修改）；
- **受影响的下游资产**：参数引用该对象类型的动作、列引用变更属性的对象视图、条件引用变更属性的自动化、绑定到该对象类型的同步映射。

这是纯只读分析，不修改本体。FDE 在把草稿交给客户发布前，可用它确认"改这个字段会影响谁"，避免漏改引用方。

## 校验与 Diff

保存 draft 时平台做两层校验：

- **结构校验**：JSON Schema（未知字段、类型错误、必填缺失直接报错并定位）。
- **语义校验**：动作引用的对象/属性是否存在、CEL 表达式可解析、规则目标合法、治理配置完整。

发布前可查看 **diff 对比**：按对象/关系/动作分组列出新增、删除、变更（属性级展开），破坏性变更（删除被引用的类型、修改主键等）会被实例感知检查拦截。

## AI 辅助建模（FDE）

FDE 可把现有 DDL 或表结构直接交给平台生成可审阅的本体草稿：「Ontology · AI 建模」页粘贴 `CREATE TABLE` 语句，或调用 API 传 `tables` 结构。提取器确定性解析表名、列、类型、主键与外键，生成对象类型、属性与外键关系（snake_case 自动转 lowerCamel / PascalCase），并给出逐条建议与置信度。

E5 起可附加 `queryHistory`（历史问题）与 `mappingHints`（字段映射）作为来源信号：重复出现 ≥2 次的业务词与映射字段名生成带 `evidence`（来源类型/词/次数）的概念词条候选与指标定义知识页草稿；产出仍是 draft，需 FDE 审阅认证与发布，不绕过现有流程。

- 产出是**完整 pack 草稿**，可直接 diff、逐条人工覆盖；`applicable=false` 时说明存在校验问题，先修输入。
- `POST /api/v1/projects/{id}/ontology/assist/apply` 在 FDE 审核后把 pack 写入当前 draft（带 `If-Match` revision），写 `ontology.assist_applied` 审计；**不会自动发布**。
- 不做 OCR/VLM 文档抽取，也不取代 FDE 判断；模型网关只用于可选润色，核心抽取与校验离线可用。

![AI 辅助建模](./images/97-ontology-assist.png)

**API**：`POST /api/v1/projects/{id}/ontology/assist/suggest`、`POST .../assist/apply`。

## 本体分支与 delta 合并（FDE）

FDE 可从任意**已发布版本**拉出工作分支，在分支上独立编辑 draft，而主 draft 继续演进。合并时做三方比较（基线 → 主线、基线 → 分支）：只改一方的字段自动合并；两边改了**同一字段**则记为冲突，必须显式选择策略后才能合并。

- **分支生命周期**：`active` → `merged` / `discarded`；每个分支有独立 revision，写入时用 `If-Match` 防并发覆盖。
- **冲突策略**：`safe`（有冲突拒绝合并）、`branch-wins`（冲突以分支为准）、`main-wins`（冲突以主线为准）。
- **全局资源视图**：分支快照覆盖对象类型、动作、查询、对象视图、自动化、探索面板、实体解析、受保护资源与多源视图；`GET .../branches/{branchId}/global-plan` 逐集合列出 `branch_added` / `branch_removed` / `main_added` / `main_removed` / `applied` / `conflict`，`merge-plan` 也带同一份 `globalResources` 摘要。这让 FDE 在合并前能跨资源审阅，而不是只看对象字段 diff。
- **API**：`GET/POST /api/v1/projects/{id}/ontology/branches`；`GET /.../branches/{branchId}/draft`、`PUT .../draft`（If-Match）；`POST .../validate`；`GET .../merge-plan?strategy=...`；`GET .../branches/{branchId}/global-plan`；`POST .../merge`（If-Match 主 draft revision）；`DELETE .../{branchId}`。
- **合并后仍需发布**：分支合并只更新主 draft，数据兼容性校验、客户确认与 `publish` 走既有发布流程。
- **受保护资源联动**：pack 的 `spec.protectedResources` 可声明关键对象/动作/查询/视图/自动化及 `requiredRoles` / `requiredGroups` / `minApprovals`。合并计划会列出命中的保护项；若分支改动了受保护资源，必须先由有权限的审批人以 `POST .../branches/{branchId}/protected-review` 留痕（按分支 revision 记录，支持多人门槛），否则合并返回 `PROTECTED_REVIEW_REQUIRED`。
- **外部 app/pipeline 配置（D10）**：本体包之外的 FDE 配置即代码资产通过 `GET/POST /api/v1/projects/{id}/external-configs` 登记（`kind=app|pipeline` + `slug` + JSON `config`，仅结构化配置、不执行代码、写审计）。分支创建时自动快照当前外部配置，分支 draft 更新时刷新分支侧快照；`GET .../branches/{branchId}/external-plan` 与 `global-plan` / `merge-plan` 的 `externalResources` 按 `externalApps` / `pipelines` 逐项标记 `branch_added` / `branch_removed` / `main_added` / `main_removed` / `applied` / `conflict`。审阅后调 `POST .../external-plan/review` 写 `ontology_branch.external_reviewed` 审计留痕；它只审阅，不自动把外部配置合入主线。

分支 draft 通过 API 以配置方式编辑（读取 pack → 修改 → PUT 回写）；Web 的「Ontology · 分支」页提供分支列表、合并分析与冲突处理入口，支持 `?branch=<id>` 深链接。

![本体分支与合并](./images/81-ontology-branches.png)

## 治理知识页（E1）

本体包可声明 `spec.knowledgePages`：带 apiName、displayName、body、synonyms、sourceRefs 与 `status: draft|certified` 的业务定义。只有 certified 页对 agent 可见并参与 `ontology_search`；draft 是 agent 贡献的待审知识，不进入运行时。

- **Agent 检索**：MCP `ontology_search` 返回认证定义与 sourceRefs，回答可引用同一业务术语。
- **反馈**：`ontology_submit_feedback` 记录有用性与备注，写 `ontology.feedback_submitted` 审计，供 FDE 治理人排序改进；不直接改本体。
- **贡献**：`ontology_create_page` 只写 draft（member 角色即可），经 schema 校验并 bump draft revision，写 `ontology.page_draft_created` 审计；owner/admin 通过 `POST .../certify` 认证（`ontology.page_certified`）后，经既有 draft → publish 流程发布才对整个组织生效。
- **分支审阅**：`knowledgePages` 已纳入 Global Branching 的 `globalResources`，变更在分支中标记 added/removed/conflict。

**API**：`GET/POST /api/v1/projects/{id}/knowledge-pages`、`POST .../knowledge-pages/{apiName}/feedback`、`POST .../knowledge-pages/{apiName}/certify`。

### 本体对照评测（E4）

`POST /api/v1/projects/{id}/ontology-eval`（或 `uv run python scripts/ontology_eval.py`，按 slug 解析项目）对同一问题集跑两次：baseline 只拿已发布对象类型/属性名作为上下文，grounded 额外拿认证知识页与业务概念词条。报告逐题给出两组检索证据、命中分、delta 与 `improved`/`regressed` 列表，并在固定模型/库/问题口径下给出均值。示例套件 `schema/examples/ontology-eval.yaml`。这是**检索证据命中**评测，不是端到端模型准确率；答对与否仍需 golden eval。

### 本体健康度（E3）

`GET /api/v1/projects/{id}/ontology-health` 从已有审计与反馈派生 FDE 视角的运营指标：认证/草稿知识页数、概念数、检索次数、反馈数、逐页引用/有用/无用计数，以及建议列表（从未被检索的认证页、收到否定反馈的页、待审草稿、缺少概念词条）。引用次数**只代表使用量不代表正确性**，应与 golden eval 准确率并列解读；该接口只读，不写本体。

### 开放格式交换（E2）

`GET /api/v1/projects/{id}/ontology/exchange/export?format=ossie|turtle` 从已发布本体确定性导出：Ossie 兼容 YAML（concepts + mappings）与 RDF/OWL Turtle 子集（owl:Class / DatatypeProperty / ObjectProperty、skos:Concept/altLabel）。`POST .../ontology/exchange/import` 接受两种格式，只把可支持的资源（知识页、概念词条）写入当前 draft，经过 pack schema + 语义校验并 bump revision，写 `ontology.external_imported` 审计；**不直接发布、不修改已发布版本**。不实现完整 OWL 推理，导入格式为本文记录的子集。

## 发布与版本

- **draft → publish**：一键发布生成不可变版本（version 递增），运行时读取的是已发布索引。
- **versions**：历史版本列表，支持查看与**回滚**——回滚也是一次新发布，不破坏历史。
- **export/import**：本体可导出为 YAML 在项目间迁移，支撑模板化实施。
- **细粒度资源版本（D7）**：视图（`objectViews`）、函数（`functions`）、自动化（`automations`）可单独看版本历史、对比两版差异，并把某个资源回滚到指定版本——只替换当前 draft 中的该资源，其他配置与对象数据不变。`GET .../resource-versions/{kind}/{apiName}` 列历史、`POST .../{kind}/{apiName}/diff` 出字段级变更、`POST .../{kind}/{apiName}/rollback` 带 `version` 与 `expectedRevision` 写 draft（需 owner/admin，写 `schema.resource_rollback_started` 审计）。回滚不自动发布，仍走既有 draft → publish 流程。

## FDE 待客户发布提案

外部实施工程师（支持授权 `ontology:write_draft`）不能自行发布本体：在 YAML 编辑器或表单设计器完成草稿后，点「提交待客户发布」并可选填写说明。平台会把当前草稿做**不可变快照**，附上与最新已发布版本的变更摘要，创建一条待审批提案。

客户 owner/admin 在 **Ontology · 待发布提案** 查看快照摘要、逐项变更、提交说明与支持授权标记，选择「批准并发布」或「驳回」。批准时会重新校验并发布**提案里的那份快照**（若草稿在提交后又变化，会返回 `PUBLISH_PROPOSAL_DRAFT_CHANGED`，需重新提交）；每次提交与决策都写入租户审计，带 `grantId`。若提案改动了 `spec.protectedResources` 声明的资源，还须先经 `POST .../publish-proposals/{proposalId}/protected-review` 由指定角色/组审批（人数达到 `minApprovals`），否则批准返回 `PROTECTED_PROPOSAL_REVIEW_REQUIRED`。

![提交待发布提案](./images/62-fde-submit-proposal.png)

![待客户发布提案审批](./images/61-fde-publish-proposals.png)

**API**：`GET/POST /api/v1/projects/{id}/ontology/publish-proposals`（POST 带 `If-Match` revision）、`GET .../publish-proposals/{proposalId}`、`POST .../{proposalId}/approve|reject`、`POST .../{proposalId}/protected-review`。

## 建模建议

- 从核心业务名词开始（5–10 个对象类型），先跑通数据与动作闭环，再扩展。
- 动作类型宁细勿粗：一个动作一个业务意图，治理粒度才清晰。
- 高风险动作用 `riskTier` + `requiresHumanApproval` 声明，平台会自动接管审批流（见 [05 动作与治理](./05-actions-governance.md)）。

下一章：[04 对象数据](./04-object-data.md)。
