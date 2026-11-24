import Link from "next/link";

import { SubmitPublishProposalButton } from "@/components/ontology/SubmitPublishProposalButton";
import { DraftEditor } from "@/components/ontology/editor/DraftEditor";
import { Badge, EmptyState, PageHeader } from "@/components/ontology/ui";
import { fetchDraft, isApiError } from "@/lib/api";
import { stringifyPack } from "@/lib/ontology-yaml";
import {
  findVersion,
  getDevContext,
  getVersions,
  ontologyBasePath,
} from "@/lib/ontology";
import { authEnforced } from "@/lib/session";

export const dynamic = "force-dynamic";

type EditorPageProps = {
  params: Promise<{ tenant: string; project: string }>;
};

export default async function OntologyEditorPage({ params }: EditorPageProps) {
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
            eyebrow="草稿编辑"
            title="本体草稿编辑"
            description="当前项目没有 draft，无法进入 YAML 编辑闭环。"
            actions={<Badge tone="warning">无草稿</Badge>}
          />
          <EmptyState
            title="当前没有可用 draft"
            description="请通过模板安装或导入创建一个 draft，然后回到这里继续编辑、校验和发布。"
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
  const initialYaml = stringifyPack(draft.schema);

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="草稿编辑"
        title="本体草稿编辑"
        description="直接编辑 YAML 工作草稿。校验和 Diff 会先保存当前文本；发布成功后自动生成下一 draft，丢弃会从最新 published 版本重建。"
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
          </>
        }
      />
      <DraftEditor
        tenant={context.tenant.slug}
        project={context.project.slug}
        initialYaml={initialYaml}
        initialRevision={draft.revision}
        initialVersion={draft.version}
        initialUpdatedAt={draft.updatedAt}
        initialPublishedVersion={published?.version ?? null}
      />
    </div>
  );
}
