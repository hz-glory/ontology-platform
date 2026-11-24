import Link from "next/link";
import type { ReactNode } from "react";

import { SupportGrantBanner } from "@/components/auth/SupportGrantBanner";
import { getSettingsTenant } from "@/lib/settings";

export const dynamic = "force-dynamic";

type SettingsNavProps = {
  tenantSlug: string;
  active:
    | "tenant"
    | "members"
    | "groups"
    | "projects"
    | "developer"
    | "exports"
    | "audit"
    | "support"
    | "webhooks"
    | "outbox"
    | "sync"
    | "scim"
    | "account";
};

const NAV_ITEMS: Array<{ key: SettingsNavProps["active"]; label: string; href: (slug: string) => string }> = [
  { key: "tenant", label: "租户信息", href: (slug) => `/w/${slug}/settings` },
  { key: "members", label: "成员", href: (slug) => `/w/${slug}/settings/members` },
  { key: "groups", label: "组", href: (slug) => `/w/${slug}/settings/groups` },
  { key: "projects", label: "项目", href: (slug) => `/w/${slug}/projects` },
  { key: "developer", label: "开发者", href: (slug) => `/w/${slug}/settings/developer` },
  { key: "exports", label: "数据导出", href: (slug) => `/w/${slug}/settings/exports` },
  { key: "audit", label: "审计", href: (slug) => `/w/${slug}/settings/audit` },
  { key: "support", label: "支持授权", href: (slug) => `/w/${slug}/settings/support` },
  { key: "webhooks", label: "Webhook", href: (slug) => `/w/${slug}/settings/webhooks` },
  { key: "outbox", label: "集成健康", href: (slug) => `/w/${slug}/settings/outbox` },
  { key: "sync", label: "同步健康", href: (slug) => `/w/${slug}/settings/sync` },
  { key: "scim", label: "企业身份", href: (slug) => `/w/${slug}/settings/scim` },
  { key: "account", label: "我的账号", href: (slug) => `/w/${slug}/settings/account` },
];

function SettingsNav({ tenantSlug, active }: SettingsNavProps) {
  return (
    <nav aria-label="设置导航" className="mt-6 flex gap-1 overflow-x-auto text-sm">
      {NAV_ITEMS.map((item) =>
        item.key === active ? (
          <Link
            key={item.key}
            href={item.href(tenantSlug)}
            aria-current="page"
            className="shrink-0 rounded-full bg-white px-4 py-2 font-semibold text-ink"
          >
            {item.label}
          </Link>
        ) : (
          <Link
            key={item.key}
            href={item.href(tenantSlug)}
            className="shrink-0 rounded-full px-4 py-2 font-medium text-white/60 transition hover:bg-white/10 hover:text-white"
          >
            {item.label}
          </Link>
        ),
      )}
    </nav>
  );
}

export async function SettingsShell({
  children,
  active,
  tenantSlug,
}: {
  children: ReactNode;
  active: SettingsNavProps["active"];
  tenantSlug: string;
}) {
  const tenant = await getSettingsTenant(tenantSlug);

  return (
    <div className="min-h-screen bg-paper">
      <SupportGrantBanner />
      <header className="border-b border-ink/10 bg-ink text-white">
        <div className="mx-auto max-w-6xl px-6 py-6 md:px-8">
          <div className="flex flex-wrap items-center gap-3 text-sm">
            <Link href="/" className="font-semibold tracking-tight text-white">
              ODP Core
            </Link>
            <span className="text-white/20">/</span>
            <Link href={`/w/${tenant.slug}`} className="text-white/55 hover:text-white">
              {tenant.name}
            </Link>
            <span className="text-white/20">/</span>
            <span className="text-white/55">设置</span>
            <Link
              href={`/w/${tenant.slug}`}
              className="ml-auto rounded-full border border-white/15 px-3 py-1 text-xs font-semibold text-white/70 transition hover:bg-white/10 hover:text-white"
            >
              工作台 →
            </Link>
          </div>
          <div className="mt-6 flex flex-col gap-2">
            <p className="text-xs font-medium uppercase tracking-[0.22em] text-white/40">
              组织设置
            </p>
            <h1 className="mt-2 text-3xl font-semibold tracking-tight md:text-4xl">Settings</h1>
          </div>
          <SettingsNav tenantSlug={tenantSlug} active={active} />
        </div>
      </header>
      <main className="mx-auto max-w-6xl px-6 py-10 md:px-8">{children}</main>
    </div>
  );
}
