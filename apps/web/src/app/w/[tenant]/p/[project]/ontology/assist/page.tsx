import { OntologyAssistForm } from "@/components/ontology/assist/OntologyAssistForm";
import { PageHeader, Panel } from "@/components/ontology/ui";
import { findVersion, getDevContext, getVersions } from "@/lib/ontology";

export const dynamic = "force-dynamic";

type AssistPageProps = {
  params: Promise<{ tenant: string; project: string }>;
};

export default async function OntologyAssistPage({ params }: AssistPageProps) {
  const { tenant, project } = await params;
  const context = await getDevContext(tenant, project);
  const versions = await getVersions(context.project.id).catch(() => []);
  const draft = findVersion(versions, "draft");

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Ontology · Assist"
        title="AI 辅助建模"
        description="FDE 提供 DDL 或表结构，平台生成本体草稿与对象/关系建议；所有建议可 diff、人工覆盖，写入草稿后仍需客户审批发布。"
      />
      <Panel>
        <OntologyAssistForm
          projectId={context.project.id}
          draftRevision={draft?.revision ?? 1}
        />
      </Panel>
    </div>
  );
}
