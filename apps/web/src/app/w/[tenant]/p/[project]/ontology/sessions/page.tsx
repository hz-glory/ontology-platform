import { AgentSessions } from "@/components/ontology/AgentSessions";
import { PageHeader } from "@/components/ontology/ui";
import { getDevContext } from "@/lib/ontology";

export const dynamic = "force-dynamic";

type SessionsPageProps = {
  params: Promise<{ tenant: string; project: string }>;
};

export default async function SessionsPage({ params }: SessionsPageProps) {
  const { tenant, project } = await params;
  const context = await getDevContext(tenant, project);

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="AI operations"
        title="Agent 会话"
        description="Copilot 会话的集中管理：重命名、归档、查看运行历史；归档后不再出现在侧边栏，但历史仍可追溯。"
      />
      <AgentSessions projectId={context.project.id} />
    </div>
  );
}
