import Link from "next/link";

import { ObjectTypeCard } from "@/components/ontology/ObjectTypeCard";
import { Badge, EmptyState, PageHeader } from "@/components/ontology/ui";
import { getDevContext, loadPublishedObjectTypes } from "@/lib/ontology";

export const dynamic = "force-dynamic";

type ObjectsPageProps = {
  params: Promise<{ tenant: string; project: string }>;
};

export default async function ObjectsPage({ params }: ObjectsPageProps) {
  const { tenant, project } = await params;
  const context = await getDevContext(tenant, project);
  const objectTypes = await loadPublishedObjectTypes(context.project.id);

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
          description="当前项目还没有已发布本体。运行 make seed 安装 retail 模板并发布 v1 后即可查看。"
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
        <div className="space-y-3">
          {objectTypes.map((objectType) => (
            <ObjectTypeCard key={objectType.apiName} objectType={objectType} />
          ))}
        </div>
      )}
    </div>
  );
}
