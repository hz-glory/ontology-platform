import Link from "next/link";

import { Badge, EmptyState, PageHeader, Panel } from "@/components/ontology/ui";
import { fetchObjectViews } from "@/lib/api";
import { getDevContext, ontologyBasePath } from "@/lib/ontology";

export const dynamic = "force-dynamic";

type Props = { params: Promise<{ tenant: string; project: string }> };

export default async function ViewsPage({ params }: Props) {
  const { tenant, project } = await params;
  const context = await getDevContext(tenant, project);
  const basePath = ontologyBasePath(context.tenant.slug, context.project.slug);
  const views = await fetchObjectViews(context.project.id);

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Published schema · FDE views"
        title="业务视图"
        description="由 FDE 在本体包中定义并随版本发布的客户日常视图。选择一个视图查看对象数据。"
        actions={<Badge>{views.length} 个视图</Badge>}
      />

      {views.length === 0 ? (
        <EmptyState
          title="还没有定义视图"
          description="FDE 可在本体包的 spec.objectViews 中声明视图并发布，随后即可在这里使用。"
        />
      ) : (
        <Panel>
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
            {views.map((view) => (
              <Link
                key={view.apiName}
                href={`${basePath}/views/${encodeURIComponent(view.apiName)}`}
                className="rounded-xl border border-ink/10 p-4 transition hover:border-accent/40 hover:bg-accent/5"
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="font-semibold text-ink">{view.displayName}</span>
                  <Badge tone={view.kind === "inbox" ? "accent" : "neutral"}>{view.kind}</Badge>
                </div>
                <p className="mt-1 text-xs text-ink/50">{view.objectType}</p>
                {view.description ? (
                  <p className="mt-2 text-sm text-ink/60">{view.description}</p>
                ) : null}
              </Link>
            ))}
          </div>
        </Panel>
      )}
    </div>
  );
}
