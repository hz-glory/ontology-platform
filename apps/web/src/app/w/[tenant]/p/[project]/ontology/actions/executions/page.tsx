import Link from "next/link";

import { Badge, EmptyState, PageHeader, Panel, StatusBadge } from "@/components/ontology/ui";
import { fetchActionExecutions, isApiError } from "@/lib/api";
import type { ActionExecutionListResponse } from "@/lib/api";
import { executionSummary } from "@/lib/action-data";
import { formatDateTime } from "@/lib/format";
import { getDevContext, ontologyBasePath } from "@/lib/ontology";

export const dynamic = "force-dynamic";

type ExecutionsPageProps = {
  params: Promise<{ tenant: string; project: string }>;
  searchParams: Promise<Record<string, string | string[] | undefined>>;
};

const STATUSES = [
  "",
  "pending",
  "pending_approval",
  "running",
  "succeeded",
  "failed",
  "cancelled",
];

export default async function ExecutionsPage({
  params,
  searchParams,
}: ExecutionsPageProps) {
  const { tenant, project } = await params;
  const sp = await searchParams;
  const context = await getDevContext(tenant, project);
  const timezone = context.tenant.timezone || "UTC";
  const basePath = ontologyBasePath(context.tenant.slug, context.project.slug);
  const limit = clampInt(single(sp.limit), 50, 1, 200);
  const offset = clampInt(single(sp.offset), 0, 0, 1_000_000);

  let page: ActionExecutionListResponse | null = null;
  let failure: string | null = null;
  try {
    page = await fetchActionExecutions(context.project.id, {
      status: single(sp.status) || undefined,
      actionType: single(sp.action_type) || undefined,
      actor: single(sp.actor) || undefined,
      targetObjectType: single(sp.target_object_type) || undefined,
      targetPrimaryKey: single(sp.target_primary_key) || undefined,
      createdFrom: dayBoundary(single(sp.created_from), "start"),
      createdTo: dayBoundary(single(sp.created_to), "end"),
      limit,
      offset,
    });
  } catch (error) {
    if (isApiError(error)) {
      failure = `${error.code}: ${error.message}`;
    } else {
      throw error;
    }
  }

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Action runtime"
        title="执行日志"
        description="查看动作执行、审批与失败详情。筛选条件与 REST API 一致，普通成员可读。"
        actions={
          <>
            {page ? <Badge>{page.total} 条执行</Badge> : null}
            <Link
              href={`${basePath}/actions/approvals`}
              className="rounded-lg border border-ink/10 bg-white px-3 py-2 text-xs font-semibold text-ink hover:bg-ink/5"
            >
              审批箱
            </Link>
            <Link
              href={`${basePath}/actions`}
              className="rounded-lg border border-ink/10 bg-white px-3 py-2 text-xs font-semibold text-ink hover:bg-ink/5"
            >
              动作目录
            </Link>
          </>
        }
      />

      <Panel>
        <form className="grid gap-3 md:grid-cols-3 lg:grid-cols-4" method="get">
          <label className="block text-xs font-semibold text-ink/60">
            状态
            <select
              name="status"
              defaultValue={single(sp.status) ?? ""}
              className={inputClass()}
            >
              {STATUSES.map((status) => (
                <option key={status || "all"} value={status}>
                  {status || "全部"}
                </option>
              ))}
            </select>
          </label>
          <FilterInput label="动作 API 名" name="action_type" value={single(sp.action_type)} />
          <FilterInput label="执行人" name="actor" value={single(sp.actor)} />
          <FilterInput
            label="目标对象类型"
            name="target_object_type"
            value={single(sp.target_object_type)}
          />
          <FilterInput
            label="目标主键"
            name="target_primary_key"
            value={single(sp.target_primary_key)}
          />
          <FilterInput
            label="开始日期"
            name="created_from"
            type="date"
            value={single(sp.created_from)}
          />
          <FilterInput
            label="结束日期"
            name="created_to"
            type="date"
            value={single(sp.created_to)}
          />
          <input type="hidden" name="limit" value={String(limit)} />
          <div className="flex items-end gap-2">
            <button
              type="submit"
              className="rounded-lg bg-ink px-3 py-2 text-xs font-semibold text-white"
            >
              筛选
            </button>
            <Link
              href={`${basePath}/actions/executions`}
              className="rounded-lg border border-ink/10 bg-white px-3 py-2 text-xs font-semibold text-ink hover:bg-ink/5"
            >
              清除
            </Link>
          </div>
        </form>
      </Panel>

      {failure ? (
        <Panel className="border-rose-200 bg-rose-50/70">
          <p className="font-mono text-sm text-rose-700">{failure}</p>
        </Panel>
      ) : null}

      {page ? (
        page.total === 0 ? (
          <EmptyState
            title="没有匹配的执行记录"
            description="调整筛选条件，或从对象详情页执行一个动作后回来查看。"
          />
        ) : (
          <Panel className="p-0">
            <div className="overflow-x-auto">
              <table className="w-full min-w-[860px] text-left text-sm">
                <thead>
                  <tr className="border-b border-ink/10 text-xs uppercase tracking-[0.14em] text-ink/40">
                    <th className="px-5 py-3 font-medium">状态</th>
                    <th className="px-5 py-3 font-medium">动作</th>
                    <th className="px-5 py-3 font-medium">目标</th>
                    <th className="px-5 py-3 font-medium">执行人</th>
                    <th className="px-5 py-3 font-medium">结果</th>
                    <th className="px-5 py-3 font-medium">时间</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-ink/5">
                  {page.items.map((execution) => (
                    <tr key={execution.id} className="align-top hover:bg-ink/[0.015]">
                      <td className="px-5 py-4">
                        <StatusBadge status={execution.status} />
                      </td>
                      <td className="px-5 py-4">
                        <Link
                          href={`${basePath}/actions/executions/${encodeURIComponent(execution.id)}`}
                          className="font-medium hover:text-accent"
                        >
                          {execution.actionType}
                        </Link>
                        <p className="mt-1 font-mono text-[10px] text-ink/30">
                          {execution.id}
                        </p>
                      </td>
                      <td className="px-5 py-4">
                        {execution.target ? (
                          <>
                            <Link
                              href={`${basePath}/data/${encodeURIComponent(
                                execution.target.objectType,
                              )}/${encodeURIComponent(execution.target.primaryKey)}`}
                              className="text-accent hover:underline"
                            >
                              {execution.target.title || execution.target.primaryKey}
                            </Link>
                            <p className="mt-1 font-mono text-[11px] text-ink/40">
                              {execution.target.objectType} · {execution.target.primaryKey}
                            </p>
                          </>
                        ) : (
                          <span className="text-ink/35">—</span>
                        )}
                      </td>
                      <td className="px-5 py-4 text-xs text-ink/55">
                        {execution.requestedBy}
                      </td>
                      <td className="px-5 py-4 text-xs text-ink/55">
                        {executionSummary(execution)}
                        {execution.approval ? (
                          <span className="mt-1 block text-[11px] text-amber-700">
                            审批 {execution.approval.approvalCount}/
                            {execution.approval.quorum}
                          </span>
                        ) : null}
                      </td>
                      <td className="px-5 py-4 text-xs text-ink/45">
                        {formatDateTime(execution.createdAt, timezone)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <div className="flex flex-col gap-2 border-t border-ink/10 px-5 py-3 text-xs text-ink/50 sm:flex-row sm:items-center sm:justify-between">
              <p>
                第 {page.total === 0 ? 0 : offset + 1}–
                {Math.min(offset + page.items.length, page.total)} 条，共 {page.total} 条
              </p>
              <div className="flex items-center gap-2">
                {offset > 0 ? (
                  <Link
                    href={pageHref(basePath, sp, {
                      limit,
                      offset: Math.max(0, offset - limit),
                    })}
                    className="rounded-lg border border-ink/10 bg-white px-3 py-1.5 font-medium hover:bg-ink/5"
                  >
                    上一页
                  </Link>
                ) : null}
                {offset + page.items.length < page.total ? (
                  <Link
                    href={pageHref(basePath, sp, {
                      limit,
                      offset: offset + limit,
                    })}
                    className="rounded-lg border border-ink/10 bg-white px-3 py-1.5 font-medium hover:bg-ink/5"
                  >
                    下一页
                  </Link>
                ) : null}
              </div>
            </div>
          </Panel>
        )
      ) : null}
    </div>
  );
}

function FilterInput({
  label,
  name,
  value,
  type = "text",
}: {
  label: string;
  name: string;
  value?: string;
  type?: string;
}) {
  return (
    <label className="block text-xs font-semibold text-ink/60">
      {label}
      <input
        type={type}
        name={name}
        defaultValue={value ?? ""}
        className={inputClass()}
      />
    </label>
  );
}

function inputClass(): string {
  return "mt-1.5 w-full rounded-xl border border-ink/10 bg-paper px-3 py-2.5 text-sm font-normal outline-none transition focus:border-accent/40 focus:bg-white";
}

function single(value: string | string[] | undefined): string | undefined {
  if (Array.isArray(value)) {
    return value[0];
  }
  return value;
}

function clampInt(
  value: string | undefined,
  fallback: number,
  min: number,
  max: number,
): number {
  if (!value) {
    return fallback;
  }
  const parsed = Number.parseInt(value, 10);
  if (!Number.isFinite(parsed)) {
    return fallback;
  }
  return Math.min(max, Math.max(min, parsed));
}

function dayBoundary(
  value: string | undefined,
  edge: "start" | "end",
): string | undefined {
  if (!value) {
    return undefined;
  }
  if (!/^\d{4}-\d{2}-\d{2}$/.test(value)) {
    return value;
  }
  return `${value}T${edge === "start" ? "00:00:00" : "23:59:59"}Z`;
}

function pageHref(
  basePath: string,
  sp: Record<string, string | string[] | undefined>,
  overrides: { limit: number; offset: number },
): string {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(sp)) {
    if (key === "limit" || key === "offset") {
      continue;
    }
    const current = single(value);
    if (current) {
      params.set(key, current);
    }
  }
  params.set("limit", String(overrides.limit));
  params.set("offset", String(overrides.offset));
  return `${basePath}/actions/executions?${params.toString()}`;
}