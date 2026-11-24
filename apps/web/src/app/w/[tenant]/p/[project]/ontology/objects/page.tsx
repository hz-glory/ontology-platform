import Link from "next/link";

import { ObjectTypeCard } from "@/components/ontology/ObjectTypeCard";
import { Badge, EmptyState, PageHeader } from "@/components/ontology/ui";
import { TemplateBootstrap } from "@/components/ontology/TemplateBootstrap";
import { getDevContext, loadPublishedObjectTypes, ontologyBasePath } from "@/lib/ontology";

export const dynamic = "force-dynamic";

type ObjectsPageProps = {
  params: Promise<{ tenant: string; project: string }>;
};

export default async function ObjectsPage({ params }: ObjectsPageProps) {
  const { tenant, project } = await params;
  const context = await getDevContext(tenant, project);
  const objectTypes = await loadPublishedObjectTypes(context.project.id);
  const basePath = ontologyBasePath(context.tenant.slug, context.project.slug);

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
        <div className="space-y-3">
          {objectTypes.map((objectType) => (
            <ObjectTypeCard
              key={objectType.apiName}
              objectType={objectType}
              detailHref={`${basePath}/objects/${encodeURIComponent(objectType.apiName)}`}
            />
          ))}
        </div>
      )}
    </div>
  );
}
