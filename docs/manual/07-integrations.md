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
| 通用 JDBC | Oracle / SQL Server 等标准 JDBC 驱动；`driver` + `url` + `secretRef`，表白名单；不新开裸 SQL 通道 |
| 通用 OData | 标准 OData v4 端点；`baseUrl` + `allowedHosts` + 实体白名单；`$select/$filter/$orderby/$top` 由平台生成 |

连接创建后先「测试连接」，凭据通过 `secretRef` 从环境变量解析，不明文存储/回显。

**私有化接入真系统（D5）**：JDBC/OData 是通用协议适配器，不是 SAP/Salesforce 原生语义连接器，也不做流式。连接配置形如：

```json
{
  "type": "jdbc",
  "config": {
    "driver": "oracle.jdbc.OracleDriver",
    "url": "jdbc:oracle:thin:@//erp.internal:1521/erp",
    "driverPath": "/opt/jdbc/ojdbc11.jar",
    "tables": ["ERP_REFUND"],
    "timeoutSeconds": 15
  },
  "secretRef": "ODP_JDBC_PASSWORD"
}
```

OData 连接用 `baseUrl`（http(s)）、`allowedHosts`（必须包含 baseUrl 主机）与 `tables`（EntitySet 白名单）。只有白名单内的表/实体可被剖析、同步或写回；列名来自剖析结果，所有 SELECT/UPDATE/INSERT 与 OData 查询参数均由平台生成并参数化，调用方不能传入裸 SQL 或任意 URL。真实 JDBC 需在私有化节点额外安装 `jaydebeapi` 与对应驱动 jar；缺依赖时测试连接返回明确错误。演示与 CI 可用 `"driver": "mock"`（或 OData 的 `"driver": "mock"`）配合 `fixture` 做确定性闭环，无需外部网络。

### 2. 数据集（Dataset）

从连接中圈定数据范围（表/端点/文件），平台剖析出 schema：列名、类型、空值率、基数、主键候选。

### 3. 字段映射（Mapping）

把数据集字段映射到对象类型属性，校验后保存。演示环境的制造业 pack 有一份现成映射（`discrete-manufacturing.demo-mapping.yaml`）可直接参考。

### 4. 同步（Sync）

- **手动同步**：立即拉一次。
- **调度同步**：cron 计划配置，job 队列单飞执行，失败自动重试（重试链路可见）。
- **同步运行页**：每次同步的行数、耗时、错误明细。点某次运行进入详情页，可看到映射名、模式、行数、耗时、逐行错误（含行号与原因），以及重试入口；行级错误也可从下面的 API 拉取成 CSV。失败运行同时汇总在 Settings · 同步健康（见 [09](./09-api-and-mcp.md#同步健康失败运行视图p1)）。

## API 入口

集成中心是后端最大的一组端点（21 个操作，均在租户范围），Web 工作台完全基于它们：

| 端点 | 说明 |
| --- | --- |
| `GET/POST /api/v1/tenants/{id}/connections` | 列出/创建连接；`POST .../connections/{connectionId}/test` 测试连通性 |
| `GET/POST /api/v1/tenants/{id}/datasets` | 列出/创建数据集；`POST .../datasets/{datasetId}/profile` 剖析字段与主键候选 |
| `GET/POST /api/v1/tenants/{id}/object-mappings` | 列出/创建映射；`GET/PUT .../object-mappings/{mappingId}` 查看详情/更新 |
| `POST .../object-mappings/{mappingId}/validate` | 校验映射 |
| `POST .../object-mappings/{mappingId}/preview` | 预览映射结果（不写对象） |
| `POST .../object-mappings/{mappingId}/sync` | 触发同步（支持 `mode` 与 `maxRows`） |
| `GET .../object-mappings/{mappingId}/runs` | 该映射的运行历史 |
| `GET /api/v1/tenants/{id}/lineage` | 血缘：connection → dataset → object type → action |
| `GET /api/v1/tenants/{id}/sync-runs/{runId}` | 单次运行详情 |
| `GET /api/v1/tenants/{id}/sync-runs/{runId}/errors` | 行级错误明细 |
| `GET /api/v1/tenants/{id}/sync-failures` | 全部失败运行；`POST .../sync-failures/{runId}/retry` 以原映射重试 |

凭据用 `secretRef` 引用，不明文回显；连接创建后先测试再剖析数据集，映射校验/预览通过后才同步。

## 实体解析与合并

多源同步容易产生"同一个供应商两条记录"。FDE 可在 pack 的 `spec.entityResolutions` 声明按哪些属性判定重复：

```yaml
spec:
  entityResolutions:
    - apiName: supplierDedupe
      displayName: 供应商去重
      objectType: Supplier
      matchKeys: [name]
      sourceProperty: sourceSystem
      strategy: sourcePriority
      sourcePriority: [ERP, MES]
      confidenceFields: [status]
      confidenceThreshold: 0.8
      goldenFields: [leadTimeDays]
      autoMerge: true
```

- `strategy: manual` 时由人工裁决；`sourcePriority` 时按 `sourcePriority` 数组顺序选高优先级来源为 survivor（同优先级取字段更完整者，再按主键排序）。
- `confidenceFields` 列出参与打分的字段；`confidenceWeights` 可逐字段设置权重（默认 1.0），字段得分 = 权重 × 与该组 survivor 取值一致的成员占比，按权重加权平均。`sourcePriorityBonus` 在 survivor 来自最高优先级来源时追加（0–1，封顶 1.0）。`confidenceThreshold`（默认 0.8）决定自动合并门槛。调查结果的 `confidenceDetails` 逐字段给出 `field` / `weight` / `agreement` / `expected`，可解释分数来源。`goldenFields` 从按优先级排序的成员中逐字段取第一个非空值写入 survivor，写 `entity.golden_record` 审计（含 before/after 与 revision 递增）。
- `GET /api/v1/projects/{id}/entity-resolution` 列出规则；`GET .../{name}/duplicates` 返回按 matchKeys 分组的重复对象，含来源、完整度、`suggestedSurvivor`、`confidence` 与 `goldenRecord`。
- `POST .../{name}/merge` 由 owner/admin 指定 `survivor` 与 `duplicates`（`survivor` 可省略，改由来源优先级自动选）：其余对象走既有软归档路径（幂等键 `merge:<rule>:<survivor>:<pk>`），并写 `entity.resolved` 审计。合并不物理删除，误合可通过归档恢复撤销。
- `POST .../{name}/auto-merge` 对 `autoMerge: true` 的规则批量裁决置信度达标的组；worker 每 30 秒巡检一次。自动合并写 `entity.auto_merged` 审计（含 survivor、confidence、strategy），同样可经归档恢复撤销。

## CDC 变更流与文件/对象存储连接器

**CDC changelog**：在数据集配置里声明 `cdc`，把带序列表的变更流折叠成每个主键的当前状态（保留序号最大的一条）：

```json
{
  "cdc": {
    "primaryKey": "event_id",
    "orderColumn": "sequence",
    "deleteColumn": "op",
    "deleteValues": ["D", "DELETE"]
  }
}
```

`orderColumn` 默认取映射的 watermark 列；删除事件被转成 tombstone，走既有增量同步的软删除链路。CDC 映射必须声明 `tombstoneColumn`，否则校验返回 `CDC_TOMBSTONE_REQUIRED`。PostgreSQL 源会把 `deleteColumn` 加入读取列；REST/CSV 源在内存中折叠。

**文件系统连接器**：CSV 连接的 `physicalRef` 支持 glob（如 `part-*.csv`），按文件名排序后合并读取，且限制在 `basePath` 内；`../` 与绝对路径仍被拒绝。

**对象存储（HTTP）**：REST 连接指向对象存储的 HTTPS 公开/签名 URL 即可；数据集配置 `format: "csv"` 或 `"jsonl"` 时，服务端直接解析文本，不再要求 JSON `recordsPath`；`watermarkParam` 继续用于增量拉取。全部读取有 50 MB 上限。

## 数据质量评估

FDE 可在 pack 的 `spec.qualityRules` 声明规则（必填、枚举、正则、区间、唯一，带 error/warning 严重级别），发布后调用 `GET /api/v1/projects/{id}/quality?limit=...` 对活动对象做只读扫描，得到每条规则的违规数与样例主键。这套检查与对象写入时的基础类型校验互补：写入拦截非法值，质量评估发现**已经进入系统的脏数据**（例如历史 CSV 导入的遗留值），便于在实施阶段清理。

## 数据血缘（Lineage）

血缘视图回答「这个对象类型的字段是从哪来的」：connection → dataset → object type → action 的完整链路，Web 可查。

## 写回（Writeback）

平台不只读数据，还能写回去。动作副作用支持 **PostgreSQL 写回连接器**：`insert/update/upsert/CALL`，把审批结果、状态变更写回外部系统的表（演示 ERP 就是这么搭建的）；同样支持 **`jdbc` / `odata` 通用写回**：在动作 side effect 中声明 `type: jdbc|odata`、`connection`、`table`、`keys`、`values`，仅能写白名单表、由平台生成参数化 upsert（OData 为 PATCH/POST），没有裸写通道。投递状态、影响行数、外部确认在执行详情页可见（见 [05](./05-actions-governance.md)）；失败事件进入 outbox 重试/DLQ，可从执行详情或「同步健康」重放。

端到端验收可用 `tests/test_protocol_integration_pg.py`：mock JDBC 连接 → 剖析 → 映射 → 增量同步 → 血缘 → OData 写回投递，全程无需真外部系统。

## 演示环境的四源数据

制造业演示内置 ERP/MES/CRM/HRM 四个确定性数据源（21 万对象、逐字节可复现），`make demo-seed` 一键导入。这个环境的价值：不需要先接入真实 ERP，就能完整体验映射、同步、血缘、写回、审批全流程。

下一章：[08 认证与组织](./08-auth-and-org.md)。
