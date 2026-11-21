import Link from "next/link";
import { notFound } from "next/navigation";

import { SupportGrantBanner } from "@/components/auth/SupportGrantBanner";
import {
  Badge,
  EmptyState,
  MetricCard,
  Panel,
  StatusBadge,
} from "@/components/ontology/ui";
import { WorkspaceBar } from "@/components/workspace/WorkspaceBar";
import { formatDateTime, formatStatus } from "@/lib/format";
import { unreadNotificationCount } from "@/lib/notifications";
import { ontologyBasePath } from "@/lib/ontology";
import { authEnforced } from "@/lib/session";
import {
  listTenants,
  loadProjects,
  loadTenant,
  summarizeProject,
  tenantActivity,
} from "@/lib/workspace";

export const dynamic = "force-dynamic";

export const metadata = { title: "工作台 · ODP Core" };

type TenantHomeProps = {
  params: Promise<{ tenant: string }>;
};

/**
 * Tenant home (P0-1): the landing page after login and the fix for the old
 * ``/w/{tenant}`` 404. Shows project cards, pending approvals and recent
 * activity across the tenant.
 */
export default async function TenantHomePage({ params }: TenantHomeProps) {
  const { tenant: tenantSlug } = await params;
  const [tenant, tenants] = await Promise.all([loadTenant(tenantSlug), listTenants()]);

  const timezone = tenant?.timezone || "UTC";
  if (!tenant) {
    notFound();
  }

  const projects = await loadProjects(tenant.id);
  const [summaries, activity, unread] = await Promise.all([
    Promise.all(projects.map((project) => summarizeProject(project))),
    tenantActivity(projects, 6),
    unreadNotificationCount(tenant.id),
  ]);

  const activeProjects = summaries.filter((project) => project.status === "active");
  const pendingTotal = summaries.reduce(
    (sum, project) => sum + (project.pendingApprovals ?? 0),
    0,
  );
  const pendingProject =
    summaries.find((project) => (project.pendingApprovals ?? 0) > 0) ?? summaries[0] ?? null;
  const lastActivity = activity[0] ?? null;

  return (
    <div className="min-h-screen bg-paper">
      <SupportGrantBanner />
      <header className="border-b border-ink/10 bg-white/80 backdrop-blur">
        <div className="mx-auto max-w-7xl px-6 py-5 md:px-8">
          <WorkspaceBar
            tenants={tenants}
            tenantSlug={tenant.slug}
            projects={projects}
            pendingApprovals={pendingTotal}
            approvalsHref={
              pendingProject
                ? `${ontologyBasePath(tenant.slug, pendingProject.slug)}/actions/approvals`
                : undefined
            }
            unreadNotifications={unread}
            secure={authEnforced()}
          />

          <div className="mt-7 flex flex-col gap-4 md:flex-row md:items-end md:justify-between">
            <div>
              <p className="text-xs font-semibold uppercase tracking-[0.22em] text-accent">
                Workspace
              </p>
              <h1 className="mt-2 text-3xl font-semibold tracking-tight md:text-4xl">
                {tenant.name}
              </h1>
              <p className="mt-2 max-w-2xl text-sm leading-6 text-ink/60">
                从项目进入工作台：浏览对象、执行动作、处理审批与查看集成。租户级成员、项目与支持授权在设置中管理。
              </p>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <Badge tone="accent">{tenant.role}</Badge>
              <Badge>{tenant.timezone}</Badge>
              <Link
                href={`/w/${tenant.slug}/projects`}
                className="rounded-lg bg-ink px-4 py-2 text-sm font-semibold text-white hover:bg-ink/90"
              >
                管理项目
              </Link>
              <Link
                href={`/w/${tenant.slug}/settings`}
                className="rounded-lg border border-ink/10 bg-white px-4 py-2 text-sm font-semibold text-ink hover:bg-ink/5"
              >
                租户设置
              </Link>
            </div>
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-7xl space-y-8 px-6 py-8 md:px-8">
        <section className="grid gap-4 sm:grid-cols-3">
          <MetricCard
            label="活跃项目"
            value={activeProjects.length}
            detail={`共 ${summaries.length} 个项目（含已归档）`}
            tone="accent"
          />
          <MetricCard
            label="待审批"
            value={pendingTotal}
            detail={
              pendingTotal > 0 && pendingProject
                ? `最早来自 ${pendingProject.name}`
                : "审批箱已清空"
            }
            tone={pendingTotal > 0 ? "warning" : "success"}
          />
          <MetricCard
            label="最近执行"
            value={lastActivity ? formatStatus(lastActivity.execution.status) : "暂无"}
            detail={
              lastActivity
                ? `${lastActivity.execution.actionType} · ${formatDateTime(
                    lastActivity.execution.createdAt,
                  )}`
                : "项目还没有动作执行记录"
            }
          />
        </section>

        {pendingTotal > 0 && pendingProject ? (
          <Panel className="border-amber-200 bg-amber-50/70">
            <div className="flex flex-col gap-3 md:flex-row md:items-center md:justify-between">
              <div>
                <p className="text-sm font-semibold text-amber-900">
                  有 {pendingTotal} 个动作等待审批
                </p>
                <p className="mt-1 text-sm text-amber-800/80">
                  高风险动作在批准前不会修改业务数据。审批人可以在审批箱查看影响并投票。
                </p>
              </div>
              <Link
                href={`${ontologyBasePath(tenant.slug, pendingProject.slug)}/actions/approvals`}
                className="shrink-0 rounded-lg bg-amber-900 px-4 py-2 text-sm font-semibold text-white hover:bg-amber-950"
              >
                打开审批箱
              </Link>
            </div>
          </Panel>
        ) : null}

        <section className="space-y-4">
          <div className="flex flex-wrap items-end justify-between gap-2">
            <div>
              <h2 className="text-xl font-semibold tracking-tight">项目</h2>
              <p className="mt-1 text-sm text-ink/55">
                选择项目进入工作台：对象数据、动作、审批、集成与业务应用都在项目内。
              </p>
            </div>
            <Link
              href={`/w/${tenant.slug}/projects`}
              className="text-sm font-semibold text-accent hover:underline"
            >
              新建 / 管理项目 →
            </Link>
          </div>

          {summaries.length === 0 ? (
            <EmptyState
              title="还没有项目"
              description="项目是本体、数据、动作与审计的隔离单元。创建一个空白项目或从模板开始。"
              action={
                <Link
                  href={`/w/${tenant.slug}/projects`}
                  className="rounded-lg bg-ink px-4 py-2 text-sm font-semibold text-white"
                >
                  创建第一个项目
                </Link>
              }
            />
          ) : (
            <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
              {summaries.map((project) => (
                <Link
                  key={project.id}
                  href={`/w/${tenant.slug}/p/${project.slug}`}
                  className="group flex flex-col rounded-2xl border border-ink/10 bg-white p-5 shadow-sm transition hover:border-accent/40 hover:shadow-md"
                >
                  <div className="flex items-start justify-between gap-3">
                    <div className="min-w-0">
                      <p className="truncate text-base font-semibold group-hover:text-accent">
                        {project.name}
                      </p>
                      <p className="mt-1 truncate font-mono text-xs text-ink/40">
                        {project.slug}
                      </p>
                    </div>
                    <StatusBadge status={project.status} />
                  </div>

                  <p className="mt-3 line-clamp-2 min-h-[2.5rem] text-sm leading-5 text-ink/55">
                    {project.description?.trim() ||
                      (project.templateSource
                        ? `模板：${project.templateSource}`
                        : "进入项目工作台查看本体、数据、动作与集成。")}
                  </p>

                  <div className="mt-4 flex flex-wrap items-center gap-2 text-xs">
                    {project.pendingApprovals ? (
                      <span className="rounded-full border border-amber-200 bg-amber-50 px-2.5 py-1 font-semibold text-amber-800">
                        待审批 {project.pendingApprovals}
                      </span>
                    ) : (
                      <span className="rounded-full border border-ink/10 bg-ink/5 px-2.5 py-1 text-ink/50">
                        无待审批
                      </span>
                    )}
                    <span className="text-ink/45">
                      {project.lastExecution
                        ? `最近：${project.lastExecution.actionType} · ${formatStatus(
                            project.lastExecution.status,
                          )}`
                        : "还没有执行记录"}
                    </span>
                  </div>
                </Link>
              ))}
            </div>
          )}
        </section>

        <section className="grid gap-4 lg:grid-cols-[1.4fr_0.6fr]">
          <Panel>
            <div className="flex items-center justify-between gap-2">
              <h2 className="text-lg font-semibold">最近动作</h2>
              <span className="text-xs text-ink/40">跨项目 · 最新 {activity.length} 条</span>
            </div>
            {activity.length === 0 ? (
              <p className="mt-4 text-sm text-ink/55">
                项目还没有动作执行。打开对象详情选择一个动作后，记录会出现在这里。
              </p>
            ) : (
              <div className="mt-4 overflow-x-auto">
                <table className="w-full min-w-[34rem] text-sm">
                  <thead>
                    <tr className="border-b border-ink/10 text-left text-xs uppercase tracking-[0.14em] text-ink/40">
                      <th className="pb-2 pr-3 font-medium">动作</th>
                      <th className="pb-2 pr-3 font-medium">项目</th>
                      <th className="pb-2 pr-3 font-medium">状态</th>
                      <th className="pb-2 font-medium">时间</th>
                    </tr>
                  </thead>
                  <tbody>
                    {activity.map((item) => (
                      <tr key={item.execution.id} className="border-b border-ink/5 last:border-0">
                        <td className="py-2.5 pr-3">
                          <Link
                            href={`${ontologyBasePath(
                              tenant.slug,
                              item.project.slug,
                            )}/actions/executions/${encodeURIComponent(item.execution.id)}`}
                            className="font-medium hover:text-accent"
                          >
                            {item.execution.actionType}
                          </Link>
                        </td>
                        <td className="py-2.5 pr-3 text-ink/55">{item.project.name}</td>
                        <td className="py-2.5 pr-3">
                          <StatusBadge status={item.execution.status} />
                        </td>
                        <td className="py-2.5 text-xs text-ink/50">
                          {formatDateTime(item.execution.createdAt, timezone)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Panel>

          <Panel className="flex flex-col justify-between">
            <div>
              <p className="text-xs font-semibold uppercase tracking-[0.18em] text-ink/40">
                组织
              </p>
              <h2 className="mt-3 text-lg font-semibold">成员与治理</h2>
              <p className="mt-2 text-sm leading-6 text-ink/55">
                邀请成员、管理组与支持授权，或查看项目列表与归档状态。
              </p>
            </div>
            <div className="mt-5 flex flex-col gap-2">
              <Link
                href={`/w/${tenant.slug}/settings/members`}
                className="rounded-lg border border-ink/10 px-3 py-2 text-sm font-medium hover:bg-ink/5"
              >
                成员管理
              </Link>
              <Link
                href={`/w/${tenant.slug}/settings/groups`}
                className="rounded-lg border border-ink/10 px-3 py-2 text-sm font-medium hover:bg-ink/5"
              >
                组与权限
              </Link>
              <Link
                href={`/w/${tenant.slug}/settings/support`}
                className="rounded-lg border border-ink/10 px-3 py-2 text-sm font-medium hover:bg-ink/5"
              >
                FDE 支持授权
              </Link>
            </div>
          </Panel>
        </section>
      </main>

      <footer className="mx-auto flex max-w-7xl flex-col gap-2 border-t border-ink/10 px-6 py-6 text-xs text-ink/45 md:flex-row md:justify-between md:px-8">
        <span>ODP Core · 工作台</span>
        <span>{authEnforced() ? "已登录会话" : "开发上下文"}</span>
      </footer>
    </div>
  );
}