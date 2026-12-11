# 10 · 角色工作手册

前九章按**功能**组织；本章按**你是谁**组织。每个角色一节：你的第一天怎么开始、常用入口在哪、哪些事能做、哪些事被谁挡住（以及看到 403 时意味着什么）。

## 快速定位

| 你是谁 | 平台角色 | 你的核心动作 | 去哪 |
| --- | --- | --- | --- |
| 在平台上干活的人 | operator | 浏览数据、执行动作、盯审批 | [§ 业务操作员](#业务操作员operator) |
| 把业务装进本体的人 | builder | 建模型、导数据、调映射 | [§ 建模者与数据团队](#建模者与数据团队builder) |
| 管组织的人 | owner / admin | 成员、组、项目、授权、API Key | [§ 管理员](#管理员owneradmin) |
| 只看不动的人 | viewer / auditor | 浏览、审计、导出报告 | [§ 只读观察者](#只读观察者viewerauditor) |
| 外部驻场工程师 | fde_support（授权） | 限时限权的项目支持 | [§ 外部 FDE 工程师](#外部-fde-工程师fde_support) |
| 写程序对接的人 | API Key / MCP | 程序化读写、Agent 集成 | [§ API 与集成开发者](#api-与集成开发者) |

> 角色由管理员在 **Settings → 成员** 分配，变更即时生效并写审计（见 [08](./08-auth-and-org.md)）。动作级权限还可以绑定**组**，比如只有 `finance-approver` 组能审批退款——角色够高但不在组里，照样会被挡。

## 业务操作员（operator）

**你的一天**：登录 → 「Ontology · 数据」找到自己负责的对象 → 详情页发起动作 → 高风险动作等审批结果 → 执行日志确认。

- **看数据**：对象浏览器支持搜索、分面过滤、保存视图（[04](./04-object-data.md)）。常用筛选组合可保存为**项目级视图**（团队成员可复用），不用每次重新点。
- **导数据**：对象列表右上角的**导出 CSV** 按当前搜索/筛选/排序与列配置下载全部匹配对象（不限于当前页），后端流式产出，2 万行也能直接下载（[04](./04-object-data.md#csv-导出)）。
- **账号安全**：Settings → 我的账号可自助改密码、开启 TOTP MFA（验证码 + 一次性恢复码）、绑定 OIDC 身份；开启 MFA 后登录需先输密码再输验证码（[08](./08-auth-and-org.md#账号安全密码mfa-与-oidc-绑定)）。
- **跑动作**：在对象详情页选动作 → 先**预览**（看规则、副作用、警告，不落数据）→ 提交（[05](./05-actions-governance.md)）。普通动作立即执行；高风险动作进审批箱，等人批。同类动作要批量处理多个对象时，可用批量 API（`POST /actions/{type}/batch`，每个对象独立执行与审计，[05](./05-actions-governance.md#批量执行对象批量动作)）。
- **等审批**：审批箱里能看到你提交的项——风险等级、预计到期、已投几票。**申请人不能批准自己的高风险动作**（SELF_APPROVAL_FORBIDDEN）；如果超时窗口到了还没人批，系统会自动取消并写审计，你需要重新提交。

**你会遇到的拦截**：

| 现象 | 意味着什么 | 怎么办 |
| --- | --- | --- |
| 403 `ACTION_PERMISSION_DENIED` | 动作声明了 `permissions.execute.groups`，你不在组里 | 请管理员把你加进所需组（错误信息会列出所需组与你所在的组） |
| 403 `FORBIDDEN` | 角色不够（如 operator 试图发布本体、改草稿） | 发布/建模需要 builder 及以上；找建模者或管理员 |
| 409 `PROJECT_ARCHIVED` | 项目已归档 | 找管理员恢复项目 |

## 建模者与数据团队（builder）

**你的核心循环**：改草稿 → diff 对比 → 请 owner/admin 发布 → 导数据 → 配映射同步。

- **建模**：YAML 编辑器与可视化表单设计器双轨（[03](./03-ontology-modeling.md)）。你可以在草稿里随意试错——只有**发布**才影响运行时，而发布是 owner/admin 的按钮。
- **导数据**：CSV 导入向导（上传 → 对象类型 → 字段映射 → 预览 → 异步任务 → 进度/错误 CSV）已在 Web 交付，入口在项目「导入」；导出的对象 CSV 与错误 CSV 共用同一套下载通道（[04](./04-object-data.md)）。
- **接外部系统**：集成中心连接 ERP/MES/CRM/HRM → 数据集映射到对象类型 → 调度同步 → 血缘可查（[07](./07-integrations.md)）。
- **表达业务规则**：值类型、派生属性（可筛选/排序/分面/聚合）、跨关系聚合、命名函数与函数驱动动作，都在同一份本体包里定义，不需要改运行时代码（[03](./03-ontology-modeling.md)）。
- **交付客户界面**：用 `spec.objectViews` 定义收件箱/台账，发布后客户在 Ontology「视图」页签直接使用；阈值/筛选触发的自动化与场景推演也在本体包里配置（[03](./03-ontology-modeling.md)）。
- **应用客户差异**：L2/L3 Overlay 用语义补丁表达客户扩展，先 `plan` 看影响再 `apply` 到草稿，模板升级不必分叉（[03](./03-ontology-modeling.md)）。
- **验证数据**：质量规则与实体解析（重复检测 + 归档合并）用于导入后的数据治理（[07](./07-integrations.md)）；发布前用影响分析确认改动波及哪些动作/视图/自动化/同步（[03](./03-ontology-modeling.md)）。

**你会遇到的拦截**：

| 现象 | 意味着什么 | 怎么办 |
| --- | --- | --- |
| 403 `FORBIDDEN`（发布） | 发布永远是 owner/admin 的操作 | 请管理员审阅草稿后发布 |
| 409 `VERSION_CONFLICT` | 别人先改了草稿（expected revision 不匹配） | 刷新拿到最新 revision，重新提交你的修改 |

## 管理员（owner/admin）

**你的职责**：把人、权限、项目和外部支持管好。

- **成员与组**：邀请成员（邮件令牌，7 天有效）、改角色、移除成员——移除会**立即撤销**其在本租户全部会话（[08](./08-auth-and-org.md)）。组用于动作执行与审批的组级门。
- **项目**：创建（可选模板）、归档、设租户级项目数上限（[08](./08-auth-and-org.md)）。
- **支持授权（Support Grant）**：给外部驻场工程师开限时、限权的项目访问；**Settings → 支持授权** 表单式创建 + 一键撤销（截图与细节见 [08](./08-auth-and-org.md#fde-支持授权support-grant)）。
- **API Key**：给集成方发 key（scope 限 read/write/data:write/ontology:write），到期与撤销即时生效（[09](./09-api-and-mcp.md)）。
- **Webhook 订阅**：把 outbox 事件推到客户系统（主题过滤 + HMAC 签名 + 失败重试），密钥只显示一次（[09](./09-api-and-mcp.md#webhook-订阅p1)）。
- **审计**：**Settings → 审计** 提供租户级审计中心——时间窗口（1h/24h/7d/30d/全部）、事件类型前缀、操作者、资源与项目过滤，展开看 before/after/metadata，并按当前筛选导出 CSV（[08](./08-auth-and-org.md#审计中心)）。对象详情页仍有对象级时间线；FDE 的每步操作都带 `grantId`，与人手操作可区分。

**权限边界速记**：发布本体、成员/组/项目/API Key/支持授权管理 = owner/admin；草稿编辑与导入 = builder+；动作执行 = operator+（加组门）；浏览 = 全部成员。

## 只读观察者（viewer/auditor）

- **viewer**（只读成员）与 **auditor**（审计角色）：能浏览对象、动作目录、执行日志、业务应用页面；任何写操作都会被 403。
- API Key 用 `read` scope 调用等同于 viewer：读没问题，写一律 `403 FORBIDDEN`。
- **auditor 的主场**：**Settings → 审计**（`/w/{tenant}/settings/audit`）——筛选最近 24 小时、按 `action.*` / `schema.*` / 成员或 API Key 事件追溯，展开看 before/after，一键导出当前筛选的 CSV（[08](./08-auth-and-org.md#审计中心)）。对象详情页的时间线、审批投票明细（[05](./05-actions-governance.md)）与 FDE 操作留痕（actor = `fde_support` + grantId）可交叉核对。
- **auditor 的边界**：能读审计、能导出，但不能创建/修改对象、执行动作、邀请成员、管理 API Key 或项目——写操作一律 403；租户级审计对 viewer 也不开放。

## 外部 FDE 工程师（fde_support）

你不是客户组织的员工——你的访问来自一张**限时、限权的支持授权**。完整旅程：

1. **收到邀请**：客户管理员在 Settings → 支持授权里为你创建授权；你还没有账号时，管理员会拿到一条邀请令牌发给你。
2. **接受邀请**：打开注册链接（或 `/invite` 页）→ 设置密码 → 自动进入客户租户（viewer 角色）并绑定授权。已有账号时，管理员直接创建授权，你登录即生效。
3. **登录后**：工作台与设置页顶部有一条持续显示的**支持授权模式**横幅——你的身份（fde_support）、授权范围、到期时间一目了然。
4. **你能做的**（取决于授权作用域）：`project:read` 浏览项目数据与对象审计时间线；`ontology:write_draft` 改本体**草稿**，并在设计器/YAML 编辑器点「提交待客户发布」把草稿快照与变更摘要送审；`data:import` 跑 CSV 导入；`actions:execute` 执行/补偿动作。在草稿里还可定义值类型/派生属性/命名函数/对象视图/自动化/Overlay 补丁，并用 `GET .../ontology/impact` 看变更影响——这些都随提案一起送客户审阅。
5. **你不能做的**（无论授权怎么开）：发布本体、创建/修改对象数据、邀请成员、创建 API Key、管理组——这些永远需要正式角色。提交提案后由客户 owner/admin 在「待发布提案」页批准并发布或驳回。
6. **你的留痕**：每一步操作在审计里以 `fde_support` 身份 + `grantId` 记录，客户随时可查。
7. **到期或撤销**：授权到期由后台任务自动过期（惰性校验保证即时拒绝）；客户点撤销时你的会话**当场失效**（下一个请求 401 `SESSION_REVOKED`），成员资格停用。需要继续支持就请管理员再开一张。
8. **演示彩排**：交付前按 [`docs/demo-walkthrough.md`](../demo-walkthrough.md) 的 20 分钟四场景脚本走查，并用 `make demo-reset` / `make demo-rehearsal` 验证可重复性；闭环页锚点（`QI-00001` / `PO-00005` / `MCH-00001` / `SO-01992`）与失败注入命令见 [06 业务应用](./06-business-apps.md#四场景串联演示与自动彩排fde)。
9. **自动化交付**：在 pack 的 `spec.automations` 声明条件（阈值/筛选/时间窗/数据集刷新/组合）与效果（动作/函数/通知/回退）并随本体发布；在「Ontology · 自动化」页手动执行、暂停/恢复并查看审计历史，客户侧不提供规则编辑器（[03](./03-ontology-modeling.md#业务自动化fde)）。
10. **对象探索面板**：在 pack 中声明 `spec.explorerCharts` / `spec.explorerComparisons`，随本体发布后在「Ontology · 探索」页生成图表与对象集比较；客户只读使用，无需拖拽搭建器（[06](./06-business-apps.md#对象探索)）。
11. **MCP builder profile**：FDE 也可通过 MCP 用 `get_ontology_draft` / `update_ontology_draft` / `validate_ontology_draft` / `diff_ontology_draft` 改草稿并提交 `submit_publish_proposal`；只有 owner/admin 能在 Web 批准发布，MCP 侧没有 `publish` 工具（[09](./09-api-and-mcp.md#mcp-工具服务端口-8001)）。

## API 与集成开发者

- **交互式文档**：<http://localhost:8000/docs>（Swagger UI）——232 个路径 / 275 个操作全部可在线调试（[09](./09-api-and-mcp.md)）。
- **开发者控制台**：Settings · 开发者（`/w/{tenant}/settings/developer`）——创建/撤销 API Key、复制 MCP 配置、导出 OpenAPI/本体 schema，并在线调用 `query_objects` 等工具验证权限（[09](./09-api-and-mcp.md)）。
- **认证**：用户走 Bearer JWT；机器对机器走 `X-API-Key`（owner/admin 在开发者控制台签发，scope 限权）。**两种凭证不可混用**（同请求都带会 401）。四种 scope：`read`（只读）、`write`（写 + 动作）、`data:write`（Agent 数据录入：只写对象、不能执行动作）、`ontology:write`（builder：读写草稿并提交发布提案，不能发布）。scope 不足返回 403 `SCOPE_REQUIRED`。
- **MCP**：Agent / LLM 客户端通过 MCP 工具服务（端口 8001）调用平台能力，走同一套动作契约与权限门（[09](./09-api-and-mcp.md)）。`create_object` / `update_object` 两个写工具带幂等键和乐观锁，适合 Agent 把数据录进本体。
- **类型化 SDK**：`GET /projects/{id}/sdk?language=typescript|python` 生成客户端源码，`GET .../sdk/package?language=...` 下载版本绑定的 ZIP 包（含 manifest、README、可直接安装的项目骨架）；Ontology 概览页右上角也有下载入口。源码包含对象/动作输入类型与 list/get/execute/listLinks/runQuery 方法（[09](./09-api-and-mcp.md)）。
- **函数与治理 API**：`GET/POST .../functions` 列出并只读调用命名函数，`POST .../functions/{name}/aggregate` 做自定义聚合；`POST .../scenarios/preview` 批量只读推演动作影响（[03](./03-ontology-modeling.md)）。
- **数据治理 API**：质量评估、实体解析、时序点与事件时间线分别见 [07](./07-integrations.md) 与 [04](./04-object-data.md)，均沿用会话/API Key 凭证与租户隔离。
- **约定**：camelCase JSON、稳定错误码、`Idempotency-Key` 幂等、`X-Request-Id` 追踪——写客户端前先读 [09](./09-api-and-mcp.md) 的约定表。

## 通知中心（全员）

工作台顶栏的**铃铛**就是你的站内收件箱（`/w/{tenant}/notifications`），红点表示未读数（[08](./08-auth-and-org.md#通知中心)）：

- **operator**：提交高风险动作后，等审批结果通知；动作失败会收到含错误原因的提醒。审批待办只发给真正能批准的人（申请人自己不会收到待办）。
- **builder / admin**：同步失败会通知项目 owner/admin/builder；审批待办会通知满足角色/组条件的审批人。铃铛与「待审批」徽标是两个独立信号：前者是通知，后者是当前仍待决的审批数。
- **viewer / auditor**：能看到发给自己的通知，但不能执行审批；租户级审计仍需 owner/admin/auditor（[08](./08-auth-and-org.md#审计中心)）。

单条「标为已读」或「全部标为已读」会同步清除顶栏徽标。通知不做邮件，全部在站内完成。

## 通用错误码心法

403 = 你**是谁**的问题（角色/组/作用域不够）；404 = 你**看的东西不属于你**（跨租户一律 404，不泄露存在性）；409 = **业务状态**不允许（归档、草稿冲突、重复成员）；401 = **凭证**失效（被移出租户、授权被撤、令牌过期）。遇到报错先看 `error.code`，每个码在对应章节都有解释。

---

回到[手册目录](./README.md)。
