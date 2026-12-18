# 08 · 认证与组织

平台支持多租户：一个组织（租户）内可以有多个项目，每个项目有自己的本体、数据与动作。本章介绍登录认证与组织管理。

## 登录与注册

- **邮箱密码**：注册 → 邮箱验证（控制台令牌）→ 登录；支持会话刷新与登出（access/refresh 双 token 旋转，旧令牌即时失效）。
- **OIDC 单点登录**：对接企业 IdP（支持 PKCE），首次登录自动开通账号并绑定租户。
- **开发模式**（`AUTH_MODE=dev`）：本地演示免登录直接浏览；生产环境强制禁用开发模式与默认密钥。

![登录页](./images/01-login.png)

### 忘记密码与重置

登录页的「忘记密码」进入 `/forgot-password`：输入注册邮箱提交后，后端发送带令牌的重置链接（令牌仅一次有效、有时效）。打开邮件链接进入 `/reset-password`，页面会从 URL 读取 `token`，粘贴令牌并设置至少 12 位新密码即可登录；令牌无效或过期时返回稳定错误码，需重新申请。管理员无法代用户重置密码。

![忘记密码](./images/74-forgot-password.png)

注册后还会经过 `/verify-email`（邮箱验证，可用控制台令牌完成演示）与 `/invite/accept`（接受邀请、设置密码）；OIDC/SAML 登录回调分别由 `/oidc/complete` 与 SAML ACS 端点完成会话写入。这些页面都是自助入口，不需要管理员介入。

**API**：`POST /api/v1/auth/forgot-password`、`POST /api/v1/auth/reset-password`、`POST /api/v1/auth/verify-email`、`POST /api/v1/auth/resend-verification`、`POST /api/v1/auth/accept-invite`。

## 租户与项目

- **租户（Tenant）**：一个组织一个租户，数据完全隔离——跨租户访问统一 404，不泄露存在性。
- **项目（Project）**：租户内的工作单元（一个本体 + 一套数据 + 一组动作）。可设租户级项目数上限，归档后写操作拒绝（409）。
- **区域设置**：`locale`（如 `en` / `zh`）与 `timezone` 一起在 Settings · 租户信息维护；时区影响全站时间展示（见下文），区域设置影响本地化格式。租户名与 slug 也在同一表单修改。

## 成员、角色与组

**Settings** 管理组织成员与权限：

![组织设置](./images/16-settings.png)

- **成员**：邀请（邮件令牌）→ 接受 → 建号入租户；角色变更即时生效并写审计。
- **角色**：`owner / admin / builder / operator / viewer / auditor`——从完全管理到只读、建模、执行与审计。`auditor` 可读全租户审计并导出，但不能改任何数据。
- **组（Group）**：动作权限可绑定组（如 `finance-approver`），审批网关同样按角色/组校验——"不在组里的人"无法审批，即使他的角色够高。
- **会话治理**：移除成员会立即撤销其在本租户的全部会话（SESSION_REVOKED）。

## FDE 支持授权（Support Grant）

客户（owner/admin）可以为外部实施工程师（FDE）开一个**限时、限权**的项目访问授权，用于驻场支持期间安全地代操作：

- **创建**：`POST /api/v1/tenants/{tenant_id}/support-grants`，指定 FDE 邮箱、项目、作用域与天数（最长 30 天）。FDE 无账号时会自动发出邀请（响应带 `inviteToken`，接受后自动绑定授权）。
- **五种作用域**：`project:read`（只读）、`ontology:write_draft`（改本体草稿）、`data:import`（导入数据）、`actions:execute`（执行动作）、`audit:read`（读审计）。
- **身份识别**：FDE 登录后所有操作以 `fde_support` 身份记录，审计事件带 `grantId`，客户可在审计中看到 FDE 的每一步。
- **硬边界**：FDE 不能发布本体（owner/admin 才能发布）、不能创建/改对象数据、不能邀请成员、不能创建 API Key——授权不改变这些角色门。
- **随时可撤**：owner/admin 撤销（`POST .../support-grants/{id}/revoke`）后，FDE 的会话立即失效（401 `SESSION_REVOKED`）、成员资格停用；到期由后台任务自动过期，API/UI 即时拒绝。
- 同一用户在同一租户同一时间只有一个激活授权。

> FDE 的完整旅程视角（收到邀请 → 激活 → 能做/不能做 → 到期）见 [10 · 角色工作手册](./10-role-playbook.md#外部-fde-工程师fde_support)。

### 在设置页管理

**Settings → 支持授权** 提供完整管理界面：表单式创建（邮箱、项目、天数、五个作用域开关）+ 授权记录列表（active/revoked 状态徽标 + 一键撤销）。给未注册邮箱创建授权时，页面会直接显示邀请令牌，复制给工程师即可——接受邀请后自动绑定授权，无需手工关联。

![支持授权管理](./images/30-support-grants.png)

FDE 登录后，工作台与设置页顶部会持续显示**支持授权模式**横幅——标注当前身份、授权范围与到期时间，客户和工程师随时能看到"这是限权会话"。

```bash
# 创建授权（未注册的 FDE 会收到邀请邮件，响应含 inviteToken）
curl -X POST "http://localhost:8000/api/v1/tenants/{tenant_id}/support-grants" \
  -H "Authorization: Bearer $ACCESS_TOKEN" -H "Content-Type: application/json" \
  -d '{"email": "fde@odp.dev", "scopes": ["project:read", "actions:execute"],
       "days": 14, "projectId": "..." }'

# 撤销（即时生效）
curl -X POST "http://localhost:8000/api/v1/tenants/{tenant_id}/support-grants/{grant_id}/revoke" \
  -H "Authorization: Bearer $ACCESS_TOKEN"
```

## 权限在运行时的样子

| 场景 | 行为 |
| --- | --- |
| viewer 执行动作 | 403 FORBIDDEN（角色门） |
| operator 执行未授权组的动作 | 403 ACTION_PERMISSION_DENIED（返回所需组与用户所在组） |
| 高风险动作申请人 = 审批人 | 403 SELF_APPROVAL_FORBIDDEN（见 [05](./05-actions-governance.md)） |
| 第三方账号访问租户 | 404 TENANT_NOT_FOUND（不泄露存在性） |
| API Key 以 `read` 作用域写数据 | 403 FORBIDDEN（作用域映射为 viewer 角色，见 [09](./09-api-and-mcp.md)） |
| FDE 授权尝试发布本体 | 403 FORBIDDEN（发布永远是 owner/admin） |
| FDE 授权尝试邀请成员/建 API Key | 403 FORBIDDEN（授权不含管理权） |
| 过期/撤销的 FDE 会话 | 401 SESSION_REVOKED（即时失效，见上文支持授权） |

## Onboarding

新注册用户走 onboarding 向导：创建租户 → 选择本体模板（零售/制造）→ 建项目 → 发布初始本体 → 进入工作台。全程有 API 支撑（BFF），可自动化。

## 审计中心

成员/角色/组变更、登录/登出/会话、对象写入、动作执行、导入、本体发布、API Key 与支持授权等事件全部写入 `audit_events`（append-only，数据库触发器拒绝 UPDATE/DELETE）。**Settings → 审计** 提供租户级查询入口，owner / admin / auditor 可访问；其他角色会看到权限提示。

![审计中心](./images/40-audit-center.png)

- **时间窗口**：最近 1 小时 / 24 小时 / 7 天 / 30 天 / 全部（默认 24 小时）。
- **过滤条件**：事件类型（支持前缀，如 `schema.*`、`action.*`；也可精确到 `action.failed`）、操作者类型（用户 / API Key / FDE / 系统 / 开发身份）、资源类型、资源 ID、项目。
- **分页**：每页 50 条，显示总数与当前区间；筛选后自动回到第一页。
- **before / after / metadata**：点击任意事件展开，查看变更前后 JSON、元数据、事件 ID、操作者 ID、来源 IP、支持授权 ID 与 User-Agent：

![展开 before/after](./images/41-audit-before-after.png)

- **CSV 导出**：右上角「导出 CSV」会带上**当前筛选条件**（时间窗口 + 所有过滤项），列包含 `id/created_at/event_type/actor_type/actor_id/resource_type/resource_id/project_id/grant_id/ip/user_agent/before/after/metadata`，便于交给审计/合规团队离线分析。
- **API**：`GET /api/v1/tenants/{tenant_id}/audit-events`（列表 + facets + 分页）与 `GET /api/v1/tenants/{tenant_id}/audit-events/export.csv`（流式导出），参数同名：`from`/`to`（ISO 时间）、`eventType`、`actorType`、`actorId`、`resourceType`、`resourceId`、`projectId`、`limit`（1–200）、`offset`。
- **权限门**：租户级审计仅 owner/admin/auditor，或持有 `audit:read` 作用域的 FDE 支持授权；跨租户访问统一 404 `TENANT_NOT_FOUND`，不泄露存在性。审计本身也是 append-only，界面不提供删除。

> 对象详情页仍保留对象级审计时间线（单对象的修改历史与版本对比）；审计中心用于**跨对象、跨项目**的租户级追溯与导出。

## 通知中心

高风险动作提交后，审批人会在工作台顶栏的**铃铛**上看到未读徽标（开发环境无真实成员时，通知以租户级形式展示给开发身份）。审批待办、审批结果、动作失败与同步失败都会写入 `notifications`，并汇总在 **通知中心**（`/w/{tenant}/notifications`）。不做邮件——所有提醒都在站内。

![通知中心](./images/42-notification-center.png)

- **五类事件**：`approval.pending`（待审批，发给满足审批条件且未禁用的 operator+ 成员；owner/admin 始终可批）、`approval.approved` / `approval.rejected` / `approval.cancelled`（结果通知发起人）、`action.failed`（动作失败通知发起人）、`sync.failed`（同步失败通知项目 owner/admin/builder）。
- **未读徽标**：铃铛旁边的红色圆点就是未读数；点击铃铛进入通知中心。租户首页、项目首页与 Ontology 工作台共用同一徽标，数字来自同一端点。

![铃铛与未读徽标](./images/43-notification-badge.png)

- **标记已读**：每条未读通知右侧有「标为已读」，顶部有「全部标为已读」；操作通过 BFF 写回，随后刷新页面让徽标与列表同步。
- **筛选与分页**：按「全部 / 未读」切换，每页 50 条，支持翻页。
- **权限**：JWT 用户只看发给自己的通知加租户级通知；跨租户访问统一 404 `TENANT_NOT_FOUND`。审计中心仍需要 owner/admin/auditor，而通知中心对所有租户成员开放。

**API**：`GET /api/v1/tenants/{tenant_id}/notifications`（`unreadOnly` / `limit` / `offset`，响应含 `unread` 计数）、`POST /api/v1/tenants/{tenant_id}/notifications/{notification_id}/read`、`POST /api/v1/tenants/{tenant_id}/notifications/read-all`。

## 账号安全：密码、MFA 与 OIDC 绑定

**Settings → 我的账号** 集中管理登录方式（需要真实登录；开发模式无用户记录，因此页面会给出提示）。

- **修改密码**：填写当前密码与新密码（至少 12 位）。当前密码错误返回 400 `INVALID_CURRENT_PASSWORD`；成功后其他设备的登录态仍有效，可在「会话」列表逐个撤销。
- **双因素认证（TOTP）**：点「启用 MFA」→ 用验证器 App 扫描 URI 或输入密钥 → 填 6 位验证码确认。启用后登录变成两步：密码正确先返回 `mfaRequired` 与挑战令牌，页面自动切到验证码输入；输错验证码不会消耗挑战令牌，可重试。**10 个恢复码只在启用/重新生成时显示一次**，平台只存 SHA-256 哈希；每个恢复码只能登录一次。关闭 MFA 需要验证码或恢复码。
- **OIDC 绑定**：配置了 `OIDC_*` 后，账号页列出已绑定的外部身份，并可将 IdP 签发的 ID Token 绑定到当前账号；**IdP 邮箱必须与账号邮箱完全一致**，否则 400 `OIDC_EMAIL_CONFLICT`。`/me` 的 `mfaEnabled` / `oidcLinked` 标志供 UI 直接读取。

**API**：`POST /api/v1/auth/change-password`、`GET/POST /api/v1/auth/mfa/{status,setup,enable,disable,recovery-codes}`、`POST /api/v1/auth/mfa/verify`（与 `/login` 的 `MfaRequiredResponse` 配套）、`GET /api/v1/auth/oidc/identities`。所有身份变更写租户级审计（`user.password_changed`、`user.mfa_enabled/disabled`、`user.oidc_bound`）。

**API 安全响应头（阶段 B 加固）**：所有响应（含错误与 CORS 预检）统一带 `X-Content-Type-Options: nosniff`、`X-Frame-Options: DENY`、`Referrer-Policy: strict-origin-when-cross-origin`、`Permissions-Policy`（禁用摄像头/麦克风/定位）与受限 `Content-Security-Policy`（禁止 framing/object、固定 base-uri/form-action，保留内置 API 文档可用性）。`app_env=production` 时追加 `Strict-Transport-Security: max-age=31536000; includeSubDomains`；开发环境不发送 HSTS，避免本地 HTTP 调试受影响。会话与 OIDC flow cookie 已是 `HttpOnly` + `SameSite=Lax`，生产环境追加 `Secure`。

## 审批委托

**Settings → 我的账号 → 审批委托** 允许 operator+ 成员把审批决策权临时交给同租户的另一位 operator+ 成员（例如休假期间）。创建时选择代理人、生效/结束时间与原因；委托到期或主动撤销后立即失效。

- 只转移**审批决策权**：代理人不会获得执行权限、租户角色或数据访问权，也不会出现在成员列表。
- 审批箱与通知会同时把待办送给原审批人及其当前代理人；任一人投票后，该级其他人不能再重复投。
- 代理人的投票与审计事件都会记录 `delegatedFrom`（被代理人邮箱），执行详情的投票明细里显示「代理 …」标记，方便事后区分。

![审批委托](./images/52-approval-delegation.png)

**API**：`GET/POST /api/v1/tenants/{tenant_id}/approval-delegations`、`DELETE /api/v1/tenants/{tenant_id}/approval-delegations/{id}`。开发模式没有真实用户，接口返回 `APPROVAL_DELEGATION_REAL_USER_REQUIRED`。

## 字段级脱敏与标记展示

对象详情会把 schema 里的「敏感」标记与实际发生的「已隐藏」标记分开显示：前者是定义，后者说明当前主体确实看不到原值；对象 API 响应带 `maskedFields` 列出被掩码的属性，便于客户应用做同样的提示。

本体属性可声明 `sensitive: true` 或 `classification: confidential|restricted`。对象列表、详情与 CSV 导出在返回给非特权角色（operator/builder/viewer）时会把这些字段替换为 `••••`；owner/admin 与 auditor 仍可读原值。搜索与分面早已排除敏感属性，因此脱敏后不会被绕过。脱敏在 service 层完成，REST、导出与调用同一 service 的入口行为一致。

**验证**：PG 端到端用同一 Order 对象分别以 operator 与 owner 身份读取，确认前者得到掩码、后者得到原值。

## SCIM 2.0 用户供给（P1）

**Settings → 企业身份** 由 owner/admin 创建租户级 SCIM Bearer 令牌（只存 SHA-256 摘要，明文仅显示一次），在 IdP 配置基础 URL `https://<host>/scim/v2`。服务端提供 `GET /scim/v2/ServiceProviderConfig`、`GET/POST /scim/v2/Users`、`GET/PATCH/DELETE /scim/v2/Users/{id}`；`userName` 作为登录邮箱，`userType` 映射租户角色，`active:false` / DELETE 会即时停用成员资格并撤销会话。所有供给操作写租户审计。

![SCIM 供给令牌](./images/67-scim-tokens.png)

## SAML 2.0 SSO（P1）

**Settings → 企业身份** 还可为每个租户配置一个 SAML IdP：SP 实体 ID、IdP SSO URL、IdP 实体 ID、签名证书 PEM、`email/role/displayName` 属性映射与默认角色。登录页提供「企业 SSO」入口，输入租户标识后由平台生成 AuthnRequest 并重定向到 IdP；IdP 的 SAMLResponse 回到 ACS 后，平台用配置证书验证 XML 数字签名、校验 issuer/audience/时间窗，并按断言属性 JIT 创建或更新租户成员与角色，最后签发标准 ODP 会话（Web BFF 将 token 写入 httpOnly Cookie）。

![SAML SSO 配置](./images/68-saml-config.png)

**API**：`GET/PUT/DELETE /api/v1/tenants/{id}/saml-config`、`GET /api/v1/auth/saml/authorize?tenant=<slug>`、`POST /api/v1/auth/saml/acs`（表单 `SAMLResponse` + `RelayState`）。

## 环境与版本

工作台顶栏右侧的环境徽标展示**真实状态**，不再固定显示开发文案：

- **已启用认证**（`AUTH_ENFORCE=1` 或 `AUTH_MODE=jwt`）：绿色「已登录 · v0.1.0」，悬停可看到认证方式、部署环境与 API 版本；不会再出现 `DEV MODE` 或「无登录」说明。
- **本地开发**（未启用认证）：琥珀色「开发模式 · v0.1.0」，明确提示当前是仅本地演示。

**Settings → 租户信息** 底部新增「环境与版本」面板，展示 API 上报的部署环境（development/test/production）、API 版本、当前 Web 认证状态，以及 API/数据库健康检查。徽标与面板都从 `/healthz`、`/readyz` 与同一认证开关读取，不会出现「页面说开发、路由却要求登录」的矛盾。

![工作台环境徽标](./images/46-environment-badge.png)

![环境与版本面板](./images/47-runtime-status.png)

**API**：`GET /healthz` 与 `GET /version` 现在都返回 `environment` 字段（`development` / `test` / `production`）。

## 租户时区

租户的 `timezone`（IANA 名称，如 `Asia/Shanghai`）现在贯穿 Web 时间展示：布局层解析租户时区并下发给服务端单元格与客户端组件，`formatDateTime(value, timeZone)` 统一输出本地时间与时区缩写（不再固定 UTC）。无效时区自动回退 UTC；跨时区团队不再看到错误的「今天/昨天」。

![按租户时区展示的审计时间](./images/45-tenant-timezone.png)

**API**：`/api/v1/projects` 与 dev context 的租户对象都带 `tenantTimezone` / `timezone` 字段，Web 读链无需额外探测。

## 数据导出（P1）

Settings · 数据导出为 owner/admin 提供自助全量导出：选择项目点「导出项目」，或直接点「导出租户」。请求会立即返回 `202` 与一个导出任务，后台 worker 扫描数据并生成 ZIP，页面刷新后状态变为 `completed` 即出现「下载 ZIP」。

每个 ZIP 包含：本体 schema（`schema.yaml`，租户范围按项目分到 `schemas/`）、对象 `objects.jsonl`（只含未归档对象）、审计 `audit.csv`（与审计中心同 14 列）与 `manifest.json`（范围、统计、生成时间）。下载统一走 `/api/backend` BFF，二进制流直接透传，token 不进入浏览器 JS。导出绕过字段脱敏，文件应按内部合规要求保管。

**API**：`POST /api/v1/projects/{id}/export`、`GET /api/v1/projects/{id}/exports/{exportId}`（状态）、`GET /api/v1/projects/{id}/exports/{exportId}/download`（ZIP）；租户范围对应 `POST /api/v1/tenants/{id}/export`、`GET /api/v1/tenants/{id}/exports`、`GET /api/v1/tenants/{id}/exports/{exportId}`（状态）与 `/download`。非 owner/admin 返回 403，跨租户/跨项目任务统一 404。

![项目与租户数据导出](./images/71-data-exports.png)

## 审计保留策略（P1）

审计中心底部提供 owner/admin 可用的保留策略面板：设置保留天数（0 = 永不清理）、法律保全开关，并可先「预览清理」确认过期事件数，再点「立即清理」。未显式保存策略时不会自动删除任何事件（默认 365 天仅作为展示值）。

清理不会削弱 append-only 保证：数据库触发器继续拒绝普通 UPDATE / DELETE / TRUNCATE，只有保留任务在事务内设置 `odp.audit_prune` 标记后才允许删除窗口外事件；每次清理与策略变更都会写入新的审计事件。worker 定期巡检已配置且未处于法律保全的租户。

**API**：`GET /api/v1/tenants/{id}/audit-retention`（策略）、`PUT .../audit-retention`（保存）、`GET .../audit-retention/preview`（预览）、`POST .../audit-retention/prune`（`dryRun` 控制预览/实删）。

![审计保留策略](./images/72-audit-retention.png)

---

## 用量与配额（阶段 C 计量基础）

owner/admin 可按租户设置月度用量配额并查看当期用量：`GET /api/v1/tenants/{id}/usage` 返回 `api_requests` / `object_writes` / `action_executions` / `semantic_searches` 四项的使用量、上限与百分比（自然月，UTC）；`GET/PUT /api/v1/tenants/{id}/usage-quota` 读取/保存 `limits` 与 `enforcement`。未配置配额的租户不写任何计数行，行为与之前完全一致。

当某项配置了配额且 `enforcement=true` 时，对象创建/更新、动作执行与语义检索会在写入前检查：超过上限返回 429 `USAGE_QUOTA_EXCEEDED`（含 metric / limit / period）；设置 `enforcement=false` 则只计量不拦截。幂等重放不重复计数，同一事务内被回滚的写入也不留下用量。每次配额变更写 `tenant.usage_quota_updated` 审计。

这是计费的**计量基础**，不含 Stripe/发票/多区域计费或 Marketplace；客户合同计费仍由商务流程处理。

## 接口错误文案双语（阶段 C）

REST 错误统一走 `code/message/details` 信封。`Accept-Language: en` 会把已收录的稳定错误码（如 `AUTH_REQUIRED`、`FORBIDDEN`、`NOT_FOUND`、`USAGE_QUOTA_EXCEEDED`、`DATA_RESIDENCY_VIOLATION`、`FUNCTION_CALL_FAILED` 等）切换为英文文案；默认或 `zh` 返回中文。响应头 `X-Locale` 回显实际选用语言；未收录的动态消息（含参数化细节）保持原文，不会丢失诊断信息。这是 i18n 基础，Web 全量界面文案本地化仍是独立工作。

## 自定义域名（阶段 C）

owner/admin 可用 `GET/POST /api/v1/tenants/{id}/domains` 登记租户访问域名（纯主机名、无 scheme/路径/端口、全局唯一），平台返回一次性验证 token；客户在 DNS 配置 TXT 后由管理员调 `POST .../domains/{domainId}/verify` 并回填 token 完成验证。验证分两步且写 `tenant_domain.added` / `tenant_domain.verified` 审计；平台**不主动发起外部 DNS/HTTP 请求**，符合私有化网络边界。

只有 `verified` 的域名会被用于生成绝对链接：通知中心、审批提醒等原本的 `/w/{tenant}/{project}/...` 相对路径会变成 `https://<verified-domain>/w/...`；未配置或未验证时保持相对路径，行为不变。

---

回到[手册目录](./README.md)。
