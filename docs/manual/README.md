# ODP Core 客户使用手册

> 本手册面向平台的客户、评估者与实施顾问，介绍 ODP Core（Ontology Delivery Platform）的基本功能与操作路径。
> 手册中的截图取自制造业演示环境（租户 `acme` / 项目 `manufacturing-demo`），你可以在本地用 `make demo-reset && ./scripts/dev.sh` 复现同样的界面。

## 阅读指南

| 章节 | 内容 | 适合谁 |
| --- | --- | --- |
| [01 平台概述](./01-platform-overview.md) | 平台定位、核心概念、工作台与导航、架构图 | 所有人，建议先读 |
| [02 快速开始](./02-quickstart.md) | 10 分钟跑起来并完成第一次动作执行 | 评估者、开发者 |
| [03 本体建模](./03-ontology-modeling.md) | 对象/关系/动作类型建模、YAML 与表单设计器、值类型与属性元数据、本体图谱、类型详情与引用、schema 导出、版本发布与回滚 | 建模者、数据团队、FDE |
| [04 对象数据](./04-object-data.md) | 对象浏览、手工新建/编辑、跨类型全局搜索、详情、搜索、分面、批量动作、CSV 导入向导、按当前筛选导出 CSV、保存视图、归档对象恢复 | 业务用户、数据团队 |
| [05 动作与治理](./05-actions-governance.md) | 动作执行、执行前影响预览、审批箱、多级串行审批、SLA 提醒/升级、风险等级、副作用写回、补偿 | 业务用户、治理负责人 |
| [06 业务应用](./06-business-apps.md) | 运营控制塔、运营指标、质量调查台、供应链风险板、订单 360、Copilot 会话与工具轨迹、模型配置与预算、Agent 评测 | 业务用户、管理层 |
| [07 集成中心](./07-integrations.md) | 数据源连接、数据集映射、同步调度、血缘与写回 | 实施顾问、数据工程 |
| [08 认证与组织](./08-auth-and-org.md) | 登录、租户、成员/组/角色、组织设置、审计中心、通知中心、密码/MFA/OIDC 绑定、审批委托、字段级脱敏、SCIM 用户供给、SAML SSO、租户时区、环境与版本、项目/租户数据导出、审计保留策略 | 管理员、审计员、全体成员 |
| [09 API 与 MCP](./09-api-and-mcp.md) | OpenAPI 文档、REST 约定、API Key 开发者控制台、MCP 工具服务、Webhook 投递日志、全局 outbox/DLQ 与同步失败视图、限流与 Prometheus 指标、备份恢复演练与告警规则 | 开发者、集成方、运维 |
| [10 角色工作手册](./10-role-playbook.md) | 按「你是谁」组织的操作路径：操作员/建模者/管理员/只读/FDE/集成开发者 | 所有人，按需跳读 |

> **不确定从哪章读起？** 直接看[第 10 章 · 角色工作手册](./10-role-playbook.md)——按你的身份（operator / builder / admin / viewer / FDE 工程师 / 集成开发者）给出第一天路径、常用入口、权限边界与常见报错解读。

## 你将在手册中看到的功能全景

- **本体（Ontology）建模**：用 YAML 或可视化表单定义对象类型、关系类型、动作类型，diff 对比后一键发布，支持版本回滚。
- **对象数据管理**：按类型浏览对象实例，搜索/分面/保存视图，多选批量执行动作，CSV 向导（上传 → 映射 → 10 行预览 → 异步导入 → 错误 CSV）并自动物化关系；按当前搜索/筛选/列配置流式导出 CSV。
- **动作运行时（Action-as-a-Contract）**：动作先预览后执行；高风险动作强制人工审批，支持按角色/组/指定用户的多级串行审批与逐级通知；副作用经 outbox 可靠写回外部系统；支持补偿与全链路审计。
- **业务应用**：基于本体直接生成的控制塔、质量调查台、供应链风险板、订单 360 等分析页面，以及可对话的 Copilot 助手。
- **集成中心**：连接 ERP/MES/CRM/HRM 等数据源，映射字段到本体，调度同步，血缘可查。
- **认证与组织**：租户隔离、成员邀请、角色与组权限、OIDC 登录与绑定，自助修改密码/TOTP MFA（恢复码），按租户时区展示全站时间；owner/admin/auditor 可用的租户级审计中心（筛选、before/after、CSV 导出）；全体成员共用的站内通知中心（铃铛/未读徽标、审批待办与失败提醒、标记已读）。顶栏环境徽标与 Settings「环境与版本」面板展示真实认证状态、部署环境、API 版本与健康检查。
- **API 与 MCP**：160 路径 / 195 操作的 OpenAPI 文档 + 交互式调试，开发者控制台自助创建/撤销 API Key、复制 MCP 配置、导出本体 schema 并在线调用工具测试台，MCP 工具服务对接任意 LLM 客户端；另有查询类型、语义索引、对象聚合、Copilot 会话 SSE 等程序化能力。

## 截图与维护约定

- 截图位于 [`images/`](./images/)，文件名 `NN-页面名.png`，与章节引用一一对应。
- **每轮新功能交付后同步更新本手册**：新页面/新交互要有截图，新概念要在对应章节补一段说明（这是仓库的常设规则，见 `docs/PROGRESS.md`）。
- 截图用 Chrome headless 生成（1440×1700 视口）：

```bash
CHROME='/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'
"$CHROME" --headless=new --disable-gpu --hide-scrollbars \
  --window-size=1440,1700 --virtual-time-budget=9000 \
  --screenshot=docs/manual/images/NN-name.png \
  'http://localhost:3000/w/acme/p/manufacturing-demo/<path>'
```

## 给投资人与开源读者的一句话

ODP Core 把「数据 + 语义 + 行动」放进同一个本体：数据经集成中心绑定进来，业务在对象上以动作的方式发生，治理（审批、风险、审计、写回）是动作契约的一部分，而不是事后补丁。本手册的每一章都对应一个已经运行的功能，不是路线图。
