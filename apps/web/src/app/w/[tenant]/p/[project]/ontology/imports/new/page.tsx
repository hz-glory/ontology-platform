import Link from "next/link";

import { EmptyState, PageHeader } from "@/components/ontology/ui";
import { ImportWizard } from "@/components/ontology/imports/ImportWizard";
import {
  getDevContext,
  loadPublishedObjectTypes,
  ontologyBasePath,
} from "@/lib/ontology";

export const dynamic = "force-dynamic";

export const metadata = { title: "CSV 导入 · ODP Core" };

type NewImportPageProps = {
  params: Promise<{ tenant: string; project: string }>;
};

export default async function NewImportPage({ params }: NewImportPageProps) {
  const { tenant, project } = await params;
  const context = await getDevContext(tenant, project);
  const objectTypes = await loadPublishedObjectTypes(context.project.id);
  const basePath = ontologyBasePath(context.tenant.slug, context.project.slug);

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Data import"
        title="新建 CSV 导入"
        description="选择对象类型与 CSV 文件，映射列到属性，先预览前 10 行再提交。导入在后台异步执行，可查看进度与逐行错误。"
        actions={
          <Link
            href={`${basePath}/imports`}
            className="rounded-lg border border-ink/10 bg-white px-3 py-2 text-xs font-semibold text-ink hover:bg-ink/5"
          >
            返回任务列表
          </Link>
        }
      />

      {objectTypes.length === 0 ? (
        <EmptyState
          title="还没有已发布的对象类型"
          description="CSV 导入需要目标对象类型。先发布本体，再回来导入数据。"
          action={
            <Link
              href={`${basePath}/versions`}
              className="rounded-lg bg-ink px-4 py-2 text-sm font-semibold text-white"
            >
              去发布本体
            </Link>
          }
        />
      ) : (
        <ImportWizard
          projectId={context.project.id}
          basePath={basePath}
          objectTypes={objectTypes}
        />
      )}
    </div>
  );
}
