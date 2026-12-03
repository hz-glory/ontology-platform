import Link from "next/link";

import { EquipmentRiskBoard } from "@/components/ontology/maintenance/EquipmentRiskBoard";
import { Badge, PageHeader } from "@/components/ontology/ui";
import { fetchEquipmentRisks, fetchEquipmentRiskInvestigation } from "@/lib/api";
import { getDevContext, loadPublishedActionTypes, ontologyBasePath } from "@/lib/ontology";

export const dynamic = "force-dynamic";

type MaintenancePageProps = {
  params: Promise<{ tenant: string; project: string }>;
  searchParams: Promise<{ machine?: string }>;
};

export default async function MaintenancePage({ params, searchParams }: MaintenancePageProps) {
  const { tenant, project } = await params;
  const { machine } = await searchParams;
  const context = await getDevContext(tenant, project);
  const machineKey = machine?.trim() || "MCH-00001";
  const basePath = ontologyBasePath(context.tenant.slug, context.project.slug);

  const [investigation, risks, actionTypes] = await Promise.all([
    fetchEquipmentRiskInvestigation(context.project.id, machineKey).catch(() => null),
    fetchEquipmentRisks(context.project.id).catch(() => []),
    loadPublishedActionTypes(context.project.id).catch(() => []),
  ]);

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Equipment"
        title="设备预测性维护闭环"
        description="从停机历史与已发布 OEE 查询出发，识别预测风险，按受治理动作排程维修、完成执行并用 OEE 验证关闭。"
        actions={
          <>
            <Badge tone="accent">EQUIPMENT · PREDICTIVE</Badge>
            <Link
              href={`${basePath}/data/Machine`}
              className="rounded-lg border border-ink/10 bg-white px-3 py-2 text-xs font-semibold text-ink hover:bg-ink/5"
            >
              设备数据
            </Link>
            <Link
              href={`${basePath}/actions/executions`}
              className="rounded-lg border border-ink/10 bg-white px-3 py-2 text-xs font-semibold text-ink hover:bg-ink/5"
            >
              执行日志
            </Link>
          </>
        }
      />

      {investigation ? (
        <EquipmentRiskBoard
          tenant={tenant}
          project={project}
          basePath={basePath}
          machine={machineKey}
          investigation={investigation}
          risks={risks}
          actionTypes={actionTypes}
          timezone={context.tenant.timezone || "UTC"}
        />
      ) : (
        <div className="rounded-2xl border border-rose-200 bg-rose-50 p-6 text-sm text-rose-700">
          无法读取设备 {machineKey} 的诊断上下文。请确认已发布制造本体并导入演示数据。
        </div>
      )}
    </div>
  );
}
