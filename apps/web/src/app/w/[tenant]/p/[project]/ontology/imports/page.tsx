import Link from "next/link";

import { Badge, EmptyState, PageHeader, Panel, StatusBadge } from "@/components/ontology/ui";
import { formatDateTime } from "@/lib/format";
import {
  IMPORT_STATUS_FILTERS,
  importProgress,
  type ImportJobList,
} from "@/lib/imports";
import { getDevContext, ontologyBasePath } from "@/lib/ontology";
import { isApiError } from "@/lib/api";
import { settingsGet } from "@/lib/settings";

export const dynamic = "force-dynamic";

export const metadata = { title: "CSV 导入任务 · ODP Core" };

type ImportListPageProps = {
  params: Promise<{ tenant: string; project: string }>;
  searchParams: Promise<Record<string, string | string[] | undefined>>;
};

function first(value: string | string[] | undefined): string | undefined {
  return Array.isArray(value) ? value[0] : value;
}

function clampInt(value: string | undefined, fallback: number, min: number, max: number): number {
  const parsed = value ? Number.parseInt(value, 10) : Number.NaN;
  if (Number.isNaN(parsed)) {
    return fallback;
  }
  return Math.min(max, Math.max(min, parsed));
}

export default async function ImportListPage({ params, searchParams }: ImportListPageProps) {
  const { tenant, project } = await params;
  const sp = await searchParams;
  const context = await getDevContext(tenant, project);
  const timezone = context.tenant.timezone || "UTC";
  const basePath = ontologyBasePath(context.tenant.slug, context.project.slug);
  const status = first(sp.status) ?? "";
  const limit = clampInt(first(sp.limit), 20, 1, 100);
  const offset = clampInt(first(sp.offset), 0, 0, 1_000_000);

  const query = new URLSearchParams();
  query.set("limit", String(limit));
  query.set("offset", String(offset));
  if (status) {
    query.set("status", status);
  }

  let page: ImportJobList | null = null;
  let failure: string | null = null;
  try {
    page = await settingsGet<ImportJobList>(
      `/api/v1/projects/${encodeURIComponent(context.project.id)}/imports?${query.toString()}`,
    );
  } catch (error) {
    if (isApiError(error)) {
      failure = `${error.code}: ${error.message}`;
    } else {
      throw error;
    }
  }

  function filterHref(value: string): string {
    const params = new URLSearchParams();
    if (value) {
      params.set("status", value);
    }
    const suffix = params.toString();
    return `${basePath}/imports${suffix ? `?${suffix}` : ""}`;
  }

  const previousOffset = Math.max(0, offset - limit);
  const nextOffset = offset + limit;
  const hasPrevious = offset > 0;
  const hasNext = page ? nextOffset < page.total : false;

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Data import"
        title="CSV 导入任务"
        description="上传、映射、预览与异步导入记录。任务结束后可下载逐行错误 CSV，修正后重新导入。"
        actions={
          <>
            {page ? <Badge>{page.total} 个任务</Badge> : null}
            <Link
              href={`${basePath}/imports/new`}
              className="rounded-lg bg-ink px-4 py-2 text-sm font-semibold text-white hover:bg-ink/90"
            >
              新建导入
            </Link>
          </>
        }
      />

      <div className="flex flex-wrap gap-1">
        {IMPORT_STATUS_FILTERS.map((item) => {
          const active = item.value === status;
          return (
            <Link
              key={item.value || "all"}
              href={filterHref(item.value)}
              className={`rounded-full px-3 py-1.5 text-xs font-semibold transition ${
                active
                  ? "bg-ink text-white"
                  : "border border-ink/10 bg-white text-ink/60 hover:bg-ink/5 hover:text-ink"
              }`}
            >
              {item.label}
            </Link>
          );
        })}
      </div>

      {failure ? (
        <Panel className="border-rose-200 bg-rose-50/70">
          <p className="font-mono text-sm text-rose-700">{failure}</p>
        </Panel>
      ) : null}

      {page ? (
        page.items.length === 0 ? (
          <EmptyState
            title="还没有导入任务"
            description="上传一个 CSV，把列映射到对象属性，先预览再导入。适合从 ERP 导出或 Excel 整理的数据。"
            action={
              <Link
                href={`${basePath}/imports/new`}
                className="rounded-lg bg-ink px-4 py-2 text-sm font-semibold text-white"
              >
                新建导入
              </Link>
            }
          />
        ) : (
          <Panel className="overflow-x-auto">
            <table className="w-full min-w-[52rem] text-sm">
              <thead>
                <tr className="border-b border-ink/10 text-left text-xs uppercase tracking-[0.14em] text-ink/40">
                  <th className="pb-2 pr-3 font-medium">文件</th>
                  <th className="pb-2 pr-3 font-medium">对象类型</th>
                  <th className="pb-2 pr-3 font-medium">模式</th>
                  <th className="pb-2 pr-3 font-medium">状态</th>
                  <th className="pb-2 pr-3 font-medium">进度</th>
                  <th className="pb-2 pr-3 font-medium">创建时间</th>
                  <th className="pb-2 font-medium">操作</th>
                </tr>
              </thead>
              <tbody>
                {page.items.map((job) => {
                  const progress = importProgress(job);
                  return (
                    <tr key={job.id} className="border-b border-ink/5 last:border-0">
                      <td className="max-w-[16rem] py-3 pr-3">
                        <Link
                          href={`${basePath}/imports/${job.id}`}
                          className="block truncate font-medium hover:text-accent"
                        >
                          {job.filename}
                        </Link>
                        <span className="font-mono text-[0.7rem] text-ink/40">
                          {job.id.slice(0, 8)}
                        </span>
                      </td>
                      <td className="py-3 pr-3 font-mono text-xs text-ink/60">
                        {job.objectType}
                      </td>
                      <td className="py-3 pr-3 text-xs text-ink/55">{job.mode}</td>
                      <td className="py-3 pr-3">
                        <StatusBadge status={job.status} />
                      </td>
                      <td className="py-3 pr-3 text-xs text-ink/55">
                        {progress.processed}/{progress.total}
                        {progress.failed > 0 ? (
                          <span className="ml-1 text-rose-600">· {progress.failed} 失败</span>
                        ) : null}
                      </td>
                      <td className="py-3 pr-3 text-xs text-ink/50">
                        {formatDateTime(job.createdAt, timezone)}
                      </td>
                      <td className="py-3">
                        <Link
                          href={`${basePath}/imports/${job.id}`}
                          className="text-xs font-semibold text-accent hover:underline"
                        >
                          查看 →
                        </Link>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>

            <div className="mt-4 flex flex-wrap items-center justify-between gap-2 text-xs text-ink/50">
              <span>
                显示 {offset + 1}–{Math.min(offset + limit, page.total)} / 共 {page.total} 个
              </span>
              <div className="flex gap-2">
                {hasPrevious ? (
                  <Link
                    href={`${basePath}/imports?${new URLSearchParams({
                      ...(status ? { status } : {}),
                      limit: String(limit),
                      offset: String(previousOffset),
                    }).toString()}`}
                    className="rounded-lg border border-ink/10 bg-white px-3 py-1.5 font-semibold text-ink hover:bg-ink/5"
                  >
                    上一页
                  </Link>
                ) : null}
                {hasNext ? (
                  <Link
                    href={`${basePath}/imports?${new URLSearchParams({
                      ...(status ? { status } : {}),
                      limit: String(limit),
                      offset: String(nextOffset),
                    }).toString()}`}
                    className="rounded-lg border border-ink/10 bg-white px-3 py-1.5 font-semibold text-ink hover:bg-ink/5"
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