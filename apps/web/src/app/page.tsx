import { fetchApiHealth } from "@/lib/api";

export const dynamic = "force-dynamic";

const docsUrl = `${process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000"}/docs`;

const milestones = [
  { name: "M0", detail: "骨架、CI、迁移、健康检查", state: "current" },
  { name: "M1", detail: "认证、租户、项目", state: "next" },
  { name: "M2", detail: "本体设计器与发布", state: "next" },
  { name: "M3", detail: "CSV 导入与对象浏览器", state: "next" },
  { name: "M4", detail: "动作运行时与手工录入", state: "next" },
];

function StatusDot({ ok }: { ok: boolean }) {
  return (
    <span
      className={`inline-block h-2.5 w-2.5 rounded-full ${
        ok ? "bg-emerald-500" : "bg-amber-500"
      }`}
    />
  );
}

export default async function Home() {
  const health = await fetchApiHealth();
  const apiOk = health.status === "ok";

  return (
    <main className="mx-auto flex min-h-screen max-w-6xl flex-col gap-10 px-6 py-14 md:px-10">
      <header className="flex flex-col gap-4 border-b border-ink/10 pb-8 md:flex-row md:items-end md:justify-between">
        <div>
          <p className="text-sm font-medium uppercase tracking-[0.25em] text-accent">
            Ontology Delivery Platform
          </p>
          <h1 className="mt-3 text-4xl font-semibold tracking-tight md:text-5xl">
            ODP Core
          </h1>
          <p className="mt-3 max-w-2xl text-base leading-7 text-ink/60">
            用一份 schema 驱动业务对象、手工录入、动作、审批、审计和 agent 工具。
            当前处于 M0：先把可运行、可迁移、可观测的骨架打通。
          </p>
        </div>
        <div className="rounded-2xl border border-ink/10 bg-white px-5 py-4 shadow-sm">
          <div className="flex items-center gap-2 text-sm font-medium">
            <StatusDot ok={apiOk} />
            API {apiOk ? "healthy" : "degraded"}
          </div>
          <p className="mt-2 text-xs text-ink/50">
            {health.service ?? "odp-api"} · {health.version ?? "version unknown"}
          </p>
          {health.error ? (
            <p className="mt-2 max-w-[16rem] text-xs text-amber-700">{health.error}</p>
          ) : null}
        </div>
      </header>

      <section className="grid gap-4 md:grid-cols-3">
        <div className="rounded-2xl border border-ink/10 bg-white p-6 shadow-sm">
          <p className="text-xs font-semibold uppercase tracking-[0.2em] text-ink/40">
            Runtime
          </p>
          <p className="mt-4 text-2xl font-semibold">4 processes</p>
          <p className="mt-2 text-sm leading-6 text-ink/60">
            web、api、worker、mcp 通过 PostgreSQL 和共享 Python 包解耦部署。
          </p>
        </div>
        <div className="rounded-2xl border border-ink/10 bg-white p-6 shadow-sm">
          <p className="text-xs font-semibold uppercase tracking-[0.2em] text-ink/40">
            Data
          </p>
          <p className="mt-4 text-2xl font-semibold">PostgreSQL 16</p>
          <p className="mt-2 text-sm leading-6 text-ink/60">
            初始迁移已包含 tenants、projects 和 job_queue；后续按里程碑扩展。
          </p>
        </div>
        <div className="rounded-2xl border border-ink/10 bg-white p-6 shadow-sm">
          <p className="text-xs font-semibold uppercase tracking-[0.2em] text-ink/40">
            Contract
          </p>
          <p className="mt-4 text-2xl font-semibold">PRD v0.1</p>
          <p className="mt-2 text-sm leading-6 text-ink/60">
            所有接口、schema 和里程碑以仓库根目录的 odp-prd.md 为准。
          </p>
        </div>
      </section>

      <section className="grid gap-6 lg:grid-cols-[1.3fr_0.7fr]">
        <div className="rounded-2xl border border-ink/10 bg-white p-6 shadow-sm">
          <div className="flex items-center justify-between">
            <h2 className="text-lg font-semibold">Milestones</h2>
            <span className="rounded-full bg-accent/10 px-3 py-1 text-xs font-medium text-accent">
              M0 in progress
            </span>
          </div>
          <ol className="mt-5 space-y-3">
            {milestones.map((milestone) => (
              <li
                key={milestone.name}
                className="flex items-center gap-4 rounded-xl border border-ink/5 px-4 py-3"
              >
                <span
                  className={`flex h-10 w-10 shrink-0 items-center justify-center rounded-lg text-sm font-semibold ${
                    milestone.state === "current"
                      ? "bg-accent text-white"
                      : "bg-ink/5 text-ink/50"
                  }`}
                >
                  {milestone.name}
                </span>
                <span className="text-sm text-ink/70">{milestone.detail}</span>
              </li>
            ))}
          </ol>
        </div>

        <div className="rounded-2xl border border-ink/10 bg-ink p-6 text-white shadow-sm">
          <p className="text-xs font-semibold uppercase tracking-[0.2em] text-white/50">
            Next
          </p>
          <h2 className="mt-4 text-2xl font-semibold">M1 认证与租户</h2>
          <p className="mt-3 text-sm leading-6 text-white/60">
            注册、登录、refresh token、租户、成员、邀请和 onboarding。
          </p>
          <a
            className="mt-6 inline-flex rounded-lg bg-white px-4 py-2 text-sm font-semibold text-ink"
            href={docsUrl}
          >
            Open API docs
          </a>
        </div>
      </section>

      <footer className="mt-auto flex flex-col gap-2 border-t border-ink/10 pt-6 text-xs text-ink/50 md:flex-row md:justify-between">
        <span>ODP Core v0.1 · M0</span>
        <span>Health: /healthz · Ready: /readyz · Queue: job_queue</span>
      </footer>
    </main>
  );
}
