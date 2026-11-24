import { PublishProposalList } from "@/components/ontology/PublishProposalList";
import { PageHeader, Panel } from "@/components/ontology/ui";
import type { PublishProposal } from "@/lib/api";
import { fetchPublishProposals, isApiError } from "@/lib/api";
import { getDevContext } from "@/lib/ontology";

export const dynamic = "force-dynamic";

type ProposalsPageProps = {
  params: Promise<{ tenant: string; project: string }>;
};

export default async function ProposalsPage({ params }: ProposalsPageProps) {
  const { tenant, project } = await params;
  const context = await getDevContext(tenant, project);
  let proposals: PublishProposal[] = [];
  let failure: string | null = null;
  try {
    proposals = await fetchPublishProposals(context.project.id);
  } catch (error) {
    if (isApiError(error)) {
      failure = `${error.code}: ${error.message}`;
    } else {
      throw error;
    }
  }

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="FDE delivery"
        title="待客户发布提案"
        description="实施工程师提交本体草稿提案与变更摘要；客户 owner/admin 在这里批准并发布，或驳回后继续编辑。"
      />
      <Panel>
        {failure ? <p className="text-sm text-rose-700">{failure}</p> : null}
        <PublishProposalList
          tenant={context.tenant.slug}
          project={context.project.slug}
          projectId={context.project.id}
          proposals={proposals}
        />
      </Panel>
    </div>
  );
}
