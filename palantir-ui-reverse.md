# Palantir Foundry UI 逆向分析（公开资料版）

> 目标：只使用公开文档、公开 demo/教程、开源代码和专利，反推 Palantir 的产品语法、本体原语和接口表面，用于设计自己的平台。
>
> 边界：不访问任何需要登录的实例，不绕过权限，不抓包，不复制受版权保护的界面资产或大段文案。我们要的是**结构**，不是像素。
>
> 证据等级：官方文档 > 开源代码 > 专利 > 公开 demo/教程 > 第三方文章。文中所有“推断”都按推断标注，不把推断当事实。

---

## 0. 结论先行

### 0.1 一句话结论

**Palantir 的 UI 更像一个 IDE，而不是一个应用。** 它把底层本体暴露出来，是因为它的用户是 builder。你逆向 UI，拿到的是“语言的名词表 + 工作流的语法”，不是“运行时语义 + 交付方法”。

### 0.2 能逆向出什么

- **12 个核心原语**：Ontology、ObjectType、Property、LinkType、Interface、SharedPropertyType、ActionType、Parameter、Rule、SubmissionCriterion、SideEffect、Function/QueryType。
- **6 条关键工作流**：建对象类型、建关系、建动作、对象视图/动作表单、分支/提案/合并、SDK/MCP 生成。
- **一套信息架构**：资源树 + 编辑器 + 检查器 + 版本控制 + 构建状态 + 依赖/影响分析。
- **一个接口事实**：公开 REST API 长期以“读”为主，authoring 主要在 UI；2026 年 MCP 开始补上“写 schema”的能力。这说明 Palantir 自己也在把 IDE  Agent 化。

### 0.3 不能逆向出什么

- 事务边界、一致性模型、幂等与补偿。
- 权限继承、marking 传播、多租户隔离。
- 索引管道的延迟、失败模式、重试语义。
- 动作副作用的投递保证。
- 性能、成本、内部服务边界。
- FDE 的交付方法——这才是 Palantir 最深的护城河。

### 0.4 最值得抄的 7 个设计

1. **单一 schema 源 → 多投影**：同一份对象/动作定义，生成对象视图、动作表单、SDK、MCP tool、审计事件。
2. **ActionType 是一等公民**：参数 + 规则 + 提交条件 + 副作用 + 权限，打包成一个契约。
3. **LinkType 显式化**：方向、基数、外键/连接数据集，不把关系藏在 SQL 里。
4. **ObjectType 三件套**：backing datasource、primary key、title key。主键决定身份，title key 决定可读性。
5. **分支/提案/合并 + 依赖图 + 构建状态**：不是简单的“保存”，而是可评审的变更。
6. **Action Log 作为对象类型**：动作历史本身可查询、可审计、可做异常语料。
7. **Marketplace 化的 model pack**：对象、关系、动作可以打包、安装、复用。

### 0.5 不该抄的 4 个东西

1. **巨型低代码 UI**（Workshop / Quiver / Slate）。这是上一个时代的产物，不是 agent 时代的入口。
2. **把本体绑死在自家数据栈**。Palantir 的 Ontology 离不开 Foundry；我们应该让本体能跑在客户的 PostgreSQL / Iceberg / Trino 上。
3. **全量重建、全量合并的粗粒度**。分支合并如果只能 all-or-nothing，规模化会非常痛苦。
4. **封闭、不可导出的模型格式**。可导出（YAML/JSON/RDF）本身就是差异化。

### 0.6 对 ODP 的 5 条直接影响

1. L0 元模型直接采用 object / link / action / interface / parameter / rule / criterion / side-effect 这组原语，但用 **YAML/JSON 定义**，UI 只做可视化。
2. L1/L2 用 **overlay**，不用 fork；分支/提案只作为晋升机制，不作为运行时隔离。
3. **Action contract 一份 schema 生成 MCP / REST / 表单 / 审计**，和现有方案完全一致。
4. **不做 Workshop 级低代码**；做“生成式视图 + 控制面”，把搭建成本压到 schema 和模板。
5. **Action Log / 异常作为一等对象**，自动成为评测语料和下一轮 L1 的输入。

---

## 1. 方法与证据等级

| 来源                     | 能看到什么                  | 可信度 | 法律风险           | 备注                |
| ---------------------- | ---------------------- | --- | -------------- | ----------------- |
| 官方文档                   | 原语定义、字段、工作流步骤、API 路径   | 高   | 低（阅读/引用事实）     | 本文主要依据            |
| 开源代码（Blueprint / OSDK） | UI 组件、设计语言、SDK 形态、调用方式 | 高   | 低（Apache-2.0）  | 可直接复用             |
| 专利                     | 数据模型、对象类型编辑器、动态本体      | 高   | 中（实施权利要求可能需许可） | 只读，不做 claim chart |
| 公开 demo / 教程           | 真实点击路径、表单长什么样、默认行为     | 中   | 低              | 可能有版本差异           |
| 第三方文章                  | 经验总结、术语解释              | 中   | 低              | 用来交叉验证            |
| 截图 / 录屏                | 布局、字段、交互细节             | 中   | 中（界面表达受版权保护）   | 只做 IA 参考，不像素克隆    |
| HAR / 抓包               | 真实端点、请求/响应 schema      | 高   | 高（仅授权实例）       | 需客户授权 + 脱敏        |
| 未授权实例                  | 不应触碰                   | —   | 极高             | 不做                |

---

## 2. Palantir 的 UI 表面地图

| 应用                                     | 主要用户              | 核心 UI                                    | 暴露的原语                                             | 对我们的价值                  |
| -------------------------------------- | ----------------- | ---------------------------------------- | ------------------------------------------------- | ----------------------- |
| **Ontology Manager (OMA)**             | 本体 builder        | 左侧资源树 + 右侧编辑器 + 属性/动作/关系页 + 分支/提案 + 构建状态 | ObjectType、Property、LinkType、ActionType、Interface | **高**：这是 L0/L1 的 IDE 原型 |
| **Object Explorer / Object View**      | 业务用户              | 搜索、列表、对象详情、属性、链接、动作、编辑历史                 | Object、ObjectSet、Action、Action Log                | 中：metadata-driven 渲染的参考 |
| **Workshop**                           | 应用 builder        | 页面、布局、widget、事件、动作、样式、移动端                | Widget、Event、Action 绑定                            | 低：不建议复刻                 |
| **Quiver**                             | 分析师               | 对象集、图表、分析画布                              | ObjectSet、Aggregation                             | 低：BI 能力可集成              |
| **Slate**                              | 前端开发者             | 自定义 React 应用                             | 任意                                                | 低：不是我们的战场               |
| **Pipeline Builder**                   | 数据工程师             | DAG、数据源、转换、输出                            | Dataset、Pipeline                                  | 低：接客户现有栈                |
| **Developer Console**                  | 开发者               | 新建应用、选资源、生成 SDK、文档、MCP                   | ObjectType、ActionType、QueryType                   | **高**：schema → code 的投影 |
| **AIP Agent Studio / Threads / Logic** | builder / 业务      | agent、工具、函数、对话                           | Action、Function、Object                            | **高**：agent 入口          |
| **Global Branching**                   | builder / release | 分支、提案、评审、合并、构建选项                         | Branch、Proposal、Change                            | **高**：变更治理              |
| **Marketplace / DevOps**               | 产品团队              | 打包、安装、升级 ontology 资源                     | Product、Model Pack                                | **高**：L1 复用             |
| **Compass / Data Lineage**             | 所有人               | 搜索、血缘、依赖                                 | Metadata、Lineage                                  | 中：影响分析                  |
| **Control Panel / Security**           | 管理员               | 用户、组、marking、权限                          | Principal、Permission                              | **高**：控制面               |

### 2.1 一张图看懂

```
Datasets / Virtual Tables / Models
              │
              ▼
      Pipeline Builder
              │
              ▼
   ┌─────────────────────┐
   │  Ontology Manager   │  ← builder 的 IDE
   │  Object / Link /    │
   │  Action / Interface │
   └─────────┬───────────┘
             │  schema + config
             ▼
   ┌─────────────────────┐
   │  Object Storage v2  │  ← index / query / action funnel
   └─────────┬───────────┘
             │
     ┌───────┼────────┬──────────┬──────────┐
     ▼       ▼        ▼          ▼          ▼
 Object   Workshop  OSDK       OMCP      Marketplace
 Explorer / Views   (TS/Py/Java) (agents)  (model packs)
```

**关键观察**：Ontology Manager 不是“一个页面”，它是整个平台的**配置中心**。对象视图、动作表单、SDK、MCP tool、Marketplace 产品，全部是同一份 schema 的不同投影。

---

## 3. 六条关键工作流（UI → 底层结构）

### 3.1 建对象类型：一个“六步向导 + 保存/合并”

公开文档列出的步骤：

1. 选择 backing datasource
2. 填 object type metadata（ID、display name、plural、API name）
3. 创建/映射 properties
4. 配置 primary key 和 title key
5. 可选：生成默认 actions（create / modify / delete），并指定可执行用户/组
6. 选择保存位置（project）
7. 点 Save——**只是 stage，不是 commit**
8. 回到 Ontology Manager，Save change to ontology；在分支上还要 merge / build

**反推出的底层结构**：

- ObjectType 不是“一张表”，而是“数据源 + 元数据 + 属性映射 + 身份 + 展示 + 动作 + 项目归属”的组合。
- 创建是**两阶段**：先 stage，再 commit；有分支时还要 proposal / merge / index。
- 主键是身份，title key 是可读性；两者在 active 后不易改。
- 默认动作是“生成”的，不是硬编码；说明 ActionType 可以由 ObjectType 派生。
- 保存位置是 project，说明权限和生命周期挂在项目上，不只挂在类型上。

**对 ODP**：

- L1/L2 的 object type 定义用 YAML，字段至少包含：`apiName`、`displayName`、`pluralDisplayName`、`primaryKey`、`titleKey`、`properties`、`backing`、`project`、`status`。
- 创建走 `validate → stage → diff → apply`，不直接写生产。
- 默认动作可以由模板生成，但必须允许覆盖。

### 3.2 建关系：方向、基数、外键/连接数据集

公开文档显示：

- LinkType 连接两个 ObjectType。
- 支持一对一、一对多、多对多。
- 多对多需要独立的 join dataset，并且这个 dataset 要像其他 pipeline 输出一样维护。
- 外键关系通过 Modify object rule 显式改外键属性；多对多通过 create/delete link rule。

**反推出的底层结构**：

- LinkType 不是简单的图边，它有：
  - `fromObjectType` / `toObjectType`
  - `cardinality`
  - 外键映射（1:N）
  - join dataset（M:N）
  - 方向性（业务语义上谁指向谁）
- 关系和对象一样，是受权限、状态、依赖影响的一等资源。

**对 ODP**：

- 关系必须有显式基数和完整性约束；不要只存一个 `related_ids` 数组。
- M:N 用 join 表，不用 JSON 数组；这样可查询、可审计、可约束。
- LinkType 也要有 `status` 和 `owner`，否则无法治理。

### 3.3 建动作：参数 → 规则 → 提交条件 → 副作用 → 权限

公开文档显示，ActionType 由五部分组成：

1. **Parameters**：类型化输入，可以是 primitive、object reference、object set、struct、value type；支持默认值、下拉选项、从 object set 取选项、参数间覆盖。
2. **Rules**：create object、modify object、delete object、create link、delete link；还有面向 interface 的变体。
3. **Submission criteria**：条件 + 操作符，可引用参数和用户属性；决定“能不能提交”。
4. **Side effects**：通知、webhook 等。
5. **Permissions**：谁能执行；部分文档提到 read-time enforcement，需要在提交路径上再确认。

**反推出的底层结构**：

```
ActionType
  ├─ parameters[]        ← 表单/API/MCP 的输入 schema
  ├─ rules[]             ← 确定性写操作
  ├─ submissionCriteria[]← 策略/校验
  ├─ sideEffects[]       ← 外部副作用
  ├─ authorization       ← 主体/组/权限
  └─ form config         ← 展示与交互
```

这说明 Palantir 的“动作”不是 RPC，而是**契约**：输入、校验、执行、副作用、权限、审计是一体的。

**对 ODP**：

- 这正是我们说的“动作即契约”。一份 action schema 同时生成：
  - MCP tool
  - REST endpoint
  - 审批表单
  - 审计事件
- 规则要三分：
  - 确定性规则 → OPA/CEL
  - 过程性规则 → Temporal
  - 判断性规则 → Agent
- 副作用走 outbox，不直接写外部系统。
- 权限必须在**提交时**强校验，不能只做读时过滤。

### 3.4 对象视图与动作表单：metadata-driven UI

公开文档显示：

- Object View 展示属性、链接、动作、编辑历史。
- Action 表单由参数自动生成；object reference 参数会变成对象下拉，显示 title key，写入 primary key。
- Action Log 可以配置成对象类型，并有 Action Log Timeline widget。

**反推出的底层结构**：

- 对象视图不是手写的，是 schema 的投影。
- 动作表单不是手写的，是 parameter schema 的投影。
- 审计不是日志文件，是可查询的对象。

**对 ODP**：

- 这是我们最应该复用的模式：**UI 由 schema 生成，而不是由前端团队逐页搭**。
- 但生成的是“任务视图”，不是“低代码画布”。
- Action Log 直接进 L2/L3，作为异常与评测语料。

### 3.5 Workshop：页面 + widget + 事件 + 动作

公开文档显示：

- Workshop 有 Pages、Layouts、Widgets、Events、Actions。
- 页面是空白画布，module header 跨页保留；支持 tabs、modal、样式配置、移动端。
- 动作在 Workshop 里通过 action type 绑定。

**反推出的底层结构**：

```
Workshop App
  ├─ pages[]
  │   ├─ layout
  │   └─ widgets[]
  ├─ events[]        ← widget 触发
  ├─ actions[]       ← 绑定 ActionType
  └─ style/theme
```

**对 ODP**：

- 不要做这个。它是“人搭应用”的极致，但和 agent 时代的方向相反。
- 我们只做：
  - schema 驱动的只读视图
  - 审批/异常处理台
  - 生成式任务页（按任务临时生成，不常驻）
- 把“搭应用”留给 agent 和模板，不留给画布。

### 3.6 分支 / 提案 / 合并：Ontology 的 Git

公开文档显示：

- 创建 branch → 修改 → 创建 proposal → 评审/审批 → merge 到 main。
- Proposal 类似 Pull Request，有 reviews、name、description。
- Global Branching 覆盖 dataset authoring、Pipeline Builder、Ontology Manager、Workshop。
- Merge 时可以选择构建受影响资源，或触发更大范围构建。
- 分支可以 rebase 到最新 main。

**反推出的底层结构**：

- Ontology 配置是版本化的。
- 资源之间有依赖图，merge 需要计算影响范围。
- 变更需要评审和审批，不是“谁都能直接改 main”。
- 合并粒度可能是 all-or-nothing（社区有抱怨），这是我们要避免的。

**对 ODP**：

- L1/L2 用 overlay，不用 fork。
- 变更走 `plan → blast radius → apply → proof`。
- 支持按 delta 合并，不要求整包合并。
- 审批链和权限模型要和 action 权限共用控制面。

### 3.7 SDK / MCP 生成：schema 即接口

公开文档显示：

- Developer Console 新建应用，选择 object types / action types，生成 TypeScript / Python / Java SDK。
- OSDK 提供 `@osdk/client`、`@osdk/react`，支持 query、action、聚合、实时订阅。
- OMCP 把 object types、action types、query functions 暴露成 MCP tools，外部 agent 可以读对象、执行动作、查询数据。
- Palantir MCP 面向 builder，可以修改 ontology 结构，但不能写数据。
- 公开 issue 显示：REST 侧长期只有 GET/LIST，没有创建 object/action/link type 的端点；MCP 后来补上了生命周期管理。

**反推出的底层结构**：

- schema 是唯一源，SDK/MCP/REST 都是生成物。
- 动作是 agent 的工具边界；对象是 agent 的上下文。
- authoring 正在从“人点 UI”转向“agent 调 MCP”。

**对 ODP**：

- 这是最强的方向验证：**agent 时代的入口是 MCP，不是 UI**。
- 我们的 action registry 必须能一键生成 MCP tool，并且权限、审计、幂等都在服务端。
- 公开 REST 写能力不足，是我们的机会：从第一天就提供完整的 schema CRUD + action apply。

---

## 4. 原语清单（Primitive Inventory）

| 原语                       | 定义                  | 关键字段                                                                     | UI 位置                    | ODP 映射        |
| ------------------------ | ------------------- | ------------------------------------------------------------------------ | ------------------------ | ------------- |
| **Ontology**             | 一整套对象、关系、动作、函数的容器   | rid、apiName、displayName                                                  | Ontology Manager 顶层      | 租户/领域本体       |
| **ObjectType**           | 一类业务实体的 schema      | apiName、displayName、plural、primaryKey、titleKey、properties、backing、status | Object types             | L1/L2 实体      |
| **Property**             | ObjectType 的属性      | apiName、dataType、array、nullable、valueType、visibility                     | Properties               | 属性/字段         |
| **LinkType**             | 两个 ObjectType 之间的关系 | from、to、cardinality、FK/join dataset                                      | Link types / graph       | 关系            |
| **Interface**            | 对象类型的形状契约，支持多态      | apiName、properties、implementers                                          | Interfaces               | 抽象类型/能力       |
| **SharedPropertyType**   | 可复用的属性定义            | apiName、dataType、valueType                                               | Shared properties        | 共享字段          |
| **ActionType**           | 受权限约束的写事务契约         | parameters、rules、criteria、sideEffects、auth                               | Action types             | 动作契约          |
| **Parameter**            | 动作输入                | name、type、required、default、options                                       | Action 参数页               | 输入 schema     |
| **Rule**                 | 动作的确定性写操作           | create/modify/delete object/link                                         | Rules 页                  | 执行规则          |
| **SubmissionCriterion**  | 动作提交前的条件            | conditions、operators、user/group                                          | Submission criteria      | 策略/校验         |
| **SideEffect**           | 动作提交后的外部效果          | notification、webhook                                                     | Side effects             | 事件/集成         |
| **Function / QueryType** | 代码逻辑或查询             | inputs、outputs、code                                                      | Functions / Query types  | 函数/服务         |
| **ObjectSet**            | 对象集合，可查询/聚合         | filter、type                                                              | Object Explorer / Quiver | 查询结果          |
| **Action Log**           | 动作历史，可作为对象类型        | actionType、objects、actor、timestamp                                       | Action Log               | 审计/异常         |
| **Object Storage v1/v2** | 对象后端                | index、writeback/materialized dataset                                     | 后端配置                     | 存储/索引         |
| **Type Group**           | 对象类型分组              | name、members                                                             | Ontology Manager         | 领域分组          |
| **Project / Permission** | 资源归属与权限             | project、group、role                                                       | Control Panel            | 租户/权限         |
| **Branch / Proposal**    | 变更分支与评审             | branch、proposal、review、merge                                             | Global Branching         | overlay/晋升    |
| **Marketplace Product**  | 可安装的资源包             | product、version、dependencies                                             | Marketplace              | L1 model pack |


**术语对照**：

- ObjectType ≈ 我们说的“实体类型”
- LinkType ≈ “关系类型”
- ActionType ≈ “动作契约”
- Parameter + SubmissionCriterion + Rule ≈ “动作 schema + 策略 + 执行”
- Action Log ≈ “审计/异常对象”
- Branch/Proposal ≈ “overlay + 晋升评审”
- Marketplace Product ≈ “L1 行业包”

---

## 5. 反推出的概念数据模型（候选，不是 Palantir 内部 schema）

### 5.1 ERD

```
Ontology
  ├─ 1..* ObjectType
  │        ├─ 1..* Property
  │        ├─ 0..* LinkType (from/to)
  │        ├─ 0..* ActionType
  │        │       ├─ 1..* Parameter
  │        │       ├─ 0..* Rule
  │        │       ├─ 0..* SubmissionCriterion
  │        │       └─ 0..* SideEffect
  │        ├─ 0..* Interface
  │        └─ 0..* TypeGroup
  ├─ 0..* QueryType / Function
  ├─ 0..* SharedPropertyType
  └─ 0..* Branch / Proposal
```

### 5.2 候选 schema（节选）

> 下面是根据公开文档合成的**候选模型**，用于我们自己的设计，不代表 Palantir 的真实内部结构。

```json
{
  "objectType": {
    "apiName": "Employee",
    "displayName": "Employee",
    "pluralDisplayName": "Employees",
    "description": "A full-time or part-time employee",
    "status": "ACTIVE",
    "primaryKey": "employeeId",
    "titleKey": "fullName",
    "properties": {
      "employeeId": { "dataType": { "type": "integer" }, "primaryKey": true },
      "fullName": { "dataType": { "type": "string" }, "titleKey": true },
      "office": { "dataType": { "type": "string" } },
      "startDate": { "dataType": { "type": "date" } }
    },
    "backing": {
      "datasource": "ri.dataset.xxx",
      "objectStorage": "V2"
    },
    "implements": ["Person"],
    "project": "ri.project.xxx"
  },
  "linkType": {
    "apiName": "Employee_Manager",
    "from": "Employee",
    "to": "Employee",
    "cardinality": "MANY_TO_ONE",
    "foreignKey": { "fromProperty": "managerId", "toProperty": "employeeId" }
  },
  "actionType": {
    "apiName": "AssignEmployee",
    "displayName": "Assign employee",
    "parameters": [
      { "name": "employee", "type": "objectReference", "objectType": "Employee", "required": true },
      { "name": "role", "type": "string", "required": true }
    ],
    "rules": [
      { "type": "modifyObject", "object": "$employee", "assignments": { "role": "$role" } }
    ],
    "submissionCriteria": [
      { "condition": "user.group", "operator": "in", "value": "hr-admins" }
    ],
    "sideEffects": [
      { "type": "notification", "template": "role-changed" }
    ]
  }
}
```

### 5.3 几个容易忽略的语义

- **apiName 是稳定接口**，displayName 可以改；对外契约用 apiName。
- **primaryKey 是身份**，active 后不应随便改；改主键等于改对象身份。
- **titleKey 是展示**，影响列表、搜索、关系预览。
- **status 有生命周期**：ACTIVE / ENDORSED / EXPERIMENTAL / DEPRECATED。
- **OSv1 vs OSv2**：v1 用 writeback dataset；v2 通过 Actions + Object Data Funnel 写入，物化数据集只用于下游消费。
- **M:N 关系**需要 join dataset，且要维护；不是免费的。
- **Action Log** 可以是对象类型，因此能被查询、图表、agent 使用。

---

## 6. 反推出的 API / 接口表面

| 接口                                                          | 用途                              | 证据              | 备注                                 |
| ----------------------------------------------------------- | ------------------------------- | --------------- | ---------------------------------- |
| `GET /v2/ontologies`                                        | 列出本体                            | 公开 API 文档       | 读                                  |
| `GET /v2/ontologies/{ontology}/objectTypes`                 | 列出对象类型                          | 公开 API 文档       | 读                                  |
| `GET /v2/ontologies/{ontology}/objectTypes/{objectType}`    | 取对象类型                           | 公开 API 文档       | 返回 apiName、primaryKey、properties 等 |
| `GET /v2/ontologies/{ontology}/linkTypes`                   | 列出关系类型                          | 公开 API 文档       | 读                                  |
| `GET /v2/ontologies/{ontology}/actionTypes`                 | 列出动作类型                          | 公开 API 文档       | 读                                  |
| `GET /v2/ontologies/{ontology}/queryTypes`                  | 列出查询类型                          | 公开 API 文档       | 读                                  |
| `GET /v2/ontologies/{ontology}/objects/{objectType}`        | 列对象                             | 公开 API 文档       | 支持分页/过滤                            |
| `POST /v2/ontologies/{ontology}/actions/{actionType}/apply` | 执行动作                            | 公开文档/OSDK       | 具体路径以文档为准                          |
| OSDK `client(Employee).fetchPage()`                         | 查询对象                            | OSDK 文档         | 生成式客户端                             |
| OSDK `applyAction()`                                        | 执行动作                            | OSDK 文档         | 支持 validation/optimistic update    |
| OSDK subscriptions                                          | 实时订阅                            | OSDK v2.1       | WebSocket                          |
| OMCP tools                                                  | 把 object/action/query 暴露给 agent | Ontology MCP 文档 | OAuth + audit                      |
| Palantir MCP                                                | builder 侧修改 ontology 结构         | Palantir MCP 文档 | 不写数据                               |

### 6.1 一个重要的接口事实

公开 issue（`palantir/foundry-platform-python#318`）显示：**REST API 长期只支持 GET/LIST object types、action types、link types、query types，不支持创建**。要建本体，只能在 UI 里点。后来 MCP 补上了 create/update/delete 的能力。

这说明了三件事：

1. Palantir 的 authoring 长期是 **UI-first**，不是 API-first。
2. UI 逆向之所以有价值，是因为**很多能力只存在于 UI 的点击路径里**。
3. 2026 年 MCP 的补位，说明 Palantir 自己也在把 IDE 变成 agent 可调用的接口。

**对我们的启示**：从第一天就做 **API-first + schema-as-code**，把 UI 只当可视化层。这是我们可以正面超车的地方。

---

## 7. 从 UI 能推出 / 不能推出

| 能推出                 | 不能推出                    |
| ------------------- | ----------------------- |
| 对象、属性、关系、动作的名称和形状   | 事务边界和一致性模型              |
| 创建工作流的步骤和必填字段       | 幂等、重试、补偿的真实语义           |
| 动作的参数、规则、提交条件、副作用分类 | 副作用投递保证（至少一次/恰好一次）      |
| 权限模型表面（用户/组/提交条件）   | 权限继承、marking 传播、行级/列级细节 |
| 分支/提案/合并的流程         | 合并的冲突解决算法               |
| SDK/MCP 的投影方式       | 索引管道的延迟、失败模式、容量         |
| UI 的信息架构            | 内部服务边界、性能、成本            |
| 对象存储 v1/v2 的概念差异    | 多租户隔离的真实实现              |
| Marketplace 的资源打包方式 | FDE 的交付方法、组织流程          |

**一句话**：UI 给你**名词和语法**，不给**语义和运行时**。不要用 UI 逆向替代架构设计。

---

## 8. 对 ODP 的映射：复用 / 自研 / 不抄

| Palantir 模式                          | ODP 对应                      | 决策               | 说明                                    |
| ------------------------------------ | --------------------------- | ---------------- | ------------------------------------- |
| ObjectType / LinkType / ActionType   | L0 元模型                      | **直接采用语法**       | 用 YAML/JSON 定义，不用图库存元模型               |
| Property / ValueType / Interface     | L0/L1                       | **采用**           | 支持多态和共享属性                             |
| Action parameters + rules + criteria | Action Contract             | **采用并拆分**        | 确定性→OPA/CEL；过程性→Temporal；判断性→Agent    |
| Side effects                         | 事件/集成                       | **采用，但加 outbox** | 不直接写外部系统                              |
| Action Log                           | 审计/异常对象                     | **采用**           | 自动成为评测语料                              |
| Branch / Proposal / Merge            | Overlay + 晋升                | **采用概念，不做 fork** | `plan → blast radius → apply → proof` |
| Marketplace Product                  | L1 model pack               | **采用**           | 版本、依赖、安装、升级                           |
| OSDK / OMCP                          | MCP / REST 生成               | **采用**           | 一份 schema 多投影                         |
| Workshop / Quiver / Slate            | 低代码/BI/自定义应用                | **不抄**           | 用生成式视图 + 现有 BI                        |
| Object Storage v2                    | 对象索引/查询                     | **不抄实现**         | PostgreSQL + Iceberg + Trino；必要时 AGE  |
| 封闭模型格式                               | 可导出本体                       | **反向差异化**        | YAML/JSON/RDF 导出                      |
| 读时权限                                 | 提交时强校验                      | **反向差异化**        | 权限进 action 提交路径                       |
| 巨型 IDE                               | Schema-as-code + CLI + 轻 UI | **反向差异化**        | UI 只做控制面/审批/异常                        |

### 8.1 产品形态建议

不要做“Palantir 克隆”，做 **Palantir-shaped、agent-native、portable** 的产品：

- **入口**：MCP + CLI + 轻量 Web 控制台。
- **核心**：L0 元模型 + L1 行业包 + 控制面（权限、审批、审计、评测、回滚）。
- **UI**：只保留三类页面：
  1. 本体/模型浏览与 diff
  2. 审批与异常处理
  3. 评测与运行状态
- **不做**：低代码应用搭建、BI 画布、通用工作流设计器。

---

## 9. 合法“仿造”的策略

### 9.1 复制语法，不复制表达

- **可以**：学习对象/关系/动作的抽象、工作流步骤、信息架构、交互模式。
- **不要**：像素级复刻界面、复制图标/插图/文案/配色、使用 Palantir 商标或近似标识。
- **建议**：用 Blueprint（Apache-2.0）或自己的设计系统，做“同类工作流”，不做“同款界面”。

### 9.2 不做“兼容层”，做“迁移/导入”

- 不要声称与 Palantir API 兼容。
- 如果要做迁移，用客户授权的导出/官方 API，不靠 UI 抓包。
- 迁移工具是 legitimate 的服务生意，但需要客户授权和法务审查。

### 9.3 Clean room

- 一队人写“功能规格”，另一队人实现；中间不传代码、不传截图、不传受保护的表达。
- 记录所有公开来源（URL、日期、用途），形成 source log。
- 规格只描述“行为/输入/输出/约束”，不描述“具体视觉实现”。

### 9.4 专利

- Palantir 有大量本体/数据集成相关专利，例如 `US9589014B2`（Creating data in a data store using a dynamic ontology），涉及对象类型编辑器、对象类型 URI、base type、icon 等。
- **读专利是合法的**，而且信息密度高；但**实施权利要求**可能需要许可。
- 在正式商业化前，让专利律师做一次 freedom-to-operate（FTO）筛查，尤其是“动态本体”“对象类型编辑”“动作驱动写入”这些方向。
- 本文不是法律意见。

### 9.5 UI 版权

- 界面布局/交互模式通常被视为“想法/功能”，版权保护较弱；但具体的视觉表达（图标、插图、文案、排版、配色）受版权保护。
- 不要直接截取 Palantir 的界面做自己的产品；不要复制其设计资产。
- 如果要参考，做“低保真线框图 + 自己的视觉系统”。

---

## 10. 下一步：还能怎么深挖

### 10.1 我可以继续做的

1. **把本文变成 `palantir-primitives.yaml` + JSON Schema**：可直接作为 ODP 的 L0 草案。
2. **用 Blueprint 做一个轻量原型**：只复刻“对象类型编辑器 + 动作编辑器 + diff/审批”三条工作流，不复制视觉。
3. **做一份“Palantir vs ODP”能力矩阵**：逐项标注 adopt / adapt / avoid。
4. **读你提供的 10–20 张截图**：补全 UI 字段、默认值、交互细节。
5. **解析你有权限实例的 HAR（脱敏）**：产出真实端点地图和请求/响应 schema。
6. **做专利权利要求对照表**：需要律师参与，我可以先做技术映射。

### 10.2 我需要你提供的材料（按价值排序）

1. 公开 demo 视频链接 / 官方文档里你觉得最像“核心工作流”的页面。
2. 10–20 张关键界面截图（放到项目目录，我可以直接读）。
3. 你有权限的实例的 HAR（先脱敏：去掉 token、cookie、租户 ID、业务数据）。
4. 你想要的“仿造”边界：是学交互，还是要做迁移工具，还是要做竞品替代？

### 10.3 建议的下一步

先做 **`palantir-primitives.yaml` + JSON Schema**，用它和现有的 `odp-solution.md` 里的 L0 做 diff。这样我们不是“看完觉得有道理”，而是能直接判断：

- 哪些原语我们已经有；
- 哪些我们缺；
- 哪些 Palantir 有但我们不该要；
- 哪些我们可以做得更好（可导出、提交时权限、agent-first）。

---

## 11. 参考链接

### 官方文档

- Ontology 总览：<https://palantir.com/docs/foundry/ontology/overview>
- 创建对象类型：<https://palantir.com/docs/foundry/object-link-types/create-object-type>
- 对象类型总览：<https://palantir.com/docs/foundry/object-link-types/object-types-overview>
- 属性元数据：<https://palantir.com/docs/foundry/object-link-types/property-metadata>
- Ontology Manager：<https://palantir.com/docs/foundry/ontology-manager/overview>
- Action types 总览：<https://palantir.com/docs/foundry/action-types/overview>
- Action rules：<https://palantir.com/docs/foundry/action-types/rules>
- Action parameters：<https://palantir.com/docs/foundry/action-types/parameter-overview>
- Submission criteria：<https://palantir.com/docs/foundry/action-types/submission-criteria>
- Action permissions：<https://palantir.com/docs/foundry/action-types/permissions>
- Object Storage 总览：<https://palantir.com/docs/foundry/object-backend/overview>
- OSv1 → OSv2 迁移：<https://palantir.com/docs/foundry/object-backend/osv1-osv2-migration>
- Ontology branching：<https://palantir.com/docs/foundry/ontologies/branching-ontology>
- Ontology proposals：<https://palantir.com/docs/foundry/ontologies/review-ontology-proposals>
- OSDK 总览：<https://palantir.com/docs/foundry/ontology-sdk/overview>
- TypeScript OSDK subscriptions：<https://palantir.com/docs/foundry/ontology-sdk/typescript-subscriptions>
- Developer Console：<https://palantir.com/docs/foundry/developer-console/create-application>
- Ontology MCP：<https://palantir.com/docs/foundry/ontology-mcp/overview>
- Palantir MCP：<https://palantir.com/docs/foundry/palantir-mcp/overview>
- Workshop layouts：<https://palantir.com/docs/foundry/workshop/concepts-layouts>
- Workshop actions：<https://palantir.com/docs/foundry/workshop/actions-use>
- REST API v2 总览：<https://palantir.com/docs/foundry/api/v2/general/overview/introduction>
- Get Object Type v2：<https://www.palantir.com/docs/foundry/api/ontologies-v2-resources/object-types/get-object-type>

### 开源代码

- Blueprint（Apache-2.0）：<https://github.com/palantir/blueprint>
- OSDK TypeScript：<https://github.com/palantir/osdk-ts>
- Foundry Platform Python SDK：<https://github.com/palantir/foundry-platform-python>
- REST schema 写入 issue：<https://github.com/palantir/foundry-platform-python/issues/318>

### 专利

- US9589014B2：<https://patents.google.com/patent/US9589014B2/en>

---

## 附录 A：UI 逆向检查表

每次看一个新界面，按这个表填：

- [ ] 这个页面服务谁？（builder / operator / admin / agent）
- [ ] 它暴露了哪些原语？（object / link / action / parameter / rule / criterion / side effect）
- [ ] 哪些字段是必填？哪些是自动生成？
- [ ] 保存是 stage 还是 commit？有没有分支/提案？
- [ ] 保存后会不会触发 build/index？失败怎么提示？
- [ ] 有没有依赖/影响分析？能看到 downstream 吗？
- [ ] 权限在哪里配置？是读时还是写时？
- [ ] 这个能力有没有 API/MCP 对应？还是只能点 UI？
- [ ] 这个交互是“产品语法”还是“视觉表达”？
- [ ] 如果只抄语法，最小实现是什么？

## 附录 B：一句话判断

**如果一份 UI 逆向的产出是“截图 + 配色 + 布局”，那它只能做演示；如果产出是“原语 + 契约 + 依赖图 + 变更流程”，那它才能变成平台。**
