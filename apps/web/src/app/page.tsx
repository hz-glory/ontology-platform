import Link from "next/link";
import { redirect } from "next/navigation";

import { fetchApiHealth } from "@/lib/api";
import { getDemoPath } from "@/lib/ontology";
import { authEnforced } from "@/lib/session";
import { fetchSessionMe } from "@/lib/session-context";
import { settingsGet, type SettingsProject } from "@/lib/settings";
import { readLastWorkspace } from "@/lib/workspace";

export const dynamic = "force-dynamic";

const docsUrl = `${process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000"}/docs`;

const capabilities = [
  {
    title: "本体建模",
    detail: "对象、属性、关系、动作、接口与共享属性，YAML 与表单双轨编辑，diff 后发布。",
  },
  {
    title: "对象与关系",
    detail: "JSONB 对象存储、跨类型链接、搜索与分面、保存视图与批量动作。",
  },
  {
    title: "动作即契约",
    detail: "参数 schema、CEL 条件、声明式规则、权限、审批与补偿都在发布前声明。",
  },
  {
    title: "审批与审计",
    detail: "高风险动作人工网关、法定人数、超时自动取消、不可变审计事件。",
  },
  {
    title: "集成与写回",
    detail: "ERP/MES/CRM/HRM 连接、字段映射、增量同步、血缘与 outbox 写回。",
  },
  {
    title: "Agent 与 MCP",
    detail: "同一份本体自动生成 MCP 工具，Copilot 在护栏内检索、提案与执行。",
  },
];

const loop = [
  { step: "01", title: "建模", detail: "选模板或自己定义对象/关系/动作，校验并发布。" },
  { step: "02", title: "进数据", detail: "集成同步或 SQL/CSV 导入，关系自动物化。" },
  { step: "03", title: "跑动作", detail: "预览契约、提交执行，高风险进入审批箱。" },
  { step: "04", title: "看治理", detail: "执行日志、审计时间线、副作用投递与补偿。" },
];

export default async function Home() {
  // Signed-in users skip the marketing page and return to their workspace.
  const me = await fetchSessionMe();
  if (me) {
    if (!me.emailVerifiedAt) {
      redirect("/onboarding");
    }
    const projects = await settingsGet<SettingsProject[]>("/api/v1/projects").catch(
      () => [] as SettingsProject[],
    );
    const last = await readLastWorkspace();
    const lastProject = last
      ? projects.find(
          (project) => `/w/${project.tenantSlug}/p/${project.slug}` === last,
        )
      : undefined;
    const target =
      lastProject ?? projects.find((project) => project.status === "active") ?? projects[0];
    if (target) {
      redirect(`/w/${target.tenantSlug}/p/${target.slug}`);
    }
    redirect("/onboarding");
  }

  const [health, demoPath] = await Promise.all([fetchApiHealth(), getDemoPath()]);
  const apiOk = health.status === "ok";
  const secure = authEnforced();
  const primaryHref = secure ? "/login" : demoPath;
  const primaryLabel = secure ? "登录进入工作台" : "打开演示工作台";

  return (
    <main className="min-h-screen bg-paper">
      <header className="border-b border-ink/10 bg-white/70 backdrop-blur">
        <div className="mx-auto flex max-w-6xl flex-wrap items-center gap-3 px-6 py-4 md:px-10">
          <Link href="/" className="font-semibold tracking-tight">
            ODP Core
          </Link>
          <span className="text-xs text-ink/40">Ontology Delivery Platform</span>
          <div className="ml-auto flex items-center gap-2 text-sm">
            <a
              href={docsUrl}
              className="rounded-lg px-3 py-1.5 text-xs font-semibold text-ink/60 hover:bg-ink/5 hover:text-ink"
            >
              API 文档
            </a>
            {secure ? (
              <>
                <Link
                  href="/login"
                  className="rounded-lg border border-ink/10 bg-white px-3 py-1.5 text-xs font-semibold text-ink hover:bg-ink/5"
                >
                  登录
                </Link>
                <Link
                  href="/register"
                  className="rounded-lg bg-ink px-3 py-1.5 text-xs font-semibold text-white hover:bg-ink/90"
                >
                  注册
                </Link>
              </>
            ) : (
              <Link
                href={demoPath}
                className="rounded-lg bg-ink px-3 py-1.5 text-xs font-semibold text-white hover:bg-ink/90"
              >
                打开演示
              </Link>
            )}
          </div>
        </div>
      </header>

      <section className="mx-auto grid max-w-6xl gap-10 px-6 py-16 md:px-10 lg:grid-cols-[1.25fr_0.75fr] lg:py-20">
        <div>
          <p className="text-xs font-semibold uppercase tracking-[0.22em] text-accent">
            Ontology · Actions · Agents
          </p>
          <h1 className="mt-4 text-4xl font-semibold leading-tight tracking-tight md:text-5xl">
            让业务对象、动作与 Agent
            <br />
            共用一张本体。
          </h1>
          <p className="mt-5 max-w-2xl text-base leading-8 text-ink/60">
            一次建模，同时生成数据录入表单、关系浏览、动作契约、审批网关、审计事件与 MCP
            工具。先让一个客户在 30 分钟内跑通，再扩展成平台。
          </p>
          <div className="mt-8 flex flex-wrap items-center gap-3">
            <Link
              href={primaryHref}
              className="rounded-lg bg-ink px-5 py-2.5 text-sm font-semibold text-white hover:bg-ink/90"
            >
              {primaryLabel} →
            </Link>
            <a
              href={docsUrl}
              className="rounded-lg border border-ink/15 bg-white px-5 py-2.5 text-sm font-semibold text-ink hover:bg-ink/5"
            >
              查看 OpenAPI
            </a>
            {secure ? (
              <Link
                href="/register"
                className="text-sm font-semibold text-accent hover:underline"
              >
                新客户注册
              </Link>
            ) : (
              <Link href="/login" className="text-sm font-semibold text-ink/50 hover:text-ink">
                已有账号登录
              </Link>
            )}
          </div>
          <p className="mt-4 text-xs text-ink/40">
            演示路径：{demoPath} · 认证模式：{secure ? "会话登录" : "开发模式（仅本地演示）"}
          </p>
        </div>

        <div className="flex flex-col gap-4">
          <div className="rounded-2xl border border-ink/10 bg-white p-6 shadow-sm">
            <div className="flex items-center gap-2 text-sm font-medium">
              <span
                className={`h-2.5 w-2.5 rounded-full ${
                  apiOk ? "bg-emerald-500" : "bg-amber-500"
                }`}
              />
              API {apiOk ? "healthy" : "degraded"}
            </div>
            <p className="mt-2 text-xs text-ink/50">
              {health.service ?? "odp-api"} · {health.version ?? "version unknown"}
            </p>
            {health.error ? (
              <p className="mt-2 text-xs text-amber-700">{health.error}</p>
            ) : null}
            <dl className="mt-5 grid grid-cols-2 gap-3 text-xs text-ink/50">
              <div className="rounded-lg bg-ink/[0.03] px-3 py-2">
                <dt>运行时</dt>
                <dd className="mt-1 font-semibold text-ink">web · api · worker · mcp</dd>
              </div>
              <div className="rounded-lg bg-ink/[0.03] px-3 py-2">
                <dt>存储</dt>
                <dd className="mt-1 font-semibold text-ink">PostgreSQL 16</dd>
              </div>
            </dl>
          </div>

          <div className="rounded-2xl border border-ink/10 bg-ink p-6 text-white shadow-sm">
            <p className="text-xs font-semibold uppercase tracking-[0.2em] text-white/50">
              15 分钟闭环
            </p>
            <ol className="mt-4 space-y-3 text-sm">
              {[
                "注册并创建租户与项目",
                "安装模板或导入 schema 并发布",
                "导入一批对象数据",
                "执行动作 → 审批 → 查看审计",
              ].map((item, index) => (
                <li key={item} className="flex items-start gap-3">
                  <span className="mt-0.5 flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-white/10 text-[0.65rem] font-semibold">
                    {index + 1}
                  </span>
                  <span className="text-white/75">{item}</span>
                </li>
              ))}
            </ol>
          </div>
        </div>
      </section>

      <section className="border-y border-ink/10 bg-white/60">
        <div className="mx-auto max-w-6xl px-6 py-14 md:px-10">
          <div className="flex flex-col gap-2 md:flex-row md:items-end md:justify-between">
            <div>
              <h2 className="text-2xl font-semibold tracking-tight">一份 schema，六种产物</h2>
              <p className="mt-2 text-sm text-ink/55">
                本体不是文档，而是运行时：模型变化会同步到表单、API、动作与 Agent 工具。
              </p>
            </div>
            <span className="text-xs text-ink/40">Object · Link · Action · Interface · MCP</span>
          </div>
          <div className="mt-8 grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
            {capabilities.map((item) => (
              <div
                key={item.title}
                className="rounded-2xl border border-ink/10 bg-white p-5 shadow-sm"
              >
                <p className="text-sm font-semibold">{item.title}</p>
                <p className="mt-2 text-sm leading-6 text-ink/55">{item.detail}</p>
              </div>
            ))}
          </div>
        </div>
      </section>

      <section className="mx-auto max-w-6xl px-6 py-14 md:px-10">
        <h2 className="text-2xl font-semibold tracking-tight">从建模到治理的闭环</h2>
        <div className="mt-8 grid gap-4 md:grid-cols-4">
          {loop.map((item) => (
            <div key={item.step} className="rounded-2xl border border-ink/10 bg-white p-5">
              <p className="font-mono text-xs text-accent">{item.step}</p>
              <p className="mt-3 text-base font-semibold">{item.title}</p>
              <p className="mt-2 text-sm leading-6 text-ink/55">{item.detail}</p>
            </div>
          ))}
        </div>

        <div className="mt-12 flex flex-col gap-4 rounded-3xl border border-ink/10 bg-white p-8 shadow-sm md:flex-row md:items-center md:justify-between">
          <div>
            <h2 className="text-xl font-semibold tracking-tight">准备好自己走一遍了吗？</h2>
            <p className="mt-2 text-sm text-ink/55">
              {secure
                ? "登录后回到上次项目；没有账号可以注册并创建组织。"
                : "演示环境已预置制造业本体与 21 万对象，可以直接浏览、执行动作与审批。"}
            </p>
          </div>
          <div className="flex flex-wrap gap-3">
            <Link
              href={primaryHref}
              className="rounded-lg bg-ink px-5 py-2.5 text-sm font-semibold text-white hover:bg-ink/90"
            >
              {primaryLabel}
            </Link>
            <a
              href={docsUrl}
              className="rounded-lg border border-ink/15 bg-white px-5 py-2.5 text-sm font-semibold text-ink hover:bg-ink/5"
            >
              API 文档
            </a>
          </div>
        </div>
      </section>

      <footer className="border-t border-ink/10">
        <div className="mx-auto flex max-w-6xl flex-col gap-2 px-6 py-6 text-xs text-ink/45 md:flex-row md:justify-between md:px-10">
          <span>ODP Core · Ontology Delivery Platform</span>
          <span>Health: /healthz · Ready: /readyz · OpenAPI: /openapi.json</span>
        </div>
      </footer>
    </main>
  );
}
