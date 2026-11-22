import Link from "next/link";

import { WorkspaceSwitcher } from "@/components/workspace/WorkspaceSwitcher";
import { getRuntimeInfo } from "@/lib/runtime";

type WorkspaceBarProps = {
  tenants: Array<{ slug: string; name: string }>;
  tenantSlug: string;
  projects: Array<{ slug: string; name: string; status?: string }>;
  projectSlug?: string;
  pendingApprovals?: number | null;
  approvalsHref?: string;
  unreadNotifications?: number | null;
};

/**
 * Shared top bar for the tenant home, project home and ontology workspace:
 * product mark, tenant/project switcher, approvals shortcut and environment
 * badge. The badge is derived from the same auth switch as the middleware:
 * authenticated deployments show the real session state and API version,
 * while the development badge only appears when auth is not enforced (P0-8).
 */
export async function WorkspaceBar({
  tenants,
  tenantSlug,
  projects,
  projectSlug,
  pendingApprovals,
  approvalsHref,
  unreadNotifications,
}: WorkspaceBarProps) {
  const runtime = await getRuntimeInfo();
  const secure = runtime.authEnforced;
  const version = runtime.version === "unknown" ? null : runtime.version;
  const badgeLabel = secure ? "已登录" : "开发模式";

  return (
    <div className="flex flex-wrap items-center gap-3 text-sm">
      <Link href="/" className="shrink-0 font-semibold tracking-tight text-ink">
        ODP Core
      </Link>
      <span aria-hidden className="text-ink/20">
        /
      </span>
      <WorkspaceSwitcher
        tenants={tenants}
        tenantSlug={tenantSlug}
        projects={projects}
        projectSlug={projectSlug}
      />

      <div className="ml-auto flex flex-wrap items-center gap-2">
        {typeof pendingApprovals === "number" && pendingApprovals > 0 ? (
          <Link
            href={approvalsHref ?? `/w/${tenantSlug}`}
            className="inline-flex items-center gap-1.5 rounded-full border border-amber-200 bg-amber-50 px-3 py-1 text-xs font-semibold text-amber-800 hover:bg-amber-100"
          >
            <span className="h-1.5 w-1.5 rounded-full bg-amber-500" />
            待审批 {pendingApprovals}
          </Link>
        ) : null}
        <Link
          href={`/w/${tenantSlug}/notifications`}
          aria-label="通知中心"
          title="通知中心"
          className="relative inline-flex h-8 w-8 items-center justify-center rounded-lg border border-ink/10 bg-white text-ink/70 transition hover:bg-ink/5"
        >
          <svg
            aria-hidden
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            strokeWidth="1.8"
            className="h-4 w-4"
          >
            <path
              strokeLinecap="round"
              strokeLinejoin="round"
              d="M15 17h5l-1.4-1.4A2 2 0 0 1 18 14.2V11a6 6 0 0 0-12 0v3.2a2 2 0 0 1-.6 1.4L4 17h5m6 0a3 3 0 0 1-6 0m6 0H9"
            />
          </svg>
          {typeof unreadNotifications === "number" && unreadNotifications > 0 ? (
            <span className="absolute -right-1.5 -top-1.5 inline-flex min-w-[18px] items-center justify-center rounded-full bg-rose-600 px-1 text-[0.62rem] font-bold leading-[18px] text-white shadow-sm">
              {unreadNotifications > 99 ? "99+" : unreadNotifications}
            </span>
          ) : null}
        </Link>
        <Link
          href={`/w/${tenantSlug}/settings`}
          className="rounded-lg border border-ink/10 bg-white px-3 py-1.5 text-xs font-semibold text-ink hover:bg-ink/5"
        >
          设置
        </Link>
        <span
          title={`认证：${secure ? "会话登录" : "开发模式（仅本地）"} · 环境：${runtime.environment} · API：${version ? `v${version}` : "不可用"}`}
          className={`inline-flex items-center gap-1.5 rounded-full border px-3 py-1 text-xs font-semibold ${
            secure
              ? "border-emerald-200 bg-emerald-50 text-emerald-700"
              : "border-amber-200 bg-amber-50 text-amber-800"
          }`}
        >
          <span
            className={`h-1.5 w-1.5 rounded-full ${secure ? "bg-emerald-500" : "bg-amber-500"}`}
          />
          {badgeLabel}
          {version ? <span className="font-normal opacity-70">v{version}</span> : null}
        </span>
      </div>
    </div>
  );
}
