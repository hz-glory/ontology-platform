import Link from "next/link";
import { notFound } from "next/navigation";

import { ObjectForm } from "@/components/ontology/data/ObjectForm";
import { Badge, PageHeader, Panel } from "@/components/ontology/ui";
import { fetchObjectEntry, isApiError } from "@/lib/api";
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

type EditObjectPageProps = {
  params: Promise<{
    tenant: string;
    project: string;
    objectType: string;
    primaryKey: string;
  }>;
};

export default async function EditObjectPage({ params }: EditObjectPageProps) {
  const { tenant, project, objectType: objectTypeName, primaryKey } = await params;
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
  const detailHref = `${listHref}/${encodeURIComponent(primaryKey)}`;

  if (!canWriteObjectType(objectType)) {
    return (
      <div className="space-y-6">
        <PageHeader
          eyebrow="Manual entry"
          title={`编辑 ${objectTypeLabel(objectType)}`}
          description="high / critical 对象已隐藏 Web 写入口。"
          actions={
            <Link
              href={detailHref}
              className="rounded-lg border border-ink/10 bg-white px-3 py-2 text-xs font-semibold text-ink hover:bg-ink/5"
            >
              返回详情
            </Link>
          }
        />
        <Panel className="border-amber-200 bg-amber-50/70">
          <p className="text-sm font-semibold text-amber-900">
            当前对象 risk tier 为 {riskTier(objectType)}
          </p>
          <p className="mt-2 text-sm leading-6 text-amber-900/70">
            请通过业务动作或受控 REST 流程修改数据。返回详情可继续只读浏览。
          </p>
        </Panel>
      </div>
    );
  }

  let object;
  try {
    object = await fetchObjectEntry(context.project.id, objectType.apiName, primaryKey);
  } catch (error) {
    if (isApiError(error, "OBJECT_NOT_FOUND")) {
      notFound();
    }
    throw error;
  }

  const fields = objectFields(objectType, sharedTypes).filter(
    (field) => field.formVisible && field.apiName !== objectType.primaryKey,
  );

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Manual entry"
        title={`编辑 ${objectTypeLabel(objectType)}`}
        description={`${object.title} · ${object.primaryKey}。主键不可修改；提交需要 If-Match revision。`}
        actions={
          <>
            <Badge tone="accent">revision {object.revision}</Badge>
            <Link
              href={detailHref}
              className="rounded-lg border border-ink/10 bg-white px-3 py-2 text-xs font-semibold text-ink hover:bg-ink/5"
            >
              返回详情
            </Link>
          </>
        }
      />
      <ObjectForm
        mode="edit"
        tenant={context.tenant.slug}
        project={context.project.slug}
        basePath={basePath}
        objectType={objectType.apiName}
        objectLabel={objectTypeLabel(objectType)}
        fields={fields}
        primaryKey={object.primaryKey}
        revision={object.revision}
        initialData={object.data}
      />
    </div>
  );
}
