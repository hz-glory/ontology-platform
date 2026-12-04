import Link from "next/link";
import { notFound } from "next/navigation";
import type { ReactNode } from "react";

import { BusinessHeader, LiveBadge } from "@/components/business/BusinessHeader";
import { CopilotDock } from "@/components/copilot/CopilotDock";
import { Badge, EmptyState, MetricCard, Panel } from "@/components/ontology/ui";
import type { Tone } from "@/components/ontology/ui";
import { isApiError } from "@/lib/api";
import type { ObjectEntry } from "@/lib/api";
import { formatDateTime } from "@/lib/format";
import {
  demoToday,
  loadOrder360,
  parseTimestamp,
  statusLabel,
} from "@/lib/order-360";
import type {
  Order360Data,
  Order360Ref,
  Order360Risk,
  Order360RiskLevel,
  Order360TimelineEvent,
} from "@/lib/order-360";
import {
  controlTowerPath,
  getDevContext,
  loadPublishedObjectTypes,
  ontologyBasePath,
  order360Path,
  orderListPath,
} from "@/lib/ontology";

export const dynamic = "force-dynamic";

type OrderDetailPageProps = {
  params: Promise<{ tenant: string; project: string; orderKey: string }>;
};

const RISK_CATEGORY_LABELS: Record<Order360Risk["category"], string> = {
  delivery: "交付",
  production: "生产",
  quality: "质量",
  supply: "供应",
  inventory: "库存",
};

export default async function OrderDetailPage({ params }: OrderDetailPageProps) {
  const { tenant, project, orderKey } = await params;
  const context = await getDevContext(tenant, project);
  const timezone = context.tenant.timezone || "UTC";
  const objectTypes = await loadPublishedObjectTypes(context.project.id);
  const basePath = ontologyBasePath(context.tenant.slug, context.project.slug);
  const listPath = orderListPath(context.tenant.slug, context.project.slug);
  const copilotSuggestions = [
    'call list_object_types {}，列出本体中的对象类型',
    `call get_object {"objectType": "SalesOrder", "primaryKey": "${orderKey}"}，总结这张订单的关键信息与风险`,
  ];

  if (!objectTypes.some((objectType) => objectType.apiName === "SalesOrder")) {
    return (
      <div className="min-h-screen bg-paper">
        <BusinessHeader
          tenantSlug={context.tenant.slug}
          projectSlug={context.project.slug}
          tenantName={context.tenant.name}
          projectName={context.project.name}
          basePath={basePath}
          appLabel="Order 360"
          title="订单 360"
          description="从销售订单到客户、物料、BOM、库存、采购、生产工单与质量检验的跨系统视图。"
          active="orders"
          badge={<LiveBadge />}
        />
        <main className="mx-auto max-w-7xl px-6 py-10 md:px-8">
          <EmptyState
            title="当前本体没有销售订单"
            description="订单 360 需要已发布本体包含 SalesOrder 对象类型。请切换项目或先在设计器中发布销售订单模型。"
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

  const available = new Set(objectTypes.map((objectType) => objectType.apiName));
  let data: Order360Data;
  try {
    data = await loadOrder360(context.project.id, orderKey, available);
  } catch (error) {
    if (isApiError(error, "OBJECT_NOT_FOUND")) {
      notFound();
    }
    throw error;
  }

  const {
    order,
    customer,
    salesRep,
    lines,
    products,
    materials,
    boms,
    bomComponents,
    productionOrders,
    workOrders,
    inspections,
    workCenters,
    machines,
    inventory,
    purchaseOrders,
    purchaseOrderLines,
    suppliers,
    summary,
    risks,
    timeline,
  } = data;

  const productById = new Map(
    products.map((product) => [
      stringValue(product.data.productId) || product.primaryKey,
      product,
    ]),
  );
  const materialById = new Map(
    materials.map((material) => [
      stringValue(material.data.materialId) || material.primaryKey,
      material,
    ]),
  );
  const workCenterById = new Map(
    workCenters.map((workCenter) => [workCenter.primaryKey, workCenter]),
  );
  const supplierById = new Map(
    suppliers.map((supplier) => [
      stringValue(supplier.data.supplierId) || supplier.primaryKey,
      supplier,
    ]),
  );
  const purchaseOrderById = new Map(
    purchaseOrders.map((purchaseOrder) => [purchaseOrder.primaryKey, purchaseOrder]),
  );
  const bomById = new Map(boms.map((bom) => [bom.primaryKey, bom]));
  const inspectionsByWorkOrder = groupBy(inspections, (inspection) =>
    stringValue(inspection.data.workOrderId),
  );
  const purchaseOrderLinesByOrder = groupBy(purchaseOrderLines, (line) =>
    stringValue(line.data.purchaseOrderId),
  );
  const inventoryByMaterial = groupBy(inventory, (balance) =>
    stringValue(balance.data.materialId),
  );
  const visiblePurchaseOrders = [...purchaseOrders]
    .sort(
      (left, right) =>
        purchaseOrderPriority(left) - purchaseOrderPriority(right) ||
        (parseTimestamp(stringValue(left.data.expectedDate)) ?? Number.MAX_SAFE_INTEGER) -
          (parseTimestamp(stringValue(right.data.expectedDate)) ?? Number.MAX_SAFE_INTEGER),
    )
    .slice(0, 12);

  const inventoryRows = materials.map((material) => {
    const key = stringValue(material.data.materialId) || material.primaryKey;
    const balances = inventoryByMaterial.get(key) ?? [];
    const onHand = sum(balances, "onHandQuantity");
    const reserved = sum(balances, "reservedQuantity");
    const availableQuantity = sum(balances, "availableQuantity");
    const safetyStock = numberValue(material.data.safetyStock);
    const status =
      balances.length === 0
        ? "missing"
        : availableQuantity <= 0
          ? "shortage"
          : safetyStock > 0 && availableQuantity < safetyStock
            ? "below"
            : "ok";
    return {
      material,
      onHand,
      reserved,
      availableQuantity,
      safetyStock,
      warehouses: balances.length,
      status,
    };
  });

  const bomRows = bomComponents.map((component) => {
    const bom = bomById.get(stringValue(component.data.bomId));
    const product = bom
      ? productById.get(stringValue(bom.data.productId))
      : undefined;
    const material = materialById.get(stringValue(component.data.materialId));
    return { component, bom, product, material };
  });

  return (
    <div className="min-h-screen bg-paper">
      <BusinessHeader
        tenantSlug={context.tenant.slug}
        projectSlug={context.project.slug}
        tenantName={context.tenant.name}
        projectName={context.project.name}
        basePath={basePath}
        appLabel="Order 360"
        title={`订单 ${order.title}`}
        description="销售订单贯穿客户、产品 BOM、库存、采购、生产工单与质量检验的统一视图。"
        active="orders"
        badge={<LiveBadge />}
        actions={
          <>
            <Link
              href={listPath}
              className="rounded-lg border border-white/15 bg-white/5 px-4 py-2 text-white/80 transition hover:bg-white/10"
            >
              ← 订单列表
            </Link>
            <Link
              href={`${basePath}/orders/fulfillment?salesOrder=${encodeURIComponent(order.primaryKey)}`}
              className="rounded-lg border border-white/15 bg-white/5 px-4 py-2 text-white/80 transition hover:bg-white/10"
            >
              履约风险闭环
            </Link>
            <Link
              href={controlTowerPath(context.tenant.slug, context.project.slug)}
              className="rounded-lg border border-white/15 bg-white/5 px-4 py-2 text-white/80 transition hover:bg-white/10"
            >
              控制塔
            </Link>
            <Link
              href={objectHref(basePath, {
                objectType: "SalesOrder",
                primaryKey: order.primaryKey,
                title: order.title,
              })}
              className="rounded-lg bg-white px-4 py-2 text-ink transition hover:bg-white/90"
            >
              对象详情 →
            </Link>
          </>
        }
      />

      <main className="mx-auto max-w-7xl space-y-6 px-6 py-10 md:px-8">
        {data.warnings.length > 0 ? (
          <Panel className="border-amber-200 bg-amber-50/70">
            <p className="text-sm font-semibold text-amber-900">
              部分关联数据读取失败（{data.warnings.length}）
            </p>
            <ul className="mt-2 space-y-1 text-xs leading-5 text-amber-900/70">
              {data.warnings.slice(0, 5).map((warning) => (
                <li key={warning}>{warning}</li>
              ))}
            </ul>
          </Panel>
        ) : null}

        {data.missingTypes.length > 0 ? (
          <Panel className="border-dashed bg-white/60">
            <p className="text-sm font-semibold text-ink/70">
              本体缺少部分订单链路类型
            </p>
            <p className="mt-1 text-xs leading-5 text-ink/45">
              以下类型未发布，相关区块会自动隐藏或显示空状态：{" "}
              <span className="font-mono">{data.missingTypes.join(", ")}</span>
            </p>
          </Panel>
        ) : null}

        <Panel className="space-y-6">
          <div className="flex flex-col gap-4 lg:flex-row lg:items-start lg:justify-between">
            <div>
              <p className="text-xs font-semibold uppercase tracking-[0.2em] text-accent">
                SalesOrder 360
              </p>
              <h2 className="mt-1 text-2xl font-semibold tracking-tight text-ink">
                {order.title}
              </h2>
              <p className="mt-1 text-sm text-ink/50">
                {summary.customerName} · 销售代表 {summary.salesRepName || "—"} · 订单日期{" "}
                {formatDate(summary.orderDate, timezone)}
              </p>
            </div>
            <div className="flex flex-wrap gap-2">
              <Badge tone={statusTone(summary.orderStatus)}>
                {statusLabel(summary.orderStatus)}
              </Badge>
              <RiskBadge level={summary.riskLevel} />
              {summary.overdueDays > 0 ? (
                <Badge tone="danger">逾期 {summary.overdueDays} 天</Badge>
              ) : (
                <Badge tone="success">未逾期</Badge>
              )}
            </div>
          </div>

          <dl className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
            <Meta
              label="客户"
              value={summary.customerName || "—"}
              sub={summary.customerId || undefined}
              href={
                customer
                  ? `${basePath}/data/Customer/${encodeURIComponent(
                      stringValue(customer.data.customerId) || customer.primaryKey,
                    )}`
                  : undefined
              }
            />
            <Meta
              label="订单金额"
              value={formatMoney(order.data.totalAmount)}
              sub={`${summary.lineCount} 行 · ${formatNumber(summary.lineQuantity)} 件`}
            />
            <Meta
              label="需求日期"
              value={formatDate(summary.requestedDate, timezone)}
              sub={summary.overdueDays > 0 ? `已逾期 ${summary.overdueDays} 天` : "按计划交付"}
            />
            <Meta
              label="销售代表"
              value={summary.salesRepName || "—"}
              sub={summary.salesRepId || undefined}
              href={
                salesRep
                  ? `${basePath}/data/Employee/${encodeURIComponent(salesRep.primaryKey)}`
                  : undefined
              }
            />
          </dl>
        </Panel>

        <section className="grid gap-4 sm:grid-cols-2 xl:grid-cols-5">
          <MetricCard
            label="生产完成率"
            value={percent(summary.workOrderCompletionRate)}
            detail={`${formatNumber(summary.workOrderCompleted)} / ${formatNumber(
              summary.workOrderPlanned,
            )} · ${summary.workOrderCount} 个工单`}
            tone={
              summary.workOrderCompletionRate >= 0.8
                ? "success"
                : summary.lateWorkOrderCount > 0
                  ? "warning"
                  : "accent"
            }
          />
          <MetricCard
            label="交付"
            value={summary.overdueDays > 0 ? `${summary.overdueDays} 天` : "按计划"}
            detail={`需求 ${formatDate(summary.requestedDate, timezone)}${summary.lateProductionOrderCount > 0 ? ` · ${summary.lateProductionOrderCount} 个生产订单延期` : ""}`}
            tone={summary.overdueDays > 0 ? "danger" : "success"}
          />
          <MetricCard
            label="质量不良率"
            value={percent(summary.defectRate)}
            detail={`${summary.inspectionFailCount} 不合格 / ${summary.inspectionCount} 检验`}
            tone={summary.inspectionFailCount > 0 ? "danger" : "success"}
          />
          <MetricCard
            label="供应风险"
            value={`${summary.latePurchaseOrderCount} 张延迟`}
            detail={`${summary.pendingApprovalPurchaseOrderCount} 待审批 · ${summary.highRiskSupplierCount} 家高风险供应商`}
            tone={
              summary.latePurchaseOrderCount > 0 || summary.highRiskSupplierCount > 0
                ? "warning"
                : "success"
            }
          />
          <MetricCard
            label="库存缺口"
            value={`${summary.inventoryShortageCount} 项`}
            detail={`${summary.inventoryBelowSafetyCount} 项低于安全库存 · ${summary.machineCount} 台关联设备`}
            tone={summary.inventoryShortageCount > 0 ? "danger" : "success"}
          />
        </section>

        <Panel className="space-y-4">
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div>
              <h2 className="text-base font-semibold text-ink">风险与建议</h2>
              <p className="mt-1 text-xs leading-5 text-ink/45">
                基于交付、生产、质量、供应与库存的确定性规则计算，可下钻到对应对象。
              </p>
            </div>
            <RiskBadge level={summary.riskLevel} count={summary.riskCount} />
          </div>

          {["shipped", "closed", "cancelled"].includes(summary.orderStatus) ? (
            <p className="rounded-xl border border-ink/10 bg-ink/[0.02] px-3 py-2 text-xs leading-5 text-ink/50">
              订单已处于最终状态，以下风险为关联对象的历史异常，仅供追溯。
            </p>
          ) : null}

          {risks.length === 0 ? (
            <div className="rounded-xl border border-emerald-200 bg-emerald-50/60 px-4 py-4">
              <p className="text-sm font-semibold text-emerald-800">未发现显著风险</p>
              <p className="mt-1 text-xs text-emerald-800/70">
                订单交付、生产进度、质量、供应与库存均在当前规则阈值内。
              </p>
            </div>
          ) : (
            <ul className="grid gap-3 lg:grid-cols-2">
              {risks.map((risk) => (
                <li
                  key={risk.id}
                  className={`rounded-xl border px-4 py-3 ${riskSurface(risk.level)}`}
                >
                  <div className="flex flex-wrap items-center gap-2">
                    <Badge tone={riskTone(risk.level)}>{riskLevelLabel(risk.level)}</Badge>
                    <span className="text-[11px] font-semibold uppercase tracking-[0.12em] text-ink/40">
                      {RISK_CATEGORY_LABELS[risk.category]}
                    </span>
                    <span className="text-sm font-semibold text-ink">{risk.title}</span>
                  </div>
                  <p className="mt-1.5 text-xs leading-5 text-ink/60">{risk.detail}</p>
                  {risk.ref ? (
                    <Link
                      href={objectHref(basePath, risk.ref)}
                      className="mt-2 inline-flex text-xs font-semibold text-accent hover:underline"
                    >
                      查看 {risk.ref.primaryKey} →
                    </Link>
                  ) : null}
                </li>
              ))}
            </ul>
          )}
        </Panel>

        <Panel className="space-y-4">
          <SectionHeader
            title="订单行与产品"
            description="销售订单行、产品主数据与对应物料。"
            count={lines.length}
            href={`${basePath}/data/SalesOrderLine`}
          />
          <DataTable
            rows={lines}
            rowKey={(line) => line.id}
            empty="订单没有行项目。"
            columns={[
              {
                label: "行号",
                render: (line) => (
                  <span className="font-mono text-xs text-ink/60">
                    {stringValue(line.data.lineNumber) || "—"}
                  </span>
                ),
              },
              {
                label: "产品",
                render: (line) => {
                  const product = productById.get(
                    stringValue(line.data.productId),
                  );
                  return product ? (
                    <ObjectLink basePath={basePath} object={product} />
                  ) : (
                    <span className="font-mono text-xs text-ink/45">
                      {stringValue(line.data.productId) || "—"}
                    </span>
                  );
                },
              },
              {
                label: "产品物料",
                render: (line) => {
                  const product = productById.get(
                    stringValue(line.data.productId),
                  );
                  const material = product
                    ? materialById.get(stringValue(product.data.materialId))
                    : undefined;
                  return material ? (
                    <ObjectLink
                      basePath={basePath}
                      object={material}
                      label={`${stringValue(material.data.materialCode) || material.primaryKey} ${material.title}`}
                    />
                  ) : (
                    <span className="text-xs text-ink/35">—</span>
                  );
                },
              },
              {
                label: "数量",
                align: "right",
                render: (line) => (
                  <span className="font-mono text-xs text-ink/60">
                    {formatNumber(numberValue(line.data.quantity))}
                  </span>
                ),
              },
              {
                label: "状态",
                render: (line) => (
                  <Badge tone={statusTone(stringValue(line.data.status))}>
                    {statusLabel(stringValue(line.data.status))}
                  </Badge>
                ),
              },
              {
                label: "单价",
                align: "right",
                render: (line) => (
                  <span className="font-mono text-xs text-ink/60">
                    {formatMoney(line.data.unitPrice)}
                  </span>
                ),
              },
              {
                label: "行金额",
                align: "right",
                render: (line) => (
                  <span className="font-mono text-xs font-semibold text-ink">
                    {formatMoney(line.data.lineAmount)}
                  </span>
                ),
              },
            ]}
          />
        </Panel>

        <section className="grid gap-6 xl:grid-cols-2">
          <Panel className="space-y-4">
            <SectionHeader
              title="生产订单"
              description="销售订单对应的生产批次与计划进度。"
              count={productionOrders.length}
              href={`${basePath}/data/ProductionOrder`}
            />
            <DataTable
              rows={productionOrders}
              rowKey={(production) => production.id}
              empty="没有关联的生产订单。"
              columns={[
                {
                  label: "生产订单",
                  render: (production) => (
                    <ObjectLink basePath={basePath} object={production} />
                  ),
                },
                {
                  label: "产品",
                  render: (production) => {
                    const product = productById.get(
                      stringValue(production.data.productId),
                    );
                    return product ? (
                      <ObjectLink basePath={basePath} object={product} />
                    ) : (
                      <span className="font-mono text-xs text-ink/45">
                        {stringValue(production.data.productId) || "—"}
                      </span>
                    );
                  },
                },
                {
                  label: "状态",
                  render: (production) => (
                    <Badge tone={statusTone(stringValue(production.data.status))}>
                      {statusLabel(stringValue(production.data.status))}
                    </Badge>
                  ),
                },
                {
                  label: "计划结束",
                  render: (production) => (
                    <span className="text-xs text-ink/50">
                      {formatDate(production.data.plannedEnd, timezone)}
                    </span>
                  ),
                },
                {
                  label: "计划 / 完成",
                  align: "right",
                  render: (production) => (
                    <span className="font-mono text-xs text-ink/60">
                      {formatNumber(numberValue(production.data.plannedQuantity))} /{" "}
                      {formatNumber(numberValue(production.data.completedQuantity))}
                    </span>
                  ),
                },
                {
                  label: "进度",
                  align: "right",
                  render: (production) => (
                    <ProgressBar
                      value={
                        numberValue(production.data.plannedQuantity) > 0
                          ? numberValue(production.data.completedQuantity) /
                            numberValue(production.data.plannedQuantity)
                          : 0
                      }
                    />
                  ),
                },
              ]}
            />
          </Panel>

          <Panel className="space-y-4">
            <SectionHeader
              title="生产工单"
              description="工单状态、工作中心、产出与质量结果。"
              count={workOrders.length}
              href={`${basePath}/data/WorkOrder`}
            />
            <DataTable
              rows={workOrders}
              rowKey={(workOrder) => workOrder.id}
              empty="没有关联的生产工单。"
              columns={[
                {
                  label: "工单",
                  render: (workOrder) => (
                    <ObjectLink basePath={basePath} object={workOrder} />
                  ),
                },
                {
                  label: "状态",
                  render: (workOrder) => (
                    <Badge tone={statusTone(stringValue(workOrder.data.status))}>
                      {statusLabel(stringValue(workOrder.data.status))}
                    </Badge>
                  ),
                },
                {
                  label: "工作中心",
                  render: (workOrder) => {
                    const workCenter = workCenterById.get(
                      stringValue(workOrder.data.workCenterId),
                    );
                    return workCenter ? (
                      <ObjectLink basePath={basePath} object={workCenter} />
                    ) : (
                      <span className="font-mono text-xs text-ink/45">
                        {stringValue(workOrder.data.workCenterId) || "—"}
                      </span>
                    );
                  },
                },
                {
                  label: "完成 / 计划",
                  align: "right",
                  render: (workOrder) => (
                    <span className="font-mono text-xs text-ink/60">
                      {formatNumber(numberValue(workOrder.data.completedQuantity))} /{" "}
                      {formatNumber(numberValue(workOrder.data.plannedQuantity))}
                    </span>
                  ),
                },
                {
                  label: "报废",
                  align: "right",
                  render: (workOrder) => (
                    <span className="font-mono text-xs text-ink/50">
                      {formatNumber(numberValue(workOrder.data.scrapQuantity))}
                    </span>
                  ),
                },
                {
                  label: "质量",
                  render: (workOrder) => {
                    const related =
                      inspectionsByWorkOrder.get(workOrder.primaryKey) ?? [];
                    const failures = related.filter(
                      (inspection) =>
                        stringValue(inspection.data.result) === "fail",
                    );
                    if (related.length === 0) {
                      return <span className="text-xs text-ink/35">—</span>;
                    }
                    return (
                      <Badge tone={failures.length > 0 ? "danger" : "success"}>
                        {failures.length > 0
                          ? `${failures.length} 不合格`
                          : "合格"}
                      </Badge>
                    );
                  },
                },
              ]}
            />
          </Panel>
        </section>

        <section className="grid gap-6 xl:grid-cols-2">
          <Panel className="space-y-4">
            <SectionHeader
              title="质量检验"
              description="关联工单的检验记录与不良情况。"
              count={inspections.length}
              href={`${basePath}/data/QualityInspection`}
            />
            <DataTable
              rows={inspections}
              rowKey={(inspection) => inspection.id}
              empty="没有关联的质量检验。"
              columns={[
                {
                  label: "检验",
                  render: (inspection) => (
                    <ObjectLink basePath={basePath} object={inspection} />
                  ),
                },
                {
                  label: "结果",
                  render: (inspection) => (
                    <Badge tone={statusTone(stringValue(inspection.data.result))}>
                      {statusLabel(stringValue(inspection.data.result))}
                    </Badge>
                  ),
                },
                {
                  label: "不良 / 样本",
                  align: "right",
                  render: (inspection) => (
                    <span className="font-mono text-xs text-ink/60">
                      {formatNumber(numberValue(inspection.data.defectCount))} /{" "}
                      {formatNumber(numberValue(inspection.data.sampleSize))}
                    </span>
                  ),
                },
                {
                  label: "不良率",
                  align: "right",
                  render: (inspection) => {
                    const samples = numberValue(inspection.data.sampleSize);
                    const rate =
                      samples > 0
                        ? numberValue(inspection.data.defectCount) / samples
                        : 0;
                    return (
                      <span
                        className={`font-mono text-xs font-semibold ${
                          rate >= 0.05 ? "text-rose-600" : "text-ink/60"
                        }`}
                      >
                        {percent(rate)}
                      </span>
                    );
                  },
                },
                {
                  label: "检验时间",
                  render: (inspection) => (
                    <span className="text-xs text-ink/50">
                      {formatDateTime(stringValue(inspection.data.inspectedAt), timezone)}
                    </span>
                  ),
                },
                {
                  label: "工单",
                  render: (inspection) => {
                    const workOrder = workOrders.find(
                      (candidate) =>
                        candidate.primaryKey ===
                        stringValue(inspection.data.workOrderId),
                    );
                    return workOrder ? (
                      <ObjectLink basePath={basePath} object={workOrder} />
                    ) : (
                      <span className="font-mono text-xs text-ink/45">
                        {stringValue(inspection.data.workOrderId) || "—"}
                      </span>
                    );
                  },
                },
              ]}
            />
          </Panel>

          <Panel className="space-y-4">
            <SectionHeader
              title="采购与供应"
              description="订单物料对应的采购订单、供应商与到货风险。"
              count={purchaseOrders.length}
              href={`${basePath}/data/PurchaseOrder`}
            />
            <DataTable
              rows={visiblePurchaseOrders}
              rowKey={(purchaseOrder) => purchaseOrder.id}
              empty="没有关联的采购订单。"
              columns={[
                {
                  label: "采购订单",
                  render: (purchaseOrder) => (
                    <ObjectLink basePath={basePath} object={purchaseOrder} />
                  ),
                },
                {
                  label: "供应商",
                  render: (purchaseOrder) => {
                    const supplier = supplierById.get(
                      stringValue(purchaseOrder.data.supplierId),
                    );
                    return supplier ? (
                      <ObjectLink basePath={basePath} object={supplier} />
                    ) : (
                      <span className="font-mono text-xs text-ink/45">
                        {stringValue(purchaseOrder.data.supplierId) || "—"}
                      </span>
                    );
                  },
                },
                {
                  label: "状态",
                  render: (purchaseOrder) => (
                    <Badge tone={statusTone(stringValue(purchaseOrder.data.status))}>
                      {statusLabel(stringValue(purchaseOrder.data.status))}
                    </Badge>
                  ),
                },
                {
                  label: "预计到货",
                  render: (purchaseOrder) => (
                    <span className="text-xs text-ink/50">
                      {formatDate(purchaseOrder.data.expectedDate, timezone)}
                    </span>
                  ),
                },
                {
                  label: "行数",
                  align: "right",
                  render: (purchaseOrder) => (
                    <span className="font-mono text-xs text-ink/60">
                      {purchaseOrderLinesByOrder.get(purchaseOrder.primaryKey)?.length ?? 0}
                    </span>
                  ),
                },
                {
                  label: "金额",
                  align: "right",
                  render: (purchaseOrder) => (
                    <span className="font-mono text-xs text-ink/60">
                      {formatMoney(purchaseOrder.data.totalAmount)}
                    </span>
                  ),
                },
              ]}
            />
            <p className="text-xs text-ink/40">
              显示 {visiblePurchaseOrders.length} / {purchaseOrders.length} 张采购订单，按到货风险排序。
              关联供应商：{suppliers.length} 家 · 高风险{" "}
              {summary.highRiskSupplierCount} 家 · 采购行{" "}
              {purchaseOrderLines.length} 条
            </p>
          </Panel>
        </section>

        <section className="grid gap-6 xl:grid-cols-2">
          <Panel className="space-y-4">
            <SectionHeader
              title="产品 BOM"
              description="订单产品对应的 BOM 与组件物料。"
              count={bomRows.length}
              href={`${basePath}/data/BomComponent`}
            />
            <DataTable
              rows={bomRows}
              rowKey={(row) => row.component.id}
              empty="没有找到产品 BOM 组件。"
              columns={[
                {
                  label: "BOM",
                  render: (row) =>
                    row.bom ? (
                      <ObjectLink
                        basePath={basePath}
                        object={row.bom}
                        label={
                          stringValue(row.bom.data.bomCode) || row.bom.primaryKey
                        }
                      />
                    ) : (
                      <span className="text-xs text-ink/35">—</span>
                    ),
                },
                {
                  label: "产品",
                  render: (row) =>
                    row.product ? (
                      <ObjectLink basePath={basePath} object={row.product} />
                    ) : (
                      <span className="text-xs text-ink/35">—</span>
                    ),
                },
                {
                  label: "组件物料",
                  render: (row) =>
                    row.material ? (
                      <ObjectLink
                        basePath={basePath}
                        object={row.material}
                        label={`${stringValue(row.material.data.materialCode) || row.material.primaryKey} ${row.material.title}`}
                      />
                    ) : (
                      <span className="font-mono text-xs text-ink/45">
                        {stringValue(row.component.data.materialId) || "—"}
                      </span>
                    ),
                },
                {
                  label: "用量",
                  align: "right",
                  render: (row) => (
                    <span className="font-mono text-xs text-ink/60">
                      {formatQuantity(row.component.data.quantity)}
                    </span>
                  ),
                },
                {
                  label: "报废率",
                  align: "right",
                  render: (row) => (
                    <span className="font-mono text-xs text-ink/50">
                      {percent(numberValue(row.component.data.scrapRate))}
                    </span>
                  ),
                },
              ]}
            />
          </Panel>

          <Panel className="space-y-4">
            <SectionHeader
              title="物料与库存"
              description="按物料汇总仓库余额，标记零库存与低于安全库存。"
              count={inventoryRows.length}
              href={`${basePath}/data/InventoryBalance`}
            />
            <DataTable
              rows={inventoryRows}
              rowKey={(row) => row.material.id}
              empty="没有关联的物料或库存记录。"
              columns={[
                {
                  label: "物料",
                  render: (row) => (
                    <ObjectLink
                      basePath={basePath}
                      object={row.material}
                      label={`${stringValue(row.material.data.materialCode) || row.material.primaryKey} ${row.material.title}`}
                    />
                  ),
                },
                {
                  label: "安全库存",
                  align: "right",
                  render: (row) => (
                    <span className="font-mono text-xs text-ink/50">
                      {formatNumber(row.safetyStock)}
                    </span>
                  ),
                },
                {
                  label: "现有",
                  align: "right",
                  render: (row) => (
                    <span className="font-mono text-xs text-ink/50">
                      {formatNumber(row.onHand)}
                    </span>
                  ),
                },
                {
                  label: "预留",
                  align: "right",
                  render: (row) => (
                    <span className="font-mono text-xs text-ink/45">
                      {formatNumber(row.reserved)}
                    </span>
                  ),
                },
                {
                  label: "可用",
                  align: "right",
                  render: (row) => (
                    <span
                      className={`font-mono text-xs font-semibold ${
                        row.status === "shortage"
                          ? "text-rose-600"
                          : row.status === "below"
                            ? "text-amber-700"
                            : "text-ink/70"
                      }`}
                    >
                      {formatNumber(row.availableQuantity)}
                    </span>
                  ),
                },
                {
                  label: "仓库",
                  align: "right",
                  render: (row) => (
                    <span className="font-mono text-xs text-ink/40">
                      {row.warehouses}
                    </span>
                  ),
                },
                {
                  label: "状态",
                  render: (row) => (
                    <Badge tone={inventoryTone(row.status)}>
                      {inventoryLabel(row.status)}
                    </Badge>
                  ),
                },
              ]}
            />
          </Panel>
        </section>

        <Panel className="space-y-4">
          <SectionHeader
            title="跨系统时间线"
            description="CRM、ERP、MES、QMS、SCM 的关键业务节点，按时间升序排列。"
            count={timeline.length}
          />
          {timeline.length === 0 ? (
            <p className="text-sm text-ink/45">没有可展示的时间线事件。</p>
          ) : (
            <div className="max-h-[640px] overflow-y-auto pr-1">
              <ol className="relative space-y-4 border-l border-ink/10 pl-5">
                {timeline.map((event) => (
                  <TimelineRow key={event.id} event={event} basePath={basePath}  timeZone={timezone} />
                ))}
              </ol>
            </div>
          )}
        </Panel>

        <Panel className="bg-ink text-white">
          <p className="text-xs font-semibold uppercase tracking-[0.18em] text-white/45">
            Read-only 360
          </p>
          <h3 className="mt-2 text-base font-semibold">跨系统视图不直接修改业务数据</h3>
          <p className="mt-2 max-w-3xl text-xs leading-5 text-white/60">
            订单 360 只读取已发布本体与对象运行时。状态变更继续通过注册动作执行；
            高风险动作进入审批提案，审批通过后只执行一次。页面中的每个对象都可下钻到对象详情。
          </p>
        </Panel>
      </main>

      <footer className="mx-auto flex max-w-7xl flex-col gap-2 border-t border-ink/10 px-6 py-6 text-xs text-ink/45 md:flex-row md:justify-between md:px-8">
        <span>Order 360 · {order.primaryKey}</span>
        <span>
          {summary.productionOrderCount} 生产订单 · {summary.workOrderCount} 工单 ·{" "}
          {summary.inspectionCount} 检验 · {summary.purchaseOrderCount} 采购订单
        </span>
      </footer>

      <CopilotDock
        tenant={context.tenant.slug}
        project={context.project.slug}
        ontologyBase={basePath}
        actionsBase={basePath}
        suggestions={copilotSuggestions}
        title="订单 360 Copilot"
      />
    </div>
  );
}

function Meta({
  label,
  value,
  sub,
  href,
}: {
  label: string;
  value: string;
  sub?: string;
  href?: string;
}) {
  return (
    <div className="rounded-xl border border-ink/5 bg-ink/[0.02] px-4 py-3">
      <dt className="text-[11px] font-semibold uppercase tracking-[0.14em] text-ink/40">
        {label}
      </dt>
      <dd className="mt-1.5 break-words text-sm font-semibold text-ink/80">
        {href ? (
          <Link href={href} className="hover:text-accent hover:underline">
            {value}
          </Link>
        ) : (
          value
        )}
      </dd>
      {sub ? <p className="mt-0.5 font-mono text-[11px] text-ink/35">{sub}</p> : null}
    </div>
  );
}

function SectionHeader({
  title,
  description,
  count,
  href,
}: {
  title: string;
  description: string;
  count?: number;
  href?: string;
}) {
  return (
    <div className="flex items-start justify-between gap-4">
      <div>
        <div className="flex flex-wrap items-center gap-2">
          <h2 className="text-base font-semibold text-ink">{title}</h2>
          {typeof count === "number" ? <Badge>{count}</Badge> : null}
        </div>
        <p className="mt-1 text-xs leading-5 text-ink/45">{description}</p>
      </div>
      {href ? (
        <Link
          href={href}
          className="shrink-0 text-xs font-semibold text-accent hover:underline"
        >
          对象列表 →
        </Link>
      ) : null}
    </div>
  );
}

type Column<T> = {
  label: string;
  align?: "right";
  render: (row: T) => ReactNode;
};

function DataTable<T>({
  rows,
  columns,
  rowKey,
  empty,
}: {
  rows: T[];
  columns: Column<T>[];
  rowKey: (row: T) => string;
  empty: string;
}) {
  if (rows.length === 0) {
    return <p className="text-sm text-ink/45">{empty}</p>;
  }
  return (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[640px] text-left text-sm">
        <thead className="border-b border-ink/10 text-[11px] uppercase tracking-[0.12em] text-ink/40">
          <tr>
            {columns.map((column) => (
              <th
                key={column.label}
                className={`py-2 pr-3 font-semibold last:pr-0 ${
                  column.align === "right" ? "text-right" : ""
                }`}
              >
                {column.label}
              </th>
            ))}
          </tr>
        </thead>
        <tbody className="divide-y divide-ink/5">
          {rows.map((row) => (
            <tr key={rowKey(row)}>
              {columns.map((column) => (
                <td
                  key={column.label}
                  className={`py-3 pr-3 last:pr-0 ${
                    column.align === "right" ? "text-right" : ""
                  }`}
                >
                  {column.render(row)}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function ObjectLink({
  basePath,
  object,
  label,
}: {
  basePath: string;
  object: ObjectEntry;
  label?: string;
}) {
  return (
    <Link
      href={objectHref(basePath, {
        objectType: object.objectType,
        primaryKey: object.primaryKey,
        title: object.title,
      })}
      className="font-medium text-ink hover:text-accent hover:underline"
    >
      {label || object.title || object.primaryKey}
    </Link>
  );
}

function ProgressBar({ value }: { value: number }) {
  const clamped = Math.min(1, Math.max(0, value));
  return (
    <div className="ml-auto flex w-24 items-center gap-2">
      <div className="h-1.5 flex-1 overflow-hidden rounded-full bg-ink/[0.08]">
        <div
          className={`h-full rounded-full ${clamped >= 0.8 ? "bg-emerald-500" : clamped > 0 ? "bg-accent" : "bg-ink/20"}`}
          style={{ width: `${clamped * 100}%` }}
        />
      </div>
      <span className="font-mono text-[11px] text-ink/45">{percent(clamped)}</span>
    </div>
  );
}

function TimelineRow({
  event,
  basePath,
  timeZone,
}: {
  event: Order360TimelineEvent;
  basePath: string;
  timeZone: string;
}) {
  return (
    <li className="relative">
      <span
        className={`absolute -left-[27px] top-1.5 h-3 w-3 rounded-full border-2 border-paper ${timelineDot(event.tone)}`}
      />
      <div className="flex flex-wrap items-center gap-2">
        <span className="font-mono text-[11px] text-ink/40">
          {formatTimelineTime(event.at, timeZone)}
        </span>
        <Badge tone={timelineTone(event.tone)}>{event.system}</Badge>
        <span className="text-sm font-semibold text-ink">{event.label}</span>
      </div>
      <p className="mt-1 text-xs leading-5 text-ink/55">{event.detail}</p>
      {event.ref ? (
        <Link
          href={objectHref(basePath, event.ref)}
          className="mt-1 inline-flex text-[11px] font-semibold text-accent hover:underline"
        >
          {event.ref.objectType} · {event.ref.primaryKey} →
        </Link>
      ) : null}
    </li>
  );
}

function RiskBadge({
  level,
  count,
}: {
  level: Order360RiskLevel | "none";
  count?: number;
}) {
  return (
    <Badge tone={riskTone(level)}>
      {riskLevelLabel(level)}
      {typeof count === "number" && count > 0 ? ` · ${count} 项` : ""}
    </Badge>
  );
}

function riskTone(level: Order360RiskLevel | "none"): Tone {
  if (level === "critical" || level === "high") {
    return "danger";
  }
  if (level === "medium") {
    return "warning";
  }
  if (level === "low") {
    return "accent";
  }
  return "success";
}

function riskSurface(level: Order360RiskLevel): string {
  if (level === "critical" || level === "high") {
    return "border-rose-200 bg-rose-50/70";
  }
  if (level === "medium") {
    return "border-amber-200 bg-amber-50/70";
  }
  return "border-sky-200 bg-sky-50/60";
}

function riskLevelLabel(level: Order360RiskLevel | "none"): string {
  if (level === "critical") {
    return "严重";
  }
  if (level === "high") {
    return "高";
  }
  if (level === "medium") {
    return "中";
  }
  if (level === "low") {
    return "低";
  }
  return "正常";
}

function statusTone(value: string): Tone {
  if (["cancelled", "fail", "faulted", "high", "blocked"].includes(value)) {
    return "danger";
  }
  if (
    ["paused", "conditional", "medium", "pending_approval", "maintenance", "constrained"].includes(
      value,
    )
  ) {
    return "warning";
  }
  if (
    ["completed", "closed", "pass", "received", "approved", "running", "active", "fulfilled"].includes(
      value,
    )
  ) {
    return "success";
  }
  if (["in_production", "in_progress", "released"].includes(value)) {
    return "accent";
  }
  return "neutral";
}

function inventoryTone(status: string): Tone {
  if (status === "shortage") {
    return "danger";
  }
  if (status === "below") {
    return "warning";
  }
  if (status === "missing") {
    return "neutral";
  }
  return "success";
}

function inventoryLabel(status: string): string {
  if (status === "shortage") {
    return "零库存";
  }
  if (status === "below") {
    return "低于安全库存";
  }
  if (status === "missing") {
    return "无记录";
  }
  return "正常";
}

function purchaseOrderPriority(purchaseOrder: ObjectEntry): number {
  const status = stringValue(purchaseOrder.data.status);
  if (status === "cancelled") {
    return 4;
  }
  if (status === "received" || status === "closed") {
    return 3;
  }
  if (status === "pending_approval") {
    return 0;
  }
  const expected = parseTimestamp(stringValue(purchaseOrder.data.expectedDate));
  const cutoff = parseTimestamp(`${demoToday()}T23:59:59Z`);
  if (expected !== null && cutoff !== null && expected < cutoff) {
    return 0;
  }
  return 2;
}

function timelineTone(tone: Order360TimelineEvent["tone"]): Tone {
  if (tone === "danger") {
    return "danger";
  }
  if (tone === "warning") {
    return "warning";
  }
  if (tone === "success") {
    return "success";
  }
  if (tone === "accent") {
    return "accent";
  }
  return "neutral";
}

function timelineDot(tone: Order360TimelineEvent["tone"]): string {
  if (tone === "danger") {
    return "bg-rose-500";
  }
  if (tone === "warning") {
    return "bg-amber-500";
  }
  if (tone === "success") {
    return "bg-emerald-500";
  }
  if (tone === "accent") {
    return "bg-accent";
  }
  return "bg-slate-300";
}

function formatTimelineTime(value: string, timeZone: string = "UTC"): string {
  if (/^\d{4}-\d{2}-\d{2}$/.test(value)) {
    return value;
  }
  return formatDateTime(value, timeZone);
}

function objectHref(basePath: string, ref: Order360Ref): string {
  return `${basePath}/data/${encodeURIComponent(ref.objectType)}/${encodeURIComponent(
    ref.primaryKey,
  )}`;
}

function groupBy<T>(items: T[], key: (item: T) => string): Map<string, T[]> {
  const groups = new Map<string, T[]>();
  for (const item of items) {
    const groupKey = key(item);
    const group = groups.get(groupKey);
    if (group) {
      group.push(item);
    } else {
      groups.set(groupKey, [item]);
    }
  }
  return groups;
}

function sum(items: ObjectEntry[], property: string): number {
  return items.reduce((total, item) => total + numberValue(item.data[property]), 0);
}

function formatDate(value: unknown, timeZone: string = "UTC"): string {
  const text = stringValue(value);
  if (!text) {
    return "—";
  }
  if (/^\d{4}-\d{2}-\d{2}$/.test(text)) {
    return text;
  }
  return formatDateTime(text, timeZone);
}

function formatQuantity(value: unknown): string {
  if (!value || typeof value !== "object") {
    return numberValue(value).toLocaleString("zh-CN", { maximumFractionDigits: 2 });
  }
  const record = value as Record<string, unknown>;
  const amount = numberValue(record.value);
  const uom = stringValue(record.uom);
  return `${amount.toLocaleString("zh-CN", { maximumFractionDigits: 2 })}${
    uom ? ` ${uom}` : ""
  }`;
}

function formatMoney(value: unknown): string {
  if (!value || typeof value !== "object") {
    return "—";
  }
  const record = value as Record<string, unknown>;
  const amount = numberValue(record.amount);
  const currency = stringValue(record.currency);
  return `${currency} ${amount.toLocaleString("zh-CN", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  })}`.trim();
}

function formatNumber(value: number): string {
  return value.toLocaleString("zh-CN", { maximumFractionDigits: 2 });
}

function percent(value: number): string {
  return `${(value * 100).toFixed(1)}%`;
}

function numberValue(value: unknown): number {
  if (typeof value === "number" && Number.isFinite(value)) {
    return value;
  }
  if (typeof value === "string" && value.trim() !== "") {
    const parsed = Number(value);
    return Number.isFinite(parsed) ? parsed : 0;
  }
  return 0;
}

function stringValue(value: unknown): string {
  if (typeof value === "string") {
    return value;
  }
  if (typeof value === "number" && Number.isFinite(value)) {
    return String(value);
  }
  return "";
}