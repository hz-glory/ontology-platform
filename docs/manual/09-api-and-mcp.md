# 09 · API 与 MCP

平台的一切能力都有程序化入口：REST API（本章）、MCP 工具服务（供 Agent 与第三方集成）、以及完整可交互的 API 文档。Web 工作台本身也完全建立在这套 API 之上——界面上能做的事，API 都能做。

## OpenAPI 文档与交互式调试

API 遵循 **OpenAPI 3.1** 规范，当前 **265 个路径 / 315 个操作**全部自动生成文档。错误响应支持中英文：客户端传 `Accept-Language: en`（或 `zh`）即可切换稳定错误码的文案，响应带 `X-Locale`；未收录的动态消息保持原文（[08](./08-auth-and-org.md#接口错误文案双语)）。（另有 2 个不进入 schema 的内部指标端点）。可用 `GET /openapi.json` 自行核对数量：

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
| 连接/数据集/映射/同步/血缘 | `/api/v1/tenants/{id}/connections`、`/datasets`、`/object-mappings`、`/lineage`、`/sync-runs` | [07](./07-integrations.md) |
| outbox 重放 | `/api/v1/projects/{id}/outbox-events/*` | [05](./05-actions-governance.md) |
| 认证/成员/租户 | `/api/v1/auth/*`、`/api/v1/tenants/*` | [08](./08-auth-and-org.md) |
| **API Key 管理** | `POST/GET/DELETE /api/v1/tenants/{id}/api-keys` | 本章下节 |
| **FDE 支持授权** | `POST/GET /api/v1/tenants/{id}/support-grants`、`POST .../{grant_id}/revoke` | [08](./08-auth-and-org.md) |
| **租户审计** | `GET /api/v1/tenants/{id}/audit-events`、`GET .../audit-events/export.csv` | [08](./08-auth-and-org.md#审计中心) |
| **命名函数（沙箱）** | `GET /api/v1/projects/{id}/functions`、`POST .../functions/{name}/call`、`POST .../functions/{name}/aggregate` | [03](./03-ontology-modeling.md) |
| **对象视图定义** | `GET /api/v1/projects/{id}/object-views`、`GET .../{name}` | [03](./03-ontology-modeling.md) |
| **对象评论与行内编辑** | `GET/POST /api/v1/projects/{id}/objects/{type}/{key}/comments`、`POST .../objects/{type}/comment-counts`、`POST .../objects/{type}/{key}/inline-edit` | [04](./04-object-data.md) |
| **细粒度资源版本** | `GET /api/v1/projects/{id}/resource-versions/{kind}/{apiName}`、`POST .../{kind}/{apiName}/diff`、`POST .../{kind}/{apiName}/rollback` | [03](./03-ontology-modeling.md) |
| **对象历史快照** | `GET /api/v1/projects/{id}/objects/{type}/{key}/history`、`GET .../history/snapshot?revision=..&at=..`、`GET .../history/export?format=json\|csv` | [04](./04-object-data.md) |
| **治理知识页** | `GET/POST /api/v1/projects/{id}/knowledge-pages`、`POST .../knowledge-pages/{apiName}/feedback`、`POST .../knowledge-pages/{apiName}/certify` | [03](./03-ontology-modeling.md) |
| **开放格式交换** | `GET /api/v1/projects/{id}/ontology/exchange/export?format=ossie\|turtle`、`POST .../ontology/exchange/import` | [03](./03-ontology-modeling.md) |
| **本体健康度** | `GET /api/v1/projects/{id}/ontology-health` | [03](./03-ontology-modeling.md) |
| **本体对照评测** | `POST /api/v1/projects/{id}/ontology-eval`（CLI：`scripts/ontology_eval.py`） | [03](./03-ontology-modeling.md) |
| **外部 Agent 网关** | `GET/POST /api/v1/projects/{id}/agent-gateway/clients`、`POST .../agent-gateway/invoke` | [09](./09-api-and-mcp.md#外部-agent-网关e6) |
| **外部配置全局分支** | `GET/POST /api/v1/projects/{id}/external-configs`、`GET /api/v1/projects/{id}/ontology/branches/{branchId}/external-plan`、`POST .../external-plan/review` | [03](./03-ontology-modeling.md) |
| **用量与配额** | `GET /api/v1/tenants/{id}/usage`、`GET/PUT /api/v1/tenants/{id}/usage-quota` | [08](./08-auth-and-org.md) |
| **自定义域名** | `GET/POST /api/v1/tenants/{id}/domains`、`POST .../domains/{domainId}/verify` | [08](./08-auth-and-org.md) |
| **数据驻留** | `GET/PUT /api/v1/tenants/{id}/data-residency` | [11](./11-private-deployment.md) |
| **发布影响分析** | `GET /api/v1/projects/{id}/ontology/impact` | [03](./03-ontology-modeling.md) |
| **类型化 SDK** | `GET /api/v1/projects/{id}/sdk?language=typescript\|python&version=...`、`GET .../sdk/package?language=...&version=...`、`GET .../sdk/versions`、`GET .../sdk/distribution`、`GET/POST .../sdk/subscriptions` | [09](./09-api-and-mcp.md) |
| **数据质量评估** | `GET /api/v1/projects/{id}/quality?limit=...` | [07](./07-integrations.md) |
| **行动日志对象** | `GET /api/v1/projects/{id}/action-logs/contract`、`GET .../action-logs`、`GET .../action-logs/{executionId}`、`POST .../action-logs/aggregate` | [05](./05-actions-governance.md) |
| **AI 辅助建模** | `POST /api/v1/projects/{id}/ontology/assist/suggest`、`POST .../assist/apply`（写入 draft，不发布） | [03](./03-ontology-modeling.md) |
| **对象探索面板** | `GET /api/v1/projects/{id}/explorer/panels`、`GET .../explorer/charts/{name}`、`GET .../explorer/compare/{name}`、`GET .../explorer/pivots/{name}` | [06](./06-business-apps.md) |
| **多源对象视图** | `GET /api/v1/projects/{id}/multi-source-views`、`GET .../multi-source-views/{name}/records?limit=...`、`POST .../multi-source-views/{name}/write-back` | [03](./03-ontology-modeling.md) |
| **实体解析与合并** | `GET /api/v1/projects/{id}/entity-resolution`、`GET .../{name}/duplicates`、`POST .../{name}/merge`、`POST .../{name}/auto-merge` | [07](./07-integrations.md) |
| **时序点查询** | `GET /api/v1/projects/{id}/objects/{type}/{pk}/timeseries/{property}` | [03](./03-ontology-modeling.md) |
| **事件时间线** | `GET /api/v1/projects/{id}/objects/{type}/{pk}/timeline` | [04](./04-object-data.md) |
| **Overlay plan/apply** | `POST /api/v1/projects/{id}/ontology/overlay/plan`、`POST .../apply` | [03](./03-ontology-modeling.md) |
| **AI 应用层（N5）** | `GET/POST /api/v1/projects/{id}/agent/eval/experiments`、`POST .../experiments/{id}/compare`、`PATCH/POST /agent/threads/{id}[/archive]`、`GET .../runs`、`POST /attachments/{id}/index`、`POST /documents/search` | [06](./06-business-apps.md) |
| **订单履约风险闭环** | `GET /api/v1/projects/{id}/fulfillment-risks`、`GET .../fulfillment-risks/investigate?salesOrder=...` | [06](./06-business-apps.md) |
| **设备预测性维护闭环** | `GET /api/v1/projects/{id}/equipment-risks`、`GET .../equipment-risks/investigate?machine=...` | [06](./06-business-apps.md) |
| **供应链风险响应闭环** | `GET /api/v1/projects/{id}/supply-risk-incidents`、`GET .../supply-risk-incidents/investigate?purchaseOrder=...` | [06](./06-business-apps.md) |
| **质量事故闭环（制造）** | `GET /api/v1/projects/{id}/quality-incidents`、`GET .../quality-incidents/investigate?inspection=...` | [06](./06-business-apps.md) |
| **质量门禁/隔离区** | `GET /api/v1/projects/{id}/quality/quarantine[/{quarantineId}]`、`POST .../{quarantineId}/retry`、`POST .../discard` | [05](./05-actions-governance.md) |
| **接口与类型分组运行时** | `GET /api/v1/projects/{id}/interfaces[/{apiName}[/object-types]]`、`GET .../type-groups[/{apiName}]` | [03](./03-ontology-modeling.md) |
| **本体分支与合并** | `GET/POST /api/v1/projects/{id}/ontology/branches`、`GET/PUT .../branches/{branchId}/draft`、`GET .../merge-plan?strategy=...`、`POST .../merge`、`DELETE .../{branchId}` | [03](./03-ontology-modeling.md) |
| **动作通用撤销** | `GET /api/v1/projects/{id}/action-executions/{executionId}/revert-plan`、`POST .../{executionId}/revert`（需 Idempotency-Key） | [05](./05-actions-governance.md) |
| **对象附件** | `GET/POST /api/v1/projects/{id}/objects/{type}/{pk}/attachments`、`GET/DELETE /api/v1/projects/{id}/attachments/{attachmentId}?inline=1`（预览用 inline，下载用默认 attachment） | [04](./04-object-data.md) |
| **物化派生刷新** | `POST /api/v1/projects/{id}/ontology/derived/refresh?objectType=...&primaryKey=...` | [03](./03-ontology-modeling.md) |
| **业务自动化定义与运行时** | `GET /api/v1/projects/{id}/automations`、`GET .../automations/{name}/history`、`POST .../automations/{name}/run`、`POST .../automations/{name}/pause`、`POST .../automations/{name}/resume` | [03](./03-ontology-modeling.md) |
| **场景推演（只读）** | `POST /api/v1/projects/{id}/scenarios/preview` | [03](./03-ontology-modeling.md) |
| **查询类型（SQL/聚合）** | `GET /api/v1/projects/{id}/queries`、`POST .../queries/{type}/run` | 本章下节 |
| **语义索引** | `GET/POST /api/v1/projects/{id}/semantic-index/{objectType}` | 本章下节 |
| **对象聚合** | `POST /api/v1/projects/{id}/objects/{type}/aggregate` | [04](./04-object-data.md) |
| **Copilot 会话/SSE** | `GET/POST /api/v1/projects/{id}/agent/threads`、`POST .../messages/stream` | [06](./06-business-apps.md) |
| **保存视图（Object Set）** | `GET/POST /api/v1/projects/{id}/object-sets`、`GET .../{setId}/run` | [04](./04-object-data.md) |
| **项目/租户导出** | `POST /api/v1/projects/{id}/export`、`GET /api/v1/tenants/{id}/exports` | [08](./08-auth-and-org.md) |
| **审计保留策略** | `GET/PUT /api/v1/tenants/{id}/audit-retention` | [08](./08-auth-and-org.md) |
| **运营指标** | `GET /api/v1/projects/{id}/kpis`、`GET .../kpis/{apiName}` | [06](./06-business-apps.md#运营指标) |
| **MCP 工具目录（Web）** | `GET /api/v1/projects/{id}/mcp/tools` | 本章下节 |

## 认证模式

- **开发模式**（`AUTH_MODE=dev`）：本地演示，所有请求解析为显式的 development owner，开箱即用。
- **生产模式**（`AUTH_MODE=jwt`）：`POST /api/v1/auth/login` 换取 bearer access token；refresh token 旋转，登出即时撤销；角色与组每请求从租户数据库解析（见 [08](./08-auth-and-org.md)）。
- **API Key**（生产模式）：`X-API-Key` 头携带租户级程序化凭证，见下节。

## API Key：程序化集成凭证

API Key 供 ERP / MES / CRM 等系统集成方以最小权限访问平台 REST API——管理员创建、**密钥只存哈希**、作用域映射角色、全程审计：

| 特性 | 说明 |
| --- | --- |
| **最小权限** | 四个作用域：`read`（视图者，只读）、`write`（操作者，写数据 + 发起动作，含 read）、`data:write`（Agent 数据录入专用：只写对象数据，不能发起动作）、`ontology:write`（builder，读写本体草稿并提交发布提案，不能发布）；不能提升为 owner/admin |
| **哈希存储** | 原始密钥 `odp_<40位十六进制>` **只在创建时返回一次**，之后仅显示前缀 `odp_xxxxxxxx` |
| **治理一致** | 写路径的角色门、风险门、审批状态机与真人会话完全相同；每个请求记审计（actor 为 api key）；需要能力之外的写操作返回 403 `SCOPE_REQUIRED`（详情带 `requiredScopes`） |
| **生命周期** | 可设置过期时间（`expiresAt`）；吊销即时生效（后续请求 401 `API_KEY_REVOKED`）；`lastUsedAt` 可识别僵尸密钥 |
| **不能自管** | API Key 无权管理 API Key（403 `API_KEY_MANAGEMENT_FORBIDDEN`），管理端点仅限人类 owner/admin |

### 创建与管理（人类 owner/admin）

```bash
# 创建（raw 密钥只在这一次响应中出现，立即妥善保存）
curl -X POST "http://localhost:8000/api/v1/tenants/{tenant_id}/api-keys" \
  -H "Authorization: Bearer $ACCESS_TOKEN" -H "Content-Type: application/json" \
  -d '{"name": "erp-sync", "scopes": ["write"], "expiresAt": "2026-12-31T00:00:00Z"}'
# → 201 {"id": "...", "keyPrefix": "odp_0b344bd6", "key": "odp_a1b2c3...", "scopes": ["write"], ...}

# 列表（无 raw 密钥）
curl "http://localhost:8000/api/v1/tenants/{tenant_id}/api-keys" \
  -H "Authorization: Bearer $ACCESS_TOKEN"

# 吊销（即时生效）
curl -X DELETE "http://localhost:8000/api/v1/tenants/{tenant_id}/api-keys/{key_id}" \
  -H "Authorization: Bearer $ACCESS_TOKEN"   # → 204
```

### Web 开发者控制台（推荐）

**Settings · 开发者** 把上述生命周期做成自助页面：创建密钥（名称 / 作用域 / 有效期）、列表（前缀、状态、最近使用）、一键撤销；明文只在创建成功后显示一次，并提示立即复制保存：

![开发者控制台](./images/38-developer-console.png)

同一页面还提供：

- **MCP 配置**：选择项目后生成可直接粘贴到 Cursor / Claude Code / 自建 Agent 的 `mcpServers` 片段（含 `X-API-Key` 与 `X-Project-Id`），密钥留空时使用占位符。
- **导出与文档**：`llms.txt` 工具索引、OpenAPI JSON、Swagger UI、本体 YAML/JSON 导出。
- **REST 快速开始**：带密钥头的 curl 片段。
- **工具测试台**：选择项目与工具（`query_objects` / `list_object_types` / `describe_object_type` / `get_object` / `list_links`），编辑 JSON 参数并直接调用 MCP；粘贴 API Key 可验证作用域与撤销，留空则使用当前登录会话（dev 模式为开发身份）：

![MCP 工具测试台](./images/39-mcp-test-bench.png)

> 生产模式（`AUTH_MODE=jwt`）下，MCP 也接受 `X-API-Key`（或人类会话 bearer）；撤销后下一次调用立即返回 401 `API_KEY_REVOKED`。开发模式仍解析为 development owner，便于本地演示。

### 使用（集成方）

```bash
# 读：等同视图者
curl "http://localhost:8000/api/v1/projects/{project_id}/objects/Supplier" \
  -H "X-API-Key: odp_a1b2c3..."

# 写：等同操作者——幂等键、乐观锁（If-Match）、审批状态机与 Web 端完全一致
curl -X POST "http://localhost:8000/api/v1/projects/{project_id}/objects/Supplier" \
  -H "X-API-Key: odp_a1b2c3..." -H "Idempotency-Key: erp-2026-001" \
  -H "Content-Type: application/json" \
  -d '{"data": {"supplierId": "SUP-1001", "name": "Acme 金属", "status": "active", "riskTier": "low"}}'
```

错误码：`API_KEY_INVALID`(401) / `API_KEY_EXPIRED`(401) / `API_KEY_REVOKED`(401) / `API_KEY_ERROR`(400)。**安全提示**：同一请求同时带 `Authorization: Bearer` 与 `X-API-Key` 会被拒绝（401 `AUTH_REQUIRED`）——凭证不可混用。

## 类型化 SDK（OSDK）

`GET /api/v1/projects/{id}/sdk?language=typescript|python` 会从**最新已发布本体**生成可直接使用的客户端源码（纯文本响应）：对象类型与动作输入类型、ODP 数据类型到 TS/Python 类型的映射，以及带 list / get / execute / listLinks / runQuery 方法的 `OdpClient`。构造时直接传项目 UUID。`language` 非法返回 400 `INVALID_REQUEST`。

**正式包下载**：`GET /api/v1/projects/{id}/sdk/package?language=typescript|python&version=<本体版本>` 返回 ZIP（`application/zip`，文件名 `odp-sdk-v<本体版本>-<语言>.zip`），内含 `manifest.json`（本体版本、`sdkVersion=0.1.<version>`）、`README.md`，以及 TypeScript 的 `package.json` / `tsconfig.json` / `src/index.ts` 或 Python 的 `pyproject.toml` / `odp_sdk/__init__.py` / `odp_sdk/client.py` / `odp_sdk/py.typed`。TS 包带 `build` / `prepublishOnly` 脚本与 `dist` 输出配置，Python 包带 `readme` 与 `py.typed`，可直接进入 npm / PyPI 发布流水线（实际发布需要客户自己的 registry 凭据，平台不代为上传）。Ontology 概览页右上角提供 TS / Python 两个下载入口。

**版本订阅**：`GET .../sdk/versions` 列出已发布本体版本与对应 `sdkVersion`；`GET .../sdk/distribution?language=...&version=...` 返回注册表类型、sha256、文件名与安装命令；`POST .../sdk/subscriptions`（`{"version", "channel"}`）记录消费方的版本固定，`GET .../sdk/subscriptions` 列出订阅。订阅写审计，不改变本体版本。

这份 SDK 与 REST / MCP 共用同一份本体契约：对象属性、动作参数与权限随版本更新，客户应用不必手写对象结构或请求路径。

![Ontology 概览页的 SDK 下载入口](./images/94-sdk-download.png)

## FDE 支持授权（Support Grant）端点

见 [08 · 认证与组织](./08-auth-and-org.md)。速查：

| 端点 | 说明 |
| --- | --- |
| `POST /api/v1/tenants/{id}/support-grants` | 创建授权（email/scopes/days≤30/projectId）；未注册邮箱返回 `inviteToken` |
| `GET /api/v1/tenants/{id}/support-grants` | 列出全部授权（含状态 active/revoked/expired） |
| `POST /api/v1/tenants/{id}/support-grants/{grant_id}/revoke` | 撤销，会话即时失效 |

FDE 的操作以 `fde_support` 身份写审计并带 `grantId`；作用域之外的写操作一律 403。

## Webhook 订阅（P1）

平台可以把 outbox 事件**推送到客户自己的系统**（ERP/MES/质量管理平台等），无需轮询：

| 端点 | 说明 |
| --- | --- |
| `POST /api/v1/tenants/{id}/webhooks` | 创建订阅（name/url/topics/projectId）；响应中的 `secret` **只显示一次** |
| `GET /api/v1/tenants/{id}/webhooks` | 列出订阅（密钥已脱敏） |
| `POST /api/v1/tenants/{id}/webhooks/{id}/revoke` | 停用订阅，后续事件不再投递 |
| `GET /api/v1/tenants/{id}/webhook-deliveries` | 投递日志：按订阅/状态/DLQ 过滤，分页 |
| `POST /api/v1/tenants/{id}/webhook-deliveries/{deliveryId}/retry` | 重试死信投递（要求订阅仍启用） |

**Settings → Webhook** 提供同款管理界面：表单式创建（名称/接收端 URL/项目范围/主题卡片/自定义主题）+ 订阅列表（主题标签、脱敏密钥、失败次数、最近投递、一键停用）。创建成功后页面会把签名密钥显示一次，复制保存到接收端即可。

![Webhook 订阅管理](./images/31-webhooks.png)

**投递日志与死信队列**：同一页面下方新增投递日志表，记录每次签名投递的订阅、主题、状态、尝试次数与响应/错误；可切换「全部 / 待投递 / 已成功 / 死信队列」并按订阅过滤。失败 5 次进入 `failed`（DLQ）后，订阅仍启用时点「重试」会把投递重置为 pending、清空尝试次数与错误，并写 `webhook.delivery_retried` 审计。只有 owner/admin 可查看与重试。

![Webhook 投递日志与死信队列](./images/55-webhook-delivery-log.png)

- **主题过滤**：`topics` 支持精确匹配（`object.created`）、命名空间通配（`action.*`）、全部（`*`）。
- **安全**：仅允许 http(s) 公网地址（拒绝 localhost / 私网 / 链路本地，防 SSRF）；每笔投递使用订阅专属密钥做 **HMAC-SHA256 签名**，请求头 `X-ODP-Signature: sha256=<hex>`，并带 `X-ODP-Event-Id` / `X-ODP-Topic` / `X-ODP-Subscription-Id` / `Idempotency-Key`。客户接收端应按原始 body 验签后处理。
- **可靠性**：worker 每轮把新 outbox 事件扇出给匹配的订阅，投递失败按指数退避重试（最多 5 次），之后标记 `failed`；列表中的 `failureCount` / `lastDeliveredAt` 可观察订阅健康度。
- **治理**：创建/撤销写 append-only 审计（`webhook.created` / `webhook.revoked`），只有 owner/admin 可管理。

```bash
curl -X POST "http://localhost:8000/api/v1/tenants/{tenant_id}/webhooks" \
  -H "Authorization: Bearer $ACCESS_TOKEN" -H "Content-Type: application/json" \
  -d '{"name": "erp-events", "url": "https://erp.example.com/hooks/odp",
       "topics": ["action.*", "object.created"]}'
# → 201 {..., "secret": "whsec_..."}  ← 立即保存到接收端配置
```

接收端验签（Python 示例）：

```python
import hashlib, hmac
expected = "sha256=" + hmac.new(SECRET, raw_body, hashlib.sha256).hexdigest()
assert hmac.compare_digest(expected, request.headers["X-ODP-Signature"])
```

## 集成健康：全局 Outbox / DLQ（P1）

**Settings → 集成健康** 汇总当前租户全部项目的外发事件，不再需要逐个执行详情翻找：

| 端点 | 说明 |
| --- | --- |
| `GET /api/v1/tenants/{id}/outbox-events` | 按项目 / 状态 / 主题 / DLQ 过滤并分页 |
| `POST /api/v1/projects/{id}/outbox-events/{eventId}/replay` | 重放单条死信事件（沿用项目级端点） |

页面提供项目、状态、主题筛选；`dead` 与 `failed` 事件显示重放按钮，重放会把状态重置为 `pending`、清空尝试与错误，并写 `outbox.replayed` 审计。普通成功事件可展开查看载荷与是否有外部确认响应。

![集成健康与死信事件](./images/56-integration-health-dlq.png)

## 同步健康：失败运行视图（P1）

**Settings → 同步健康** 汇总全部项目的数据同步失败记录，把散落在各映射运行页里的失败集中展示：

| 端点 | 说明 |
| --- | --- |
| `GET /api/v1/tenants/{id}/sync-failures` | 按项目/映射过滤失败运行，带映射名、对象类型、连接名与错误摘要 |
| `POST /api/v1/tenants/{id}/sync-failures/{runId}/retry` | 以原映射/模式发起新同步，`retryOf` 指向原失败运行 |

列表显示失败映射与对象类型、数据源连接、错误摘要与行级错误数、尝试次数；「详情」跳到项目内的运行详情（含逐行错误），「重试」新建一次关联到原运行的新同步（仅 builder+ 可操作）。失败通知仍会发到通知中心，与本页互为入口。

![同步失败统一视图](./images/57-sync-failures.png)

## MCP 工具服务（端口 8001）

[MCP（Model Context Protocol）](https://modelcontextprotocol.io) 让任何 LLM 客户端把 ODP 当作工具使用：

- **端点**：`POST /mcp`（JSON-RPC，方法 `initialize` / `ping` / `tools/list` / `tools/call`）；`GET /healthz`、`GET /readyz`、`GET /llms.txt`。
- **认证**：生产模式用 `X-API-Key`（Settings · 开发者创建）或 `Authorization: Bearer <session token>`；开发模式为 development owner。`llms.txt` 提供模型/人可读的工具说明。
- **工具目录（Web/REST）**：`GET /api/v1/projects/{id}/mcp/tools` 返回当前项目可见的工具及参数 schema——先查目录再调用，避免猜工具名。

静态工具共 21 个（其中 6 个 builder profile 工具），按权限动态可见：

| 类别 | 工具 | 说明 |
| --- | --- | --- |
| 本体发现 | `list_object_types`、`describe_object_type`、`list_actions`、`describe_action` | 先描述类型/动作，拿到完整字段与参数表 |
| 对象读取 | `query_objects`、`get_object`、`list_links` | 按本体字段筛选对象实例、按主键取详情、查关系 |
| 检索 | `semantic_search` | 混合语义检索（概念扩展 + RRF 融合向量/BM25，默认 `mode=hybrid`），回答带对象引用；`mode` 可选 `vector`/`bm25`；索引需先按本章「语义索引」建立 |
| 治理只读 | `get_action_execution`、`list_audit_events` | 查执行状态与审计轨迹 |
| 知识回流（E1） | `ontology_search`、`ontology_submit_feedback`、`ontology_create_page` | 检索认证知识页、提交审计反馈、只写 draft 的知识贡献（需人工认证发布） |
| 数据录入 | `create_object`、`update_object` | 必填 `objectType`、属性 `data`、幂等键 `idempotencyKey`；更新另需 `primaryKey` 与 `expectedRevision` 乐观锁。与 REST 共用 service 层（角色门、校验、审计一致），写 `mcp.tool_called` 审计；`data:write` scope 的 API Key 可录数据但不能执行动作（需 `write`） |
| 动作 | 每个启用的动作类型一个工具 | 名称取 `projections.mcp.toolName`，未配置时取动作 API 名的 snake_case（如 `approve_refund`）；仅 `projections.mcp.enabled=true` 的动作会暴露。提交后进入与人工完全相同的审批状态机——**Agent 没有审批工具，不能自批**（见 [05](./05-actions-governance.md)） |
| Builder profile | `get_ontology_draft`、`update_ontology_draft`、`validate_ontology_draft`、`diff_ontology_draft`、`submit_publish_proposal`、`list_publish_proposals` | 仅 builder+ 角色、持 `ontology:write` scope 的 API Key 或 `ontology:write_draft` 支持授权的调用方可见。读写草稿、做 schema/语义/兼容性校验与 diff，并把草稿提交为**待客户审批的发布提案**；**没有 `publish` 工具**——Agent 可以改本体但不能自行发布 |

> 注意：`query_objects` 是**对象实例筛选工具**，不是 SQL 查询类型；SQL/聚合查询类型是独立的 REST 能力（见下节）。

MCP 是平台接入企业 AI 栈的桥梁：Claude、Cursor 或自建 Agent 都能通过它读写本体数据、发起受治理的动作。Agent/Copilot 复用同一套运行时，因此工具清单、权限与审计完全一致。

## 外部 Agent 网关（E6）

不把 ODP 的 API Key 直接交给外部 agent。owner/admin 用 `POST /api/v1/projects/{id}/agent-gateway/clients` 登记客户端名与工具白名单，响应**一次性返回** clientId 与 secret（仅存 SHA-256）。外部 agent 调 `POST .../agent-gateway/invoke` 并附 clientId/secret/tool/arguments；平台校验密钥、状态与工具白名单，以只读 viewer 身份调用 MCP runtime，写 `mcp.gateway_call` 审计并更新 lastUsedAt。`GET .../agent-gateway/clients` 列出客户端、调用总数与按工具计数，便于安全团队查看使用与收敛白名单。写工具与动作仍需走带 scope/审批的人类或 API Key 路径，网关默认只读。

## 查询类型（Query Types）

本体可以声明只读的 SQL/聚合「查询类型」，把常用分析固化成带契约、带参数校验、带权限的可复用端点。它与 MCP 的 `query_objects`（按本体字段筛选对象实例）是两回事。

| 端点 | 说明 |
| --- | --- |
| `GET /api/v1/projects/{id}/queries` | 列出已发布查询类型及其契约 |
| `GET /api/v1/projects/{id}/queries/{queryType}/contract` | 查看参数 schema、返回列与权限要求 |
| `POST /api/v1/projects/{id}/queries/{queryType}/run?limit=...` | 带参数执行，`limit` 1–10000；只读，不写对象/审计 |

先读 contract 再传参数，可以避免把不合法字段塞进查询。查询类型走发布后的本体，与对象数据使用同一权限边界。

## 语义索引（Semantic Index）

`semantic_search` 工具需要为每个对象类型建立向量索引；Web 没有索引管理页，用以下 API 运维（索引只覆盖已发布本体中的非归档对象）：

| 端点 | 说明 |
| --- | --- |
| `GET /api/v1/projects/{id}/semantic-index/{objectType}` | 查看索引统计（已索引数量、Embedding 维度等） |
| `POST /api/v1/projects/{id}/semantic-index/{objectType}/reindex` | 重建索引（单次上限 50,000 对象，批 128）；本体或数据大批量变化后重跑 |
| `POST /api/v1/projects/{id}/semantic-index/{objectType}/search` | 直接检索：`query`、`limit`、`minScore`、`mode`（`vector`/`hybrid`/`bm25`）；返回带对象引用的命中、每项 `signals` 与本轮 `matchedConcepts` |

文本源为标题 + 主键 + 已发布本体中的可检索文本属性；属性按声明顺序拼接。带 `sensitive` / `classification` / `markings` 的属性，以及对象数据里 `_cellMarkings` / `_cellClassification` 命中的字段，不进入索引文本；语义搜索结果仍按调用方分类/标记逐条校验。对象策略谓词下推到候选 SQL，CBAC 过滤发生在排序与分页之前。语义检索与关键词搜索（[04](./04-object-data.md#全局搜索跨类型)）互补：前者处理跨词转述，后者精确实词/子串。

`hybrid` 模式（Copilot 默认）把 FDE 配置的概念词条（[03](./03-ontology-modeling.md)）扩展进查询，并用归一化 RRF 融合 pgvector 余弦相似度与 tsvector/BM25 排序；`vector` 保持原纯向量口径，`bm25` 仅走词级。效果可用 `uv run python scripts/semantic_eval.py` 复测（按 `acme` / `manufacturing-demo` slug 解析项目），报告对比纯向量与混合模式的 recall@5 / hitRate / MRR。

**自动重建**：单对象写入（手工 / 动作 / 归档恢复）投递 `semantic_index_object` 任务，按「项目 + 对象类型 + 主键」合并待处理任务，worker 只 upsert/删除该对象的向量（归档对象会移除索引）；CSV 导入、集成同步与本体发布仍投递整类型的 `semantic_reindex` 任务，适合批量变更。两类任务都写 `semantic_index.rebuilt` / `semantic_index.object_updated` 日志；无需手工跑 reindex，上面的手动端点仍可用于强制全量重建。

## 对象聚合与保存视图

- `POST /api/v1/projects/{id}/objects/{objectType}/aggregate`：按属性分组做 count/sum/avg/min/max，筛选条件与对象列表一致。
- 保存视图：`GET/POST /api/v1/projects/{id}/object-sets`、`GET/PUT/DELETE .../object-sets/{setId}`、`GET .../object-sets/{setId}/run`（[04](./04-object-data.md) 的「保存视图」即这组端点）。

## Copilot 会话 API（SSE）

Copilot 侧栏（[06](./06-business-apps.md)）的会话、流式回复与工具轨迹都有程序化入口：

| 端点 | 说明 |
| --- | --- |
| `GET/POST /api/v1/projects/{id}/agent/threads` | 列出/新建会话 |
| `GET /api/v1/projects/{id}/agent/threads/{threadId}` | 读取会话完整消息、工具轨迹、引用与提案 |
| `POST /api/v1/projects/{id}/agent/threads/{threadId}/messages` | 非流式发消息 |
| `POST /api/v1/projects/{id}/agent/threads/{threadId}/messages/stream` | SSE 流式发消息 |
| `GET /api/v1/projects/{id}/agent/runs/{runId}` | 查询单次运行的状态、步骤与用量 |

SSE 事件依次为 `run_started` → `step_started` / `tool_result`（逐步）→ `citations` → `assistant_message` → `run_completed`，失败时以 `run_failed`（或路由级 `error`）结束。`tool_result` 带 `tool`、`status`、`latencyMs`、`proposal`、`executionId` 与错误码；`run_completed` 带 `steps`、`usage`、`citations`、`proposals`。这与 Web 侧栏展开的工具轨迹是同一份数据，便于自建前端复刻体验。

## 后台任务清单

worker 的队列处理器与周期巡检如下，便于运维判断「结果为什么还没出来」：

| 类型 | 触发 | 职责 |
| --- | --- | --- |
| `import_csv` | CSV 导入向导提交 | 异步导入与关系物化 |
| `materialize_links` | 导入完成 | 物化对象关系 |
| `purge_expired` | 每日调度 | 清理过期导入文件（保留任务与错误记录） |
| `sync_mapping` | 手动/ cron 同步 | 外部数据源同步与写回 |
| `export_project` / `export_tenant` | 数据导出页 | 生成 ZIP 快照 |
| outbox / webhook 投递 | 每轮循环 | 可靠写回与死信重试 |
| 审批 SLA / 过期审批 / 支持授权过期 | `approval_sweep_interval` | 提醒升级、过期处理 |
| 审计保留巡检 | 同上 | 按租户策略清理窗口外事件（见 [08](./08-auth-and-org.md)） |

## 限流与指标（P1）

生产模式（`AUTH_MODE=jwt`）下 API 启用滑动窗口限流，按凭证哈希/IP 与路由类别分别计数：普通 API 600/min、MCP 60/min、动作执行 10/min、导入 5/hour（可用环境变量覆盖）。超限返回 429 `RATE_LIMITED`、带 `Retry-After` 与 `X-RateLimit-*` 响应头；本地 dev 模式不启用，方便演示与测试。

`GET /metrics`（或 BFF 路径 `/api/backend/v1/metrics`）以 Prometheus 文本格式输出 `odp_http_requests_total`、`odp_http_rate_limited_total` 与按状态码分组的 `odp_http_responses_total`，可直接接入 Prometheus/Grafana 告警规则。Settings · 租户信息的「环境与版本」面板也提供入口。

![运行时与健康指标](./images/69-runtime-metrics.png)

## 备份、恢复与告警（P1）

运维侧提供三个 Make 入口（本地 PostgreSQL 工具不在 PATH 时可用 `ODP_PG_BIN=<bin目录>` 指定）：

- `make backup`：`pg_dump -Fc` 生成自定义格式 dump 到 `var/backups/`，并写同名 JSON manifest（创建时间、字节数、对象/租户/已发布版本计数；连接串脱敏）。
- `make restore FILE=var/backups/odp-....dump`：恢复到目标库并自动执行 smoke 校验（租户/对象/已发布版本计数）。
- `make restore-drill DATABASE_URL=postgresql://.../<临时库>`：备份后恢复到临时库并校验，用于定期演练，避免触碰生产库。

`deploy/alerts.yml` 提供可直接导入 Prometheus 的告警规则组 `odp-core-api`（基于上面的 `/metrics`）：限流突增（`OdpHighRateLimit`）、5xx 错误率（`OdpHighErrorRate`）、流量掉零（`OdpNoTraffic`）。导入后可与 Grafana 告警面板组合，形成从指标到恢复演练的闭环。

回到[手册目录](./README.md)。
