import type { Metadata } from "next";
import Link from "next/link";
import type { ReactNode } from "react";

import { OntologyNav } from "@/components/ontology/OntologyNav";
import { SupportGrantBanner } from "@/components/auth/SupportGrantBanner";
import { isApiError } from "@/lib/api";
import {
  SEED_ONTOLOGY_PATH,
  getDevContext,
  ontologyBasePath,
} from "@/lib/ontology";

export const dynamic = "force-dynamic";

export const metadata: Metadata = {
  title: "Ontology · ODP Core",
};

type OntologyLayoutProps = {
  children: ReactNode;
  params: Promise<{ tenant: string; project: string }>;
};

export default async function OntologyLayout({ children, params }: OntologyLayoutProps) {
  const { tenant, project } = await params;

  let context;
  try {
    context = await getDevContext(tenant, project);
  } catch (error) {
    return <ContextFailure tenant={tenant} project={project} error={error} />;
  }

  const basePath = ontologyBasePath(context.tenant.slug, context.project.slug);

  return (
    <div className="min-h-screen bg-paper">
      <SupportGrantBanner />
      <header className="border-b border-ink/10 bg-white/80 backdrop-blur">
        <div className="mx-auto max-w-7xl px-6 py-5 md:px-8">
          <div className="flex flex-wrap items-center gap-3 text-sm">
            <Link href="/" className="font-semibold tracking-tight text-ink">
              ODP Core
            </Link>
            <span className="text-ink/20">/</span>
            <span className="text-ink/50">Ontology Delivery Platform</span>
            <span className="ml-auto inline-flex items-center gap-1.5 rounded-full border border-amber-200 bg-amber-50 px-3 py-1 text-xs font-semibold text-amber-800">
              <span className="h-1.5 w-1.5 rounded-full bg-amber-500" />
              DEV MODE
            </span>
            <span className="rounded-full border border-accent/20 bg-accent/10 px-3 py-1 text-xs font-semibold text-accent">
              DRAFT EDITING
            </span>
          </div>

          <div className="mt-5 flex flex-col gap-3 md:flex-row md:items-end md:justify-between">
            <div>
              <p className="text-xs font-medium uppercase tracking-[0.2em] text-ink/40">
                {context.tenant.name} / {context.project.name}
              </p>
              <h1 className="mt-2 text-3xl font-semibold tracking-tight md:text-4xl">
                Ontology
              </h1>
              <p className="mt-2 max-w-3xl text-sm leading-6 text-ink/55">
                当前使用开发上下文解析 tenant / project，无登录。索引页读取最新已发布本体；编辑页写入工作 draft。
              </p>
            </div>
            <div className="rounded-xl border border-ink/10 bg-white px-4 py-3 text-xs text-ink/50">
              <p>
                tenant <span className="font-mono text-ink/70">{context.tenant.slug}</span>
              </p>
              <p className="mt-1">
                project <span className="font-mono text-ink/70">{context.project.slug}</span>
              </p>
            </div>
          </div>

          <OntologyNav basePath={basePath} />
        </div>
      </header>

      <main className="mx-auto max-w-7xl px-6 py-10 md:px-8">{children}</main>

      <footer className="mx-auto flex max-w-7xl flex-col gap-2 border-t border-ink/10 px-6 py-6 text-xs text-ink/45 md:flex-row md:justify-between md:px-8">
        <span>Development context · no authentication</span>
        <span>Ontology API v1 · read-only indexes · draft editing</span>
      </footer>
    </div>
  );
}

function ContextFailure({
  tenant,
  project,
  error,
}: {
  tenant: string;
  project: string;
  error: unknown;
}) {
  const code = isApiError(error) ? error.code : "UNKNOWN";
  const message =
    error instanceof Error ? error.message : "无法从 API 解析开发上下文。";

  return (
    <main className="mx-auto flex min-h-screen max-w-3xl items-center px-6 py-16">
      <div className="w-full rounded-3xl border border-ink/10 bg-white p-8 shadow-sm">
        <p className="text-xs font-semibold uppercase tracking-[0.22em] text-amber-700">
          Development context unavailable
        </p>
        <h1 className="mt-3 text-3xl font-semibold tracking-tight">无法打开本体页面</h1>
        <p className="mt-3 text-sm leading-6 text-ink/60">
          tenant <span className="font-mono text-ink/80">{tenant}</span> / project{" "}
          <span className="font-mono text-ink/80">{project}</span>
        </p>
        <div className="mt-5 rounded-xl border border-ink/10 bg-ink/[0.02] px-4 py-3 text-sm">
          <p className="font-mono text-xs text-ink/45">{code}</p>
          <p className="mt-1 text-ink/65">{message}</p>
        </div>
        <p className="mt-5 text-sm leading-6 text-ink/55">
          请确认 API 已启动、已执行 <code className="rounded bg-ink/5 px-1 py-0.5">make seed</code>，
          且 API 进程使用 <code className="rounded bg-ink/5 px-1 py-0.5">AUTH_MODE=dev</code>。
        </p>
        <div className="mt-6 flex flex-wrap gap-3">
          <Link
            href={SEED_ONTOLOGY_PATH}
            className="rounded-lg bg-ink px-4 py-2 text-sm font-semibold text-white"
          >
            打开 seed 示例
          </Link>
          <Link
            href="/"
            className="rounded-lg border border-ink/10 bg-white px-4 py-2 text-sm font-semibold text-ink"
          >
            返回首页
          </Link>
        </div>
      </div>
    </main>
  );
}
