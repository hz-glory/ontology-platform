import Link from "next/link";
import type { ReactNode } from "react";

import { LogoutButton } from "@/components/auth/LogoutButton";
import { ProjectSwitcher } from "@/components/settings/ProjectSwitcher";
import { controlTowerPath, orderListPath, qualityPath, supplyRiskPath } from "@/lib/ontology";

export type BusinessNavKey =
  | "control-tower"
  | "orders"
  | "kpis"
  | "work-orders"
  | "quality"
  | "supply-risk";

type BusinessHeaderProps = {
  tenantSlug: string;
  projectSlug: string;
  tenantName: string;
  projectName: string;
  basePath: string;
  appLabel: string;
  title: string;
  description: string;
  active: BusinessNavKey;
  badge?: ReactNode;
  actions?: ReactNode;
};

export function BusinessHeader({
  tenantSlug,
  projectSlug,
  tenantName,
  projectName,
  basePath,
  appLabel,
  title,
  description,
  active,
  badge,
  actions,
}: BusinessHeaderProps) {
  const navItems: Array<{ key: BusinessNavKey; label: string; href: string }> = [
    {
      key: "control-tower",
      label: "控制塔",
      href: controlTowerPath(tenantSlug, projectSlug),
    },
    {
      key: "orders",
      label: "订单 360",
      href: orderListPath(tenantSlug, projectSlug),
    },
    { key: "kpis", label: "运营指标", href: `${basePath}/kpis` },
    {
      key: "work-orders",
      label: "生产工单",
      href: `${basePath}/data/WorkOrder`,
    },
    {
      key: "quality",
      label: "质量调查",
      href: qualityPath(tenantSlug, projectSlug),
    },
    {
      key: "supply-risk",
      label: "供应链风险",
      href: supplyRiskPath(tenantSlug, projectSlug),
    },
  ];

  return (
    <header className="border-b border-ink/10 bg-ink text-white">
      <div className="mx-auto max-w-7xl px-6 py-6 md:px-8">
        <div className="flex flex-wrap items-center gap-3 text-sm">
          <Link href="/" className="font-semibold tracking-tight text-white">
            ODP Core
          </Link>
          <span className="text-white/20">/</span>
          <span className="text-white/55">{appLabel}</span>
          <span className="ml-auto flex items-center gap-2">
            <Link
              href={`/w/${tenantSlug}/settings`}
              className="rounded-full border border-white/20 px-3 py-1 text-xs font-medium text-white/70 transition hover:bg-white/10 hover:text-white"
            >
              设置
            </Link>
            <ProjectSwitcher tenantSlug={tenantSlug} projectSlug={projectSlug} />
            {badge}
            <LogoutButton />
          </span>
        </div>

        <div className="mt-6 flex flex-col gap-5 lg:flex-row lg:items-end lg:justify-between">
          <div>
            <p className="text-xs font-medium uppercase tracking-[0.22em] text-white/40">
              {tenantName} / {projectName}
            </p>
            <h1 className="mt-2 text-3xl font-semibold tracking-tight md:text-4xl">{title}</h1>
            <p className="mt-2 max-w-3xl text-sm leading-6 text-white/55">{description}</p>
          </div>
          {actions ? <div className="flex flex-wrap gap-2 text-xs font-semibold">{actions}</div> : null}
        </div>

        <nav aria-label="业务应用导航" className="mt-6 flex gap-1 overflow-x-auto text-sm">
          {navItems.map((item) =>
            item.key === active ? (
              <Link
                key={item.key}
                href={item.href}
                aria-current="page"
                className="shrink-0 rounded-full bg-white px-4 py-2 font-semibold text-ink"
              >
                {item.label}
              </Link>
            ) : (
              <Link
                key={item.key}
                href={item.href}
                className="shrink-0 rounded-full px-4 py-2 font-medium text-white/60 transition hover:bg-white/10 hover:text-white"
              >
                {item.label}
              </Link>
            ),
          )}
        </nav>
      </div>
    </header>
  );
}

export function LiveBadge({ label = "LIVE · DEMO" }: { label?: string }) {
  return (
    <span className="inline-flex items-center gap-1.5 rounded-full border border-emerald-300/30 bg-emerald-300/10 px-3 py-1 text-xs font-semibold text-emerald-200">
      <span className="h-1.5 w-1.5 rounded-full bg-emerald-300" />
      {label}
    </span>
  );
}
