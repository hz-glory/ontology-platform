import Link from "next/link";

import { ObjectTypeCard } from "@/components/ontology/ObjectTypeCard";
import { Badge, EmptyState, PageHeader } from "@/components/ontology/ui";
import { TemplateBootstrap } from "@/components/ontology/TemplateBootstrap";
import { fetchTypeGroups } from "@/lib/api";
import { getDevContext, loadPublishedObjectTypes, ontologyBasePath } from "@/lib/ontology";

export const dynamic = "force-dynamic";

type ObjectsPageProps = {
  params: Promise<{ tenant: string; project: string }>;
};

export default async function ObjectsPage({ params }: ObjectsPageProps) {
  const { tenant, project } = await params;
  const context = await getDevContext(tenant, project);
  const [objectTypes, typeGroups] = await Promise.all([
    loadPublishedObjectTypes(context.project.id),
    fetchTypeGroups(context.project.id).catch(() => []),
  ]);
  const basePath = ontologyBasePath(context.tenant.slug, context.project.slug);
  const groupedNames = new Set(typeGroups.flatMap((group) => group.objectTypes));
  const ungrouped = objectTypes.filter((item) => !groupedNames.has(item.apiName));

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Published schema"
        title="对象类型"
        description="对象类型定义业务实体、主键、标题键和属性。展开每一项查看完整属性与约束。"
        actions={<Badge>{objectTypes.length} 个对象类型</Badge>}
      />

      {objectTypes.length === 0 ? (
        <EmptyState
          title="暂无可显示的对象类型"
          description="当前项目还没有已发布本体。选择一个起始模板一键安装并发布，或在本体编辑器中自行建模。"
          action={
            <div className="flex flex-col items-center gap-3">
              <TemplateBootstrap projectId={context.project.id} />
              <Link href="/" className="text-xs text-ink/50 hover:text-ink">
                返回首页
              </Link>
            </div>
          }
        />
      ) : (
        <div className="space-y-8">
          {typeGroups.map((group) => {
            const members = objectTypes.filter((item) => group.objectTypes.includes(item.apiName));
            if (members.length === 0) return null;
            return (
              <section key={group.apiName}>
                <div className="mb-3 flex flex-wrap items-center gap-2">
                  <h3 className="text-base font-semibold">{group.displayName}</h3>
                  <Badge tone="accent">{members.length}</Badge>
                  <span className="font-mono text-[10px] text-ink/35">{group.apiName}</span>
                </div>
                {group.description ? (
                  <p className="mb-3 text-xs leading-5 text-ink/50">{group.description}</p>
                ) : null}
                <div className="space-y-3">
                  {members.map((objectType) => (
                    <ObjectTypeCard
                      key={objectType.apiName}
                      objectType={objectType}
                      detailHref={`${basePath}/objects/${encodeURIComponent(objectType.apiName)}`}
                    />
                  ))}
                </div>
              </section>
            );
          })}
          {ungrouped.length > 0 ? (
            <section>
              <div className="mb-3 flex flex-wrap items-center gap-2">
                <h3 className="text-base font-semibold">未分组</h3>
                <Badge>{ungrouped.length}</Badge>
              </div>
              <div className="space-y-3">
                {ungrouped.map((objectType) => (
                  <ObjectTypeCard
                    key={objectType.apiName}
                    objectType={objectType}
                    detailHref={`${basePath}/objects/${encodeURIComponent(objectType.apiName)}`}
                  />
                ))}
              </div>
            </section>
          ) : null}
        </div>
      )}
    </div>
  );
}
