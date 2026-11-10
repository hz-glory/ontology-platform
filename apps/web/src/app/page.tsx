import Link from "next/link";

import { fetchApiHealth } from "@/lib/api";
import { getDemoPath, SEED_EDITOR_PATH } from "@/lib/ontology";

export const dynamic = "force-dynamic";

const docsUrl = `${process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000"}/docs`;

const milestones = [
  { name: "E0", detail: "运行时骨架、CI、迁移、健康检查", state: "done" },
  { name: "E1", detail: "本体建模核心：API + Web 编辑闭环", state: "current" },
  { name: "E2", detail: "对象数据、手工录入、CSV 导入", state: "next" },
  { name: "E3", detail: "动作运行时、审批、审计", state: "next" },
  { name: "E4", detail: "认证、租户、成员、onboarding", state: "next" },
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
  const demoPath = await getDemoPath();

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
            当前处于 E1：本体校验、发布 API、只读浏览与 YAML 草稿编辑闭环已经可用。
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
          <Link
            href={demoPath}
            className="mt-4 inline-flex rounded-lg bg-ink px-3 py-2 text-xs font-semibold text-white"
          >
            打开 demo 本体 →
          </Link>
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
            所有接口、schema 和里程碑以 docs/odp-prd.md 为准。
          </p>
        </div>
      </section>

      <section className="grid gap-6 lg:grid-cols-[1.3fr_0.7fr]">
        <div className="rounded-2xl border border-ink/10 bg-white p-6 shadow-sm">
          <div className="flex items-center justify-between">
            <h2 className="text-lg font-semibold">Milestones</h2>
            <span className="rounded-full bg-accent/10 px-3 py-1 text-xs font-medium text-accent">
              E1 in progress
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
                      : milestone.state === "done"
                        ? "bg-emerald-600 text-white"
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
            Now
          </p>
          <h2 className="mt-4 text-2xl font-semibold">E1 本体编辑闭环</h2>
          <p className="mt-3 text-sm leading-6 text-white/60">
            除对象、关系、动作和版本浏览外，YAML 草稿现在支持保存、校验、Diff、发布与重置。
            下一轮补表单化设计器。
          </p>
          <div className="mt-6 flex flex-wrap gap-2">
            <Link
              className="inline-flex rounded-lg bg-white px-4 py-2 text-sm font-semibold text-ink"
              href={SEED_EDITOR_PATH}
            >
              Open draft editor
            </Link>
            <a
              className="inline-flex rounded-lg border border-white/20 px-4 py-2 text-sm font-semibold text-white"
              href={docsUrl}
            >
              API docs
            </a>
          </div>
        </div>
      </section>

      <footer className="mt-auto flex flex-col gap-2 border-t border-ink/10 pt-6 text-xs text-ink/50 md:flex-row md:justify-between">
        <span>ODP Core v0.1 · E1</span>
        <span>Health: /healthz · Ready: /readyz · Queue: job_queue</span>
      </footer>
    </main>
  );
}
