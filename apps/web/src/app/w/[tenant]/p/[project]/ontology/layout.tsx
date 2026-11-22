import type { Metadata } from "next";
import Link from "next/link";
import type { ReactNode } from "react";

import { OntologyNav } from "@/components/ontology/OntologyNav";
import { SupportGrantBanner } from "@/components/auth/SupportGrantBanner";
import { WorkspaceBar } from "@/components/workspace/WorkspaceBar";
import { isApiError } from "@/lib/api";
import { unreadNotificationCount } from "@/lib/notifications";
import { authEnforced } from "@/lib/session";
import { getRuntimeInfo } from "@/lib/runtime";
import {
  SEED_ONTOLOGY_PATH,
  getDevContext,
  ontologyBasePath,
} from "@/lib/ontology";
import { listTenants, loadProjects, pendingApprovalCount } from "@/lib/workspace";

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
  const [tenants, projects, pending, unread] = await Promise.all([
    listTenants(),
    loadProjects(context.tenant.id),
    pendingApprovalCount(context.project.id),
    unreadNotificationCount(context.tenant.id),
  ]);
  const secure = authEnforced();
  const runtime = await getRuntimeInfo();
  const projectHome = `/w/${context.tenant.slug}/p/${context.project.slug}`;

  return (
    <div className="min-h-screen bg-paper">
      <SupportGrantBanner />
      <header className="border-b border-ink/10 bg-white/80 backdrop-blur">
        <div className="mx-auto max-w-7xl px-6 py-5 md:px-8">
          <WorkspaceBar
            tenants={tenants}
            tenantSlug={context.tenant.slug}
            projects={projects}
            projectSlug={context.project.slug}
            pendingApprovals={pending}
            approvalsHref={`${basePath}/actions/approvals`}
            unreadNotifications={unread}
          />

          <div className="mt-6 flex flex-col gap-3 md:flex-row md:items-end md:justify-between">
            <div>
              <p className="text-xs font-medium uppercase tracking-[0.2em] text-ink/40">
                <Link href={`/w/${context.tenant.slug}`} className="hover:text-accent">
                  {context.tenant.name}
                </Link>
                <span className="px-1.5 text-ink/20">/</span>
                <Link href={projectHome} className="hover:text-accent">
                  {context.project.name}
                </Link>
              </p>
              <h1 className="mt-2 text-3xl font-semibold tracking-tight md:text-4xl">
                Ontology
              </h1>
              <p className="mt-2 max-w-3xl text-sm leading-6 text-ink/55">
                {secure
                  ? "已登录会话解析 tenant / project，权限按租户成员与角色校验。索引页读取最新已发布本体；编辑页写入工作 draft。"
                  : "开发模式：无需登录，使用本地开发上下文解析 tenant / project。索引页读取最新已发布本体；编辑页写入工作 draft。"}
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
        <span>
          {secure ? "已登录会话" : "开发模式 · 无需登录"}
          {runtime.version !== "unknown" ? ` · ODP Core v${runtime.version}` : ""}
        </span>
        <span>Ontology API v1 · 只读索引 · 草稿编辑</span>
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
  const secure = authEnforced();
  const code = isApiError(error) ? error.code : "UNKNOWN";
  const message =
    error instanceof Error
      ? error.message
      : secure
        ? "无法解析当前账号可访问的工作区。"
        : "无法从 API 解析开发上下文。";

  return (
    <main className="mx-auto flex min-h-screen max-w-3xl items-center px-6 py-16">
      <div className="w-full rounded-3xl border border-ink/10 bg-white p-8 shadow-sm">
        <p className="text-xs font-semibold uppercase tracking-[0.22em] text-amber-700">
          {secure ? "Workspace unavailable" : "开发模式 · 上下文不可用"}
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
          {secure ? (
            <>
              请确认当前账号已登录，并且是 tenant{" "}
              <span className="font-mono text-ink/75">{tenant}</span> 的成员；跨租户访问会统一返回 404。
            </>
          ) : (
            <>
              请确认 API 已启动、已执行{" "}
              <code className="rounded bg-ink/5 px-1 py-0.5">make seed</code>，且 API
              进程使用 <code className="rounded bg-ink/5 px-1 py-0.5">AUTH_MODE=dev</code>。
            </>
          )}
        </p>
        <div className="mt-6 flex flex-wrap gap-3">
          {secure ? null : (
            <Link
              href={SEED_ONTOLOGY_PATH}
              className="rounded-lg bg-ink px-4 py-2 text-sm font-semibold text-white"
            >
              打开 seed 示例
            </Link>
          )}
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
