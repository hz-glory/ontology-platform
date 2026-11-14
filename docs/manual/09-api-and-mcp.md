# 09 · API 与 MCP

平台的一切能力都有程序化入口：REST API（本章）、MCP 工具服务（供 Agent 与第三方集成）、以及完整可交互的 API 文档。Web 工作台本身也完全建立在这套 API 之上——界面上能做的事，API 都能做。

## OpenAPI 文档与交互式调试

API 遵循 **OpenAPI 3.1** 规范，106 个端点全部自动生成文档：

- **Swagger UI**：<http://localhost:8000/docs> —— 按功能分组浏览、在线调试、查看请求/响应 schema：

![Swagger UI](./images/17-swagger-docs.png)

- **ReDoc**：<http://localhost:8000/redoc> —— 阅读友好的三栏排版，适合打印与评审：

![ReDoc](./images/18-redoc.png)

- **机器可读 schema**：<http://localhost:8000/openapi.json> —— 可直接生成各语言的客户端 SDK（openapi-generator、Postman、Insomnia 导入）。

生产环境默认关闭交互式文档页（`/docs`、`/redoc`），schema 保留供内部工具链使用。

## API 约定

| 约定 | 说明 |
| --- | --- |
| **JSON 命名** | 全部请求/响应使用 camelCase |
| **错误信封** | `{"error": {"code", "message", "details", "requestId"}}`，错误码全局稳定可编程处理 |
| **分页** | `limit`/`offset` 参数，响应 `{items, total, limit, offset}` |
| **幂等** | 写端点支持 `Idempotency-Key` 头，重试安全 |
| **请求追踪** | 每个响应带 `X-Request-Id`，与日志/审计可关联 |
| **验证** | schema 定义在 `/openapi.json`，错误信息带字段级 details |

关键端点速查：

| 能力 | 端点 | 章节 |
| --- | --- | --- |
| 本体 draft/发布/版本 | `/api/v1/projects/{id}/ontology/*` | [03](./03-ontology-modeling.md) |
| 对象读写/搜索/分面 | `/api/v1/projects/{id}/objects/{type}/*` | [04](./04-object-data.md) |
| 动作预览/执行 | `/api/v1/projects/{id}/actions/*/execute` | [05](./05-actions-governance.md) |
| **审批箱/批准/拒绝** | `/api/v1/projects/{id}/action-executions/inbox`、`/{execution_id}/approve`、`/reject` | [05](./05-actions-governance.md) |
| CSV 导入 | `/api/v1/projects/{id}/imports/*` | [04](./04-object-data.md) |
| 集成/同步/血缘 | `/api/v1/projects/{id}/integrations/*` | [07](./07-integrations.md) |
| outbox 重放 | `/api/v1/projects/{id}/outbox-events/*` | [05](./05-actions-governance.md) |
| 认证/成员/租户 | `/api/v1/auth/*`、`/api/v1/tenants/*` | [08](./08-auth-and-org.md) |

## 认证模式

- **开发模式**（`AUTH_MODE=dev`）：本地演示，所有请求解析为显式的 development owner，开箱即用。
- **生产模式**（`AUTH_MODE=jwt`）：`POST /api/v1/auth/login` 换取 bearer access token；refresh token 旋转，登出即时撤销；角色与组每请求从租户数据库解析（见 [08](./08-auth-and-org.md)）。

## MCP 工具服务（端口 8001）

[MCP（Model Context Protocol）](https://modelcontextprotocol.io) 让任何 LLM 客户端把 ODP 当作工具使用：

- **端点**：`POST /mcp`（JSON-RPC）——工具发现、调用与提案。
- **工具索引**：`GET /llms.txt` —— 给模型/人读的工具清单。
- **只读工具**：`query_objects`（SQL 查询类型）、`get_object`、`list_links`、`semantic_search`（向量检索）——回答均带对象引用。
- **动作工具**：动作以 `execute_<action>` 形式暴露，提交后同样进入审批状态机——**Agent 没有审批工具，不能自批**，治理与人工入口完全一致（见 [05](./05-actions-governance.md)）。

MCP 是平台接入企业 AI 栈的桥梁：Claude、Cursor 或自建 Agent 都能通过它读写本体数据、发起受治理的动作。

回到[手册目录](./README.md)。
