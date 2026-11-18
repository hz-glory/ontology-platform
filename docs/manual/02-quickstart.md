# 02 · 快速开始

## 环境要求

- Python 3.12 + [uv](https://docs.astral.sh/uv/)
- Node.js 22（Web 前端）
- PostgreSQL 16（本地或 Docker）

## 启动

```bash
# 1. 安装依赖
uv sync --extra dev

# 2. 准备数据库并导入演示数据（快照恢复约 25 秒）
make demo-reset

# 3. 拉起全栈（api :8000 / mcp :8001 / web :3000）
./scripts/dev.sh
```

打开 <http://localhost:3000>，看到登录页：

![登录页](./images/01-login.png)

开发模式（`AUTH_MODE=dev`）下可直接点击「注册新账号」创建账号，或用开发上下文直接浏览演示工作台；生产环境使用邮箱密码或 OIDC 登录（见 [08 认证与组织](./08-auth-and-org.md)）。

## 自助 Onboarding：注册 → 发布第一个本体

生产模式（`AUTH_MODE=jwt`）注册后自动进入四步 onboarding 向导，全程无代码：

1. **确认租户信息**：注册时已自动创建组织，可直接改名或跳过。
2. **创建项目（选模板）**：模板下拉动态读取 `GET /api/v1/templates`（离散制造 31 对象 / 零售供应链 6 对象），选中后展示模板说明；创建项目时模板装入草稿：

![Onboarding 模板选择](./images/19-onboarding-template.png)

3. **建第一个对象类型**（可选）：填 apiName 与 1–2 个属性，追加到草稿。
4. **发布上线**：一键发布草稿为 v1——发布前工作台是空的，发布后数据录入与动作才可用：

![Onboarding 发布](./images/20-onboarding-publish.png)

发布成功后直接给出后续入口（录数据 / 建动作 / MCP 配置）：

![Onboarding 完成](./images/21-onboarding-published.png)

> 邮箱验证页验证成功后，也有「继续：完成租户初始化」按钮回到向导。

## 工作台导航

登录后进入工作台，左侧主导航覆盖全部功能域：

| 入口 | 功能 | 手册章节 |
| --- | --- | --- |
| **Ontology · 概览/图谱** | 本体总览与可视化图谱 | [03](./03-ontology-modeling.md) |
| **Ontology · 数据** | 对象浏览器（搜索/分面/保存视图） | [04](./04-object-data.md) |
| **Ontology · 动作/执行日志/审批箱** | 动作目录、执行记录、待审批队列 | [05](./05-actions-governance.md) |
| **Ontology · 集成** | 数据源、数据集、映射、同步、血缘 | [07](./07-integrations.md) |
| **控制塔 / 质量 / 供应风险 / 订单** | 制造业业务应用 | [06](./06-business-apps.md) |
| **Settings** | 租户、成员、组、项目、账号 | [08](./08-auth-and-org.md) |

## 10 分钟体验路径

1. **看数据**：打开「Ontology · 数据」→ 选 `PurchaseOrder` → 搜索 `PO-00800` → 查看对象详情与关联关系（第 04 章）。
2. **跑动作**：在对象详情页选一个动作（如 `QuarantineBatch`）→ 预览 → 提交 → 执行日志看结果（第 05 章）。
3. **走审批**：打开「审批箱」→ 看到刚才的高风险动作 → 观察风险等级与自批限制（第 05 章）。
4. **问 Copilot**：在控制塔或对象页打开 Copilot 侧栏 → 提问（如「最近有哪些批次缺陷率最高？」）→ 查看引用与动作提案（第 06 章）。
5. **看业务全景**：控制塔 KPI → 下钻风险清单 → 订单 360 全链路（第 06 章）。

## 下一步

- 不知道自己该读什么：[10 角色工作手册](./10-role-playbook.md)（按身份找路径）
- 想改本体结构：[03 本体建模](./03-ontology-modeling.md)
- 想接入自己的数据：[07 集成中心](./07-integrations.md)
