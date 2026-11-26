import Link from "next/link";
import { notFound } from "next/navigation";

import { Badge, EmptyState, PageHeader, Panel } from "@/components/ontology/ui";
import { fetchObjectEntries, fetchObjectView, isApiError } from "@/lib/api";
import { getDevContext, ontologyBasePath } from "@/lib/ontology";

export const dynamic = "force-dynamic";

type Props = {
  params: Promise<{ tenant: string; project: string; viewName: string }>;
};

export default async function ViewPage({ params }: Props) {
  const { tenant, project, viewName } = await params;
  const context = await getDevContext(tenant, project);
  const basePath = ontologyBasePath(context.tenant.slug, context.project.slug);

  let view;
  try {
    view = await fetchObjectView(context.project.id, viewName);
  } catch (error) {
    if (isApiError(error, "OBJECT_VIEW_NOT_FOUND")) {
      notFound();
    }
    throw error;
  }

  let page;
  try {
    page = await fetchObjectEntries(context.project.id, view.objectType, {
      filters: view.filters,
      sorts: view.sort ? [view.sort] : [],
      limit: 50,
    });
  } catch (error) {
    if (isApiError(error, "INVALID_FILTER")) {
      return (
        <div className="space-y-6">
          <PageHeader eyebrow="业务视图" title={view.displayName} description="视图筛选条件无效。" />
          <Panel>
            <Badge tone="danger">INVALID_FILTER</Badge>
            <Link href={`${basePath}/views`} className="mt-3 inline-block text-xs text-accent">
              返回视图列表 →
            </Link>
          </Panel>
        </div>
      );
    }
    throw error;
  }

  const detailBase = `${basePath}/data/${encodeURIComponent(view.objectType)}`;

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="业务视图 · FDE 配置"
        title={view.displayName}
        description={view.description ?? `基于对象类型 ${view.objectType} 的视图`}
        actions={
          <>
            <Badge tone={view.kind === "inbox" ? "accent" : "neutral"}>{view.kind}</Badge>
            <Badge>{page.total} 条对象</Badge>
            <Link href={`${basePath}/views`} className="text-xs font-semibold text-accent">
              全部视图
            </Link>
          </>
        }
      />

      {page.items.length === 0 ? (
        <EmptyState title="没有匹配的对象" description="当前筛选条件下没有数据。" />
      ) : (
        <Panel>
          <div className="overflow-x-auto">
            <table className="w-full min-w-[640px] text-left text-sm">
              <thead className="border-b border-ink/10 text-xs uppercase tracking-[0.14em] text-ink/40">
                <tr>
                  <th className="pb-3 pr-4 font-medium">主键</th>
                  <th className="pb-3 pr-4 font-medium">标题</th>
                  {view.columns.map((column) => (
                    <th key={column} className="pb-3 pr-4 font-medium">
                      {column}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody className="divide-y divide-ink/5">
                {page.items.map((item) => (
                  <tr key={item.id} className="align-top">
                    <td className="py-3 pr-4 font-mono text-xs text-ink/60">{item.primaryKey}</td>
                    <td className="py-3 pr-4">
                      <Link
                        href={`${detailBase}/${encodeURIComponent(item.primaryKey)}`}
                        className="font-medium hover:text-accent"
                      >
                        {item.title}
                      </Link>
                    </td>
                    {view.columns.map((column) => (
                      <td key={column} className="py-3 pr-4 text-ink/70">
                        {formatCell(item.data[column])}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Panel>
      )}
    </div>
  );
}

function formatCell(value: unknown): string {
  if (value === null || value === undefined) {
    return "—";
  }
  if (typeof value === "object") {
    return JSON.stringify(value);
  }
  return String(value);
}
