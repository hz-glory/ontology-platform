import Link from "next/link";

import { FulfillmentRiskBoard } from "@/components/ontology/fulfillment/FulfillmentRiskBoard";
import { Badge, PageHeader } from "@/components/ontology/ui";
import { fetchFulfillmentRisks, fetchFulfillmentRiskInvestigation } from "@/lib/api";
import { getDevContext, loadPublishedActionTypes, ontologyBasePath } from "@/lib/ontology";

export const dynamic = "force-dynamic";

type FulfillmentPageProps = {
  params: Promise<{ tenant: string; project: string }>;
  searchParams: Promise<{ salesOrder?: string }>;
};

export default async function FulfillmentPage({ params, searchParams }: FulfillmentPageProps) {
  const { tenant, project } = await params;
  const { salesOrder } = await searchParams;
  const context = await getDevContext(tenant, project);
  const orderKey = salesOrder?.trim() || "SO-01992";
  const basePath = ontologyBasePath(context.tenant.slug, context.project.slug);

  const [investigation, risks, actionTypes] = await Promise.all([
    fetchFulfillmentRiskInvestigation(context.project.id, orderKey).catch(() => null),
    fetchFulfillmentRisks(context.project.id).catch(() => []),
    loadPublishedActionTypes(context.project.id).catch(() => []),
  ]);

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Order fulfillment"
        title="订单履约风险闭环"
        description="从客户订单承诺日期出发，串联生产、工单、批次与质量证据；用受治理的生产加急与客户承诺更新完成响应闭环。"
        actions={
          <>
            <Badge tone="accent">ORDER · FULFILLMENT</Badge>
            <Link
              href={`${basePath}/orders/${encodeURIComponent(orderKey)}`}
              className="rounded-lg border border-ink/10 bg-white px-3 py-2 text-xs font-semibold text-ink hover:bg-ink/5"
            >
              订单 360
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
        <FulfillmentRiskBoard
          tenant={tenant}
          project={project}
          basePath={basePath}
          salesOrder={orderKey}
          investigation={investigation}
          risks={risks}
          actionTypes={actionTypes}
          timezone={context.tenant.timezone || "UTC"}
        />
      ) : (
        <div className="rounded-2xl border border-rose-200 bg-rose-50 p-6 text-sm text-rose-700">
          无法读取订单 {orderKey} 的履约上下文。请确认已发布制造本体并导入演示数据。
        </div>
      )}
    </div>
  );
}
