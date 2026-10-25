# ODP Core 工作进展

> 这是当前唯一的进度交接文件。后续每次暂停前更新本文件，下一次从这里继续。
> 工作目录：`/Users/xiejinian/projects/ontology-platform`
> 最后更新：2026-10-25

## 1. 当前状态

| 项 | 状态 |
|---|---|
| 当前分支 | `main` |
| M0 基线提交 | `bc8f860 chore: bootstrap ODP Core M0 runtime` |
| 当前里程碑 | M1：认证、租户、成员、项目、Onboarding |
| M1 状态 | 配置基础完成；下一步 `security.py` |
| 工作区 | 本文件提交后应保持 clean |

### 本轮已完成

- 完成并验证 M0 全部骨架。
- 初始化 git 仓库，M0 已提交。
- 将 PRD、方案、调研和 Palantir 设计文档迁移到 `docs/`，并更新仓库内引用。
- 开始 M1，新增：
  - `packages/core/odp_core/enums.py`
  - 包含 `Role`、`UserStatus`、`AuthTokenType`、`ProjectStatus`、`ActorType`、`EmailTemplate`
  - 该文件目前没有被任何代码引用。
- 完成 M1 配置基础：
  - 新增 `argon2-cffi`、`PyJWT`、`email-validator` 依赖并更新 `uv.lock`。
  - `Settings` 增加 JWT（secret/issuer/audience/TTL）、密码最小长度、登录限流、SMTP、交易邮件 TTL、邀请 TTL、项目上限。
  - 生产环境拒绝默认或过短的 `JWT_SECRET`；`SMTP_FROM` 做邮箱格式校验。
  - `.env.example` 同步新增配置。

### 已暂停事项

- 未开始 M1 的 `security.py`、模型、迁移、API、UI。
- 未修改 PRD、schema、M0 基线。
- 临时 PostgreSQL 已停止；本地服务进程已清理。

## 2. M0 交付与验证记录

### 已交付

```text
apps/api             FastAPI 服务，/healthz /readyz /version
apps/mcp             MCP 服务壳，/healthz /readyz，POST /mcp 返回 501
apps/worker          PostgreSQL job_queue 拉取/重试骨架，无业务 handler
apps/web             Next.js 15 App Router 状态页，/healthz
packages/core        UUIDv7、settings、结构化日志、枚举
packages/db          SQLAlchemy 模型、session、Alembic
infra/docker         共享 Python 镜像
scripts              dev.sh、smoke.sh、seed.py
docs/adr             0001 M0 runtime layout
.github/workflows    CI：Python、schema、迁移、web、docker build
```

### M0 数据库

- 迁移：`packages/db/migrations/versions/0001_initial.py`
- 表：`tenants`、`projects`、`job_queue`
- UUID 主键由应用侧 UUIDv7 生成。
- `make seed` 当前只创建：
  - tenant `acme` / `Acme Retail`
  - project `retail-supply-chain` / `Retail Supply Chain`

### 已验证命令

```bash
cd /Users/xiejinian/projects/ontology-platform

uv sync --extra dev
make check
# 12 passed
# ruff passed
# mypy passed
# schema validate passed

make migration-check     # 需要真实 PostgreSQL
make seed                # 需要真实 PostgreSQL

cd apps/web
npm ci
npm run lint
npm run typecheck
npm run build
```

### 真实 PostgreSQL 验证

本机没有 Docker daemon。使用临时 `pgserver` 内置的 PostgreSQL 16 做了验证：

- 临时 Python venv：`/tmp/odp-pgvenv`
- 临时数据目录：`/tmp/odp-pgdata`
- 验证过：
  - `alembic upgrade head`
  - `alembic current` → `0001_initial (head)`
  - `alembic check` → 无 drift
  - `alembic downgrade base` → `upgrade head` 往返
  - `scripts/seed.py`
  - `/readyz` 在数据库可用时 200，不可用时 503
  - worker `process_one()` 能 claim 未知 job 并按退避重试
  - `scripts/smoke.sh` 对 API/MCP/Web 通过
- 临时数据库已停止，数据目录保留在 `/tmp/odp-pgdata`，可重新启动或删除。

### 前端验证

- 使用便携 Node 22：`/tmp/odp-node/bin`（如已不存在，重新下载 Node 22）。
- `npm ci` 已通过；`package-lock.json` 已修复为跨平台可选依赖完整，CI/Dockerfile 使用 `npm ci`。
- Next.js 15.5.28 + React 19.3.1 构建通过。
- standalone 产物模拟 Docker 启动后，`/healthz` 和首页正常。
- 已知：
  - `next lint` 在 Next 15 有 deprecated 提示，但 lint 通过。
  - `npm start` 与 `output: standalone` 会提示应使用 `node .next/standalone/server.js`；Docker 路径已经是 standalone。
  - FastAPI TestClient 有 Starlette `httpx` deprecation warning，测试通过。

### Docker 状态

- `docker-compose.yml`、Python/Web Dockerfile 已写。
- 本机没有 Docker，未实际构建镜像。
- CI 中已配置 `docker compose config` 和两个镜像构建。

## 3. M1 目标与范围

PRD：`odp-prd.md` 的 5.1、5.2、5.3、7.3、11.1、11.2 Phase 2。

M1 验收目标：

> 注册 → 创建租户/默认项目 → 登录 → 邀请成员 → 成员接受邀请 → 进入项目。

本里程碑只做认证与租户/项目基础，不进入 M2 本体设计器。

### 计划实现

1. 数据库表（迁移 `0002_auth_tenancy`）
   - `users`
   - `user_identities`（先建表，OIDC 可后接）
   - `sessions`
   - `auth_tokens`
   - `invitations`
   - `memberships`
   - `groups`
   - `group_members`
   - `audit_events`（M1 成员/项目写操作需要）
   - 扩展 `tenants`：`timezone`、`locale`
   - 扩展 `projects`：`description`、`template_source`

2. 安全基础设施
   - Argon2id 密码哈希
   - JWT access token
   - 随机 refresh token，DB 只存 SHA-256 hash
   - refresh token 旋转
   - 邮箱验证 token、重置密码 token、邀请 token
   - 登录限流（进程内，测试环境关闭；P1 换 Redis）
   - 生产环境默认 JWT secret 检查

3. API（`/api/v1`）
   - `POST /auth/register`
   - `POST /auth/login`
   - `POST /auth/refresh`
   - `POST /auth/logout`
   - `POST /auth/verify-email`
   - `POST /auth/resend-verification`
   - `POST /auth/forgot-password`
   - `POST /auth/reset-password`
   - `POST /auth/accept-invite`
   - `GET /me`、`PATCH /me`
   - `GET /me/sessions`、`DELETE /me/sessions/{id}`
   - `GET /tenants`、`GET /tenants/{id}`、`PATCH /tenants/{id}`
   - 成员：列表、邀请、改角色、移除
   - 组：列表、创建、更新、删除、组成员查询/替换
   - 项目：列表、创建、详情、更新、归档
   - Onboarding：状态读取、租户更新、默认项目更新

4. 邮件
   - 通过 `job_queue` 入队 `email.send`
   - worker 注册 email handler
   - 模板：邮箱验证、重置密码、邀请
   - 本地 MailHog；`EMAIL_BACKEND=console` 可作为无 SMTP 回退
   - 所有 token 只通过链接传递，不返回给前端

5. RBAC 与租户隔离
   - 角色：owner/admin/builder/operator/viewer/auditor
   - 非成员访问租户/项目统一 404
   - builder+ 创建/编辑项目
   - owner/admin 管理成员和组、归档项目
   - 至少保留一个 owner
   - owner 不能移除自己
   - 移除成员后撤销其 sessions
   - 未验证用户只允许访问 onboarding 和自身基础信息

6. Web
   - `/login`
   - `/register`
   - `/verify-email`
   - `/forgot-password`
   - `/reset-password`
   - `/accept-invite`
   - `/onboarding`
   - `/w/[tenant]/home`
   - `/w/[tenant]/projects`
   - `/w/[tenant]/settings/members`
   - Next 服务端 route handler/server action 代理 API，token 放 HttpOnly cookie
   - 添加对应 loading/error/empty 状态

7. 测试
   - 单元：密码、token、slug、JWT
   - 集成：注册、登录、refresh 旋转、logout、验证、重置、邀请、角色、项目、组、租户隔离
   - 前端：typecheck + build；E2E 可在 M1 完成后再补 Playwright
   - 迁移：`alembic check`、upgrade/downgrade 往返

## 4. 待确认决策

这些是 M1 开始前需要拍板或至少按建议实现的点：

1. **注册自动建租户/项目**
   - PRD 5.1 写“注册后创建用户、租户、默认项目，角色 owner”，同时 onboarding 又要求填租户/项目。
   - 建议：注册时自动创建租户 + 默认项目，onboarding 只做更新和引导；避免用户撞到空仪表盘。

2. **未验证邮箱的访问边界**
   - PRD 5.1 写“只能访问 onboarding”。
   - 建议：`/auth/*`、`/me`、`/onboarding/*` 允许未验证；租户/项目/成员/组正式 API 要求 `email_verified_at`，否则 403 `EMAIL_NOT_VERIFIED`。

3. **OIDC 范围**
   - PRD 5.1 要求 Google/Microsoft/Keycloak。
   - 建议：本轮先完成邮箱密码闭环；先提供 OIDC 配置和明确的 501/未配置响应，完整 OIDC code flow 下一小步补。若要求 M1 必须包含 OIDC，则需增加 Authlib、state/PKCE、callback 和测试。

4. **审计表提前到 M1**
   - PRD 把审计 API 放 M4，但 5.2 要求角色变更写审计。
   - 建议：M1 建 `audit_events` 表并写事件，M4 再做查询/导出 API。

5. **refresh token 传递**
   - 建议 API 返回 JSON token 以方便测试；Web 代理层将 refresh token 写入 HttpOnly/SameSite cookie，浏览器不直接访问 FastAPI。

## 5. 下次继续的确切步骤

按以下顺序，不要一次性跳到 M2：

1. [x] 更新 `pyproject.toml`：`argon2-cffi`、`pyjwt`、`email-validator`。
2. [x] 扩展 `odp_core/settings.py`：JWT、邮件、邀请、限流、项目上限。
3. 新增 `odp_core/security.py`：Argon2、JWT、opaque token、hash、slugify。
4. 扩展 `odp_db/models.py` 并新增 `0002_auth_tenancy.py`。
5. 补 `odp_api/errors.py`、认证依赖、RBAC 依赖。
6. 实现 auth / me / tenants / members / groups / projects / onboarding 路由。
7. 实现 `odp_worker` email handler 和模板。
8. 写集成测试并跑：
   ```bash
   make check
   make migration-check
   ```
9. 再实现 Web 登录、注册、验证、Onboarding、项目/成员页面。
10. 更新 `README.md`、本文件、必要时新增 ADR。
11. 最后提交 M1。

> 当前只做第 3 步，完成并验证后暂停。不要在同一轮继续第 4 步。

## 6. 环境恢复提示

### Python

```bash
cd /Users/xiejinian/projects/ontology-platform
uv sync --extra dev
```

### 真实 PostgreSQL（无 Docker 时）

```bash
uv venv /tmp/odp-pgvenv --python 3.12
uv pip install --python /tmp/odp-pgvenv/bin/python pgserver

rm -rf /tmp/odp-pgdata
/tmp/odp-pgvenv/bin/python - <<'PY'
from pgserver import get_server
server = get_server('/tmp/odp-pgdata', cleanup_mode=None)
print(server.get_uri())
PY
```

然后创建 `odp` 角色/数据库，并使用类似：

```bash
export DATABASE_URL='postgresql+psycopg://odp:odp@/odp?host=/private/tmp/odp-pgdata'
uv run alembic -c packages/db/alembic.ini upgrade head
uv run python scripts/seed.py
```

停止：

```bash
/tmp/odp-pgvenv/lib/python3.12/site-packages/pgserver/pginstall/bin/pg_ctl \
  -D /private/tmp/odp-pgdata stop -m fast
```

### Web

```bash
# 如果 /tmp/odp-node 不存在，重新下载 Node 22 x64 到 /tmp/odp-node
export PATH=/tmp/odp-node/bin:$PATH
cd apps/web
npm ci
npm run lint
npm run typecheck
npm run build
```

## 7. 已知注意点

- 本机 `brew` 在 Intel macOS 上安装 `postgresql@16 node@22` 很慢且最终被中止；不要依赖 brew 完成验证。
- `schema/validate.py` 在 `uv run` 下可运行；PRD 中的 `python schema/validate.py` 需要先安装 dev 依赖。
- 现有 PRD/方案文档有 Markdown 行尾双空格，`git diff --check` 会报 trailing whitespace，这是原文档格式，不要误删。
- 新生成文件不要留多余 EOF 空行；提交前用：
  ```bash
  git diff --cached --check -- . ':!docs/odp-prd.md' ':!docs/odp-solution.md' ':!docs/oss-landscape.md' ':!docs/palantir-l0-basic-plan.md' ':!docs/palantir-ui-reverse.md'
  ```
- M0 提交使用临时身份：
  ```bash
  git -c user.name="ODP Core" -c user.email="odp@localhost" commit ...
  ```
  仓库没有配置持久 git 身份。
- `next lint` 是 Next 15 的旧命令；M2 前可考虑迁移到 ESLint CLI，但不是 M1 阻塞项。
- FastAPI/Starlette 的 TestClient 弃用警告来自 `httpx`，当前测试全部通过；如未来要求零 warning，再迁移到 `httpx2`。
- `uv.lock` 通过 `[tool.uv]` 约束 `argon2-cffi-bindings<26`：26.x 不再提供 macOS x86_64 wheel，本机 Intel 会现场编译且极慢；25.1.0 有可用 wheel。

## 8. 当前待办勾选

- [x] M0 仓库/CI/Compose/迁移/健康检查
- [x] M0 本地 Python/Web/真实 PG 验证
- [x] M0 提交
- [x] 设计/PRD 文档迁移到 `docs/`
- [x] 新增 M1 共享枚举（未接入）
- [x] M1 依赖与 settings
- [ ] M1 模型与迁移
- [ ] M1 密码/JWT/refresh
- [ ] M1 注册/登录/验证/重置
- [ ] M1 租户/成员/组/项目 API
- [ ] M1 RBAC 与租户隔离测试
- [ ] M1 邮件 job + 模板
- [ ] M1 Onboarding API
- [ ] M1 Web 登录/注册/Onboarding/项目/成员
- [ ] M1 全量测试与提交
