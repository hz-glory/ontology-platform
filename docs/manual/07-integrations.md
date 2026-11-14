# 07 · 集成中心

集成中心把外部系统（ERP/MES/CRM/HRM/任意 REST/CSV 文件）的数据接入本体：连接 → 数据集 → 字段映射 → 同步 → 血缘。这是实施一个客户项目的第一步。

## 集成总览

**Ontology · 集成**：连接、数据集、同步运行、血缘一屏总览：

![集成中心](./images/15-integrations.png)

## 四步接入

### 1. 连接（Connection）

支持的数据源类型：

| 类型 | 说明 |
| --- | --- |
| PostgreSQL 直连 | 库表即数据集，支持写回（见下文） |
| REST/JSON API | 配置 recordsPath 剖析响应结构，支持全量/增量 + watermark |
| CSV / 文件 | 服务端路径安全校验，剖析空值率/基数/主键建议 |

连接创建后先「测试连接」，凭据加密存储。

### 2. 数据集（Dataset）

从连接中圈定数据范围（表/端点/文件），平台剖析出 schema：列名、类型、空值率、基数、主键候选。

### 3. 字段映射（Mapping）

把数据集字段映射到对象类型属性，校验后保存。演示环境的制造业 pack 有一份现成映射（`discrete-manufacturing.demo-mapping.yaml`）可直接参考。

### 4. 同步（Sync）

- **手动同步**：立即拉一次。
- **调度同步**：cron 计划配置，job 队列单飞执行，失败自动重试（重试链路可见）。
- **同步运行页**：每次同步的行数、耗时、错误明细。

## 数据血缘（Lineage）

血缘视图回答「这个对象类型的字段是从哪来的」：connection → dataset → object type → action 的完整链路，Web 可查。

## 写回（Writeback）

平台不只读数据，还能写回去。动作副作用支持 **PostgreSQL 写回连接器**：`insert/update/upsert/CALL`，把审批结果、状态变更写回外部系统的表（演示 ERP 就是这么搭建的）。投递状态、影响行数、外部确认在执行详情页可见（见 [05](./05-actions-governance.md)）。

## 演示环境的四源数据

制造业演示内置 ERP/MES/CRM/HRM 四个确定性数据源（21 万对象、逐字节可复现），`make demo-seed` 一键导入。这个环境的价值：不需要先接入真实 ERP，就能完整体验映射、同步、血缘、写回、审批全流程。

下一章：[08 认证与组织](./08-auth-and-org.md)。
