import { ModelOperationsPanel } from "@/components/ontology/ModelOperationsPanel";
import { PageHeader } from "@/components/ontology/ui";
import { getDevContext } from "@/lib/ontology";

export const dynamic = "force-dynamic";

type ModelOpsPageProps = {
  params: Promise<{ tenant: string; project: string }>;
};

export default async function ModelOpsPage({ params }: ModelOpsPageProps) {
  const { tenant, project } = await params;
  const context = await getDevContext(tenant, project);

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="AI operations"
        title="模型与用量"
        description="查看并调整当前项目的模型配置，按模型汇总近 30 天的 token、成本与延迟。"
      />
      <ModelOperationsPanel
        projectId={context.project.id}
        projectSlug={context.project.slug}
      />
    </div>
  );
}
