import Link from "next/link";

import { SupportGrantBanner } from "@/components/auth/SupportGrantBanner";
import { Badge, Panel } from "@/components/ontology/ui";
import { NotificationsManager } from "@/components/workspace/NotificationsManager";
import { WorkspaceBar } from "@/components/workspace/WorkspaceBar";
import { listNotifications } from "@/lib/notifications";
import { authEnforced } from "@/lib/session";
import { getSettingsTenant } from "@/lib/settings";
import { listTenants, loadProjects } from "@/lib/workspace";

export const dynamic = "force-dynamic";

export const metadata = { title: "通知中心 · ODP Core" };

const PAGE_SIZE = 50;

type PageProps = {
  params: Promise<{ tenant: string }>;
  searchParams: Promise<Record<string, string | string[] | undefined>>;
};

function first(value: string | string[] | undefined): string {
  if (Array.isArray(value)) {
    return value[0] ?? "";
  }
  return value ?? "";
}

export default async function NotificationsPage({ params, searchParams }: PageProps) {
  const { tenant: tenantSlug } = await params;
  const query = await searchParams;
  const tenant = await getSettingsTenant(tenantSlug);

  const unreadOnly = first(query.unreadOnly) === "1";
  const pageNumber = Math.max(1, Number.parseInt(first(query.page) || "1", 10) || 1);
  const offset = (pageNumber - 1) * PAGE_SIZE;
  const paramsString = new URLSearchParams({
    limit: String(PAGE_SIZE),
    offset: String(offset),
    ...(unreadOnly ? { unreadOnly: "true" } : {}),
  }).toString();

  const [page, tenants, projects] = await Promise.all([
    listNotifications(tenant.id, paramsString),
    listTenants(),
    loadProjects(tenant.id),
  ]);

  const totalPages = Math.max(1, Math.ceil(page.total / PAGE_SIZE));
  const pageHref = (target: number, only = unreadOnly) => {
    const search = new URLSearchParams();
    if (only) {
      search.set("unreadOnly", "1");
    }
    if (target > 1) {
      search.set("page", String(target));
    }
    const suffix = search.toString();
    return `/w/${tenant.slug}/notifications${suffix ? `?${suffix}` : ""}`;
  };

  return (
    <div className="min-h-screen bg-paper">
      <SupportGrantBanner />
      <header className="border-b border-ink/10 bg-white/80 backdrop-blur">
        <div className="mx-auto max-w-7xl px-6 py-5 md:px-8">
          <WorkspaceBar
            tenants={tenants}
            tenantSlug={tenant.slug}
            projects={projects}
            unreadNotifications={page.unread}
            secure={authEnforced()}
          />

          <div className="mt-7 flex flex-wrap items-end justify-between gap-3">
            <div>
              <p className="text-xs font-semibold uppercase tracking-[0.22em] text-accent">
                Inbox
              </p>
              <h1 className="mt-2 text-3xl font-semibold tracking-tight md:text-4xl">
                通知中心
              </h1>
              <p className="mt-2 max-w-3xl text-sm leading-6 text-ink/60">
                审批待办、审批结果、动作失败与同步失败都会汇总到这里。带红点的通知尚未读，点击「标为已读」即可清除徽标。
              </p>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <Badge tone={page.unread > 0 ? "danger" : "success"}>{page.unread} 条未读</Badge>
              <Link
                href={pageHref(1, false)}
                className={`rounded-lg border px-3 py-1.5 text-xs font-semibold transition ${
                  unreadOnly
                    ? "border-ink/10 bg-white text-ink/60 hover:bg-ink/5"
                    : "border-ink bg-ink text-white"
                }`}
              >
                全部
              </Link>
              <Link
                href={pageHref(1, true)}
                className={`rounded-lg border px-3 py-1.5 text-xs font-semibold transition ${
                  unreadOnly
                    ? "border-ink bg-ink text-white"
                    : "border-ink/10 bg-white text-ink/60 hover:bg-ink/5"
                }`}
              >
                未读
              </Link>
            </div>
          </div>
        </div>
      </header>

      <main className="mx-auto flex max-w-7xl flex-col gap-5 px-6 py-8 md:px-8">
        <Panel className="p-4">
          <NotificationsManager
            tenantId={tenant.id}
            items={page.items}
            unread={page.unread}
          />
        </Panel>

        {totalPages > 1 ? (
          <div className="flex items-center justify-center gap-3 text-xs text-ink/55">
            {pageNumber > 1 ? (
              <Link href={pageHref(pageNumber - 1)} className="rounded-lg border border-ink/10 bg-white px-3 py-1.5 hover:bg-ink/5">
                上一页
              </Link>
            ) : null}
            <span>
              第 {pageNumber} / {totalPages} 页
            </span>
            {pageNumber < totalPages ? (
              <Link href={pageHref(pageNumber + 1)} className="rounded-lg border border-ink/10 bg-white px-3 py-1.5 hover:bg-ink/5">
                下一页
              </Link>
            ) : null}
          </div>
        ) : null}
      </main>
    </div>
  );
}
