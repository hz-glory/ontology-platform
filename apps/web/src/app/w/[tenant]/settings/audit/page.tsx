import Link from "next/link";

import { Badge, Panel, type Tone } from "@/components/ontology/ui";
import { AuditRetentionPanel } from "@/components/settings/AuditRetentionPanel";
import { SettingsShell } from "@/components/settings/SettingsShell";
import { backendDownloadHref } from "@/lib/downloads";
import { formatDateTime } from "@/lib/format";
import {
  canAudit,
  getAuditEvents,
  getProjects,
  getSettingsTenant,
  type AuditEvent,
  type AuditFacetValue,
  type SettingsProject,
} from "@/lib/settings";

export const dynamic = "force-dynamic";

export const metadata = { title: "审计 · ODP Core" };

const PAGE_SIZE = 50;

const RANGES = [
  { value: "1h", label: "最近 1 小时", hours: 1 },
  { value: "24h", label: "最近 24 小时", hours: 24 },
  { value: "7d", label: "最近 7 天", hours: 24 * 7 },
  { value: "30d", label: "最近 30 天", hours: 24 * 30 },
  { value: "all", label: "全部时间", hours: null },
] as const;

const ACTOR_TYPES = [
  { value: "", label: "全部操作者" },
  { value: "user", label: "用户" },
  { value: "api_key", label: "API Key" },
  { value: "fde_support", label: "FDE 支持授权" },
  { value: "system", label: "系统" },
  { value: "development", label: "开发身份" },
] as const;

const inputClass =
  "w-full rounded-lg border border-ink/15 bg-white px-3 py-2 text-sm outline-none focus:border-accent focus:ring-2 focus:ring-accent/20";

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

function resolveWindow(range: string): { from?: string; to?: string } {
  const preset = RANGES.find((item) => item.value === range) ?? RANGES[1];
  if (preset.hours === null) {
    return {};
  }
  const to = new Date();
  const from = new Date(to.getTime() - preset.hours * 60 * 60 * 1000);
  return { from: from.toISOString(), to: to.toISOString() };
}

type AuditQuery = {
  from?: string;
  to?: string;
  eventType?: string;
  actorType?: string;
  resourceType?: string;
  resourceId?: string;
  projectId?: string;
  limit?: number;
  offset?: number;
};

function buildQuery(input: AuditQuery): string {
  const params = new URLSearchParams();
  const pairs: Array<[string, string | undefined]> = [
    ["from", input.from],
    ["to", input.to],
    ["eventType", input.eventType],
    ["actorType", input.actorType],
    ["resourceType", input.resourceType],
    ["resourceId", input.resourceId],
    ["projectId", input.projectId],
  ];
  for (const [key, value] of pairs) {
    if (value) {
      params.set(key, value);
    }
  }
  if (typeof input.limit === "number") {
    params.set("limit", String(input.limit));
  }
  if (typeof input.offset === "number") {
    params.set("offset", String(input.offset));
  }
  return params.toString();
}

function eventTone(eventType: string): Tone {
  if (eventType === "action.failed" || eventType === "action.rejected") {
    return "danger";
  }
  if (eventType.startsWith("action.")) {
    return "accent";
  }
  if (
    eventType.startsWith("member.") ||
    eventType.startsWith("apikey.") ||
    eventType.startsWith("support_grant.") ||
    eventType.startsWith("webhook.")
  ) {
    return "warning";
  }
  if (eventType.startsWith("schema.")) {
    return "success";
  }
  return "neutral";
}

function facetOptions(facets: AuditFacetValue[], limit = 12): AuditFacetValue[] {
  return facets.slice(0, limit);
}

function JsonBlock({
  title,
  value,
}: {
  title: string;
  value: Record<string, unknown> | null;
}) {
  return (
    <div className="min-w-0">
      <p className="text-[0.68rem] font-semibold uppercase tracking-[0.16em] text-ink/40">
        {title}
      </p>
      {value ? (
        <pre className="mt-1 max-h-56 overflow-auto rounded-lg border border-ink/10 bg-white px-3 py-2 font-mono text-[0.7rem] leading-5 text-ink/75">
          {JSON.stringify(value, null, 2)}
        </pre>
      ) : (
        <p className="mt-1 text-xs text-ink/35">—</p>
      )}
    </div>
  );
}

function EventRow({
  event,
  projectName,
  timeZone,
}: {
  event: AuditEvent;
  projectName: string;
  timeZone: string;
}) {
  return (
    <details className="group border-b border-ink/5 last:border-0">
      <summary className="grid cursor-pointer list-none grid-cols-[minmax(0,10.5rem)_minmax(0,1.2fr)_minmax(0,0.9fr)_minmax(0,1.1fr)_minmax(0,7rem)_1.5rem] items-center gap-3 px-4 py-3 text-sm transition hover:bg-ink/[0.02]">
        <span className="truncate text-xs text-ink/55">{formatDateTime(event.createdAt, timeZone)}</span>
        <span className="min-w-0 truncate">
          <Badge tone={eventTone(event.eventType)}>{event.eventType}</Badge>
        </span>
        <span className="min-w-0 truncate text-xs text-ink/60">
          {event.actorType}
          {event.actorId ? (
            <span className="ml-1 font-mono text-[0.65rem] text-ink/35">
              {event.actorId.slice(0, 8)}
            </span>
          ) : null}
        </span>
        <span className="min-w-0 truncate font-mono text-[0.7rem] text-ink/60">
          {event.resourceType}
          {event.resourceId ? `/${event.resourceId}` : ""}
        </span>
        <span className="min-w-0 truncate text-xs text-ink/55">{projectName}</span>
        <span className="text-right text-ink/30 transition group-open:rotate-90">›</span>
      </summary>

      <div className="border-t border-ink/5 bg-ink/[0.02] px-4 py-4">
        <div className="grid gap-4 lg:grid-cols-3">
          <JsonBlock title="before" value={event.before} />
          <JsonBlock title="after" value={event.after} />
          <JsonBlock title="metadata" value={event.metadata} />
        </div>
        <dl className="mt-4 grid gap-x-6 gap-y-1 text-[0.7rem] text-ink/45 sm:grid-cols-2 lg:grid-cols-4">
          <div className="flex gap-1">
            <dt className="font-semibold text-ink/40">事件 ID</dt>
            <dd className="truncate font-mono">{event.id}</dd>
          </div>
          <div className="flex gap-1">
            <dt className="font-semibold text-ink/40">操作者 ID</dt>
            <dd className="truncate font-mono">{event.actorId ?? "—"}</dd>
          </div>
          <div className="flex gap-1">
            <dt className="font-semibold text-ink/40">来源 IP</dt>
            <dd className="truncate font-mono">{event.ip ?? "—"}</dd>
          </div>
          <div className="flex gap-1">
            <dt className="font-semibold text-ink/40">支持授权</dt>
            <dd className="truncate font-mono">{event.grantId ?? "—"}</dd>
          </div>
          <div className="flex gap-1 sm:col-span-2 lg:col-span-4">
            <dt className="font-semibold text-ink/40">User-Agent</dt>
            <dd className="truncate">{event.userAgent ?? "—"}</dd>
          </div>
        </dl>
      </div>
    </details>
  );
}

export default async function AuditSettingsPage({ params, searchParams }: PageProps) {
  const { tenant: tenantSlug } = await params;
  const query = await searchParams;
  const tenant = await getSettingsTenant(tenantSlug);
  const timezone = tenant.timezone || "UTC";

  if (!canAudit(tenant.role)) {
    return (
      <SettingsShell tenantSlug={tenantSlug} active="audit">
        <Panel>
          <h2 className="text-lg font-semibold">审计日志仅对 owner / admin / auditor 开放</h2>
          <p className="mt-2 text-sm leading-6 text-ink/60">
            你当前的角色是 <span className="font-mono">{tenant.role}</span>。审计包含成员、授权与
            API Key 等管理动作，属于租户治理数据。需要访问请联系租户 owner 调整角色。
          </p>
        </Panel>
      </SettingsShell>
    );
  }

  const requestedRange = first(query.range) || "24h";
  const range = RANGES.some((item) => item.value === requestedRange) ? requestedRange : "24h";
  const window = resolveWindow(range);
  const filters = {
    from: window.from,
    to: window.to,
    eventType: first(query.eventType).trim() || undefined,
    actorType: first(query.actorType).trim() || undefined,
    resourceType: first(query.resourceType).trim() || undefined,
    resourceId: first(query.resourceId).trim() || undefined,
    projectId: first(query.projectId).trim() || undefined,
  };
  const pageNumber = Math.max(1, Number.parseInt(first(query.page) || "1", 10) || 1);
  const offset = (pageNumber - 1) * PAGE_SIZE;

  const [projects, data] = await Promise.all([
    getProjects(tenant.id).catch((): SettingsProject[] => []),
    getAuditEvents(
      tenant.id,
      buildQuery({ ...filters, limit: PAGE_SIZE, offset }),
    ),
  ]);

  const totalPages = Math.max(1, Math.ceil(data.total / PAGE_SIZE));
  const projectNames = new Map(projects.map((project) => [project.id, project.name]));
  const exportQuery = buildQuery(filters);
  const pageHref = (target: number) => {
    const params = new URLSearchParams(buildQuery(filters));
    params.set("page", String(target));
    return `/w/${tenantSlug}/settings/audit?${params.toString()}`;
  };
  const exportHref = backendDownloadHref(
    `/v1/tenants/${tenant.id}/audit-events/export.csv`,
    new URLSearchParams(exportQuery),
  );

  return (
    <SettingsShell tenantSlug={tenantSlug} active="audit">
      <div className="flex flex-col gap-5">
        <div className="flex flex-wrap items-end justify-between gap-3">
          <div>
            <h1 className="text-2xl font-semibold tracking-tight">审计中心</h1>
            <p className="mt-1 max-w-3xl text-sm leading-6 text-ink/60">
              租户级 append-only 审计：谁在什么时候对哪个资源做了什么，包含 before/after
              与元数据。导出会保留当前筛选条件。
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <Badge tone="neutral">{data.total} 条事件</Badge>
            <a
              href={exportHref}
              className="rounded-lg bg-ink px-4 py-2 text-sm font-semibold text-white transition hover:bg-ink/90"
            >
              导出 CSV
            </a>
          </div>
        </div>

        <Panel className="p-4">
          <form method="get" className="grid gap-3 md:grid-cols-3 xl:grid-cols-6">
            <label className="flex flex-col gap-1.5 text-sm">
              <span className="text-xs font-semibold uppercase tracking-[0.14em] text-ink/45">
                时间范围
              </span>
              <select name="range" defaultValue={range} className={inputClass}>
                {RANGES.map((item) => (
                  <option key={item.value} value={item.value}>
                    {item.label}
                  </option>
                ))}
              </select>
            </label>

            <label className="flex flex-col gap-1.5 text-sm">
              <span className="text-xs font-semibold uppercase tracking-[0.14em] text-ink/45">
                事件类型
              </span>
              <input
                name="eventType"
                defaultValue={filters.eventType ?? ""}
                list="audit-event-types"
                placeholder="schema.* / action.succeeded"
                className={inputClass}
              />
              <datalist id="audit-event-types">
                {facetOptions(data.facets.eventTypes).map((item) => (
                  <option key={item.value} value={item.value}>
                    {item.count}
                  </option>
                ))}
              </datalist>
            </label>

            <label className="flex flex-col gap-1.5 text-sm">
              <span className="text-xs font-semibold uppercase tracking-[0.14em] text-ink/45">
                操作者
              </span>
              <select name="actorType" defaultValue={filters.actorType ?? ""} className={inputClass}>
                {ACTOR_TYPES.map((item) => (
                  <option key={item.value} value={item.value}>
                    {item.label}
                  </option>
                ))}
              </select>
            </label>

            <label className="flex flex-col gap-1.5 text-sm">
              <span className="text-xs font-semibold uppercase tracking-[0.14em] text-ink/45">
                资源类型
              </span>
              <select
                name="resourceType"
                defaultValue={filters.resourceType ?? ""}
                className={inputClass}
              >
                <option value="">全部资源</option>
                {facetOptions(data.facets.resourceTypes).map((item) => (
                  <option key={item.value} value={item.value}>
                    {item.value}（{item.count}）
                  </option>
                ))}
              </select>
            </label>

            <label className="flex flex-col gap-1.5 text-sm">
              <span className="text-xs font-semibold uppercase tracking-[0.14em] text-ink/45">
                项目
              </span>
              <select name="projectId" defaultValue={filters.projectId ?? ""} className={inputClass}>
                <option value="">全部项目</option>
                {projects.map((project) => (
                  <option key={project.id} value={project.id}>
                    {project.name}
                  </option>
                ))}
              </select>
            </label>

            <label className="flex flex-col gap-1.5 text-sm">
              <span className="text-xs font-semibold uppercase tracking-[0.14em] text-ink/45">
                资源 ID
              </span>
              <input
                name="resourceId"
                defaultValue={filters.resourceId ?? ""}
                placeholder="对象主键 / 项目 ID"
                className={inputClass}
              />
            </label>

            <div className="flex items-end gap-2 md:col-span-3 xl:col-span-6">
              <button
                type="submit"
                className="rounded-lg bg-ink px-4 py-2 text-sm font-semibold text-white transition hover:bg-ink/90"
              >
                应用筛选
              </button>
              <Link
                href={`/w/${tenantSlug}/settings/audit`}
                className="rounded-lg border border-ink/15 bg-white px-3 py-2 text-sm font-semibold text-ink transition hover:bg-ink/5"
              >
                重置
              </Link>
              <span className="ml-auto text-xs text-ink/40">
                当前窗口：{RANGES.find((item) => item.value === range)?.label} · 每页 {PAGE_SIZE} 条
              </span>
            </div>
          </form>
        </Panel>

        <Panel className="overflow-hidden p-0">
          <div className="grid grid-cols-[minmax(0,10.5rem)_minmax(0,1.2fr)_minmax(0,0.9fr)_minmax(0,1.1fr)_minmax(0,7rem)_1.5rem] gap-3 border-b border-ink/10 bg-ink/[0.03] px-4 py-2 text-[0.68rem] font-semibold uppercase tracking-[0.14em] text-ink/40">
            <span>时间</span>
            <span>事件</span>
            <span>操作者</span>
            <span>资源</span>
            <span>项目</span>
            <span />
          </div>

          {data.items.length === 0 ? (
            <div className="px-4 py-16 text-center">
              <p className="text-base font-semibold">当前筛选没有审计事件</p>
              <p className="mt-2 text-sm text-ink/55">
                放宽时间范围或清空事件类型/资源条件后再试。
              </p>
            </div>
          ) : (
            <div>
              {data.items.map((event) => (
                <EventRow
                  key={event.id}
                  event={event}
                  projectName={
                    event.projectId ? projectNames.get(event.projectId) ?? event.projectId : "—"
                  }
                 timeZone={timezone} />
              ))}
            </div>
          )}

          <div className="flex flex-wrap items-center justify-between gap-3 border-t border-ink/10 px-4 py-3 text-sm">
            <span className="text-xs text-ink/45">
              第 {offset + 1}–{Math.min(offset + data.items.length, data.total)} 条，共{" "}
              {data.total} 条
            </span>
            <div className="flex items-center gap-2">
              {pageNumber > 1 ? (
                <Link
                  href={pageHref(pageNumber - 1)}
                  className="rounded-lg border border-ink/15 bg-white px-3 py-1.5 text-xs font-semibold transition hover:bg-ink/5"
                >
                  ← 上一页
                </Link>
              ) : (
                <span className="rounded-lg border border-ink/5 px-3 py-1.5 text-xs text-ink/25">
                  ← 上一页
                </span>
              )}
              <span className="font-mono text-xs text-ink/50">
                {pageNumber} / {totalPages}
              </span>
              {pageNumber < totalPages ? (
                <Link
                  href={pageHref(pageNumber + 1)}
                  className="rounded-lg border border-ink/15 bg-white px-3 py-1.5 text-xs font-semibold transition hover:bg-ink/5"
                >
                  下一页 →
                </Link>
              ) : (
                <span className="rounded-lg border border-ink/5 px-3 py-1.5 text-xs text-ink/25">
                  下一页 →
                </span>
              )}
            </div>
          </div>
        </Panel>
        {tenant.role === "owner" || tenant.role === "admin" ? (
          <AuditRetentionPanel tenantId={tenant.id} />
        ) : null}
      </div>
    </SettingsShell>
  );
}