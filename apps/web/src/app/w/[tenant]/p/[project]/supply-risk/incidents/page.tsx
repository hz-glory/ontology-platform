import Link from "next/link";

import { SupplyRiskBoard } from "@/components/ontology/supply/SupplyRiskBoard";
import { Badge, PageHeader } from "@/components/ontology/ui";
import { fetchSupplyRiskIncidents, fetchSupplyRiskInvestigation } from "@/lib/api";
import { getDevContext, loadPublishedActionTypes, ontologyBasePath } from "@/lib/ontology";

export const dynamic = "force-dynamic";

type SupplyIncidentPageProps = {
  params: Promise<{ tenant: string; project: string }>;
  searchParams: Promise<{ purchaseOrder?: string }>;
};

export default async function SupplyIncidentPage({ params, searchParams }: SupplyIncidentPageProps) {
  const { tenant, project } = await params;
  const { purchaseOrder } = await searchParams;
  const context = await getDevContext(tenant, project);
  const orderKey = purchaseOrder?.trim() || "PO-00005";
  const basePath = ontologyBasePath(context.tenant.slug, context.project.slug);

  const [investigation, incidents, actionTypes] = await Promise.all([
    fetchSupplyRiskInvestigation(context.project.id, orderKey).catch(() => null),
    fetchSupplyRiskIncidents(context.project.id).catch(() => []),
    loadPublishedActionTypes(context.project.id).catch(() => []),
  ]);

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Supply risk"
        title="供应链风险响应闭环"
        description="从延迟采购单出发，量化物料缺口与客户违约风险，用受治理的加急/换源动作完成响应，并保留记分卡证据与审计。"
        actions={
          <>
            <Badge tone="accent">SUPPLY · INCIDENT</Badge>
            <Link
              href={`${basePath}/supply-risk`}
              className="rounded-lg border border-ink/10 bg-white px-3 py-2 text-xs font-semibold text-ink hover:bg-ink/5"
            >
              返回风险板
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
        <SupplyRiskBoard
          tenant={tenant}
          project={project}
          basePath={basePath}
          purchaseOrder={orderKey}
          investigation={investigation}
          incidents={incidents}
          actionTypes={actionTypes}
          timezone={context.tenant.timezone || "UTC"}
        />
      ) : (
        <div className="rounded-2xl border border-rose-200 bg-rose-50 p-6 text-sm text-rose-700">
          无法读取采购单 {orderKey} 的风险调查上下文。请确认已发布制造本体并导入演示数据。
        </div>
      )}
    </div>
  );
}
