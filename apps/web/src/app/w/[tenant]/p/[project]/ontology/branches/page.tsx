import { PageHeader } from "@/components/ontology/ui";
import { BranchWorkbench } from "@/components/ontology/BranchWorkbench";
import { fetchDraft } from "@/lib/api";
import { getDevContext, ontologyBasePath } from "@/lib/ontology";

export const dynamic = "force-dynamic";

type BranchesPageProps = {
  params: Promise<{ tenant: string; project: string }>;
  searchParams: Promise<{ branch?: string }>;
};

export default async function BranchesPage({ params, searchParams }: BranchesPageProps) {
  const { tenant, project } = await params;
  const { branch } = await searchParams;
  const context = await getDevContext(tenant, project);
  const draft = await fetchDraft(context.project.id);

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Ontology · FDE"
        title="本体分支与合并"
        description="从已发布版本拉出工作分支，独立于主 draft 编辑；合并时按字段做三方比较，冲突必须显式处理。"
      />
      <BranchWorkbench
        projectId={context.project.id}
        basePath={ontologyBasePath(context.tenant.slug, context.project.slug)}
        mainRevision={draft.revision}
        mainVersion={draft.version}
        initialBranch={branch ?? null}
      />
    </div>
  );
}
