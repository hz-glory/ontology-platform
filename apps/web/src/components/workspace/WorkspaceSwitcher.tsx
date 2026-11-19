"use client";

import { useRouter } from "next/navigation";
import { useTransition } from "react";

type SwitcherOption = {
  slug: string;
  name: string;
};

type WorkspaceSwitcherProps = {
  tenants: SwitcherOption[];
  tenantSlug: string;
  projects: Array<SwitcherOption & { status?: string }>;
  projectSlug?: string;
};

const selectClass =
  "max-w-[12rem] truncate rounded-lg border border-ink/15 bg-white px-2.5 py-1.5 text-xs font-medium text-ink shadow-sm outline-none transition hover:border-ink/30 focus:border-accent focus:ring-2 focus:ring-accent/20";

/**
 * Tenant / project switcher (P0-1). Native selects keep the control
 * keyboard-accessible and dependency-free; navigation happens on change.
 */
export function WorkspaceSwitcher({
  tenants,
  tenantSlug,
  projects,
  projectSlug,
}: WorkspaceSwitcherProps) {
  const router = useRouter();
  const [pending, startTransition] = useTransition();

  function go(href: string) {
    startTransition(() => router.push(href));
  }

  return (
    <div className="flex min-w-0 flex-wrap items-center gap-2">
      <label className="sr-only" htmlFor="workspace-tenant">
        切换租户
      </label>
      <select
        id="workspace-tenant"
        className={selectClass}
        value={tenantSlug}
        onChange={(event) => go(`/w/${encodeURIComponent(event.target.value)}`)}
      >
        {tenants.map((tenant) => (
          <option key={tenant.slug} value={tenant.slug}>
            {tenant.name}
          </option>
        ))}
      </select>

      {projects.length > 0 ? (
        <>
          <span aria-hidden className="text-ink/25">
            /
          </span>
          <label className="sr-only" htmlFor="workspace-project">
            切换项目
          </label>
          <select
            id="workspace-project"
            className={selectClass}
            value={projectSlug ?? ""}
            onChange={(event) => {
              const slug = event.target.value;
              if (slug) {
                go(`/w/${encodeURIComponent(tenantSlug)}/p/${encodeURIComponent(slug)}`);
              }
            }}
          >
            <option value="" disabled>
              选择项目
            </option>
            {projects.map((project) => (
              <option key={project.slug} value={project.slug}>
                {project.name}
                {project.status === "archived" ? "（已归档）" : ""}
              </option>
            ))}
          </select>
        </>
      ) : null}

      {pending ? <span className="text-xs text-ink/40">切换中…</span> : null}
    </div>
  );
}
