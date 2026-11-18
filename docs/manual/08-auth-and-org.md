# 08 · 认证与组织

平台支持多租户：一个组织（租户）内可以有多个项目，每个项目有自己的本体、数据与动作。本章介绍登录认证与组织管理。

## 登录与注册

- **邮箱密码**：注册 → 邮箱验证（控制台令牌）→ 登录；支持会话刷新与登出（access/refresh 双 token 旋转，旧令牌即时失效）。
- **OIDC 单点登录**：对接企业 IdP（支持 PKCE），首次登录自动开通账号并绑定租户。
- **开发模式**（`AUTH_MODE=dev`）：本地演示免登录直接浏览；生产环境强制禁用开发模式与默认密钥。

![登录页](./images/01-login.png)

## 租户与项目

- **租户（Tenant）**：一个组织一个租户，数据完全隔离——跨租户访问统一 404，不泄露存在性。
- **项目（Project）**：租户内的工作单元（一个本体 + 一套数据 + 一组动作）。可设租户级项目数上限，归档后写操作拒绝（409）。

## 成员、角色与组

**Settings** 管理组织成员与权限：

![组织设置](./images/16-settings.png)

- **成员**：邀请（邮件令牌）→ 接受 → 建号入租户；角色变更即时生效并写审计。
- **角色**：`owner / admin / operator / viewer`——从只读到完全管理。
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

## 审计

成员/角色/组变更、登录/登出/会话事件全部写入审计事件（append-only），与对象/动作审计同库可查。

---

回到[手册目录](./README.md)。
