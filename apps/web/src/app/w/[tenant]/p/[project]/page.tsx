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
import { isApiError } from "@/lib/api";
import { formatDateTime, formatStatus } from "@/lib/format";
import { unreadNotificationCount } from "@/lib/notifications";
import {
  getDevContext,
  getVersions,
  loadPublishedActionTypes,
  loadPublishedObjectTypes,
  ontologyBasePath,
} from "@/lib/ontology";
import type { ActionTypeIndex, ObjectTypeIndex, VersionSummary } from "@/lib/api";
import { authEnforced } from "@/lib/session";
import {
  listTenants,
  loadProjects,
  pendingApprovalCount,
  recentExecutions,
} from "@/lib/workspace";

export const dynamic = "force-dynamic";

export const metadata = { title: "项目工作台 · ODP Core" };

type ProjectHomeProps = {
  params: Promise<{ tenant: string; project: string }>;
};

async function safe<T>(promise: Promise<T>, fallback: T): Promise<T> {
  try {
    return await promise;
  } catch {
    return fallback;
  }
}

/**
 * Project home (P0-1): the fix for the old ``/w/{tenant}/p/{project}`` 404.
 * One screen answers "what is in this project and what should I do next".
 */
export default async function ProjectHomePage({ params }: ProjectHomeProps) {
  const { tenant, project } = await params;

  let context;
  try {
    context = await getDevContext(tenant, project);
  } catch (error) {
    if (isApiError(error) && error.status === 404) {
      notFound();
    }
    throw error;
  }

  const timezone = context.tenant.timezone || "UTC";
  const projectId = context.project.id;
  const basePath = ontologyBasePath(context.tenant.slug, context.project.slug);

  const [tenants, projects, objectTypes, actionTypes, versions, pending, executions, unread] =
    await Promise.all([
      listTenants(),
      loadProjects(context.tenant.id),
      safe<ObjectTypeIndex[]>(loadPublishedObjectTypes(projectId), []),
      safe<ActionTypeIndex[]>(loadPublishedActionTypes(projectId), []),
      safe<VersionSummary[]>(getVersions(projectId), []),
      pendingApprovalCount(projectId),
      recentExecutions(projectId, 8),
      unreadNotificationCount(context.tenant.id),
    ]);

  const published = versions.find((version) => version.status === "published") ?? null;
  const draft = versions.find((version) => version.status === "draft") ?? null;
  const hasOntology = versions.length > 0;

  const quickLinks = [
    {
      label: "对象数据",
      description: "浏览、搜索、筛选、批量动作",
      href: `${basePath}/data`,
      meta: `${objectTypes.length} 个对象类型`,
    },
    {
      label: "动作目录",
      description: "查看动作契约并执行",
      href: `${basePath}/actions`,
      meta: `${actionTypes.length} 个动作`,
    },
    {
      label: "审批箱",
      description: "处理高风险动作的审批",
      href: `${basePath}/actions/approvals`,
      meta: pending ? `${pending} 条待审批` : "空",
      highlight: Boolean(pending),
    },
    {
      label: "执行日志",
      description: "审计每次动作运行",
      href: `${basePath}/actions/executions`,
      meta: `${executions.length ? "最近有记录" : "暂无记录"}`,
    },
    {
      label: "本体设计",
      description: "表单化编辑对象/关系/动作",
      href: `${basePath}/designer`,
      meta: draft ? `草稿 r${draft.revision ?? "—"}` : "无草稿",
    },
    {
      label: "集成中心",
      description: "数据源、映射、同步与血缘",
      href: `${basePath}/integrations`,
      meta: "ERP / MES / CRM / HRM",
    },
    {
      label: "版本历史",
      description: "发布、回滚与 diff",
      href: `${basePath}/versions`,
      meta: published ? `v${published.version}` : "未发布",
    },
    {
      label: "控制塔",
      description: "制造业业务运营总览",
      href: `/w/${context.tenant.slug}/p/${context.project.slug}/control-tower`,
      meta: "业务应用",
    },
  ];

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
            secure={authEnforced()}
          />

          <div className="mt-7 flex flex-col gap-4 md:flex-row md:items-end md:justify-between">
            <div>
              <p className="text-xs font-semibold uppercase tracking-[0.22em] text-accent">
                {context.tenant.name} · Project workspace
              </p>
              <h1 className="mt-2 text-3xl font-semibold tracking-tight md:text-4xl">
                {context.project.name}
              </h1>
              <p className="mt-2 flex flex-wrap items-center gap-2 text-sm text-ink/55">
                <span className="font-mono text-xs">{context.project.slug}</span>
                {published ? (
                  <Badge tone="success">已发布 v{published.version}</Badge>
                ) : (
                  <Badge tone="warning">本体未发布</Badge>
                )}
                {draft ? <Badge tone="warning">草稿 r{draft.revision ?? "—"}</Badge> : null}
              </p>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <Link
                href={`${basePath}/data`}
                className="rounded-lg bg-ink px-4 py-2 text-sm font-semibold text-white hover:bg-ink/90"
              >
                打开对象数据
              </Link>
              <Link
                href={basePath}
                className="rounded-lg border border-ink/10 bg-white px-4 py-2 text-sm font-semibold text-ink hover:bg-ink/5"
              >
                本体总览
              </Link>
              <Link
                href={`/w/${context.tenant.slug}/settings/projects`}
                className="rounded-lg border border-ink/10 bg-white px-4 py-2 text-sm font-semibold text-ink hover:bg-ink/5"
              >
                项目设置
              </Link>
            </div>
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-7xl space-y-8 px-6 py-8 md:px-8">
        <section className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
          <MetricCard
            label="对象类型"
            value={objectTypes.length}
            detail={hasOntology ? "来自当前已发布本体" : "本体尚未发布"}
            tone="accent"
          />
          <MetricCard
            label="动作类型"
            value={actionTypes.length}
            detail="可在 Web / REST / MCP 执行"
          />
          <MetricCard
            label="待审批"
            value={pending ?? "—"}
            detail={pending ? "审批人会看到应用内徽标" : "审批箱已清空"}
            tone={pending ? "warning" : "success"}
          />
          <MetricCard
            label="本体版本"
            value={published ? `v${published.version}` : "未发布"}
            detail={
              draft
                ? `草稿 revision ${draft.revision ?? "—"}`
                : published
                  ? "没有进行中的草稿"
                  : "先安装模板或导入 schema"
            }
            tone={published ? "success" : "warning"}
          />
        </section>

        {!hasOntology ? (
          <Panel className="border-amber-200 bg-amber-50/70">
            <div className="flex flex-col gap-3 md:flex-row md:items-center md:justify-between">
              <div>
                <p className="text-sm font-semibold text-amber-900">这个项目还没有本体</p>
                <p className="mt-1 text-sm text-amber-800/80">
                  本体定义对象、关系与动作。可以从内置模板一键安装，或导入自己的 schema。
                </p>
              </div>
              <Link
                href={`${basePath}/versions`}
                className="shrink-0 rounded-lg bg-amber-900 px-4 py-2 text-sm font-semibold text-white hover:bg-amber-950"
              >
                安装模板 / 发布本体
              </Link>
            </div>
          </Panel>
        ) : null}

        <section className="space-y-4">
          <div>
            <h2 className="text-xl font-semibold tracking-tight">快速入口</h2>
            <p className="mt-1 text-sm text-ink/55">按任务进入，不必记住 URL。</p>
          </div>
          <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
            {quickLinks.map((link) => (
              <Link
                key={link.label}
                href={link.href}
                className={`group flex flex-col rounded-2xl border bg-white p-5 shadow-sm transition hover:shadow-md ${
                  link.highlight
                    ? "border-amber-200 hover:border-amber-300"
                    : "border-ink/10 hover:border-accent/40"
                }`}
              >
                <p className="text-sm font-semibold group-hover:text-accent">{link.label}</p>
                <p className="mt-1 text-xs leading-5 text-ink/50">{link.description}</p>
                <p className="mt-4 text-xs font-medium text-ink/45">{link.meta}</p>
              </Link>
            ))}
          </div>
        </section>

        <section className="grid gap-4 lg:grid-cols-[1.4fr_0.6fr]">
          <Panel>
            <div className="flex items-center justify-between gap-2">
              <h2 className="text-lg font-semibold">最近执行</h2>
              <Link
                href={`${basePath}/actions/executions`}
                className="text-xs font-semibold text-accent hover:underline"
              >
                查看全部 →
              </Link>
            </div>
            {executions.length === 0 ? (
              <p className="mt-4 text-sm leading-6 text-ink/55">
                还没有动作执行。打开对象数据，选择一个对象与动作；高风险动作会先进入审批箱。
              </p>
            ) : (
              <div className="mt-4 overflow-x-auto">
                <table className="w-full min-w-[36rem] text-sm">
                  <thead>
                    <tr className="border-b border-ink/10 text-left text-xs uppercase tracking-[0.14em] text-ink/40">
                      <th className="pb-2 pr-3 font-medium">动作</th>
                      <th className="pb-2 pr-3 font-medium">目标</th>
                      <th className="pb-2 pr-3 font-medium">状态</th>
                      <th className="pb-2 pr-3 font-medium">发起人</th>
                      <th className="pb-2 font-medium">时间</th>
                    </tr>
                  </thead>
                  <tbody>
                    {executions.map((execution) => (
                      <tr key={execution.id} className="border-b border-ink/5 last:border-0">
                        <td className="py-2.5 pr-3">
                          <Link
                            href={`${basePath}/actions/executions/${encodeURIComponent(
                              execution.id,
                            )}`}
                            className="font-medium hover:text-accent"
                          >
                            {execution.actionType}
                          </Link>
                        </td>
                        <td className="py-2.5 pr-3 font-mono text-xs text-ink/55">
                          {execution.target?.primaryKey ?? "全局"}
                        </td>
                        <td className="py-2.5 pr-3">
                          <StatusBadge status={execution.status} />
                        </td>
                        <td className="py-2.5 pr-3 text-xs text-ink/50">
                          {execution.requestedBy}
                        </td>
                        <td className="py-2.5 text-xs text-ink/50">
                          {formatDateTime(execution.createdAt, timezone)}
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
                Ontology
              </p>
              <h2 className="mt-3 text-lg font-semibold">本体状态</h2>
              <dl className="mt-4 space-y-2 text-sm">
                <div className="flex items-center justify-between gap-2">
                  <dt className="text-ink/50">当前发布</dt>
                  <dd className="font-medium">
                    {published ? `v${published.version}` : "未发布"}
                  </dd>
                </div>
                <div className="flex items-center justify-between gap-2">
                  <dt className="text-ink/50">草稿</dt>
                  <dd className="font-medium">
                    {draft ? `revision ${draft.revision ?? "—"}` : "无"}
                  </dd>
                </div>
                <div className="flex items-center justify-between gap-2">
                  <dt className="text-ink/50">对象类型</dt>
                  <dd className="font-medium">{objectTypes.length}</dd>
                </div>
                <div className="flex items-center justify-between gap-2">
                  <dt className="text-ink/50">动作类型</dt>
                  <dd className="font-medium">{actionTypes.length}</dd>
                </div>
              </dl>
              <p className="mt-4 text-xs leading-5 text-ink/45">
                {published
                  ? `发布于 ${formatDateTime(published.createdAt, timezone)}`
                  : "发布后对象数据与动作才会对外可用。"}
              </p>
            </div>
            <div className="mt-5 flex flex-col gap-2">
              <Link
                href={`${basePath}/designer`}
                className="rounded-lg border border-ink/10 px-3 py-2 text-sm font-medium hover:bg-ink/5"
              >
                打开本体设计器
              </Link>
              <Link
                href={`${basePath}/editor`}
                className="rounded-lg border border-ink/10 px-3 py-2 text-sm font-medium hover:bg-ink/5"
              >
                YAML 草稿编辑
              </Link>
            </div>
          </Panel>
        </section>
      </main>

      <footer className="mx-auto flex max-w-7xl flex-col gap-2 border-t border-ink/10 px-6 py-6 text-xs text-ink/45 md:flex-row md:justify-between md:px-8">
        <span>
          {context.tenant.name} / {context.project.name}
        </span>
        <span>
          {published ? `published v${published.version}` : "unpublished"} · ODP Core
        </span>
      </footer>
    </div>
  );
}