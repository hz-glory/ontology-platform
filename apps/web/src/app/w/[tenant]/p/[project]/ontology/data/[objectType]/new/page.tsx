import Link from "next/link";
import { notFound } from "next/navigation";

import { ObjectForm } from "@/components/ontology/data/ObjectForm";
import { PageHeader, Panel } from "@/components/ontology/ui";
import {
  getDevContext,
  getPublishedSharedPropertyTypes,
  loadPublishedObjectTypes,
  ontologyBasePath,
} from "@/lib/ontology";
import {
  canWriteObjectType,
  objectFields,
  objectTypeLabel,
  riskTier,
} from "@/lib/object-data";

export const dynamic = "force-dynamic";

type NewObjectPageProps = {
  params: Promise<{ tenant: string; project: string; objectType: string }>;
};

export default async function NewObjectPage({ params }: NewObjectPageProps) {
  const { tenant, project, objectType: objectTypeName } = await params;
  const context = await getDevContext(tenant, project);
  const [objectTypes, sharedTypes] = await Promise.all([
    loadPublishedObjectTypes(context.project.id),
    getPublishedSharedPropertyTypes(context.project.id),
  ]);
  const objectType = objectTypes.find((candidate) => candidate.apiName === objectTypeName);
  if (!objectType) {
    notFound();
  }

  const basePath = ontologyBasePath(context.tenant.slug, context.project.slug);
  const listHref = `${basePath}/data/${encodeURIComponent(objectType.apiName)}`;
  if (!canWriteObjectType(objectType)) {
    return (
      <div className="space-y-6">
        <PageHeader
          eyebrow="Manual entry"
          title={`新建 ${objectTypeLabel(objectType)}`}
          description="high / critical 对象已隐藏 Web 写入口。"
        />
        <Panel className="border-amber-200 bg-amber-50/70">
          <p className="text-sm font-semibold text-amber-900">
            当前对象 risk tier 为 {riskTier(objectType)}
          </p>
          <p className="mt-2 text-sm leading-6 text-amber-900/70">
            请通过业务动作或受控 REST 流程创建数据。返回列表可继续只读浏览。
          </p>
          <Link
            href={listHref}
            className="mt-4 inline-flex rounded-lg bg-ink px-3 py-2 text-xs font-semibold text-white"
          >
            返回列表
          </Link>
        </Panel>
      </div>
    );
  }

  const fields = objectFields(objectType, sharedTypes).filter(
    (field) => field.formVisible,
  );

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Manual entry"
        title={`新建 ${objectTypeLabel(objectType)}`}
        description="表单由已发布 schema 生成；projections.form=false 的属性不会渲染。提交走系统数据录入动作。"
        actions={
          <Link
            href={listHref}
            className="rounded-lg border border-ink/10 bg-white px-3 py-2 text-xs font-semibold text-ink hover:bg-ink/5"
          >
            返回列表
          </Link>
        }
      />
      <ObjectForm
        mode="create"
        tenant={context.tenant.slug}
        project={context.project.slug}
        basePath={basePath}
        objectType={objectType.apiName}
        objectLabel={objectTypeLabel(objectType)}
        fields={fields}
      />
    </div>
  );
}
