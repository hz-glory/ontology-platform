# 01 · 平台概述

## ODP Core 是什么

ODP Core（Ontology Delivery Platform）是一个**本体驱动的业务运营平台**：把企业的数据、语义与行动统一到一层「本体」上，让业务系统不再各自为政。

一句话理解三层价值：

1. **语义层**：把分散在 ERP/MES/CRM/HRM 里的数据，映射成统一的业务概念（客户、订单、批次、供应商……）。
2. **行动层**：业务不只「看」数据，而是在对象上「执行动作」——审批采购单、隔离问题批次、调整生产计划。
3. **治理层**：每个动作自带契约——谁能执行、要不要审批、风险多高、写了什么数据、如何补偿、审计在哪。

## 核心概念

| 概念 | 说明 | 例子 |
| --- | --- | --- |
| **对象类型（Object Type）** | 业务名词的定义，含属性、主键、标题规则 | `PurchaseOrder`（采购单） |
| **对象（Object）** | 对象类型的一个实例，有版本（revision）与生命周期 | `PO-00800` |
| **关系类型（Link Type）** | 两个对象类型之间的业务关系 | 采购单 ↔ 供应商 |
| **动作类型（Action Type）** | 对对象执行的原子操作契约：参数、提交条件、规则、副作用、权限、治理 | `QuarantineBatch`（隔离批次） |
| **执行（Execution）** | 动作的一次真实运行，带审计、幂等键、状态机 | 一次隔离批次的申请 |
| **审批（Approval）** | 高风险动作的前置人工网关：法定人数、角色、超时 | `finance-approver` 批准退款 |
| **副作用（Side Effect）** | 动作对外部系统的写回，经 outbox 可靠投递 | 把审批结果写回 ERP 表 |

## 工作台与导航

登录后不会落到空白页：系统记住你上次打开的项目，直接回到**项目工作台**；首次登录先进入**租户工作台**选择项目。

- **租户工作台**（`/w/{tenant}`）：项目卡片、跨项目待审批、最近动作、成员与治理入口。
- **项目工作台**（`/w/{tenant}/p/{project}`）：对象/动作/待审批/版本四项指标 + 八个快速入口 + 最近执行 + 本体状态。
- **顶部切换器**：租户与项目下拉，切换即跳转；右侧常驻「待审批 N」徽标与设置入口。
- **面包屑**：`ODP Core / 租户 / 项目` 均可点击，不再出现 404。
- **Ontology 工作台页签**：概览 / 搜索 / 图谱 / 数据 / **视图** / **探索** / **自动化** / 导入 / 指标 / 集成 / 对象类型 / 关系 / 动作 / 执行日志 / 行动分析 / AI 建模 / 设计 / 编辑 / 版本 / 待发布提案 / 模型与用量 / 评测。「视图」是 FDE 随本体发布的客户日常页面入口；页签随项目权限动态可见。

![租户工作台](./images/34-tenant-home.png)

![项目工作台](./images/35-project-home.png)

## 架构总览

```mermaid
flowchart LR
    subgraph Sources[外部系统]
        ERP[ERP]
        MES[MES]
        CRM[CRM]
        HRM[HRM]
    end

    subgraph Platform[ODP Core]
        INT[集成中心<br/>连接 · 数据集 · 映射 · 调度]
        ONT[本体运行时<br/>对象类型 · 关系类型 · 动作类型]
        DATA[对象数据<br/>实例 · 链接 · 搜索 · 分面]
        ACT[动作运行时<br/>预览 · 执行 · 审批 · outbox]
        AGENT[Agent 运行时<br/>Copilot · MCP · 护栏 · 评测]
        APP[业务应用<br/>控制塔 · 运营指标 · 质量 · 风险 · 订单 360]
        GOV[治理<br/>认证 · 租户 · 角色/组 · 审计]
    end

    ERP --> INT
    MES --> INT
    CRM --> INT
    HRM --> INT
    INT --> ONT
    ONT --> DATA
    DATA --> APP
    ONT --> ACT
    ACT -->|写回| ERP
    AGENT --> ACT
    AGENT --> DATA
    GOV --- Platform
```

- **数据进来**：集成中心把外部系统数据集映射到对象类型（第 07 章）。
- **语义定义**：本体设计器声明对象/关系/动作类型并发布（第 03 章）。
- **数据使用**：对象浏览器、搜索分面、业务分析页（第 04、06 章）。
- **业务发生**：动作执行 + 审批 + 写回（第 05 章）。
- **智能助手**：Copilot 用同一套本体回答问题、发起动作提案（第 06 章）。
- **安全底座**：认证、租户隔离、角色/组权限贯穿所有入口（第 08 章）。

## 动作即契约（Action-as-a-Contract）

这是平台最重要的设计决定。一个动作在**发布前**就声明了全部治理要素：

```yaml
apiName: QuarantineBatch
governance:
  riskTier: high            # 风险等级：low / medium / high / critical
  autonomy:
    requiresHumanApproval: true
    approval:
      roles: [admin]        # 谁可以审批
      quorum: 1             # 几票生效
      timeout: PT24H        # 超时自动失效
permissions:
  execute:
    roles: [operator]       # 谁可以发起
rules:
  - type: modifyObject      # 通过后改什么
    object: "$batch"
    assignments:
      status: quarantined
effects:
  - type: outbox            # 之后写回哪里
    delivery: postgres-writeback
```

平台据此在运行时强制执行：无权限 → 拒绝；高风险 → 必须审批；申请人自批 → `SELF_APPROVAL_FORBIDDEN`；写外部系统 → outbox 重试 + 死信可重放；全过程 → 审计事件可追溯。

## 部署形态

- **开发/演示**：`./scripts/dev.sh` 一键拉起 API（:8000）、MCP（:8001）、Web（:3000）+ 本地 PostgreSQL。
- **生产**：容器化部署（compose 已内置 demo profile），认证切 `AUTH_MODE=jwt`，禁用开发上下文。
- **规模参考**：演示库 21 万对象，列表 p95 ≈ 48ms、聚合 p95 ≈ 457ms（`make bench` 门禁持续回归）。

下一章：[02 快速开始](./02-quickstart.md)。
