import Link from "next/link";

import { Badge, EmptyState, PageHeader } from "@/components/ontology/ui";
import { fetchObjectEntries } from "@/lib/api";
import {
  getDevContext,
  getPublishedSharedPropertyTypes,
  loadPublishedObjectTypes,
  ontologyBasePath,
} from "@/lib/ontology";
import { objectTypeLabel, riskTier } from "@/lib/object-data";

export const dynamic = "force-dynamic";

type DataIndexPageProps = {
  params: Promise<{ tenant: string; project: string }>;
};

export default async function DataIndexPage({ params }: DataIndexPageProps) {
  const { tenant, project } = await params;
  const context = await getDevContext(tenant, project);
  const [objectTypes, sharedTypes] = await Promise.all([
    loadPublishedObjectTypes(context.project.id),
    getPublishedSharedPropertyTypes(context.project.id),
  ]);
  const basePath = ontologyBasePath(context.tenant.slug, context.project.slug);

  const counts = await Promise.all(
    objectTypes.map(async (objectType) => {
      try {
        const page = await fetchObjectEntries(context.project.id, objectType.apiName, {
          limit: 1,
        });
        return page.total;
      } catch {
        return null;
      }
    }),
  );

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Object data"
        title="对象数据"
        description="浏览已发布对象类型的实例。支持搜索、筛选、排序、分页和列配置；手工新建与编辑通过系统数据录入动作完成。"
        actions={<Badge>{objectTypes.length} 个对象类型</Badge>}
      />

      {objectTypes.length === 0 ? (
        <EmptyState
          title="暂无可浏览的对象类型"
          description="当前项目还没有已发布本体。运行 make seed 安装 retail 模板并发布 v1 后即可录入数据。"
          action={
            <Link
              href="/"
              className="rounded-lg bg-ink px-4 py-2 text-sm font-semibold text-white"
            >
              返回首页
            </Link>
          }
        />
      ) : (
        <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
          {objectTypes.map((objectType, index) => {
            const count = counts[index];
            const restricted = !["low", "medium"].includes(riskTier(objectType));
            return (
              <Link
                key={objectType.apiName}
                href={`${basePath}/data/${encodeURIComponent(objectType.apiName)}`}
                className="group rounded-2xl border border-ink/10 bg-white p-5 shadow-sm transition hover:-translate-y-0.5 hover:border-accent/30 hover:shadow-md"
              >
                <div className="flex items-start justify-between gap-3">
                  <div>
                    <p className="text-base font-semibold">{objectTypeLabel(objectType)}</p>
                    <p className="mt-1 font-mono text-xs text-ink/40">
                      {objectType.apiName}
                    </p>
                  </div>
                  <span className="text-3xl font-semibold tracking-tight text-ink/20 transition group-hover:text-accent">
                    {count ?? "—"}
                  </span>
                </div>
                <p className="mt-3 line-clamp-2 min-h-10 text-xs leading-5 text-ink/50">
                  {objectType.config.description ?? "暂无描述"}
                </p>
                <div className="mt-4 flex flex-wrap items-center gap-2">
                  <Badge tone="accent">
                    {objectType.config.properties?.length ?? 0} 个属性
                  </Badge>
                  <Badge tone={restricted ? "warning" : "neutral"}>
                    risk {riskTier(objectType)}
                  </Badge>
                  <Badge tone="neutral">{sharedTypes.length} 个共享类型</Badge>
                </div>
                <p className="mt-4 text-xs font-medium text-accent">浏览数据 →</p>
              </Link>
            );
          })}
        </div>
      )}
    </div>
  );
}
