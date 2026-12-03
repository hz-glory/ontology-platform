import Link from "next/link";
import type { ReactNode } from "react";

import { BusinessHeader, LiveBadge } from "@/components/business/BusinessHeader";
import { CopilotDock } from "@/components/copilot/CopilotDock";
import { ActionLauncher } from "@/components/ontology/actions/ActionLauncher";
import { Badge, EmptyState, MetricCard, Panel } from "@/components/ontology/ui";
import type { ActionTypeIndex } from "@/lib/api";
import { formatDateTime } from "@/lib/format";
import type { SharedPropertyType } from "@/lib/object-data";
import {
  controlTowerPath,
  getDevContext,
  getPublishedSharedPropertyTypes,
  loadPublishedActionTypes,
  loadPublishedObjectTypes,
  ontologyBasePath,
  order360Path,
  orderListPath,
  qualityPath,
} from "@/lib/ontology";
import { statusLabel } from "@/lib/order-360";
import {
  loadSupplyChainRisk,
  type SupplyActionCandidate,
  type SupplyCustomerOrderRow,
  type SupplyImpactChain,
  type SupplyMaterialRow,
  type SupplyPurchaseOrderRow,
  type SupplyRiskLevel,
  type SupplySupplierRow,
} from "@/lib/supply-chain-risk";

export const dynamic = "force-dynamic";

type SupplyRiskPageProps = {
  params: Promise<{ tenant: string; project: string }>;
};

const TYPE_LABELS: Record<string, string> = {
  Supplier: "供应商",
  PurchaseOrder: "采购订单",
  PurchaseOrderLine: "采购订单行",
  Material: "物料",
  InventoryBalance: "库存余额",
  BillOfMaterial: "物料清单",
  BomComponent: "BOM 组件",
  Product: "产品",
  ProductionOrder: "生产订单",
  SalesOrder: "销售订单",
  Customer: "客户",
};

const LEVEL_STYLES: Record<SupplyRiskLevel, { label: string }> = {
  critical: { label: "严重" },
  high: { label: "高" },
  medium: { label: "中" },
  low: { label: "低" },
};

const COPILOT_SUGGESTIONS = [
  'call list_object_types {}，列出本体中的对象类型',
  'call query_objects {"objectType": "PurchaseOrder", "limit": 5}，总结这些采购订单的延迟风险',
];

export default async function SupplyRiskPage({ params }: SupplyRiskPageProps) {
  const { tenant, project } = await params;
  const context = await getDevContext(tenant, project);
  const timezone = context.tenant.timezone || "UTC";
  const projectId = context.project.id;
  const basePath = ontologyBasePath(context.tenant.slug, context.project.slug);
  const objectTypes = await loadPublishedObjectTypes(projectId);
  const available = new Set(objectTypes.map((objectType) => objectType.apiName));

  if (!available.has("PurchaseOrder")) {
    return (
      <div className="min-h-screen bg-paper">
        <SupplyRiskHeader
          tenantName={context.tenant.name}
          projectName={context.project.name}
          tenantSlug={context.tenant.slug}
          projectSlug={context.project.slug}
          basePath={basePath}
          actions={null}
        />
        <main className="mx-auto max-w-7xl px-6 py-10 md:px-8">
          <EmptyState
            title="当前本体没有采购订单"
            description="供应链风险板需要已发布本体包含 PurchaseOrder、Supplier、BOM 与生产/销售订单等对象类型。请切换项目或先在设计器中发布供应链模型。"
            action={
              <Link
                href={basePath}
                className="rounded-lg bg-ink px-4 py-2 text-sm font-semibold text-white"
              >
                前往本体管理
              </Link>
            }
          />
        </main>
      </div>
    );
  }

  const [data, actionTypes, sharedTypes] = await Promise.all([
    loadSupplyChainRisk(projectId, available),
    loadPublishedActionTypes(projectId).catch(() => [] as ActionTypeIndex[]),
    getPublishedSharedPropertyTypes(projectId).catch(
      () => [] as SharedPropertyType[],
    ),
  ]);

  const approveAction = actionTypes.find(
    (action) => action.apiName === "ApprovePurchaseOrder",
  );
  const summary = data.summary;

  return (
    <div className="min-h-screen bg-paper">
      <SupplyRiskHeader
        tenantName={context.tenant.name}
        projectName={context.project.name}
        tenantSlug={context.tenant.slug}
        projectSlug={context.project.slug}
        basePath={basePath}
        actions={
          <>
            <Link
              href={controlTowerPath(context.tenant.slug, context.project.slug)}
              className="rounded-lg border border-white/15 bg-white/5 px-4 py-2 text-white/80 transition hover:bg-white/10"
            >
              运营控制塔
            </Link>
            <Link
              href={orderListPath(context.tenant.slug, context.project.slug)}
              className="rounded-lg border border-white/15 bg-white/5 px-4 py-2 text-white/80 transition hover:bg-white/10"
            >
              订单 360
            </Link>
            <Link
              href={qualityPath(context.tenant.slug, context.project.slug)}
              className="rounded-lg border border-white/15 bg-white/5 px-4 py-2 text-white/80 transition hover:bg-white/10"
            >
              质量调查
            </Link>
            <Link
              href={`${basePath}/supply-risk/incidents?purchaseOrder=PO-00005`}
              className="rounded-lg border border-white/15 bg-white/5 px-4 py-2 text-white/80 transition hover:bg-white/10"
            >
              风险响应闭环
            </Link>
            <Link
              href={`${basePath}/data/PurchaseOrder`}
              className="rounded-lg border border-white/15 bg-white/5 px-4 py-2 text-white/80 transition hover:bg-white/10"
            >
              采购数据
            </Link>
            <Link
              href={`${basePath}/actions`}
              className="rounded-lg bg-white px-4 py-2 text-ink transition hover:bg-white/90"
            >
              动作目录 →
            </Link>
          </>
        }
      />

      <main className="mx-auto max-w-7xl space-y-6 px-6 py-10 md:px-8">
        {data.warnings.length > 0 || data.missingTypes.length > 0 ? (
          <Panel className="border-amber-200 bg-amber-50/70">
            <p className="text-sm font-semibold text-amber-900">
              部分供应链数据不可用（{data.warnings.length + data.missingTypes.length}）
            </p>
            {data.missingTypes.length > 0 ? (
              <p className="mt-2 text-xs leading-5 text-amber-900/70">
                缺少对象类型：
                {data.missingTypes
                  .map((type) => TYPE_LABELS[type] ?? type)
                  .join("、")}
                。相关影响链、库存缺口或动作会自动隐藏。
              </p>
            ) : null}
            {data.warnings.length > 0 ? (
              <ul className="mt-2 space-y-1 text-xs leading-5 text-amber-900/70">
                {data.warnings.slice(0, 5).map((warning) => (
                  <li key={warning}>{warning}</li>
                ))}
              </ul>
            ) : null}
          </Panel>
        ) : null}

        <section className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
          <MetricCard
            label="逾期未清采购订单"
            value={formatNumber(summary.delayedPoCount)}
            detail={`待审批 ${formatNumber(
              summary.delayedPendingApprovalCount,
            )} 张 · 已批准 ${formatNumber(summary.delayedApprovedCount)} 张`}
            tone={summary.delayedPoCount > 0 ? "danger" : "success"}
          />
          <MetricCard
            label="延迟供应商"
            value={formatNumber(summary.delayedSupplierCount)}
            detail={`高风险 ${formatNumber(
              summary.highRiskSupplierCount,
            )} 家 · 全部待审批 PO ${formatNumber(
              summary.pendingApprovalPoCount,
            )} 张`}
            tone={summary.highRiskSupplierCount > 0 ? "danger" : "warning"}
          />
          <MetricCard
            label="受影响生产订单"
            value={formatNumber(summary.impactedProductionOrderCount)}
            detail={`关注 ${formatNumber(
              summary.cohortPoCount,
            )} 张近期延迟 PO · 生产样本 ${formatNumber(
              summary.sampledProductionOrderCount,
            )} 条`}
            tone="warning"
          />
          <MetricCard
            label="受影响客户订单"
            value={formatNumber(summary.impactedSalesOrderCount)}
            detail={`${formatNumber(
              summary.overdueCustomerOrderCount,
            )} 张已过承诺日期 · 样本金额 ${formatMoney(
              summary.atRiskSalesValue,
            )}`}
            tone={summary.overdueCustomerOrderCount > 0 ? "danger" : "warning"}
          />
        </section>

        <Panel className="border-accent/20 bg-accent/[0.03]">
          <div className="flex flex-wrap items-center gap-2">
            <Badge tone="accent">影响链窗口</Badge>
            <p className="text-sm font-semibold text-ink">
              最近 {formatNumber(summary.cohortPoCount)} 张逾期未清采购订单
            </p>
            {summary.cohortTruncated ? (
              <Badge tone="warning">
                全量 {formatNumber(summary.cohortPoTotal)} 张，窗口已截断
              </Badge>
            ) : (
              <Badge tone="success">覆盖全部逾期 PO</Badge>
            )}
            {summary.productionSampleTruncated ? (
              <Badge tone="warning">
                生产订单样本 {formatNumber(summary.sampledProductionOrderCount)} /{" "}
                {formatNumber(summary.impactedProductionOrderCount)}
              </Badge>
            ) : null}
          </div>
          <p className="mt-2 text-xs leading-5 text-ink/55">
            供应商延迟计数、PO 状态与库存缺口来自全量聚合；影响链按预计到货日从近到远选取
            {` ${formatNumber(summary.cohortPoCount)} `}
            张近期延迟 PO，再通过 BOM 关联开放生产订单与进行中的客户订单。生产订单影响范围来自全量聚合，客户订单与影响链为有界样本；物料缺口按受影响产品的开放生产需求对比在库可用量，延迟在途单独列示，不做订单级预留分配。
          </p>
        </Panel>

        <section className="grid gap-6 xl:grid-cols-[1.25fr_0.75fr]">
          <SupplierRiskPanel
            suppliers={data.suppliers}
            total={summary.delayedSupplierCount}
            basePath={basePath}
          />
          <MaterialGapPanel
            materials={data.materials}
            gapCount={summary.gapMaterialCount}
            total={summary.impactedMaterialCount}
            basePath={basePath}
          />
        </section>

        <Panel className="space-y-4">
          <SectionTitle
            title="影响链：供应商 → PO → 生产订单 → 客户订单"
            description="每条链路展示延迟 PO 所供物料如何通过 BOM 进入开放生产订单，并追溯到受影响的客户订单与承诺日期。"
            badge={`${formatNumber(data.chains.length)} / ${formatNumber(
              data.chainCount,
            )} 条展示`}
          />
          {data.chains.length === 0 ? (
            <p className="rounded-xl border border-dashed border-ink/10 bg-paper/40 px-4 py-6 text-center text-sm text-ink/45">
              当前窗口没有可关联的采购延迟影响链。请确认 BOM、生产订单与销售订单对象类型已发布且有数据。
            </p>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full min-w-[1380px] text-left text-sm">
                <thead className="border-b border-ink/10 text-[11px] uppercase tracking-[0.12em] text-ink/40">
                  <tr>
                    <th className="py-2 pr-3 font-semibold">供应商 / 采购订单</th>
                    <th className="py-2 pr-3 font-semibold">延迟物料</th>
                    <th className="py-2 pr-3 font-semibold">产品</th>
                    <th className="py-2 pr-3 font-semibold">生产订单</th>
                    <th className="py-2 pr-3 font-semibold">客户订单</th>
                    <th className="py-2 font-semibold">风险</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-ink/5">
                  {data.chains.map((chain) => (
                    <ImpactChainRow
                      key={chain.id}
                      chain={chain}
                      basePath={basePath}
                      tenantSlug={context.tenant.slug}
                      projectSlug={context.project.slug}
                     timeZone={timezone} />
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Panel>

        <section className="grid gap-6 xl:grid-cols-[1.4fr_0.6fr]">
          <PurchaseOrderPanel
            purchaseOrders={data.purchaseOrders}
            total={summary.cohortPoCount}
            basePath={basePath}
           timeZone={timezone}/>
          <PendingApprovalPanel
            candidates={data.approvalCandidates}
            action={approveAction}
            tenant={context.tenant.slug}
            project={context.project.slug}
            basePath={basePath}
            sharedTypes={sharedTypes}
          />
        </section>

        <CustomerOrderPanel
          customerOrders={data.customerOrders}
          total={summary.impactedSalesOrderCount}
          basePath={basePath}
          tenantSlug={context.tenant.slug}
          projectSlug={context.project.slug}
         timeZone={timezone}/>
      </main>

      <footer className="mx-auto flex max-w-7xl flex-col gap-2 border-t border-ink/10 px-6 py-6 text-xs text-ink/45 md:flex-row md:justify-between md:px-8">
        <span>Supply Risk Board · supplier → PO → production → customer order</span>
        <span>延迟窗口 {formatNumber(summary.cohortPoCount)} 张 PO · 影响链样本 · 物料缺口按开放生产需求</span>
      </footer>

      <CopilotDock
        tenant={context.tenant.slug}
        project={context.project.slug}
        ontologyBase={basePath}
        actionsBase={basePath}
        suggestions={COPILOT_SUGGESTIONS}
        title="供应链风险 Copilot"
      />
    </div>
  );
}

function SupplyRiskHeader({
  tenantName,
  projectName,
  tenantSlug,
  projectSlug,
  basePath,
  actions,
}: {
  tenantName: string;
  projectName: string;
  tenantSlug: string;
  projectSlug: string;
  basePath: string;
  actions: ReactNode;
}) {
  return (
    <BusinessHeader
      tenantSlug={tenantSlug}
      projectSlug={projectSlug}
      tenantName={tenantName}
      projectName={projectName}
      basePath={basePath}
      appLabel="Supply Risk Board"
      title="供应链风险板"
      description="从供应商延迟出发，沿采购订单、BOM、库存、生产订单追溯到受影响客户订单；量化缺料与承诺风险，并通过受治理的采购审批动作闭环。"
      active="supply-risk"
      badge={<LiveBadge label="SUPPLY · DEMO" />}
      actions={actions}
    />
  );
}

function SectionTitle({
  title,
  description,
  badge,
}: {
  title: string;
  description: string;
  badge?: string;
}) {
  return (
    <div className="flex flex-wrap items-start justify-between gap-2">
      <div>
        <h2 className="text-base font-semibold text-ink">{title}</h2>
        <p className="mt-1 max-w-3xl text-xs leading-5 text-ink/45">{description}</p>
      </div>
      {badge ? <Badge>{badge}</Badge> : null}
    </div>
  );
}

function SupplierRiskPanel({
  suppliers,
  total,
  basePath,
}: {
  suppliers: SupplySupplierRow[];
  total: number;
  basePath: string;
}) {
  return (
    <Panel className="space-y-4">
      <SectionTitle
        title="供应商延迟风险"
        description="按全量逾期未清 PO 计数、最大延迟、供应商风险等级与下游影响排序。"
        badge={`${suppliers.length} / ${total} 家展示`}
      />
      {suppliers.length === 0 ? (
        <p className="text-sm text-ink/45">当前没有延迟供应商。</p>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full min-w-[760px] text-left text-sm">
            <thead className="border-b border-ink/10 text-[11px] uppercase tracking-[0.12em] text-ink/40">
              <tr>
                <th className="py-2 pr-3 font-semibold">供应商</th>
                <th className="py-2 pr-3 font-semibold">风险</th>
                <th className="py-2 pr-3 text-right font-semibold">延迟 PO</th>
                <th className="py-2 pr-3 text-right font-semibold">最大延迟</th>
                <th className="py-2 pr-3 font-semibold">下游影响</th>
                <th className="py-2 text-right font-semibold">延迟金额</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-ink/5">
              {suppliers.map((row) => (
                <tr key={row.supplier.primaryKey}>
                  <td className="py-2.5 pr-3">
                    <ObjectLink
                      basePath={basePath}
                      objectType="Supplier"
                      primaryKey={row.supplier.primaryKey}
                      label={supplierName(row.supplier)}
                      className="font-semibold"
                    />
                    <p className="mt-0.5 text-[11px] text-ink/40">
                      {text(row.supplier.data.supplierCode) || row.supplier.primaryKey}
                      {row.topPurchaseOrder ? (
                        <>
                          {" · "}
                          <Link
                            href={objectHref(
                              basePath,
                              "PurchaseOrder",
                              row.topPurchaseOrder.primaryKey,
                            )}
                            className="text-accent hover:underline"
                          >
                            {row.topPurchaseOrder.title} →
                          </Link>
                        </>
                      ) : null}
                    </p>
                  </td>
                  <td className="py-2.5 pr-3">
                    <div className="flex flex-wrap gap-1">
                      <RiskBadge level={row.riskLevel} />
                      <Badge>{statusLabel(text(row.supplier.data.riskTier))}</Badge>
                    </div>
                  </td>
                  <td className="py-2.5 pr-3 text-right font-mono text-xs text-ink/60">
                    {formatNumber(row.delayedPoCount)}
                    <span className="ml-1 text-[10px] text-ink/35">
                      / {formatNumber(row.cohortDelayedPoCount)} 窗口
                    </span>
                  </td>
                  <td className="py-2.5 pr-3 text-right font-mono text-xs text-ink/60">
                    {formatDays(row.maxDelayDays)}
                  </td>
                  <td className="py-2.5 pr-3 text-[11px] leading-5 text-ink/55">
                    产品 {formatNumber(row.impactedProductCount)} · 生产{" "}
                    {formatNumber(row.impactedProductionOrderCount)} · 客户{" "}
                    {formatNumber(row.impactedSalesOrderCount)}
                  </td>
                  <td className="py-2.5 text-right font-mono text-xs text-ink/60">
                    {formatMoney(row.delayedValue)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Panel>
  );
}

function MaterialGapPanel({
  materials,
  gapCount,
  total,
  basePath,
}: {
  materials: SupplyMaterialRow[];
  gapCount: number;
  total: number;
  basePath: string;
}) {
  return (
    <Panel className="space-y-4">
      <SectionTitle
        title="物料需求缺口与库存缓冲"
        description="受影响产品开放生产订单的 BOM 需求量对比在库可用量；延迟 PO 在途量单独展示，缺口为正表示在库库存不足以覆盖当前生产需求。"
        badge={`${gapCount} 项缺口 · ${materials.length} / ${total} 项展示`}
      />
      {materials.length === 0 ? (
        <p className="text-sm text-ink/45">当前窗口没有可关联的延迟物料。</p>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full min-w-[700px] text-left text-sm">
            <thead className="border-b border-ink/10 text-[11px] uppercase tracking-[0.12em] text-ink/40">
              <tr>
                <th className="py-2 pr-3 font-semibold">物料</th>
                <th className="py-2 pr-3 text-right font-semibold">延迟 PO</th>
                <th className="py-2 pr-3 text-right font-semibold">生产需求</th>
                <th className="py-2 pr-3 text-right font-semibold">在库可用</th>
                <th className="py-2 pr-3 text-right font-semibold">延迟在途</th>
                <th className="py-2 pr-3 text-right font-semibold">缺口</th>
                <th className="py-2 text-right font-semibold">产品</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-ink/5">
              {materials.map((row) => (
                <tr key={row.material.primaryKey}>
                  <td className="py-2.5 pr-3">
                    <ObjectLink
                      basePath={basePath}
                      objectType="Material"
                      primaryKey={row.material.primaryKey}
                      label={
                        text(row.material.data.materialCode) ||
                        row.material.title ||
                        row.material.primaryKey
                      }
                      className="font-semibold"
                    />
                    <p className="mt-0.5 max-w-[180px] truncate text-[11px] text-ink/40">
                      {row.products.length > 0
                        ? row.products
                            .slice(0, 2)
                            .map((product) => product.title)
                            .join("、")
                        : text(row.material.data.name)}
                    </p>
                  </td>
                  <td className="py-2.5 pr-3 text-right font-mono text-xs text-ink/55">
                    {formatNumber(row.delayedPoCount)}
                  </td>
                  <td className="py-2.5 pr-3 text-right font-mono text-xs text-ink/55">
                    {formatNumber(row.requiredQuantity)}
                  </td>
                  <td className="py-2.5 pr-3 text-right font-mono text-xs text-ink/55">
                    {formatNumber(row.availableQuantity)}
                  </td>
                  <td className="py-2.5 pr-3 text-right font-mono text-xs text-ink/55">
                    {formatNumber(row.incomingQuantity)}
                  </td>
                  <td className="py-2.5 pr-3 text-right">
                    <span
                      className={`font-mono text-xs font-semibold ${
                        row.gapQuantity > 0 ? "text-rose-600" : "text-emerald-700"
                      }`}
                    >
                      {row.gapQuantity > 0
                        ? formatNumber(row.gapQuantity)
                        : "可覆盖"}
                    </span>
                  </td>
                  <td className="py-2.5 text-right font-mono text-xs text-ink/55">
                    {formatNumber(row.productCount)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Panel>
  );
}

function ImpactChainRow({
  chain,
  basePath,
  tenantSlug,
  projectSlug,
  timeZone,
}: {
  chain: SupplyImpactChain;
  basePath: string;
  tenantSlug: string;
  projectSlug: string;
  timeZone: string;
}) {
  return (
    <tr>
      <td className="py-3 pr-3">
        {chain.supplier ? (
          <ObjectLink
            basePath={basePath}
            objectType="Supplier"
            primaryKey={chain.supplier.primaryKey}
            label={chain.supplier.title}
            className="font-semibold"
          />
        ) : (
          <span className="text-ink/35">—</span>
        )}
        <p className="mt-0.5 text-[11px] text-ink/45">
          <Link
            href={objectHref(
              basePath,
              "PurchaseOrder",
              chain.purchaseOrder.primaryKey,
            )}
            className="font-mono text-accent hover:underline"
          >
            {chain.purchaseOrder.title}
          </Link>
          {" · "}
          延迟 {formatDays(chain.delayDays)}
        </p>
      </td>
      <td className="py-3 pr-3">
        <ObjectLink
          basePath={basePath}
          objectType="Material"
          primaryKey={chain.material.primaryKey}
          label={chain.material.title}
          className="font-semibold"
        />
        <p className="mt-0.5 text-[11px] text-ink/45">
          {chain.gapQuantity > 0 ? (
            <span className="text-rose-600">
              缺口 {formatNumber(chain.gapQuantity)}
            </span>
          ) : (
            <span className="text-emerald-700">库存可覆盖</span>
          )}
        </p>
      </td>
      <td className="py-3 pr-3">
        {chain.product ? (
          <ObjectLink
            basePath={basePath}
            objectType="Product"
            primaryKey={chain.product.primaryKey}
            label={chain.product.title}
            className="font-semibold"
          />
        ) : (
          <span className="text-ink/35">—</span>
        )}
      </td>
      <td className="py-3 pr-3 text-xs">
        {chain.productionOrder ? (
          <>
            <ObjectLink
              basePath={basePath}
              objectType="ProductionOrder"
              primaryKey={chain.productionOrder.primaryKey}
              label={chain.productionOrder.title}
              className="font-semibold"
            />
            <p className="mt-0.5 text-[11px] text-ink/45">
              {statusLabel(chain.productionStatus)} · 计划完成{" "}
              {formatDate(chain.productionPlannedEnd, timeZone)}
            </p>
          </>
        ) : (
          <span className="text-ink/35">未匹配生产订单</span>
        )}
      </td>
      <td className="py-3 pr-3 text-xs">
        {chain.salesOrder ? (
          <>
            <Link
              href={order360Path(
                tenantSlug,
                projectSlug,
                chain.salesOrder.primaryKey,
              )}
              className="font-semibold text-ink hover:text-accent hover:underline"
            >
              {chain.salesOrder.title}
            </Link>
            <p className="mt-0.5 text-[11px] text-ink/45">
              {chain.customer?.title ?? "未关联客户"} · 承诺{" "}
              {formatDate(chain.requestedDate, timeZone)}
            </p>
            {chain.overdueDays > 0 ? (
              <p className="mt-0.5 text-[11px] font-semibold text-rose-600">
                逾期 {formatDays(chain.overdueDays)}
              </p>
            ) : null}
          </>
        ) : (
          <span className="text-ink/35">未匹配客户订单</span>
        )}
      </td>
      <td className="py-3">
        <RiskBadge level={chain.riskLevel} />
      </td>
    </tr>
  );
}

function PurchaseOrderPanel({
  purchaseOrders,
  total,
  basePath,
  timeZone,
}: {
  purchaseOrders: SupplyPurchaseOrderRow[];
  total: number;
  basePath: string;
  timeZone: string;
}) {
  return (
    <Panel className="space-y-4">
      <SectionTitle
        title="近期延迟采购订单"
        description="按风险、延迟天数与缺口物料排序；生产/客户订单计数来自有界影响链样本。"
        badge={`${purchaseOrders.length} / ${total} 张展示`}
      />
      {purchaseOrders.length === 0 ? (
        <p className="text-sm text-ink/45">当前没有延迟采购订单。</p>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full min-w-[980px] text-left text-sm">
            <thead className="border-b border-ink/10 text-[11px] uppercase tracking-[0.12em] text-ink/40">
              <tr>
                <th className="py-2 pr-3 font-semibold">采购订单</th>
                <th className="py-2 pr-3 font-semibold">供应商</th>
                <th className="py-2 pr-3 font-semibold">状态</th>
                <th className="py-2 pr-3 text-right font-semibold">预计到货</th>
                <th className="py-2 pr-3 text-right font-semibold">延迟</th>
                <th className="py-2 pr-3 text-right font-semibold">行 / 物料</th>
                <th className="py-2 pr-3 text-right font-semibold">缺口物料</th>
                <th className="py-2 pr-3 text-right font-semibold">影响</th>
                <th className="py-2 pr-3 text-right font-semibold">金额</th>
                <th className="py-2 font-semibold">风险</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-ink/5">
              {purchaseOrders.map((row) => (
                <tr key={row.purchaseOrder.primaryKey}>
                  <td className="py-2.5 pr-3">
                    <ObjectLink
                      basePath={basePath}
                      objectType="PurchaseOrder"
                      primaryKey={row.purchaseOrder.primaryKey}
                      label={row.purchaseOrder.title || row.purchaseOrder.primaryKey}
                      className="font-mono font-semibold"
                    />
                  </td>
                  <td className="py-2.5 pr-3 text-xs text-ink/60">
                    {row.supplier ? supplierName(row.supplier) : "—"}
                  </td>
                  <td className="py-2.5 pr-3">
                    <Badge
                      tone={row.status === "pending_approval" ? "warning" : "accent"}
                    >
                      {statusLabel(row.status)}
                    </Badge>
                  </td>
                  <td className="py-2.5 pr-3 text-right text-xs text-ink/55">
                    {formatDate(row.expectedDate, timeZone)}
                  </td>
                  <td className="py-2.5 pr-3 text-right font-mono text-xs font-semibold text-rose-600">
                    {formatDays(row.delayDays)}
                  </td>
                  <td className="py-2.5 pr-3 text-right font-mono text-xs text-ink/55">
                    {formatNumber(row.lineCount)} / {formatNumber(row.materialCount)}
                  </td>
                  <td className="py-2.5 pr-3 text-right font-mono text-xs text-ink/55">
                    {row.gapMaterialCount > 0 ? (
                      <span className="font-semibold text-rose-600">
                        {formatNumber(row.gapMaterialCount)}
                      </span>
                    ) : (
                      "0"
                    )}
                  </td>
                  <td className="py-2.5 pr-3 text-right text-[11px] leading-5 text-ink/50">
                    产品 {formatNumber(row.productCount)} · 生产{" "}
                    {formatNumber(row.productionOrderCount)} · 客户{" "}
                    {formatNumber(row.salesOrderCount)}
                  </td>
                  <td className="py-2.5 pr-3 text-right font-mono text-xs text-ink/60">
                    {formatMoney(row.totalAmount)}
                  </td>
                  <td className="py-2.5">
                    <RiskBadge level={row.riskLevel} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Panel>
  );
}

function PendingApprovalPanel({
  candidates,
  action,
  tenant,
  project,
  basePath,
  sharedTypes,
}: {
  candidates: SupplyActionCandidate[];
  action: ActionTypeIndex | undefined;
  tenant: string;
  project: string;
  basePath: string;
  sharedTypes: SharedPropertyType[];
}) {
  return (
    <Panel className="space-y-4">
      <SectionTitle
        title="待审批采购订单"
        description="审批不会自动调整交期，但可解除采购执行阻塞。动作复用既有审批、写回与审计链路。"
        badge={
          action
            ? `${candidates.length} 张候选 · 需审批`
            : "动作未发布"
        }
      />
      {candidates.length === 0 ? (
        <p className="text-sm text-ink/45">当前没有待审批采购订单。</p>
      ) : action ? (
        <div className="space-y-4">
          {candidates.map((candidate) => (
            <div
              key={candidate.target.primaryKey}
              className="rounded-xl border border-ink/10 bg-paper/40 p-3"
            >
              <div className="mb-2 flex flex-wrap items-center gap-2 text-xs text-ink/55">
                <Link
                  href={objectHref(
                    basePath,
                    "PurchaseOrder",
                    candidate.target.primaryKey,
                  )}
                  className="font-mono font-semibold text-ink hover:text-accent hover:underline"
                >
                  {candidate.target.title}
                </Link>
                <span>{candidate.supplier?.title ?? "未关联供应商"}</span>
                <Badge tone={candidate.delayDays > 0 ? "danger" : "neutral"}>
                  {candidate.detail}
                </Badge>
              </div>
              <ActionLauncher
                tenant={tenant}
                project={project}
                basePath={basePath}
                action={action}
                target={candidate.target}
                sharedTypes={sharedTypes}
              />
            </div>
          ))}
        </div>
      ) : (
        <div className="rounded-xl border border-dashed border-ink/10 bg-paper/40 px-4 py-5 text-sm text-ink/55">
          <p>当前已发布本体没有 ApprovePurchaseOrder 动作。</p>
          <Link
            href={`${basePath}/actions`}
            className="mt-2 inline-flex text-xs font-semibold text-accent hover:underline"
          >
            查看动作目录 →
          </Link>
        </div>
      )}
    </Panel>
  );
}

function CustomerOrderPanel({
  customerOrders,
  total,
  basePath,
  tenantSlug,
  projectSlug,
  timeZone,
}: {
  customerOrders: SupplyCustomerOrderRow[];
  total: number;
  basePath: string;
  tenantSlug: string;
  projectSlug: string;
  timeZone: string;
}) {
  return (
    <Panel className="space-y-4">
      <SectionTitle
        title="受影响客户订单"
        description="来自开放生产订单样本的客户订单影响；优先展示逾期与延迟最严重的订单，可下钻到订单 360。"
        badge={`${customerOrders.length} / ${total} 张展示`}
      />
      {customerOrders.length === 0 ? (
        <p className="text-sm text-ink/45">
          当前窗口没有匹配到进行中的客户订单。
        </p>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full min-w-[1040px] text-left text-sm">
            <thead className="border-b border-ink/10 text-[11px] uppercase tracking-[0.12em] text-ink/40">
              <tr>
                <th className="py-2 pr-3 font-semibold">客户订单</th>
                <th className="py-2 pr-3 font-semibold">客户</th>
                <th className="py-2 pr-3 font-semibold">状态</th>
                <th className="py-2 pr-3 text-right font-semibold">承诺日期</th>
                <th className="py-2 pr-3 text-right font-semibold">逾期</th>
                <th className="py-2 pr-3 text-right font-semibold">延迟 PO</th>
                <th className="py-2 pr-3 text-right font-semibold">物料 / 产品</th>
                <th className="py-2 pr-3 text-right font-semibold">生产订单</th>
                <th className="py-2 pr-3 text-right font-semibold">金额</th>
                <th className="py-2 font-semibold">风险</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-ink/5">
              {customerOrders.map((row) => (
                <tr key={row.salesOrder.primaryKey}>
                  <td className="py-2.5 pr-3">
                    <Link
                      href={order360Path(
                        tenantSlug,
                        projectSlug,
                        row.salesOrder.primaryKey,
                      )}
                      className="font-semibold text-ink hover:text-accent hover:underline"
                    >
                      {row.salesOrder.title || row.salesOrder.primaryKey}
                    </Link>
                    <p className="mt-0.5 text-[11px] text-ink/35">
                      {row.salesOrder.primaryKey} · 最大延迟{" "}
                      {formatDays(row.maxDelayDays)}
                    </p>
                  </td>
                  <td className="py-2.5 pr-3 text-xs text-ink/60">
                    {row.customer ? (
                      <ObjectLink
                        basePath={basePath}
                        objectType="Customer"
                        primaryKey={row.customer.primaryKey}
                        label={row.customer.title || row.customer.primaryKey}
                        className=""
                      />
                    ) : (
                      "—"
                    )}
                  </td>
                  <td className="py-2.5 pr-3">
                    <Badge tone="accent">{statusLabel(row.status)}</Badge>
                  </td>
                  <td className="py-2.5 pr-3 text-right text-xs text-ink/55">
                    {formatDate(row.requestedDate, timeZone)}
                  </td>
                  <td className="py-2.5 pr-3 text-right font-mono text-xs">
                    {row.overdueDays > 0 ? (
                      <span className="font-semibold text-rose-600">
                        {formatDays(row.overdueDays)}
                      </span>
                    ) : (
                      <span className="text-emerald-700">未逾期</span>
                    )}
                  </td>
                  <td className="py-2.5 pr-3 text-right font-mono text-xs text-ink/55">
                    {formatNumber(row.delayedPoCount)}
                  </td>
                  <td className="py-2.5 pr-3 text-right font-mono text-xs text-ink/55">
                    {formatNumber(row.materialCount)} / {formatNumber(row.productCount)}
                  </td>
                  <td className="py-2.5 pr-3 text-right font-mono text-xs text-ink/55">
                    {formatNumber(row.productionOrderCount)}
                  </td>
                  <td className="py-2.5 pr-3 text-right font-mono text-xs text-ink/60">
                    {formatMoney(row.totalAmount)}
                  </td>
                  <td className="py-2.5">
                    <RiskBadge level={row.riskLevel} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Panel>
  );
}

function RiskBadge({ level }: { level: SupplyRiskLevel }) {
  const style = LEVEL_STYLES[level];
  const tone =
    level === "critical" || level === "high"
      ? "danger"
      : level === "medium"
        ? "warning"
        : "neutral";
  return <Badge tone={tone}>{style.label}</Badge>;
}

function ObjectLink({
  basePath,
  objectType,
  primaryKey,
  label,
  className = "",
}: {
  basePath: string;
  objectType: string;
  primaryKey: string;
  label: string;
  className?: string;
}) {
  return (
    <Link
      href={objectHref(basePath, objectType, primaryKey)}
      className={`block text-ink/65 hover:text-accent hover:underline ${className}`}
    >
      {label || primaryKey}
    </Link>
  );
}

function objectHref(
  basePath: string,
  objectType: string,
  primaryKey: string,
): string {
  return `${basePath}/data/${encodeURIComponent(objectType)}/${encodeURIComponent(
    primaryKey,
  )}`;
}

function supplierName(supplier: {
  primaryKey: string;
  title: string;
  data: Record<string, unknown>;
}): string {
  return text(supplier.data.name) || supplier.title || supplier.primaryKey;
}

function formatNumber(value: number): string {
  return value.toLocaleString("zh-CN", { maximumFractionDigits: 0 });
}

function formatMoney(value: number): string {
  return `¥${value.toLocaleString("zh-CN", { maximumFractionDigits: 0 })}`;
}

function formatDays(value: number): string {
  return `${formatNumber(Math.max(0, Math.round(value)))} 天`;
}

function formatDate(value: string, timeZone: string = "UTC"): string {
  if (!value) {
    return "—";
  }
  if (/^\d{4}-\d{2}-\d{2}$/.test(value)) {
    return value;
  }
  return formatDateTime(value, timeZone);
}

function text(value: unknown): string {
  return typeof value === "string"
    ? value
    : value === null || value === undefined
      ? ""
      : String(value);
}