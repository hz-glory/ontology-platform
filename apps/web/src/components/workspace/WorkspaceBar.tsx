import Link from "next/link";

import { WorkspaceSwitcher } from "@/components/workspace/WorkspaceSwitcher";

type WorkspaceBarProps = {
  tenants: Array<{ slug: string; name: string }>;
  tenantSlug: string;
  projects: Array<{ slug: string; name: string; status?: string }>;
  projectSlug?: string;
  pendingApprovals?: number | null;
  approvalsHref?: string;
  secure?: boolean;
};

/**
 * Shared top bar for the tenant home, project home and ontology workspace:
 * product mark, tenant/project switcher, approvals shortcut and env badge.
 */
export function WorkspaceBar({
  tenants,
  tenantSlug,
  projects,
  projectSlug,
  pendingApprovals,
  approvalsHref,
  secure = false,
}: WorkspaceBarProps) {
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
          href={`/w/${tenantSlug}/settings`}
          className="rounded-lg border border-ink/10 bg-white px-3 py-1.5 text-xs font-semibold text-ink hover:bg-ink/5"
        >
          设置
        </Link>
        <span
          className={`inline-flex items-center gap-1.5 rounded-full border px-3 py-1 text-xs font-semibold ${
            secure
              ? "border-emerald-200 bg-emerald-50 text-emerald-700"
              : "border-amber-200 bg-amber-50 text-amber-800"
          }`}
        >
          <span
            className={`h-1.5 w-1.5 rounded-full ${secure ? "bg-emerald-500" : "bg-amber-500"}`}
          />
          {secure ? "SECURE MODE" : "DEV MODE"}
        </span>
      </div>
    </div>
  );
}
