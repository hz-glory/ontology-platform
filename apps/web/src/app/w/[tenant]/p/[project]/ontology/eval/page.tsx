import { AgentEvalExperiments } from "@/components/ontology/AgentEvalExperiments";
import { AgentEvalPanel } from "@/components/ontology/AgentEvalPanel";
import { PageHeader } from "@/components/ontology/ui";
import { getDevContext } from "@/lib/ontology";

export const dynamic = "force-dynamic";

type EvalPageProps = {
  params: Promise<{ tenant: string; project: string }>;
};

export default async function EvalPage({ params }: EvalPageProps) {
  const { tenant, project } = await params;
  const context = await getDevContext(tenant, project);

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="AI operations"
        title="Agent 评测"
        description="按内置 golden 套件验证 Copilot 的工具选择、对象引用、护栏拦截与动作提案；结果可据此决定模型变更前是否需要回归。"
      />
      <AgentEvalPanel projectId={context.project.id} />
      <AgentEvalExperiments projectId={context.project.id} />
    </div>
  );
}
