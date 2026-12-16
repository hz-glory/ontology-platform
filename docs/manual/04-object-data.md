# 04 · 对象数据

对象（Object）是本体的数据实例。本章介绍对象浏览器、对象详情、搜索与分面、批量动作、CSV 导入与保存视图。

对象读取（列表与详情）在原始 `data` 之外附带 `displayValues`：由属性元数据与值类型生成的展示提示，`text` 是直接可显示的字符串（单位后缀、`decimal:N`、`percent`、`currency:XXX`、金额结构 `{amount,currency}`），`tone` 来自受限 CEL 求值的 `conditionalFormatting`（`neutral/success/warning/danger`）。对象详情页优先显示 `displayValues.text`，并在属性标题旁显示 tone 徽标与「派生」标记。CSV 导出仍使用原始值，不受格式化影响。

## 对象浏览器

**Ontology · 数据**：左侧对象类型列表，右侧该类型的实例表格。支持全文搜索、分页、排序：

![对象浏览器](./images/09-ontology-data.png)

- **搜索**：标题/主键/文本属性匹配（词级 tsvector 索引 + 中文 bigram 分词），带相关度排序，`*` 通配符自动转义。详见下文「搜索如何工作」。
- **分面**：最多 3 个属性同时分面计数，可与筛选/搜索叠加，快速定位数据分布。支持三种分面：
  - **标量分面**：枚举/布尔等逐值分组（如 Status：completed 9600 / released 5085…）。
  - **区间分面**：数值属性自动分成 4 个等宽区间（如 Planned quantity 5–18.75 / 18.75–32.5…），点击整段过滤（生成 ≥ 下界 + ≤ 上界两个筛选）。
  - **多值分面**：数组属性按元素计数（如供应商的 Capabilities：oem 3 / qa 2 / odm 1），一行数据可贡献多个值。
- **保存视图**：常用筛选组合保存为项目级视图（带 ETag/revision），团队成员可复用。

区间分面（Work order 的 Planned quantity / Completed quantity 自动分桶，带「区间」徽标）：

![区间分面](./images/25-facet-range-buckets.png)

多值分面（Supplier 的 Capabilities 按元素计数，带「多值」徽标）：

![多值分面](./images/26-facet-array.png)

## 对象附件（文件与媒体）

对象可挂附件：质检照片、图纸、供应商证书、验收单等。API 提供 `GET/POST /api/v1/projects/{id}/objects/{type}/{primaryKey}/attachments`（列表 / 上传）与 `GET/DELETE /api/v1/projects/{id}/attachments/{attachmentId}`（下载 / 删除）。下载端点支持 `?inline=1`，用于浏览器内预览；不带该参数时返回 `Content-Disposition: attachment` 强制下载。上传要求 operator+ 角色，下载/预览对所有成员开放；文件存于服务端的 `ATTACHMENT_STORAGE_DIR`（默认 `var/attachments`，按租户/项目分目录），默认单文件上限 20 MB，仅允许常见图片 / PDF / 文本类型。每次上传写 `attachment.uploaded` 审计（含 SHA-256 摘要），删除即时移除文件与元数据。

**Web 界面**：打开任意对象详情页，右侧栏「附件与证据」面板即为附件的完整操作入口——选择文件即上传，图片显示缩略图，图片与 PDF 可点击「预览」在模态框中查看，所有附件均可「下载」；operator+ 角色额外显示「删除」（带二次确认）。界面通过 BFF 代理 `/api/backend/...` 调用附件 API，令牌不进入浏览器 JS。生产环境按会话角色隐藏上传/删除入口；开发模式保留入口并由 API 执行角色校验。

![对象附件面板](./images/80-object-attachments.png)

附件与对象一起被租户边界与角色门约束；它们不改变对象本体数据，但可作为质量/审计证据在调查时引用。

## 事件时间线

对象详情页的时间线由 `GET /api/v1/projects/{id}/objects/{type}/{primaryKey}/timeline` 提供：沿关系一跳读取关联对象，挑出带时间戳字段者（如 `requestedAt`、`decidedAt`、`createdAt`），按时间倒序展示关系类型、方向与对象引用。支持 `from` / `to` 范围与 `limit`。它回答"这个订单/批次发生过什么"，与审计中心（谁改了记录）互补。

## 对象详情

点击任一对象进入详情页，右侧（或下方）展示**关联关系**（出入边）：采购单关联的供应商、产品、生产订单等一跳可达：

![对象详情](./images/10-object-detail.png)

- **版本（revision）**：每次写操作版本 +1，配合审计事件可追溯谁在什么时候改了什么。
- **动作入口**：详情页直接选择该类型可执行的动作，先预览后提交（见 [05](./05-actions-governance.md)）。
- **手动编辑**：对允许编辑的类型，可在表单中修改属性（字段校验与发布 schema 一致）。

### 手工新建与编辑对象

对象列表右上角「新建 {类型}」打开表单页；详情页「编辑」打开同样的表单并预填当前值。表单字段由**已发布本体**生成：`projections.form=false` 的属性不渲染，必填/枚举/日期/shared 类型按 schema 校验，复杂值（如金额 `{"amount","currency"}`）用 JSON 文本框输入。提交等价于一次系统数据录入动作，自动生成 `Idempotency-Key`；编辑携带页面读取到的 revision，冲突时提示重新加载而不是自动合并。`high` / `critical` 风险类型默认隐藏 Web 写入口，请通过业务动作或 REST 维护。

![手工新建对象](./images/77-new-object-form.png)

**API**：`POST /api/v1/projects/{id}/objects/{type}`（带 `Idempotency-Key`）、`PATCH /api/v1/projects/{id}/objects/{type}/{primaryKey}`（带 `If-Match`）、`DELETE .../{primaryKey}`（归档）、`POST .../{primaryKey}/restore`（恢复）。保存视图（Object Set）走 `GET/POST /api/v1/projects/{id}/object-sets` 与 `GET .../object-sets/{setId}/run`；聚合统计走 `POST /api/v1/projects/{id}/objects/{type}/aggregate`。

### 评论与行内编辑（D6）

详情页「评论与行内编辑」面板提供两种轻量协作：

- **异步评论**：写一段说明，用 `@显示名` 提及同租户成员（按活跃成员匹配，支持显示名/邮箱前缀/用户 ID）；提及写入通知中心，评论写入对象审计，不实时协同、不改对象数据。列表可按对象批量取评论数（`POST .../objects/{type}/comment-counts`），用于收件箱/列表角标。
- **行内编辑**：页面只展示 FDE 已发布的 `modifyObject` 动作（例如 `EditDefectDescription`）。保存时调用 `POST .../objects/{type}/{key}/inline-edit`，由后端校验该动作只修改当前对象类型的目标属性，再委托 `ActionService.execute` 走参数校验、权限、审批、幂等、审计与 outbox——**没有裸 PATCH 写入口**。同幂等键重放返回原执行；换值重放返回冲突。

![对象评论与行内编辑](./images/99-object-comments-inline-edit.png)

**API**：`GET/POST /api/v1/projects/{id}/objects/{type}/{key}/comments`、`POST .../objects/{type}/comment-counts`、`POST .../objects/{type}/{key}/inline-edit`。

### 历史快照与回放（D8）

对象每次写入的审计都带完整的 before/after 快照与 revision。「历史快照与回放」面板按 revision 列出这些快照，点选任一时点即可查看当时的字段值，并与当前态做字段级 diff；也可按时间戳查询（`at`），或导出 JSON/CSV。回放是**只读**的：不写对象、不写审计、不产生新版本；历史数据同样按当前主体执行字段脱敏与对象级 CBAC，隐藏对象不会通过历史接口暴露。

![对象历史快照与回放](./images/100-object-history-replay.png)

**API**：`GET /api/v1/projects/{id}/objects/{type}/{key}/history`、`GET .../history/snapshot?revision=<n>&at=<iso>`、`GET .../history/export?format=json|csv`。

## 批量动作

对象浏览器支持多选后批量执行同一动作。勾选表格左侧复选框（表头可全选当前页），工具栏会出现「已选 N 个对象」：

![批量动作](./images/32-batch-actions.png)

- 动作下拉只列出「以该对象类型为目标、带单一 objectRef 参数」的动作；共享参数（如 New status）只填一次。
- 每个对象生成**独立执行记录**：各自的审批、审计事件、副作用与幂等键，互不影响。
- 提交后顶部汇总成功/失败，并列出每个对象的执行链接；单个对象失败（如规则不满足）不会中断其余对象：

![批量执行结果](./images/33-batch-result.png)

- 单次最多 50 个对象（自动去重）；同一批重复提交（同一 Idempotency-Key）返回原结果，不会重复执行。全局动作（没有对象目标）不支持批量。API 用法见 [05 · 批量执行](./05-actions-governance.md#批量执行对象批量动作)。

## 数据从哪来

对象数据有三个来源：

| 来源 | 方式 | 章节 |
| --- | --- | --- |
| 集成同步 | 外部系统字段映射 → 定时/手动同步 | [07](./07-integrations.md) |
| CSV 导入 | 上传 CSV → 列映射 → 预览 → 异步导入并自动物化关系 | 见下文 |
| 手工录入 | 对象详情表单逐条编辑 | 本章 |

## CSV 导入

**Ontology · 导入** 提供完整的 Web 向导，也可以从对象数据页右上角的「导入 CSV」直接进入。CSV 使用 UTF-8 编码、首行为列名；平台按 API 名/显示名自动建议列映射。

![CSV 导入向导](./images/36-import-wizard.png)

1. **对象类型与文件**：选择目标类型并上传 CSV。页面会显示目标类型的主键、标题键与可映射属性数。
2. **字段映射**：逐列选择目标属性，或保留「忽略此列」。必填属性带 `*`；可点「使用建议映射」，修改后「应用映射并重新校验」。
3. **预览前 10 行**：使用与真实导入相同的校验规则（类型、枚举、必填、主键等）。有问题的单元格标红，悬停或下方列表给出错误代码与说明。
4. **写入模式**：`insert` 在主键冲突时该行失败；`upsert` 已存在则更新。勾选「物化关系」会把映射为 objectRef 的列写成对象链接。
5. **提交**：创建异步任务并跳转任务详情；列表支持按状态筛选，详情页在任务未结束时每 3 秒自动刷新。

![导入任务详情](./images/37-import-job-detail.png)

- **状态**：`queued`（等待 worker）→ `running` → `succeeded` / `partial`（部分行失败）/ `failed` / `cancelled`。
- **进度与统计**：总行数、已处理、新建、更新、失败、关系创建/错误；可随时取消（已完成的行保留）。
- **错误 CSV**：`line_number,row_number,column,property,code,message,raw_value`，只包含失败行。修正后重新导入即可，建议使用 `upsert` 避免重复。
- **限制与保留**：默认单文件上限 100 MB / 10 万行；上传文件在任务结束后保留 7 天，便于排错后重跑。

**REST API**：向导调用的就是同一组端点，适合自动化或大文件脚本：

1. `POST .../imports/preview`（multipart：`file`、`objectType`、可选 `mapping`）返回列、建议映射与前 10 行校验。
2. `POST .../imports`（multipart：`file`、`objectType`、`mapping`、`mode`、`materializeLinks`）创建异步任务。
3. `GET .../imports/{id}` 查进度与逐行错误；`POST .../imports/{id}/cancel` 取消；`GET .../imports/{id}/errors.csv` 下载错误行。

## CSV 导出

对象数据页右上角的**导出 CSV** 按当前视图下载全部匹配对象，不受分页限制：

![按当前筛选导出 CSV](./images/44-object-export.png)

- **与当前列配置一致**：导出列 = 主键 + 标题（标题键不同于主键时）+「配置列」面板选中的列（最多 5 列）+ `updatedAt`。列顺序与表格一致；复杂值以 JSON 字符串落盘。
- **与当前查询一致**：搜索词 `q`、筛选 `filter`、排序 `sort` 全部透传，导出的是当前筛选下的完整结果，而非当前页。
- **流式响应**：后端按 500 行一批从数据库游标产出，每积满 64 KB 刷出一块；Web 代理对 `text/csv` 直接透传响应流，不整体缓冲。实测 2 万行对象约 1.9 MB / 4 秒完成下载。
- **权限一致**：导出复用对象列表的同一套角色与项目门禁；未知列返回 400 `INVALID_FILTER`，跨项目仍是 404。
- **同一套下载通道**：对象导出、审计导出（[08](./08-auth-and-org.md#审计中心)）与导入错误 CSV 都走 `/api/backend` 代理，链接由同一个 helper 生成，浏览器 token 始终留在 httpOnly Cookie 中。

**REST API**：`GET /api/v1/projects/{project_id}/objects/{object_type}/export.csv?q=...&filter=...&sort=...&cols=...`。`cols` 为逗号分隔的属性 API 名；省略时回退到 schema 中的前 5 个非派生简单属性。显式指定派生属性列时导出的是其计算值（见 [03](./03-ontology-modeling.md) 的值类型与派生属性小节）。

**派生属性可筛选/排序**：由数值属性与算术运算构成的派生属性可直接出现在 `filter` / `sort` 中（如 `filter=queryWeeks:gte:3`、`sort=queryWeeks:desc`）；使用函数等复杂语法的派生属性仍可读取与导出，但不能筛选/排序/分面/聚合。可编译的派生属性也可用于分面与聚合。`derived.aggregate` 形式的跨关系聚合在详情与列表可见，但不能筛选/排序/分面/聚合，也不参与 CSV 导出（见 [03](./03-ontology-modeling.md)）。

## 点击分面之后

点击一个分面值（区间/多值/标量都一样）会把该条件追加到筛选列表并收窄结果；分面本身会基于新筛选重新计算——这就是分面导航（faceted navigation）：每点一次，剩下的选项都是「与当前选择兼容」的分布：

![区间过滤后](./images/27-facet-range-filtered.png)

上图中过滤了 Planned quantity ∈ [46.25, 60] 后：对象数从 20000 收窄到 1044，区间分面自动按子集重新分桶（47–50.25 / 50.25–53.5…），点「清除本属性」一次撤销该属性的全部筛选。

## 全局搜索（跨类型）

**Ontology · 搜索** 提供一次输入跨类型检索：对象实例（按当前角色可见性）+ 已发布的对象类型、动作类型、关系类型定义。结果按对象/类型分组，点击对象直达详情，点击类型跳到对应目录；`?q=` 可带搜索词直接打开。

![全局搜索](./images/58-global-search.png)

**API**：`GET /api/v1/projects/{id}/search?q=<关键词>&limit=50`，响应含 `objects` / `objectTypes` / `actionTypes` / `linkTypes` 四组命中及每项的可跳转标识（对象含 `objectType` + `primaryKey`）。对象实例搜索复用各类型的 tsvector 全文索引，与单类型数据页搜索行为一致。

## 搜索如何工作

中文搜索走 bigram 词级匹配：在数据页搜索框输入「划伤」，1211 条 Defect（21 万对象库）毫秒级返回，分面计数随搜索联动：

![中文搜索](./images/28-search-cjk.png)

对象搜索由三层组成：

1. **词级匹配（tsvector 索引）**：对象写入时把「标题 + 主键 + 可搜索文本属性」分词后写入 `search_vector`，查询按词命中，走 GIN 索引，10 万级对象仍是毫秒级。
   - 英文按词分词，支持前缀（搜 `NEE` 命中 `NEEDLE`）。
   - **中文按 bigram（二字片段）分词**：连续中文查询等价子串匹配（搜「表面划伤」只命中包含该连续子串的对象）；空格分词则按词召回（搜「划伤 表面」命中同时含两个词的对象，词序无关）。
2. **标题/主键子串回退**：纯通配符/标点查询（如 `50%`）退回标题/主键 ILIKE 匹配，`%`/`_` 自动转义。
3. **相关度排序**：标题/主键精确匹配 → 前缀 → 包含 → 仅属性，同分按更新时间倒序。

**搜索范围配置**：属性可在本体包里用 `projections.search: false` 显式退出搜索——该属性的值不再参与词级匹配（敏感与派生属性默认排除，不受此开关影响）：

```yaml
properties:
  - apiName: internalNote
    displayName: Internal note
    dataType: { type: string }
    projections:
      search: false
```

注意语义边界：词级匹配按「词/二字片段」命中，属性值中间的跨词子串（如搜 `eedle` 命中 `NEEDLE` 属性值）不再支持——这类查询请用标题/主键（有子串回退）或完整词。

## 搜索与分面的技术边界

- 分面限 3 个属性；struct/objectRef 等复杂类型、敏感与派生属性不参与分面。
- 区间分面的区间边界跟随当前数据分布（min–max 均分 4 桶），筛选变化后边界会变。
- 数值/区间筛选算子：eq / neq / in / gt / gte（≥）/ lt / lte（≤）；数组属性支持 eq / neq / in（按元素匹配）。
- 中文分词是应用层 bigram（无需 zhparser 扩展）；跨词转述召回请用语义检索（见 06 章）。

## 归档对象的恢复（P1）

归档是软删除，记录并未物理消失。对象列表右上角提供「显示已归档 / 隐藏已归档」开关：打开后列表同时展示当前与已归档对象，已归档行带「已归档」标记与「恢复」按钮，且不会被批量动作选中。

恢复由 `POST /api/v1/projects/{projectId}/objects/{objectType}/{primaryKey}/restore` 完成，仍需 `If-Match`（归档记录的 revision）与 `Idempotency-Key`、owner/admin 角色；恢复会保留原记录 id 与数据，仅清除 `deletedAt` 并递增 revision，同时追加 `object.restored` 审计与 outbox 事件。若已有同主键的活动对象存在，恢复返回 409 `OBJECT_RESTORE_CONFLICT`，需先归档或改名现有对象。

![归档对象恢复](./images/70-archived-object-restore.png)

下一章：[05 动作与治理](./05-actions-governance.md)。
