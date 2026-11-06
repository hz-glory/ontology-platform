import {
  fetchObjectAggregate,
  fetchObjectEntries,
  fetchObjectEntry,
  isApiError,
} from "@/lib/api";
import type { ObjectEntry, ObjectListResponse } from "@/lib/api";

export type Order360RiskLevel = "critical" | "high" | "medium" | "low";
export type Order360RiskCategory =
  | "delivery"
  | "production"
  | "quality"
  | "supply"
  | "inventory";

export type Order360Ref = {
  objectType: string;
  primaryKey: string;
  title: string;
};

export type Order360Risk = {
  id: string;
  level: Order360RiskLevel;
  category: Order360RiskCategory;
  title: string;
  detail: string;
  ref: Order360Ref | null;
};

export type Order360TimelineTone =
  | "accent"
  | "success"
  | "warning"
  | "danger"
  | "neutral";

export type Order360TimelineEvent = {
  id: string;
  at: string;
  timestamp: number;
  system: "CRM" | "ERP" | "MES" | "QMS" | "SCM" | "WMS";
  label: string;
  detail: string;
  tone: Order360TimelineTone;
  ref: Order360Ref | null;
};

export type Order360Summary = {
  orderStatus: string;
  orderDate: string;
  requestedDate: string;
  overdueDays: number;
  customerId: string;
  customerName: string;
  salesRepId: string;
  salesRepName: string;
  lineCount: number;
  lineQuantity: number;
  productCount: number;
  materialCount: number;
  productionOrderCount: number;
  lateProductionOrderCount: number;
  workOrderCount: number;
  workOrderPlanned: number;
  workOrderCompleted: number;
  workOrderScrap: number;
  workOrderCompletionRate: number;
  lateWorkOrderCount: number;
  pausedWorkOrderCount: number;
  inspectionCount: number;
  inspectionFailCount: number;
  inspectionConditionalCount: number;
  defectCount: number;
  sampleCount: number;
  defectRate: number;
  purchaseOrderCount: number;
  purchaseOrderLineCount: number;
  latePurchaseOrderCount: number;
  pendingApprovalPurchaseOrderCount: number;
  highRiskSupplierCount: number;
  inventoryShortageCount: number;
  inventoryBelowSafetyCount: number;
  inventoryMissingCount: number;
  machineCount: number;
  faultedMachineCount: number;
  riskLevel: Order360RiskLevel | "none";
  riskCount: number;
};

type Order360Facts = {
  order: ObjectEntry;
  customer: ObjectEntry | null;
  salesRep: ObjectEntry | null;
  lines: ObjectEntry[];
  products: ObjectEntry[];
  materials: ObjectEntry[];
  boms: ObjectEntry[];
  bomComponents: ObjectEntry[];
  inventory: ObjectEntry[];
  productionOrders: ObjectEntry[];
  workOrders: ObjectEntry[];
  inspections: ObjectEntry[];
  workCenters: ObjectEntry[];
  machines: ObjectEntry[];
  purchaseOrders: ObjectEntry[];
  purchaseOrderLines: ObjectEntry[];
  suppliers: ObjectEntry[];
  today: string;
  now: number;
};

export type Order360Data = Order360Facts & {
  summary: Order360Summary;
  risks: Order360Risk[];
  timeline: Order360TimelineEvent[];
  warnings: string[];
  missingTypes: string[];
};

export type OrderListItem = {
  order: ObjectEntry;
  customer: ObjectEntry | null;
  overdueDays: number;
};

export type OrderListData = {
  statusCounts: Array<{ status: string; count: number }>;
  totalOrders: number;
  inProduction: number;
  shipped: number;
  closed: number;
  openOverdue: number;
  attention: OrderListItem[];
  orders: OrderListItem[];
  ordersTotal: number;
  warnings: string[];
};

export const ORDER_360_TYPES = [
  "SalesOrder",
  "Customer",
  "Employee",
  "SalesOrderLine",
  "Product",
  "Material",
  "BillOfMaterial",
  "BomComponent",
  "InventoryBalance",
  "ProductionOrder",
  "WorkOrder",
  "WorkCenter",
  "Machine",
  "QualityInspection",
  "PurchaseOrder",
  "PurchaseOrderLine",
  "Supplier",
] as const;

export const OPEN_ORDER_STATUSES = ["confirmed", "released", "in_production"];

const CLOSED_ORDER_STATUSES = new Set(["shipped", "closed", "cancelled"]);
const FINISHED_PRODUCTION_STATUSES = new Set(["completed", "closed", "cancelled"]);
const FINISHED_PURCHASE_STATUSES = new Set(["received", "closed", "cancelled"]);

const STATUS_LABELS: Record<string, string> = {
  draft: "草稿",
  confirmed: "已确认",
  released: "已下达",
  in_production: "生产中",
  shipped: "已发货",
  closed: "已关闭",
  cancelled: "已取消",
  open: "未开始",
  fulfilled: "已履行",
  planned: "已计划",
  in_progress: "进行中",
  in_process: "生产中",
  completed: "已完成",
  paused: "已暂停",
  created: "已创建",
  pending_approval: "待审批",
  approved: "已批准",
  received: "已收货",
  pass: "合格",
  fail: "不合格",
  conditional: "有条件通过",
  minor: "轻微",
  major: "严重",
  critical: "致命",
  trainee: "见习",
  qualified: "合格资质",
  expert: "专家",
  quarantined: "已隔离",
  scrapped: "已报废",
  consumed: "已消耗",
  active: "启用",
  blocked: "已冻结",
  obsolete: "已淘汰",
  high: "高风险",
  medium: "中风险",
  low: "低风险",
  faulted: "故障",
  maintenance: "维护中",
  idle: "空闲",
  running: "运行",
  retired: "已退役",
  constrained: "受限",
  inactive: "停用",
};

const RISK_RANK: Record<Order360RiskLevel, number> = {
  critical: 4,
  high: 3,
  medium: 2,
  low: 1,
};

type LoadContext = {
  projectId: string;
  available: Set<string>;
  warnings: string[];
};

export function demoToday(): string {
  const override = process.env.ODP_DEMO_TODAY?.trim();
  if (override && /^\d{4}-\d{2}-\d{2}$/.test(override)) {
    return override;
  }
  return new Date().toISOString().slice(0, 10);
}

export function statusLabel(value: string): string {
  return STATUS_LABELS[value] ?? value;
}

export function parseTimestamp(value: string): number | null {
  if (!value) {
    return null;
  }
  const normalized = /^\d{4}-\d{2}-\d{2}$/.test(value)
    ? `${value}T00:00:00Z`
    : value;
  const timestamp = Date.parse(normalized);
  return Number.isNaN(timestamp) ? null : timestamp;
}

export function dayDiff(later: string, earlier: string): number {
  const laterMs = parseTimestamp(later);
  const earlierMs = parseTimestamp(earlier);
  if (laterMs === null || earlierMs === null) {
    return 0;
  }
  return Math.max(0, Math.round((laterMs - earlierMs) / 86_400_000));
}

export async function loadOrder360(
  projectId: string,
  orderKey: string,
  available: Set<string>,
): Promise<Order360Data> {
  const ctx: LoadContext = { projectId, available, warnings: [] };
  const today = demoToday();
  const now = parseTimestamp(`${today}T23:59:59Z`) ?? Date.now();

  const order = await fetchObjectEntry(projectId, "SalesOrder", orderKey);
  const customerId = text(order.data.customerId);
  const salesRepId = text(order.data.salesRepId);

  const [customer, salesRep, lines, productionOrders] = await Promise.all([
    getObject(ctx, "Customer", customerId),
    getObject(ctx, "Employee", salesRepId),
    listObjects(ctx, "SalesOrderLine", {
      filters: [`salesOrderId:eq:${order.primaryKey}`],
      sorts: ["lineNumber:asc"],
    }),
    listObjects(ctx, "ProductionOrder", {
      filters: [`salesOrderId:eq:${order.primaryKey}`],
      sorts: ["orderNumber:asc"],
    }),
  ]);

  const productIds = uniqueStrings([
    ...lines.map((line) => text(line.data.productId)),
    ...productionOrders.map((production) => text(production.data.productId)),
  ]);

  const [products, workOrders] = await Promise.all([
    listByKeys(ctx, "Product", "productId", productIds),
    listByKeys(
      ctx,
      "WorkOrder",
      "productionOrderId",
      productionOrders.map((production) => production.primaryKey),
      { sorts: ["workOrderNumber:asc"] },
    ),
  ]);

  const [boms, inspections, workCenters] = await Promise.all([
    listByKeys(ctx, "BillOfMaterial", "productId", productIds),
    listByKeys(
      ctx,
      "QualityInspection",
      "workOrderId",
      workOrders.map((workOrder) => workOrder.primaryKey),
      { sorts: ["inspectedAt:asc"] },
    ),
    listByKeys(
      ctx,
      "WorkCenter",
      "workCenterId",
      workOrders.map((workOrder) => text(workOrder.data.workCenterId)),
    ),
  ]);

  const [bomComponents, machines] = await Promise.all([
    listByKeys(
      ctx,
      "BomComponent",
      "bomId",
      boms.map((bom) => bom.primaryKey),
    ),
    listByKeys(
      ctx,
      "Machine",
      "workCenterId",
      workCenters.map((workCenter) => workCenter.primaryKey),
      { sorts: ["assetTag:asc"] },
    ),
  ]);

  const materialIds = uniqueStrings([
    ...products.map((product) => text(product.data.materialId)),
    ...bomComponents.map((component) => text(component.data.materialId)),
  ]);

  const [materials, inventory, purchaseOrderLines] = await Promise.all([
    listByKeys(ctx, "Material", "materialId", materialIds),
    listByKeys(ctx, "InventoryBalance", "materialId", materialIds, {
      sorts: ["materialId:asc", "warehouseId:asc"],
    }),
    listByKeys(ctx, "PurchaseOrderLine", "materialId", materialIds, {
      sorts: ["purchaseOrderId:asc", "lineNumber:asc"],
    }),
  ]);

  const purchaseOrders = await listByKeys(
    ctx,
    "PurchaseOrder",
    "purchaseOrderId",
    purchaseOrderLines.map((line) => text(line.data.purchaseOrderId)),
    { sorts: ["orderDate:desc"] },
  );
  const suppliers = await listByKeys(
    ctx,
    "Supplier",
    "supplierId",
    purchaseOrders.map((purchaseOrder) => text(purchaseOrder.data.supplierId)),
  );

  const facts: Order360Facts = {
    order,
    customer,
    salesRep,
    lines,
    products,
    materials,
    boms,
    bomComponents,
    inventory,
    productionOrders,
    workOrders,
    inspections,
    workCenters,
    machines,
    purchaseOrders,
    purchaseOrderLines,
    suppliers,
    today,
    now,
  };

  const risks = buildRisks(facts);
  const summary = buildSummary(facts, risks);
  const timeline = buildTimeline(facts, summary);

  return {
    ...facts,
    summary,
    risks,
    timeline,
    warnings: uniqueStrings(ctx.warnings),
    missingTypes: ORDER_360_TYPES.filter((type) => !available.has(type)),
  };
}

export async function loadOrderList(
  projectId: string,
  params: { query: string; status: string; limit: number; offset: number },
  available: Set<string>,
): Promise<OrderListData> {
  const ctx: LoadContext = { projectId, available, warnings: [] };
  const today = demoToday();

  if (!available.has("SalesOrder")) {
    return emptyOrderList();
  }

  let statusCounts: Array<{ status: string; count: number }> = [];
  let totalOrders = 0;
  try {
    const aggregate = await fetchObjectAggregate(projectId, "SalesOrder", {
      groupBy: ["status"],
      metrics: [{ function: "count", alias: "count" }],
      limit: 50,
    });
    statusCounts = aggregate.rows
      .map((row) => ({
        status: text(row.group.status),
        count: metricValue(row.metrics.count),
      }))
      .filter((row) => row.status !== "");
    totalOrders = aggregate.total;
  } catch (error) {
    addWarning(ctx, `SalesOrder 状态聚合读取失败：${errorMessage(error)}`);
  }

  let openOverdue = 0;
  try {
    const aggregate = await fetchObjectAggregate(projectId, "SalesOrder", {
      filters: [
        { property: "status", operator: "in", value: OPEN_ORDER_STATUSES.join(",") },
        { property: "requestedDate", operator: "lt", value: today },
      ],
      metrics: [{ function: "count", alias: "count" }],
      limit: 10,
    });
    openOverdue = metricValue(aggregate.rows[0]?.metrics.count);
  } catch (error) {
    addWarning(ctx, `SalesOrder 逾期聚合读取失败：${errorMessage(error)}`);
  }

  const attentionFilters = [
    `status:in:${OPEN_ORDER_STATUSES.join(",")}`,
    `requestedDate:lt:${today}`,
  ];
  const [attentionItems, ordersPage] = await Promise.all([
    listPage(ctx, "SalesOrder", {
      filters: attentionFilters,
      sorts: ["requestedDate:asc", "orderNumber:asc"],
      limit: 6,
    }),
    listPage(ctx, "SalesOrder", {
      query: params.query || undefined,
      filters: params.status ? [`status:eq:${params.status}`] : [],
      sorts: ["orderDate:desc", "orderNumber:asc"],
      limit: params.limit,
      offset: params.offset,
    }),
  ]);

  const customerIds = uniqueStrings(
    [...attentionItems.items, ...ordersPage.items].map((order) =>
      text(order.data.customerId),
    ),
  );
  const customers = await listByKeys(ctx, "Customer", "customerId", customerIds);
  const customerMap = new Map(
    customers.map((customer) => [
      text(customer.data.customerId) || customer.primaryKey,
      customer,
    ]),
  );

  const countFor = (status: string) =>
    statusCounts.find((row) => row.status === status)?.count ?? 0;

  return {
    statusCounts,
    totalOrders,
    inProduction: countFor("in_production"),
    shipped: countFor("shipped"),
    closed: countFor("closed"),
    openOverdue,
    attention: attentionItems.items.map((order) =>
      toOrderListItem(order, customerMap, today),
    ),
    orders: ordersPage.items.map((order) =>
      toOrderListItem(order, customerMap, today),
    ),
    ordersTotal: ordersPage.total,
    warnings: uniqueStrings(ctx.warnings),
  };
}

function toOrderListItem(
  order: ObjectEntry,
  customerMap: Map<string, ObjectEntry>,
  today: string,
): OrderListItem {
  const status = text(order.data.status);
  const requestedDate = text(order.data.requestedDate);
  const overdueDays =
    isOpenOrder(status) && requestedDate && requestedDate < today
      ? dayDiff(today, requestedDate)
      : 0;
  const customerId = text(order.data.customerId);
  return {
    order,
    customer: customerMap.get(customerId) ?? null,
    overdueDays,
  };
}

function buildSummary(
  facts: Order360Facts,
  risks: Order360Risk[],
): Order360Summary {
  const orderData = facts.order.data;
  const orderStatus = text(orderData.status);
  const requestedDate = text(orderData.requestedDate);
  const orderDate = text(orderData.orderDate);
  const overdueDays =
    isOpenOrder(orderStatus) && requestedDate && requestedDate < facts.today
      ? dayDiff(facts.today, requestedDate)
      : 0;

  const workOrderPlanned = sumNumbers(facts.workOrders, "plannedQuantity");
  const workOrderCompleted = sumNumbers(facts.workOrders, "completedQuantity");
  const workOrderScrap = sumNumbers(facts.workOrders, "scrapQuantity");
  const workOrderCompletionRate =
    workOrderPlanned > 0 ? workOrderCompleted / workOrderPlanned : 0;

  const lateProductionOrders = facts.productionOrders.filter((production) => {
    const plannedEnd = parseTimestamp(text(production.data.plannedEnd));
    return (
      plannedEnd !== null &&
      plannedEnd < facts.now &&
      !FINISHED_PRODUCTION_STATUSES.has(text(production.data.status))
    );
  });
  const lateWorkOrders = facts.workOrders.filter((workOrder) => {
    const plannedEnd = parseTimestamp(text(workOrder.data.plannedEnd));
    return (
      plannedEnd !== null &&
      plannedEnd < facts.now &&
      !["completed", "cancelled"].includes(text(workOrder.data.status))
    );
  });
  const pausedWorkOrders = facts.workOrders.filter(
    (workOrder) => text(workOrder.data.status) === "paused",
  );
  const failInspections = facts.inspections.filter(
    (inspection) => text(inspection.data.result) === "fail",
  );
  const conditionalInspections = facts.inspections.filter(
    (inspection) => text(inspection.data.result) === "conditional",
  );
  const defectCount = sumNumbers(facts.inspections, "defectCount");
  const sampleCount = sumNumbers(facts.inspections, "sampleSize");
  const defectRate = sampleCount > 0 ? defectCount / sampleCount : 0;

  const latePurchaseOrders = facts.purchaseOrders.filter((purchaseOrder) => {
    const expectedDate = parseTimestamp(text(purchaseOrder.data.expectedDate));
    return (
      expectedDate !== null &&
      expectedDate < facts.now &&
      !FINISHED_PURCHASE_STATUSES.has(text(purchaseOrder.data.status))
    );
  });
  const pendingApprovalPurchaseOrders = facts.purchaseOrders.filter(
    (purchaseOrder) => text(purchaseOrder.data.status) === "pending_approval",
  );
  const highRiskSuppliers = facts.suppliers.filter(
    (supplier) => text(supplier.data.riskTier) === "high",
  );
  const inventoryStats = computeInventoryStats(facts.materials, facts.inventory);
  const faultedMachines = facts.machines.filter(
    (machine) => text(machine.data.status) === "faulted",
  );

  return {
    orderStatus,
    orderDate,
    requestedDate,
    overdueDays,
    customerId: text(orderData.customerId),
    customerName: facts.customer?.title ?? text(orderData.customerId),
    salesRepId: text(orderData.salesRepId),
    salesRepName: facts.salesRep?.title ?? text(orderData.salesRepId),
    lineCount: facts.lines.length,
    lineQuantity: sumNumbers(facts.lines, "quantity"),
    productCount: facts.products.length,
    materialCount: facts.materials.length,
    productionOrderCount: facts.productionOrders.length,
    lateProductionOrderCount: lateProductionOrders.length,
    workOrderCount: facts.workOrders.length,
    workOrderPlanned,
    workOrderCompleted,
    workOrderScrap,
    workOrderCompletionRate,
    lateWorkOrderCount: lateWorkOrders.length,
    pausedWorkOrderCount: pausedWorkOrders.length,
    inspectionCount: facts.inspections.length,
    inspectionFailCount: failInspections.length,
    inspectionConditionalCount: conditionalInspections.length,
    defectCount,
    sampleCount,
    defectRate,
    purchaseOrderCount: facts.purchaseOrders.length,
    purchaseOrderLineCount: facts.purchaseOrderLines.length,
    latePurchaseOrderCount: latePurchaseOrders.length,
    pendingApprovalPurchaseOrderCount: pendingApprovalPurchaseOrders.length,
    highRiskSupplierCount: highRiskSuppliers.length,
    inventoryShortageCount: inventoryStats.shortage,
    inventoryBelowSafetyCount: inventoryStats.belowSafety,
    inventoryMissingCount: inventoryStats.missing,
    machineCount: facts.machines.length,
    faultedMachineCount: faultedMachines.length,
    riskLevel: overallRiskLevel(risks),
    riskCount: risks.length,
  };
}

function buildRisks(facts: Order360Facts): Order360Risk[] {
  const risks: Order360Risk[] = [];
  const orderStatus = text(facts.order.data.status);
  const requestedDate = text(facts.order.data.requestedDate);
  const overdueDays =
    isOpenOrder(orderStatus) && requestedDate && requestedDate < facts.today
      ? dayDiff(facts.today, requestedDate)
      : 0;

  if (overdueDays > 0) {
    risks.push({
      id: "delivery-overdue",
      level: overdueDays > 60 ? "critical" : overdueDays > 14 ? "high" : "medium",
      category: "delivery",
      title: "交付已逾期",
      detail: `客户需求日期 ${requestedDate}，已逾期 ${overdueDays} 天；订单当前状态为${statusLabel(
        orderStatus,
      )}。`,
      ref: refOf(facts.order),
    });
  }

  if (
    isOpenOrder(orderStatus) &&
    facts.productionOrders.length === 0 &&
    facts.lines.length > 0
  ) {
    risks.push({
      id: "production-missing",
      level: "high",
      category: "production",
      title: "缺少生产订单",
      detail: "销售订单已确认或下达，但没有关联的生产订单。",
      ref: refOf(facts.order),
    });
  }

  const lateProductionOrders = facts.productionOrders.filter((production) => {
    const plannedEnd = parseTimestamp(text(production.data.plannedEnd));
    return (
      plannedEnd !== null &&
      plannedEnd < facts.now &&
      !FINISHED_PRODUCTION_STATUSES.has(text(production.data.status))
    );
  });
  if (lateProductionOrders.length > 0) {
    risks.push({
      id: "production-late",
      level: "high",
      category: "production",
      title: "生产订单延期",
      detail: `${lateProductionOrders.length} 个生产订单计划结束已过但未完成：${lateProductionOrders
        .map((item) => item.primaryKey)
        .join("、")}。`,
      ref: refOf(lateProductionOrders[0]),
    });
  }

  const lateWorkOrders = facts.workOrders.filter((workOrder) => {
    const plannedEnd = parseTimestamp(text(workOrder.data.plannedEnd));
    return (
      plannedEnd !== null &&
      plannedEnd < facts.now &&
      !["completed", "cancelled"].includes(text(workOrder.data.status))
    );
  });
  if (lateWorkOrders.length > 0) {
    risks.push({
      id: "work-order-late",
      level: lateWorkOrders.length > 3 ? "high" : "medium",
      category: "production",
      title: "工单计划结束已过",
      detail: `${lateWorkOrders.length} 个工单已过计划结束时间但未完成：${lateWorkOrders
        .slice(0, 4)
        .map((item) => item.primaryKey)
        .join("、")}${lateWorkOrders.length > 4 ? " 等" : ""}。`,
      ref: refOf(lateWorkOrders[0]),
    });
  }

  const pausedWorkOrders = facts.workOrders.filter(
    (workOrder) => text(workOrder.data.status) === "paused",
  );
  if (pausedWorkOrders.length > 0) {
    risks.push({
      id: "work-order-paused",
      level: "medium",
      category: "production",
      title: "工单暂停",
      detail: `${pausedWorkOrders.length} 个关联工单处于暂停状态。`,
      ref: refOf(pausedWorkOrders[0]),
    });
  }

  const failInspections = facts.inspections.filter(
    (inspection) => text(inspection.data.result) === "fail",
  );
  const defectCount = sumNumbers(facts.inspections, "defectCount");
  const sampleCount = sumNumbers(facts.inspections, "sampleSize");
  const defectRate = sampleCount > 0 ? defectCount / sampleCount : 0;
  if (failInspections.length > 0) {
    risks.push({
      id: "quality-fail",
      level:
        failInspections.length >= 3 || defectRate >= 0.05 ? "critical" : "high",
      category: "quality",
      title: "关联检验不合格",
      detail: `${failInspections.length} 条不合格检验，累计不良 ${formatNumber(
        defectCount,
      )} / ${formatNumber(sampleCount)}，不良率 ${(defectRate * 100).toFixed(1)}%。`,
      ref: refOf(failInspections[0]),
    });
  } else {
    const conditionalInspections = facts.inspections.filter(
      (inspection) => text(inspection.data.result) === "conditional",
    );
    if (conditionalInspections.length > 0) {
      risks.push({
        id: "quality-conditional",
        level: "medium",
        category: "quality",
        title: "有条件通过检验",
        detail: `${conditionalInspections.length} 条检验为有条件通过，需要跟踪处置。`,
        ref: refOf(conditionalInspections[0]),
      });
    }
  }

  const faultedMachines = facts.machines.filter(
    (machine) => text(machine.data.status) === "faulted",
  );
  if (faultedMachines.length > 0) {
    risks.push({
      id: "machine-faulted",
      level: "high",
      category: "production",
      title: "关联设备故障",
      detail: `${faultedMachines.length} 台关联设备处于故障状态：${faultedMachines
        .map((machine) => text(machine.data.assetTag) || machine.primaryKey)
        .join("、")}。`,
      ref: refOf(faultedMachines[0]),
    });
  }

  const latePurchaseOrders = facts.purchaseOrders.filter((purchaseOrder) => {
    const expectedDate = parseTimestamp(text(purchaseOrder.data.expectedDate));
    return (
      expectedDate !== null &&
      expectedDate < facts.now &&
      !FINISHED_PURCHASE_STATUSES.has(text(purchaseOrder.data.status))
    );
  });
  if (latePurchaseOrders.length > 0) {
    risks.push({
      id: "purchase-late",
      level: "high",
      category: "supply",
      title: "采购预计到货已过",
      detail: `${latePurchaseOrders.length} 张关联采购订单已过预计到货日：${latePurchaseOrders
        .slice(0, 4)
        .map((item) => text(item.data.poNumber) || item.primaryKey)
        .join("、")}${latePurchaseOrders.length > 4 ? " 等" : ""}。`,
      ref: refOf(latePurchaseOrders[0]),
    });
  }

  const pendingApprovalPurchaseOrders = facts.purchaseOrders.filter(
    (purchaseOrder) => text(purchaseOrder.data.status) === "pending_approval",
  );
  if (pendingApprovalPurchaseOrders.length > 0) {
    risks.push({
      id: "purchase-pending",
      level: "medium",
      category: "supply",
      title: "采购订单待审批",
      detail: `${pendingApprovalPurchaseOrders.length} 张关联采购订单仍在等待审批。`,
      ref: refOf(pendingApprovalPurchaseOrders[0]),
    });
  }

  const highRiskSuppliers = facts.suppliers.filter(
    (supplier) => text(supplier.data.riskTier) === "high",
  );
  if (highRiskSuppliers.length > 0) {
    risks.push({
      id: "supplier-high-risk",
      level: highRiskSuppliers.length >= 3 ? "high" : "medium",
      category: "supply",
      title: "高风险供应商",
      detail: `${highRiskSuppliers.length} 家关联供应商为高风险：${highRiskSuppliers
        .slice(0, 4)
        .map((supplier) => supplier.title)
        .join("、")}${highRiskSuppliers.length > 4 ? " 等" : ""}。`,
      ref: refOf(highRiskSuppliers[0]),
    });
  }

  const inventoryStats = computeInventoryStats(facts.materials, facts.inventory);
  if (inventoryStats.shortage > 0) {
    risks.push({
      id: "inventory-shortage",
      level: "high",
      category: "inventory",
      title: "物料零可用库存",
      detail: `${inventoryStats.shortage} 个关联物料可用库存为 0，可能影响生产齐套。`,
      ref: inventoryStats.firstShortage
        ? refOf(inventoryStats.firstShortage)
        : null,
    });
  }
  if (inventoryStats.belowSafety > 0) {
    risks.push({
      id: "inventory-below-safety",
      level: "medium",
      category: "inventory",
      title: "库存低于安全库存",
      detail: `${inventoryStats.belowSafety} 个关联物料可用库存低于安全库存。`,
      ref: inventoryStats.firstBelowSafety
        ? refOf(inventoryStats.firstBelowSafety)
        : null,
    });
  }
  if (inventoryStats.missing > 0) {
    risks.push({
      id: "inventory-missing",
      level: "low",
      category: "inventory",
      title: "缺少库存记录",
      detail: `${inventoryStats.missing} 个关联物料没有库存余额记录。`,
      ref: null,
    });
  }

  return risks.sort((left, right) => RISK_RANK[right.level] - RISK_RANK[left.level]).slice(0, 10);
}

function buildTimeline(
  facts: Order360Facts,
  summary: Order360Summary,
): Order360TimelineEvent[] {
  const events: Order360TimelineEvent[] = [];
  const push = (event: Order360TimelineEvent | null) => {
    if (event) {
      events.push(event);
    }
  };

  const orderDetail = `订单状态：${statusLabel(summary.orderStatus)}`;
  push(
    eventFor(facts.order, "createdAt", "CRM", "销售订单创建", orderDetail, "accent"),
  );
  push(
    eventFor(facts.order, "confirmedAt", "CRM", "订单确认", orderDetail, "success"),
  );
  push(
    eventFor(facts.order, "releasedAt", "CRM", "订单下达", orderDetail, "success"),
  );
  push(
    eventFor(
      facts.order,
      "requestedDate",
      "CRM",
      "客户需求日期",
      summary.overdueDays > 0 ? `已逾期 ${summary.overdueDays} 天` : "交付截止",
      summary.overdueDays > 0 ? "warning" : "neutral",
    ),
  );

  for (const production of facts.productionOrders) {
    const detail = `生产 ${text(production.data.productId) || "—"} · ${statusLabel(
      text(production.data.status),
    )}`;
    push(
      eventFor(production, "createdAt", "ERP", "生产订单创建", detail, "accent"),
    );
    push(
      eventFor(production, "releasedAt", "ERP", "生产订单下达", detail, "success"),
    );
    push(
      eventFor(production, "plannedStart", "ERP", "计划开工", detail, "neutral"),
    );
    push(
      eventFor(
        production,
        "plannedEnd",
        "ERP",
        "计划完工",
        detail,
        isLateProduction(production, facts.now) ? "warning" : "neutral",
      ),
    );
  }

  for (const workOrder of facts.workOrders) {
    const status = text(workOrder.data.status);
    if (status === "cancelled") {
      continue;
    }
    const detail = `工单 ${workOrder.primaryKey} · ${statusLabel(status)}`;
    push(
      eventFor(workOrder, "actualStart", "MES", "工单开工", detail, "success"),
    );
    push(
      eventFor(workOrder, "actualEnd", "MES", "工单完工", detail, "success"),
    );
    if (isLateWorkOrder(workOrder, facts.now)) {
      push(
        eventFor(
          workOrder,
          "plannedEnd",
          "MES",
          "工单计划结束（已延期）",
          detail,
          "warning",
        ),
      );
    }
  }

  const notableInspections = facts.inspections.filter((inspection) =>
    ["fail", "conditional"].includes(text(inspection.data.result)),
  );
  const latestInspection = [...facts.inspections].sort(
    (left, right) =>
      (parseTimestamp(text(right.data.inspectedAt)) ?? 0) -
      (parseTimestamp(text(left.data.inspectedAt)) ?? 0),
  )[0];
  for (const inspection of latestInspection
    ? [...notableInspections, latestInspection]
    : notableInspections) {
    const result = text(inspection.data.result);
    push(
      eventFor(
        inspection,
        "inspectedAt",
        "QMS",
        `质量检验 · ${statusLabel(result)}`,
        `不良 ${formatNumber(inspection.data.defectCount)} / ${formatNumber(
          inspection.data.sampleSize,
        )}`,
        result === "fail" ? "danger" : result === "conditional" ? "warning" : "success",
      ),
    );
  }

  const notablePurchaseOrders = [...facts.purchaseOrders]
    .filter(
      (purchaseOrder) =>
        isLatePurchaseOrder(purchaseOrder, facts.now) ||
        text(purchaseOrder.data.status) === "pending_approval",
    )
    .sort(
      (left, right) =>
        (parseTimestamp(text(left.data.expectedDate)) ?? Number.MAX_SAFE_INTEGER) -
        (parseTimestamp(text(right.data.expectedDate)) ?? Number.MAX_SAFE_INTEGER),
    )
    .slice(0, 8);

  for (const purchaseOrder of notablePurchaseOrders) {
    const detail = `采购 ${text(purchaseOrder.data.poNumber) || purchaseOrder.primaryKey} · ${statusLabel(
      text(purchaseOrder.data.status),
    )}`;
    push(
      eventFor(purchaseOrder, "orderDate", "SCM", "采购订单创建", detail, "accent"),
    );
    push(
      eventFor(
        purchaseOrder,
        "expectedDate",
        "SCM",
        isLatePurchaseOrder(purchaseOrder, facts.now)
          ? "预计到货（已延期）"
          : "预计到货",
        detail,
        isLatePurchaseOrder(purchaseOrder, facts.now) ? "warning" : "neutral",
      ),
    );
  }

  return dedupeEvents(events).sort(
    (left, right) => left.timestamp - right.timestamp || left.id.localeCompare(right.id),
  );
}

function eventFor(
  object: ObjectEntry,
  property: string,
  system: Order360TimelineEvent["system"],
  label: string,
  detail: string,
  tone: Order360TimelineTone,
): Order360TimelineEvent | null {
  const value = text(object.data[property]);
  const timestamp = parseTimestamp(value);
  if (!value || timestamp === null) {
    return null;
  }
  return {
    id: `${object.objectType}:${object.primaryKey}:${property}`,
    at: value,
    timestamp,
    system,
    label,
    detail,
    tone,
    ref: refOf(object),
  };
}

function isLateProduction(production: ObjectEntry, now: number): boolean {
  const plannedEnd = parseTimestamp(text(production.data.plannedEnd));
  return (
    plannedEnd !== null &&
    plannedEnd < now &&
    !FINISHED_PRODUCTION_STATUSES.has(text(production.data.status))
  );
}

function isLateWorkOrder(workOrder: ObjectEntry, now: number): boolean {
  const plannedEnd = parseTimestamp(text(workOrder.data.plannedEnd));
  return (
    plannedEnd !== null &&
    plannedEnd < now &&
    !["completed", "cancelled"].includes(text(workOrder.data.status))
  );
}

function isLatePurchaseOrder(purchaseOrder: ObjectEntry, now: number): boolean {
  const expectedDate = parseTimestamp(text(purchaseOrder.data.expectedDate));
  return (
    expectedDate !== null &&
    expectedDate < now &&
    !FINISHED_PURCHASE_STATUSES.has(text(purchaseOrder.data.status))
  );
}

function computeInventoryStats(
  materials: ObjectEntry[],
  inventory: ObjectEntry[],
): {
  shortage: number;
  belowSafety: number;
  missing: number;
  firstShortage: ObjectEntry | null;
  firstBelowSafety: ObjectEntry | null;
} {
  const inventoryByMaterial = groupBy(inventory, (item) =>
    text(item.data.materialId),
  );
  let shortage = 0;
  let belowSafety = 0;
  let missing = 0;
  let firstShortage: ObjectEntry | null = null;
  let firstBelowSafety: ObjectEntry | null = null;

  for (const material of materials) {
    const key = text(material.data.materialId) || material.primaryKey;
    const balances = inventoryByMaterial.get(key) ?? [];
    if (balances.length === 0) {
      missing += 1;
      continue;
    }
    const available = balances.reduce(
      (total, balance) => total + numberValue(balance.data.availableQuantity),
      0,
    );
    const safetyStock = numberValue(material.data.safetyStock);
    if (available <= 0) {
      shortage += 1;
      firstShortage = firstShortage ?? material;
    } else if (safetyStock > 0 && available < safetyStock) {
      belowSafety += 1;
      firstBelowSafety = firstBelowSafety ?? material;
    }
  }

  return { shortage, belowSafety, missing, firstShortage, firstBelowSafety };
}

function overallRiskLevel(risks: Order360Risk[]): Order360RiskLevel | "none" {
  if (risks.length === 0) {
    return "none";
  }
  return risks.reduce<Order360RiskLevel>(
    (current, risk) =>
      RISK_RANK[risk.level] > RISK_RANK[current] ? risk.level : current,
    "low",
  );
}

async function listObjects(
  ctx: LoadContext,
  objectType: string,
  options: {
    query?: string;
    filters?: string[];
    sorts?: string[];
    limit?: number;
    offset?: number;
  } = {},
): Promise<ObjectEntry[]> {
  const page = await listPage(ctx, objectType, options);
  return page.items;
}

async function listPage(
  ctx: LoadContext,
  objectType: string,
  options: {
    query?: string;
    filters?: string[];
    sorts?: string[];
    limit?: number;
    offset?: number;
  } = {},
): Promise<ObjectListResponse> {
  const fallback: ObjectListResponse = {
    items: [],
    total: 0,
    limit: options.limit ?? 200,
    offset: options.offset ?? 0,
  };
  if (!ctx.available.has(objectType)) {
    return fallback;
  }
  try {
    return await fetchObjectEntries(ctx.projectId, objectType, {
      ...options,
      limit: options.limit ?? 200,
    });
  } catch (error) {
    addWarning(ctx, `${objectType} 读取失败：${errorMessage(error)}`);
    return fallback;
  }
}

async function listByKeys(
  ctx: LoadContext,
  objectType: string,
  property: string,
  keys: string[],
  options: {
    filters?: string[];
    sorts?: string[];
    limit?: number;
    offset?: number;
  } = {},
): Promise<ObjectEntry[]> {
  const uniqueKeys = uniqueStrings(keys);
  if (uniqueKeys.length === 0) {
    return [];
  }
  return listObjects(ctx, objectType, {
    ...options,
    filters: [...(options.filters ?? []), `${property}:in:${uniqueKeys.join(",")}`],
  });
}

async function getObject(
  ctx: LoadContext,
  objectType: string,
  primaryKey: string,
): Promise<ObjectEntry | null> {
  if (!ctx.available.has(objectType) || !primaryKey) {
    return null;
  }
  try {
    return await fetchObjectEntry(ctx.projectId, objectType, primaryKey);
  } catch (error) {
    if (!isApiError(error, "OBJECT_NOT_FOUND")) {
      addWarning(ctx, `${objectType}/${primaryKey} 读取失败：${errorMessage(error)}`);
    }
    return null;
  }
}

function addWarning(ctx: LoadContext, message: string) {
  if (!ctx.warnings.includes(message)) {
    ctx.warnings.push(message);
  }
}

function errorMessage(error: unknown): string {
  if (isApiError(error)) {
    return `${error.code}: ${error.message}`;
  }
  return error instanceof Error ? error.message : "未知错误";
}

function refOf(object: ObjectEntry): Order360Ref {
  return {
    objectType: object.objectType,
    primaryKey: object.primaryKey,
    title: object.title,
  };
}

function isOpenOrder(status: string): boolean {
  return !CLOSED_ORDER_STATUSES.has(status);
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

function dedupeEvents(events: Order360TimelineEvent[]): Order360TimelineEvent[] {
  const seen = new Set<string>();
  return events.filter((event) => {
    if (seen.has(event.id)) {
      return false;
    }
    seen.add(event.id);
    return true;
  });
}

function sumNumbers(items: ObjectEntry[], property: string): number {
  return items.reduce((total, item) => total + numberValue(item.data[property]), 0);
}

function metricValue(value: unknown): number {
  return numberValue(value);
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

function text(value: unknown): string {
  if (typeof value === "string") {
    return value;
  }
  if (typeof value === "number" && Number.isFinite(value)) {
    return String(value);
  }
  return "";
}

function uniqueStrings(values: string[]): string[] {
  return [...new Set(values.filter((value) => value !== ""))];
}

function formatNumber(value: unknown): string {
  return numberValue(value).toLocaleString("zh-CN", { maximumFractionDigits: 2 });
}

function emptyOrderList(): OrderListData {
  return {
    statusCounts: [],
    totalOrders: 0,
    inProduction: 0,
    shipped: 0,
    closed: 0,
    openOverdue: 0,
    attention: [],
    orders: [],
    ordersTotal: 0,
    warnings: [],
  };
}
