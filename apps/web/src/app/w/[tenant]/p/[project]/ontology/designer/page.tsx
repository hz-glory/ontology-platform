import Link from "next/link";

import { SubmitPublishProposalButton } from "@/components/ontology/SubmitPublishProposalButton";
import { OntologyDesigner } from "@/components/ontology/designer/OntologyDesigner";
import { Badge, EmptyState, PageHeader } from "@/components/ontology/ui";
import { fetchDraft, isApiError } from "@/lib/api";
import type { OntologyPack } from "@/lib/ontology-designer";
import {
  findVersion,
  getDevContext,
  getVersions,
  ontologyBasePath,
} from "@/lib/ontology";
import { authEnforced } from "@/lib/session";

export const dynamic = "force-dynamic";

type DesignerPageProps = {
  params: Promise<{ tenant: string; project: string }>;
};

export default async function OntologyDesignerPage({ params }: DesignerPageProps) {
  const { tenant, project } = await params;
  const context = await getDevContext(tenant, project);
  const secure = authEnforced();

  let draft;
  let versions;
  try {
    [draft, versions] = await Promise.all([
      fetchDraft(context.project.id),
      getVersions(context.project.id),
    ]);
  } catch (error) {
    if (isApiError(error, "DRAFT_NOT_FOUND")) {
      const basePath = ontologyBasePath(context.tenant.slug, context.project.slug);
      return (
        <div className="space-y-6">
          <PageHeader
            eyebrow="本体设计器"
            title="本体设计器"
            description="当前项目没有 draft，无法进入表单设计。"
            actions={<Badge tone="warning">无草稿</Badge>}
          />
          <EmptyState
            title="当前没有可用 draft"
            description="请通过模板安装或导入创建一个 draft，然后回到这里编辑对象类型、关系类型、动作类型、共享属性和接口。"
            action={
              <Link
                href={basePath}
                className="rounded-lg bg-ink px-4 py-2 text-sm font-semibold text-white"
              >
                返回本体概览
              </Link>
            }
          />
        </div>
      );
    }
    throw error;
  }

  const published = findVersion(versions, "published");
  const basePath = ontologyBasePath(context.tenant.slug, context.project.slug);

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="本体设计器"
        title="本体设计器"
        description="用表单编辑对象类型、关系类型、动作类型、共享属性和接口。保存写入当前 draft；保存并发布会先校验再发布。复杂字段仍可在 YAML 编辑器中处理。"
        actions={
          <>
            {secure ? (
              <Badge tone="success">已登录会话</Badge>
            ) : (
              <Badge tone="warning">开发模式</Badge>
            )}
            <Badge tone="accent">If-Match revision</Badge>
            <SubmitPublishProposalButton
              tenant={context.tenant.slug}
              project={context.project.slug}
              projectId={context.project.id}
            />
            <Link
              href={`${basePath}/editor`}
              className="rounded-lg border border-ink/10 bg-white px-3 py-2 text-xs font-semibold text-ink hover:bg-ink/5"
            >
              YAML 编辑器
            </Link>
          </>
        }
      />
      <OntologyDesigner
        tenant={context.tenant.slug}
        project={context.project.slug}
        initialPack={draft.schema as unknown as OntologyPack}
        initialRevision={draft.revision}
        initialVersion={draft.version}
        initialUpdatedAt={draft.updatedAt}
        initialPublishedVersion={published?.version ?? null}
      />
    </div>
  );
}
