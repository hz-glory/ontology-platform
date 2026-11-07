import {
  fetchObjectAggregate,
  fetchObjectEntries,
  isApiError,
} from "@/lib/api";
import type {
  ActionTarget,
  ObjectAggregateResponse,
  ObjectEntry,
  ObjectListResponse,
} from "@/lib/api";
import { dayDiff, demoToday } from "@/lib/order-360";

export type SupplyRiskLevel = "critical" | "high" | "medium" | "low";

export type SupplyChainRef = {
  objectType: string;
  primaryKey: string;
  title: string;
};

export type SupplySupplierRow = {
  supplier: ObjectEntry;
  delayedPoCount: number;
  cohortDelayedPoCount: number;
  maxDelayDays: number;
  avgDelayDays: number;
  delayedValue: number;
  impactedProductCount: number;
  impactedProductionOrderCount: number;
  impactedSalesOrderCount: number;
  riskLevel: SupplyRiskLevel;
  topPurchaseOrder: SupplyChainRef | null;
};

export type SupplyPurchaseOrderRow = {
  purchaseOrder: ObjectEntry;
  supplier: ObjectEntry | null;
  delayDays: number;
  status: string;
  expectedDate: string;
  totalAmount: number;
  lineCount: number;
  materialCount: number;
  remainingQuantity: number;
  gapMaterialCount: number;
  productCount: number;
  productionOrderCount: number;
  salesOrderCount: number;
  riskLevel: SupplyRiskLevel;
};

export type SupplyMaterialRow = {
  material: ObjectEntry;
  delayedPoCount: number;
  requiredQuantity: number;
  availableQuantity: number;
  incomingQuantity: number;
  gapQuantity: number;
  productCount: number;
  maxDelayDays: number;
  products: SupplyChainRef[];
};

export type SupplyImpactChain = {
  id: string;
  supplier: SupplyChainRef | null;
  purchaseOrder: SupplyChainRef;
  material: SupplyChainRef;
  product: SupplyChainRef | null;
  productionOrder: SupplyChainRef | null;
  salesOrder: SupplyChainRef | null;
  customer: SupplyChainRef | null;
  delayDays: number;
  gapQuantity: number;
  productionStatus: string;
  productionPlannedEnd: string;
  salesStatus: string;
  requestedDate: string;
  overdueDays: number;
  riskLevel: SupplyRiskLevel;
};

export type SupplyCustomerOrderRow = {
  salesOrder: ObjectEntry;
  customer: ObjectEntry | null;
  requestedDate: string;
  overdueDays: number;
  status: string;
  totalAmount: number;
  delayedPoCount: number;
  materialCount: number;
  productCount: number;
  productionOrderCount: number;
  maxDelayDays: number;
  riskLevel: SupplyRiskLevel;
};

export type SupplyActionCandidate = {
  target: ActionTarget;
  purchaseOrder: ObjectEntry;
  supplier: ObjectEntry | null;
  delayDays: number;
  detail: string;
};

export type SupplyChainSummary = {
  delayedPoCount: number;
  delayedApprovedCount: number;
  delayedPendingApprovalCount: number;
  pendingApprovalPoCount: number;
  delayedSupplierCount: number;
  highRiskSupplierCount: number;
  supplierCount: number;
  cohortPoCount: number;
  cohortPoTotal: number;
  cohortTruncated: boolean;
  maxDelayDays: number;
  avgDelayDays: number;
  delayedPoValue: number;
  impactedMaterialCount: number;
  gapMaterialCount: number;
  impactedProductCount: number;
  impactedProductionOrderCount: number;
  sampledProductionOrderCount: number;
  productionSampleTruncated: boolean;
  impactedSalesOrderCount: number;
  impactedCustomerCount: number;
  overdueCustomerOrderCount: number;
  atRiskSalesValue: number;
};

export type SupplyChainRiskData = {
  summary: SupplyChainSummary;
  suppliers: SupplySupplierRow[];
  purchaseOrders: SupplyPurchaseOrderRow[];
  materials: SupplyMaterialRow[];
  chains: SupplyImpactChain[];
  chainCount: number;
  customerOrders: SupplyCustomerOrderRow[];
  approvalCandidates: SupplyActionCandidate[];
  warnings: string[];
  missingTypes: string[];
};

export const SUPPLY_CHAIN_TYPES = [
  "Supplier",
  "PurchaseOrder",
  "PurchaseOrderLine",
  "Material",
  "InventoryBalance",
  "BillOfMaterial",
  "BomComponent",
  "Product",
  "ProductionOrder",
  "SalesOrder",
  "Customer",
] as const;

export const DELAYED_PO_COHORT_LIMIT = 60;
export const PRODUCTION_ORDER_SAMPLE_LIMIT = 200;
export const CHAIN_DISPLAY_LIMIT = 24;
export const PENDING_APPROVAL_LIMIT = 8;

const OPEN_PURCHASE_STATUSES = ["pending_approval", "approved"];
const OPEN_PRODUCTION_STATUSES = ["planned", "released", "in_progress"];
const ACTIVE_SALES_STATUSES = new Set([
  "confirmed",
  "released",
  "in_production",
]);

const RISK_RANK: Record<SupplyRiskLevel, number> = {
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

type MaterialDelayInfo = {
  materialId: string;
  remaining: number;
  poIds: Set<string>;
};

type ProductDelayInfo = {
  poIds: Set<string>;
  materialIds: Set<string>;
  maxDelayDays: number;
};

type MaterialGapInfo = {
  materialId: string;
  required: number;
  available: number;
  incoming: number;
  gap: number;
  poIds: Set<string>;
  productIds: Set<string>;
  maxDelayDays: number;
};

export async function loadSupplyChainRisk(
  projectId: string,
  available: Set<string>,
): Promise<SupplyChainRiskData> {
  const ctx: LoadContext = { projectId, available, warnings: [] };
  const today = demoToday();

  if (!available.has("PurchaseOrder")) {
    return emptyData(available, ctx.warnings);
  }

  const delayedFilters = [
    { property: "expectedDate", operator: "lt" as const, value: today },
    {
      property: "status",
      operator: "in" as const,
      value: OPEN_PURCHASE_STATUSES.join(","),
    },
  ];

  // Global aggregates keep the KPIs and supplier ranking complete even though
  // the impact graph itself works on a bounded cohort.
  const [statusAgg, delayedBySupplierAgg, delayedByStatusAgg] = await Promise.all([
    aggregate(ctx, "PurchaseOrder", {
      groupBy: ["status"],
      metrics: [{ function: "count", alias: "count" }],
      limit: 50,
    }),
    aggregate(ctx, "PurchaseOrder", {
      filters: delayedFilters,
      groupBy: ["supplierId"],
      metrics: [{ function: "count", alias: "count" }],
      limit: 200,
    }),
    aggregate(ctx, "PurchaseOrder", {
      filters: delayedFilters,
      groupBy: ["status"],
      metrics: [{ function: "count", alias: "count" }],
      limit: 20,
    }),
  ]);

  const statusCounts = new Map<string, number>();
  for (const row of statusAgg?.rows ?? []) {
    statusCounts.set(text(row.group.status), metricValue(row.metrics.count));
  }
  const delayedByStatus = new Map<string, number>();
  for (const row of delayedByStatusAgg?.rows ?? []) {
    delayedByStatus.set(text(row.group.status), metricValue(row.metrics.count));
  }
  const delayedBySupplier = new Map<string, number>();
  for (const row of delayedBySupplierAgg?.rows ?? []) {
    delayedBySupplier.set(
      text(row.group.supplierId),
      metricValue(row.metrics.count),
    );
  }

  const delayedPoCount = delayedBySupplierAgg?.total ?? 0;
  const delayedSupplierCount = delayedBySupplier.size;

  const supplierIds = uniqueStrings([...delayedBySupplier.keys()]);
  const [suppliers, focusPage, pendingPage] = await Promise.all([
    listByKeysPaged(ctx, "Supplier", "supplierId", supplierIds),
    listPage(ctx, "PurchaseOrder", {
      filters: [
        `expectedDate:lt:${today}`,
        `status:in:${OPEN_PURCHASE_STATUSES.join(",")}`,
      ],
      // Most recently missed POs are the ones still affecting current supply.
      sorts: ["expectedDate:desc", "poNumber:asc"],
      limit: DELAYED_PO_COHORT_LIMIT,
    }),
    listPage(ctx, "PurchaseOrder", {
      filters: ["status:eq:pending_approval"],
      sorts: ["expectedDate:asc", "poNumber:asc"],
      limit: 30,
    }),
  ]);

  const supplierByKey = new Map(
    suppliers.map((supplier) => [supplier.primaryKey, supplier]),
  );
  const focusOrders = focusPage.items;

  const focusLines = await listByKeysPaged(
    ctx,
    "PurchaseOrderLine",
    "purchaseOrderId",
    focusOrders.map((purchaseOrder) => purchaseOrder.primaryKey),
    {
      sorts: ["purchaseOrderId:asc", "lineNumber:asc"],
    },
  );

  const lineMaterialIds = uniqueStrings(
    focusLines.map((line) => text(line.data.materialId)),
  );
  const [materials, inventory, bomComponents] = await Promise.all([
    listByKeysPaged(ctx, "Material", "materialId", lineMaterialIds),
    listByKeysPaged(ctx, "InventoryBalance", "materialId", lineMaterialIds, {
      sorts: ["materialId:asc", "warehouseId:asc"],
    }),
    listByKeysPaged(ctx, "BomComponent", "materialId", lineMaterialIds),
  ]);

  const materialByKey = new Map(
    materials.map((material) => [material.primaryKey, material]),
  );

  const bomIds = uniqueStrings(
    bomComponents.map((component) => text(component.data.bomId)),
  );
  const boms = await listByKeysPaged(ctx, "BillOfMaterial", "bomId", bomIds);
  const bomByKey = new Map(boms.map((bom) => [bom.primaryKey, bom]));

  const productIds = uniqueStrings(
    boms.map((bom) => text(bom.data.productId)),
  );
  const products = await listByKeysPaged(ctx, "Product", "productId", productIds);
  const productByKey = new Map(
    products.map((product) => [product.primaryKey, product]),
  );

  const [productionAgg, productionPage] =
    productIds.length > 0
      ? await Promise.all([
          aggregate(ctx, "ProductionOrder", {
            filters: [
              {
                property: "status",
                operator: "in",
                value: OPEN_PRODUCTION_STATUSES.join(","),
              },
              {
                property: "productId",
                operator: "in",
                value: productIds.join(","),
              },
            ],
            groupBy: ["productId"],
            metrics: [
              { function: "count", alias: "count" },
              { function: "sum", property: "plannedQuantity", alias: "planned" },
            ],
            limit: 1000,
          }),
          listPage(ctx, "ProductionOrder", {
            filters: [
              `status:in:${OPEN_PRODUCTION_STATUSES.join(",")}`,
              `productId:in:${productIds.join(",")}`,
            ],
            sorts: ["plannedEnd:asc", "orderNumber:asc"],
            limit: PRODUCTION_ORDER_SAMPLE_LIMIT,
          }),
        ])
      : [null, null];

  const openProductionByProduct = new Map<string, number>();
  const plannedQuantityByProduct = new Map<string, number>();
  let impactedProductionOrderCount = 0;
  for (const row of productionAgg?.rows ?? []) {
    const productId = text(row.group.productId);
    const count = metricValue(row.metrics.count);
    openProductionByProduct.set(productId, count);
    plannedQuantityByProduct.set(
      productId,
      metricValue(row.metrics.planned),
    );
    impactedProductionOrderCount += count;
  }

  const productionSample = productionPage?.items ?? [];
  const productionSampleTotal = productionPage?.total ?? 0;

  const salesOrderIds = uniqueStrings(
    productionSample.map((production) => text(production.data.salesOrderId)),
  );
  const salesOrders = await listByKeysPaged(
    ctx,
    "SalesOrder",
    "salesOrderId",
    salesOrderIds,
  );
  const salesOrderByKey = new Map(
    salesOrders.map((salesOrder) => [salesOrder.primaryKey, salesOrder]),
  );

  const customerIds = uniqueStrings(
    salesOrders.map((salesOrder) => text(salesOrder.data.customerId)),
  );
  const customers = await listByKeysPaged(ctx, "Customer", "customerId", customerIds);
  const customerByKey = new Map(
    customers.map((customer) => [customer.primaryKey, customer]),
  );

  const poByKey = new Map(
    focusOrders.map((purchaseOrder) => [purchaseOrder.primaryKey, purchaseOrder]),
  );

  // ---- Material gap and BOM reverse mapping -----------------------------
  const materialDelay = new Map<string, MaterialDelayInfo>();
  const linesByPo = groupBy(focusLines, (line) =>
    text(line.data.purchaseOrderId),
  );
  for (const line of focusLines) {
    const materialId = text(line.data.materialId);
    const poId = text(line.data.purchaseOrderId);
    const quantity = numberValue(line.data.quantity);
    const received = numberValue(line.data.receivedQuantity);
    const remaining = Math.max(0, quantity - received);
    const current = materialDelay.get(materialId);
    if (current) {
      current.remaining += remaining;
      current.poIds.add(poId);
    } else {
      materialDelay.set(materialId, {
        materialId,
        remaining,
        poIds: new Set([poId]),
      });
    }
  }

  const availableByMaterial = new Map<string, number>();
  for (const balance of inventory) {
    const materialId = text(balance.data.materialId);
    availableByMaterial.set(
      materialId,
      (availableByMaterial.get(materialId) ?? 0) +
        numberValue(balance.data.availableQuantity),
    );
  }

  const productIdsByMaterial = new Map<string, Set<string>>();
  const requiredByMaterial = new Map<string, number>();
  for (const component of bomComponents) {
    const materialId = text(component.data.materialId);
    const bom = bomByKey.get(text(component.data.bomId));
    const productId = bom ? text(bom.data.productId) : "";
    if (!materialId || !productId) {
      continue;
    }
    const current = productIdsByMaterial.get(materialId) ?? new Set<string>();
    current.add(productId);
    productIdsByMaterial.set(materialId, current);

    const plannedQuantity = plannedQuantityByProduct.get(productId) ?? 0;
    if (plannedQuantity > 0) {
      const scrapRate = numberValue(component.data.scrapRate);
      const required =
        quantityValue(component.data.quantity) *
        plannedQuantity *
        (1 + Math.max(0, scrapRate));
      requiredByMaterial.set(
        materialId,
        (requiredByMaterial.get(materialId) ?? 0) + required,
      );
    }
  }

  const gapByMaterial = new Map<string, MaterialGapInfo>();
  for (const [materialId, delay] of materialDelay) {
    const available = availableByMaterial.get(materialId) ?? 0;
    const required = requiredByMaterial.get(materialId) ?? 0;
    gapByMaterial.set(materialId, {
      materialId,
      required,
      available,
      incoming: delay.remaining,
      gap: Math.max(0, required - available),
      poIds: delay.poIds,
      productIds: productIdsByMaterial.get(materialId) ?? new Set<string>(),
      maxDelayDays: 0,
    });
  }

  const delayedByProduct = new Map<string, ProductDelayInfo>();
  const productsByPo = new Map<string, Set<string>>();
  const materialsByPo = new Map<string, Set<string>>();

  for (const line of focusLines) {
    const materialId = text(line.data.materialId);
    const poId = text(line.data.purchaseOrderId);
    const delayDays = orderDelayDays(poByKey.get(poId), today);
    const poMaterials = materialsByPo.get(poId) ?? new Set<string>();
    poMaterials.add(materialId);
    materialsByPo.set(poId, poMaterials);

    const gapInfo = gapByMaterial.get(materialId);
    if (gapInfo && delayDays > gapInfo.maxDelayDays) {
      gapInfo.maxDelayDays = delayDays;
    }

    for (const productId of productIdsByMaterial.get(materialId) ?? []) {
      const products = productsByPo.get(poId) ?? new Set<string>();
      products.add(productId);
      productsByPo.set(poId, products);

      const current = delayedByProduct.get(productId);
      if (current) {
        current.poIds.add(poId);
        current.materialIds.add(materialId);
        current.maxDelayDays = Math.max(current.maxDelayDays, delayDays);
      } else {
        delayedByProduct.set(productId, {
          poIds: new Set([poId]),
          materialIds: new Set([materialId]),
          maxDelayDays: delayDays,
        });
      }
    }
  }

  const productionByProduct = groupBy(productionSample, (production) =>
    text(production.data.productId),
  );
  const productionByKey = new Map(
    productionSample.map((production) => [production.primaryKey, production]),
  );

  // ---- Customer order impact (bounded production-order sample) -----------
  const salesImpact = new Map<
    string,
    {
      poIds: Set<string>;
      materialIds: Set<string>;
      productIds: Set<string>;
      productionOrderCount: number;
      maxDelayDays: number;
    }
  >();

  for (const production of productionSample) {
    const productId = text(production.data.productId);
    const delayInfo = delayedByProduct.get(productId);
    const salesOrderId = text(production.data.salesOrderId);
    if (!delayInfo || !salesOrderId) {
      continue;
    }
    const salesOrder = salesOrderByKey.get(salesOrderId);
    if (!salesOrder || !ACTIVE_SALES_STATUSES.has(text(salesOrder.data.status))) {
      continue;
    }
    const current = salesImpact.get(salesOrderId);
    if (current) {
      delayInfo.poIds.forEach((id) => current.poIds.add(id));
      delayInfo.materialIds.forEach((id) => current.materialIds.add(id));
      current.productIds.add(productId);
      current.productionOrderCount += 1;
      current.maxDelayDays = Math.max(current.maxDelayDays, delayInfo.maxDelayDays);
    } else {
      salesImpact.set(salesOrderId, {
        poIds: new Set(delayInfo.poIds),
        materialIds: new Set(delayInfo.materialIds),
        productIds: new Set([productId]),
        productionOrderCount: 1,
        maxDelayDays: delayInfo.maxDelayDays,
      });
    }
  }

  const customerOrders: SupplyCustomerOrderRow[] = [];
  for (const [salesOrderId, impact] of salesImpact) {
    const salesOrder = salesOrderByKey.get(salesOrderId);
    if (!salesOrder) {
      continue;
    }
    const requestedDate = text(salesOrder.data.requestedDate);
    const overdueDays =
      requestedDate && requestedDate < today
        ? dayDiff(today, requestedDate)
        : 0;
    const customerId = text(salesOrder.data.customerId);
    customerOrders.push({
      salesOrder,
      customer: customerByKey.get(customerId) ?? null,
      requestedDate,
      overdueDays,
      status: text(salesOrder.data.status),
      totalAmount: moneyAmount(salesOrder.data.totalAmount),
      delayedPoCount: impact.poIds.size,
      materialCount: impact.materialIds.size,
      productCount: impact.productIds.size,
      productionOrderCount: impact.productionOrderCount,
      maxDelayDays: impact.maxDelayDays,
      riskLevel: customerRiskLevel(overdueDays, impact.maxDelayDays),
    });
  }
  customerOrders.sort(compareCustomerOrders);

  // ---- Impact chain -----------------------------------------------------
  const chains: SupplyImpactChain[] = [];
  for (const purchaseOrder of focusOrders) {
    const poId = purchaseOrder.primaryKey;
    const poLines = linesByPo.get(poId) ?? [];
    const delayDays = orderDelayDays(purchaseOrder, today);
    const supplier = supplierByKey.get(text(purchaseOrder.data.supplierId)) ?? null;

    for (const line of poLines) {
      const materialId = text(line.data.materialId);
      const material = materialByKey.get(materialId);
      if (!material) {
        continue;
      }
      const gapQuantity = gapByMaterial.get(materialId)?.gap ?? 0;

      for (const productId of productIdsByMaterial.get(materialId) ?? []) {
        const product = productByKey.get(productId);
        if (!product) {
          continue;
        }
        const linkedProduction = (productionByProduct.get(productId) ?? []).slice(0, 2);
        if (linkedProduction.length === 0) {
          chains.push(
            buildChain({
              purchaseOrder,
              supplier,
              material,
              product,
              production: null,
              salesOrder: null,
              customer: null,
              delayDays,
              gapQuantity,
              today,
            }),
          );
          continue;
        }
        for (const production of linkedProduction) {
          const candidateSalesOrder =
            salesOrderByKey.get(text(production.data.salesOrderId)) ?? null;
          const salesOrder =
            candidateSalesOrder &&
            ACTIVE_SALES_STATUSES.has(text(candidateSalesOrder.data.status))
              ? candidateSalesOrder
              : null;
          const customer = salesOrder
            ? customerByKey.get(text(salesOrder.data.customerId)) ?? null
            : null;
          chains.push(
            buildChain({
              purchaseOrder,
              supplier,
              material,
              product,
              production,
              salesOrder,
              customer,
              delayDays,
              gapQuantity,
              today,
            }),
          );
        }
      }
    }
  }
  chains.sort(compareChains);

  // ---- Purchase order rows ---------------------------------------------
  const purchaseOrders: SupplyPurchaseOrderRow[] = [];
  for (const purchaseOrder of focusOrders) {
    const poId = purchaseOrder.primaryKey;
    const poLines = linesByPo.get(poId) ?? [];
    const materialIds = materialsByPo.get(poId) ?? new Set<string>();
    const linkedProducts = productsByPo.get(poId) ?? new Set<string>();
    const delayDays = orderDelayDays(purchaseOrder, today);
    const supplier =
      supplierByKey.get(text(purchaseOrder.data.supplierId)) ?? null;

    const linkedProductionIds = new Set<string>();
    for (const productId of linkedProducts) {
      for (const production of productionByProduct.get(productId) ?? []) {
        linkedProductionIds.add(production.primaryKey);
      }
    }
    const linkedSalesIds = new Set<string>();
    for (const productionId of linkedProductionIds) {
      const production = productionByKey.get(productionId);
      const salesOrderId = production ? text(production.data.salesOrderId) : "";
      const salesOrder = salesOrderId
        ? salesOrderByKey.get(salesOrderId)
        : undefined;
      if (
        salesOrder &&
        ACTIVE_SALES_STATUSES.has(text(salesOrder.data.status))
      ) {
        linkedSalesIds.add(salesOrderId);
      }
    }

    let remainingQuantity = 0;
    let gapMaterialCount = 0;
    for (const line of poLines) {
      remainingQuantity += Math.max(
        0,
        numberValue(line.data.quantity) - numberValue(line.data.receivedQuantity),
      );
    }
    for (const materialId of materialIds) {
      if ((gapByMaterial.get(materialId)?.gap ?? 0) > 0) {
        gapMaterialCount += 1;
      }
    }

    purchaseOrders.push({
      purchaseOrder,
      supplier,
      delayDays,
      status: text(purchaseOrder.data.status),
      expectedDate: text(purchaseOrder.data.expectedDate),
      totalAmount: moneyAmount(purchaseOrder.data.totalAmount),
      lineCount: poLines.length,
      materialCount: materialIds.size,
      remainingQuantity,
      gapMaterialCount,
      productCount: linkedProducts.size,
      productionOrderCount: linkedProductionIds.size,
      salesOrderCount: linkedSalesIds.size,
      riskLevel: purchaseRiskLevel(delayDays, gapMaterialCount),
    });
  }
  purchaseOrders.sort(comparePurchaseOrders);

  // ---- Supplier rows ----------------------------------------------------
  const focusBySupplier = groupBy(focusOrders, (purchaseOrder) =>
    text(purchaseOrder.data.supplierId),
  );
  const supplierRows: SupplySupplierRow[] = [];
  for (const supplierId of supplierIds) {
    const supplier = supplierByKey.get(supplierId);
    if (!supplier) {
      continue;
    }
    const supplierOrders = focusBySupplier.get(supplierId) ?? [];
    const supplierProducts = new Set<string>();
    const supplierProductionIds = new Set<string>();
    const supplierSalesIds = new Set<string>();
    let delayedValue = 0;
    let delayTotal = 0;
    let maxDelayDays = 0;

    for (const purchaseOrder of supplierOrders) {
      const delayDays = orderDelayDays(purchaseOrder, today);
      delayedValue += moneyAmount(purchaseOrder.data.totalAmount);
      delayTotal += delayDays;
      maxDelayDays = Math.max(maxDelayDays, delayDays);
      const poProducts = productsByPo.get(purchaseOrder.primaryKey) ?? new Set<string>();
      poProducts.forEach((productId) => supplierProducts.add(productId));
    }

    for (const productId of supplierProducts) {
      const productionOrders = productionByProduct.get(productId) ?? [];
      for (const production of productionOrders) {
        supplierProductionIds.add(production.primaryKey);
        const salesOrderId = text(production.data.salesOrderId);
        const salesOrder = salesOrderId
          ? salesOrderByKey.get(salesOrderId)
          : undefined;
        if (
          salesOrder &&
          ACTIVE_SALES_STATUSES.has(text(salesOrder.data.status))
        ) {
          supplierSalesIds.add(salesOrderId);
        }
      }
    }

    const topOrder =
      [...supplierOrders].sort(
        (a, b) =>
          orderDelayDays(b, today) - orderDelayDays(a, today) ||
          text(a.data.poNumber).localeCompare(text(b.data.poNumber)),
      )[0] ?? null;
    const impactedProductionOrderCount = [...supplierProducts].reduce(
      (total, productId) => total + (openProductionByProduct.get(productId) ?? 0),
      0,
    );
    const riskLevel = supplierRiskLevel({
      supplier,
      delayedPoCount: delayedBySupplier.get(supplierId) ?? 0,
      maxDelayDays,
      impactedSalesOrderCount: supplierSalesIds.size,
    });

    supplierRows.push({
      supplier,
      delayedPoCount: delayedBySupplier.get(supplierId) ?? 0,
      cohortDelayedPoCount: supplierOrders.length,
      maxDelayDays,
      avgDelayDays:
        supplierOrders.length > 0 ? delayTotal / supplierOrders.length : 0,
      delayedValue,
      impactedProductCount: supplierProducts.size,
      impactedProductionOrderCount,
      impactedSalesOrderCount: supplierSalesIds.size,
      riskLevel,
      topPurchaseOrder: topOrder ? refOf(topOrder) : null,
    });
  }
  supplierRows.sort(compareSuppliers);

  // ---- Material rows ----------------------------------------------------
  const materialRows: SupplyMaterialRow[] = [];
  for (const [materialId, gapInfo] of gapByMaterial) {
    const material = materialByKey.get(materialId);
    if (!material) {
      continue;
    }
    materialRows.push({
      material,
      delayedPoCount: gapInfo.poIds.size,
      requiredQuantity: gapInfo.required,
      availableQuantity: gapInfo.available,
      incomingQuantity: gapInfo.incoming,
      gapQuantity: gapInfo.gap,
      productCount: gapInfo.productIds.size,
      maxDelayDays: gapInfo.maxDelayDays,
      products: [...gapInfo.productIds]
        .map((productId) => productByKey.get(productId))
        .filter((product): product is ObjectEntry => Boolean(product))
        .map(refOf)
        .sort((a, b) => a.title.localeCompare(b.title, "zh-CN")),
    });
  }
  materialRows.sort(compareMaterials);

  // ---- Approval candidates ---------------------------------------------
  const approvalCandidates: SupplyActionCandidate[] = pendingPage.items
    .filter((purchaseOrder) => text(purchaseOrder.data.status) === "pending_approval")
    .slice(0, PENDING_APPROVAL_LIMIT)
    .map((purchaseOrder) => {
      const delayDays = orderDelayDays(purchaseOrder, today);
      const supplier =
        supplierByKey.get(text(purchaseOrder.data.supplierId)) ?? null;
      return {
        target: actionTargetOf(purchaseOrder),
        purchaseOrder,
        supplier: supplier ?? null,
        delayDays,
        detail:
          delayDays > 0
            ? `已延迟 ${delayDays} 天 · 预计到货 ${text(
                purchaseOrder.data.expectedDate,
              )}`
            : `预计到货 ${text(purchaseOrder.data.expectedDate) || "未设置"}`,
      };
    });

  const summary = buildSummary({
    today,
    focusOrders,
    delayedPoCount,
    delayedByStatus,
    pendingApprovalPoCount: statusCounts.get("pending_approval") ?? 0,
    delayedSupplierCount,
    suppliers,
    openProductionByProduct,
    impactedProductionOrderCount,
    productionSample,
    productionSampleTotal,
    customerOrders,
    materialRows,
    products,
  });

  return {
    summary,
    suppliers: supplierRows.slice(0, 12),
    purchaseOrders: purchaseOrders.slice(0, 20),
    materials: materialRows.slice(0, 12),
    chains: chains.slice(0, CHAIN_DISPLAY_LIMIT),
    chainCount: chains.length,
    customerOrders: customerOrders.slice(0, 15),
    approvalCandidates,
    warnings: uniqueStrings(ctx.warnings),
    missingTypes: SUPPLY_CHAIN_TYPES.filter((type) => !available.has(type)),
  };
}

function buildSummary(input: {
  today: string;
  focusOrders: ObjectEntry[];
  delayedPoCount: number;
  delayedByStatus: Map<string, number>;
  pendingApprovalPoCount: number;
  delayedSupplierCount: number;
  suppliers: ObjectEntry[];
  openProductionByProduct: Map<string, number>;
  impactedProductionOrderCount: number;
  productionSample: ObjectEntry[];
  productionSampleTotal: number;
  customerOrders: SupplyCustomerOrderRow[];
  materialRows: SupplyMaterialRow[];
  products: ObjectEntry[];
}): SupplyChainSummary {
  const delays = input.focusOrders.map((order) =>
    orderDelayDays(order, input.today),
  );
  const delayTotal = delays.reduce((total, value) => total + value, 0);
  const delayedPoValue = input.focusOrders.reduce(
    (total, order) => total + moneyAmount(order.data.totalAmount),
    0,
  );
  const atRiskSalesValue = input.customerOrders.reduce(
    (total, row) => total + row.totalAmount,
    0,
  );
  const impactedProducts = new Set<string>();
  for (const row of input.materialRows) {
    for (const product of row.products) {
      impactedProducts.add(product.primaryKey);
    }
  }
  for (const product of input.products) {
    if (input.openProductionByProduct.has(product.primaryKey)) {
      impactedProducts.add(product.primaryKey);
    }
  }

  return {
    delayedPoCount: input.delayedPoCount,
    delayedApprovedCount: input.delayedByStatus.get("approved") ?? 0,
    delayedPendingApprovalCount:
      input.delayedByStatus.get("pending_approval") ?? 0,
    pendingApprovalPoCount: input.pendingApprovalPoCount,
    delayedSupplierCount: input.delayedSupplierCount,
    highRiskSupplierCount: input.suppliers.filter(
      (supplier) => text(supplier.data.riskTier) === "high",
    ).length,
    supplierCount: input.suppliers.length,
    cohortPoCount: input.focusOrders.length,
    cohortPoTotal: input.delayedPoCount,
    cohortTruncated: input.delayedPoCount > input.focusOrders.length,
    maxDelayDays: delays.length > 0 ? Math.max(...delays) : 0,
    avgDelayDays: delays.length > 0 ? delayTotal / delays.length : 0,
    delayedPoValue,
    impactedMaterialCount: input.materialRows.length,
    gapMaterialCount: input.materialRows.filter((row) => row.gapQuantity > 0)
      .length,
    impactedProductCount: impactedProducts.size,
    impactedProductionOrderCount: input.impactedProductionOrderCount,
    sampledProductionOrderCount: input.productionSample.length,
    productionSampleTruncated:
      input.productionSampleTotal > input.productionSample.length,
    impactedSalesOrderCount: input.customerOrders.length,
    impactedCustomerCount: new Set(
      input.customerOrders.map((row) => text(row.salesOrder.data.customerId)),
    ).size,
    overdueCustomerOrderCount: input.customerOrders.filter(
      (row) => row.overdueDays > 0,
    ).length,
    atRiskSalesValue,
  };
}

function buildChain(input: {
  purchaseOrder: ObjectEntry;
  supplier: ObjectEntry | null;
  material: ObjectEntry;
  product: ObjectEntry;
  production: ObjectEntry | null;
  salesOrder: ObjectEntry | null;
  customer: ObjectEntry | null;
  delayDays: number;
  gapQuantity: number;
  today: string;
}): SupplyImpactChain {
  const requestedDate = input.salesOrder
    ? text(input.salesOrder.data.requestedDate)
    : "";
  const overdueDays =
    requestedDate && requestedDate < input.today
      ? dayDiff(input.today, requestedDate)
      : 0;
  const productionId = input.production?.primaryKey ?? "none";
  return {
    id: `${input.purchaseOrder.primaryKey}:${input.material.primaryKey}:${
      input.product.primaryKey
    }:${productionId}`,
    supplier: input.supplier ? refOf(input.supplier) : null,
    purchaseOrder: refOf(input.purchaseOrder),
    material: refOf(input.material),
    product: refOf(input.product),
    productionOrder: input.production ? refOf(input.production) : null,
    salesOrder: input.salesOrder ? refOf(input.salesOrder) : null,
    customer: input.customer ? refOf(input.customer) : null,
    delayDays: input.delayDays,
    gapQuantity: input.gapQuantity,
    productionStatus: input.production ? text(input.production.data.status) : "",
    productionPlannedEnd: input.production
      ? text(input.production.data.plannedEnd)
      : "",
    salesStatus: input.salesOrder ? text(input.salesOrder.data.status) : "",
    requestedDate,
    overdueDays,
    riskLevel: chainRiskLevel(
      input.delayDays,
      overdueDays,
      input.gapQuantity,
    ),
  };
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
  const limit = Math.min(options.limit ?? 200, 200);
  const fallback: ObjectListResponse = {
    items: [],
    total: 0,
    limit,
    offset: options.offset ?? 0,
  };
  if (!ctx.available.has(objectType)) {
    return fallback;
  }
  try {
    return await fetchObjectEntries(ctx.projectId, objectType, {
      ...options,
      limit,
    });
  } catch (error) {
    addWarning(ctx, `${objectType} 读取失败：${errorMessage(error)}`);
    return fallback;
  }
}

async function listPaged(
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
  const limit = Math.min(options.limit ?? 200, 200);
  const items: ObjectEntry[] = [];
  let offset = options.offset ?? 0;
  let total = 0;
  for (let pageIndex = 0; pageIndex < 20; pageIndex += 1) {
    const page = await listPage(ctx, objectType, {
      ...options,
      limit,
      offset,
    });
    total = page.total;
    items.push(...page.items);
    offset += page.items.length;
    if (page.items.length < limit || offset >= total) {
      break;
    }
  }
  return { items, total, limit, offset };
}

async function listByKeysPaged(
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
  if (uniqueKeys.length === 0 || !ctx.available.has(objectType)) {
    return [];
  }
  const chunks = chunkArray(uniqueKeys, 40);
  const pages = await Promise.all(
    chunks.map((chunk) =>
      listPaged(ctx, objectType, {
        ...options,
        filters: [
          ...(options.filters ?? []),
          `${property}:in:${chunk.join(",")}`,
        ],
      }),
    ),
  );
  return dedupeObjects(pages.flatMap((page) => page.items));
}

async function aggregate(
  ctx: LoadContext,
  objectType: string,
  body: {
    filters?: Array<{
      property: string;
      operator: "eq" | "neq" | "in" | "contains" | "gt" | "lt";
      value: string;
    }>;
    groupBy?: string[];
    metrics?: Array<{
      function: "count" | "sum" | "avg" | "min" | "max";
      property?: string | null;
      alias?: string | null;
    }>;
    limit?: number;
    offset?: number;
  },
): Promise<ObjectAggregateResponse | null> {
  if (!ctx.available.has(objectType)) {
    return null;
  }
  try {
    return await fetchObjectAggregate(ctx.projectId, objectType, body);
  } catch (error) {
    addWarning(ctx, `${objectType} 聚合读取失败：${errorMessage(error)}`);
    return null;
  }
}

function orderDelayDays(order: ObjectEntry | undefined, today: string): number {
  if (!order) {
    return 0;
  }
  const expectedDate = text(order.data.expectedDate);
  return expectedDate && expectedDate < today ? dayDiff(today, expectedDate) : 0;
}

function purchaseRiskLevel(
  delayDays: number,
  gapMaterialCount: number,
): SupplyRiskLevel {
  if (delayDays >= 60 || (delayDays >= 30 && gapMaterialCount > 0)) {
    return "critical";
  }
  if (delayDays >= 30 || gapMaterialCount > 0) {
    return "high";
  }
  if (delayDays >= 14) {
    return "medium";
  }
  return "low";
}

function chainRiskLevel(
  delayDays: number,
  overdueDays: number,
  gapQuantity: number,
): SupplyRiskLevel {
  if (
    delayDays >= 60 ||
    (overdueDays > 0 && gapQuantity > 0) ||
    (overdueDays >= 30 && delayDays >= 30)
  ) {
    return "critical";
  }
  if (delayDays >= 30 || overdueDays > 0 || gapQuantity > 0) {
    return "high";
  }
  if (delayDays >= 14) {
    return "medium";
  }
  return "low";
}

function customerRiskLevel(
  overdueDays: number,
  maxDelayDays: number,
): SupplyRiskLevel {
  if (overdueDays >= 30 || (overdueDays > 0 && maxDelayDays >= 60)) {
    return "critical";
  }
  if (overdueDays > 0 || maxDelayDays >= 30) {
    return "high";
  }
  if (maxDelayDays >= 14) {
    return "medium";
  }
  return "low";
}

function supplierRiskLevel(input: {
  supplier: ObjectEntry;
  delayedPoCount: number;
  maxDelayDays: number;
  impactedSalesOrderCount: number;
}): SupplyRiskLevel {
  const highTier = text(input.supplier.data.riskTier) === "high";
  if (highTier && (input.delayedPoCount >= 4 || input.maxDelayDays >= 30)) {
    return "critical";
  }
  if (
    highTier ||
    input.delayedPoCount >= 6 ||
    input.maxDelayDays >= 60 ||
    input.impactedSalesOrderCount >= 5
  ) {
    return "high";
  }
  if (
    input.delayedPoCount >= 3 ||
    input.maxDelayDays >= 14 ||
    input.impactedSalesOrderCount > 0
  ) {
    return "medium";
  }
  return "low";
}

function compareSuppliers(a: SupplySupplierRow, b: SupplySupplierRow): number {
  return (
    RISK_RANK[b.riskLevel] - RISK_RANK[a.riskLevel] ||
    b.delayedPoCount - a.delayedPoCount ||
    b.maxDelayDays - a.maxDelayDays ||
    supplierName(a.supplier).localeCompare(supplierName(b.supplier), "zh-CN")
  );
}

function comparePurchaseOrders(
  a: SupplyPurchaseOrderRow,
  b: SupplyPurchaseOrderRow,
): number {
  return (
    RISK_RANK[b.riskLevel] - RISK_RANK[a.riskLevel] ||
    b.delayDays - a.delayDays ||
    text(a.purchaseOrder.data.poNumber).localeCompare(
      text(b.purchaseOrder.data.poNumber),
    )
  );
}

function compareChains(a: SupplyImpactChain, b: SupplyImpactChain): number {
  return (
    RISK_RANK[b.riskLevel] - RISK_RANK[a.riskLevel] ||
    b.delayDays - a.delayDays ||
    b.overdueDays - a.overdueDays ||
    a.purchaseOrder.primaryKey.localeCompare(b.purchaseOrder.primaryKey) ||
    a.material.primaryKey.localeCompare(b.material.primaryKey)
  );
}

function compareCustomerOrders(
  a: SupplyCustomerOrderRow,
  b: SupplyCustomerOrderRow,
): number {
  return (
    RISK_RANK[b.riskLevel] - RISK_RANK[a.riskLevel] ||
    b.overdueDays - a.overdueDays ||
    b.maxDelayDays - a.maxDelayDays ||
    a.requestedDate.localeCompare(b.requestedDate) ||
    a.salesOrder.primaryKey.localeCompare(b.salesOrder.primaryKey)
  );
}

function compareMaterials(a: SupplyMaterialRow, b: SupplyMaterialRow): number {
  return (
    Number(b.gapQuantity > 0) - Number(a.gapQuantity > 0) ||
    b.gapQuantity - a.gapQuantity ||
    b.requiredQuantity - a.requiredQuantity ||
    b.maxDelayDays - a.maxDelayDays ||
    text(a.material.data.materialCode).localeCompare(
      text(b.material.data.materialCode),
    )
  );
}

function supplierName(supplier: ObjectEntry): string {
  return text(supplier.data.name) || supplier.title || supplier.primaryKey;
}

function refOf(object: ObjectEntry): SupplyChainRef {
  return {
    objectType: object.objectType,
    primaryKey: object.primaryKey,
    title: object.title || object.primaryKey,
  };
}

function actionTargetOf(object: ObjectEntry): ActionTarget {
  return {
    id: object.id,
    objectType: object.objectType,
    primaryKey: object.primaryKey,
    title: object.title,
    revision: object.revision,
  };
}

function emptyData(
  available: Set<string>,
  warnings: string[],
): SupplyChainRiskData {
  return {
    summary: {
      delayedPoCount: 0,
      delayedApprovedCount: 0,
      delayedPendingApprovalCount: 0,
      pendingApprovalPoCount: 0,
      delayedSupplierCount: 0,
      highRiskSupplierCount: 0,
      supplierCount: 0,
      cohortPoCount: 0,
      cohortPoTotal: 0,
      cohortTruncated: false,
      maxDelayDays: 0,
      avgDelayDays: 0,
      delayedPoValue: 0,
      impactedMaterialCount: 0,
      gapMaterialCount: 0,
      impactedProductCount: 0,
      impactedProductionOrderCount: 0,
      sampledProductionOrderCount: 0,
      productionSampleTruncated: false,
      impactedSalesOrderCount: 0,
      impactedCustomerCount: 0,
      overdueCustomerOrderCount: 0,
      atRiskSalesValue: 0,
    },
    suppliers: [],
    purchaseOrders: [],
    materials: [],
    chains: [],
    chainCount: 0,
    customerOrders: [],
    approvalCandidates: [],
    warnings,
    missingTypes: SUPPLY_CHAIN_TYPES.filter((type) => !available.has(type)),
  };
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

function chunkArray<T>(items: T[], size: number): T[][] {
  const chunks: T[][] = [];
  for (let index = 0; index < items.length; index += size) {
    chunks.push(items.slice(index, index + size));
  }
  return chunks;
}

function dedupeObjects(items: ObjectEntry[]): ObjectEntry[] {
  const seen = new Set<string>();
  return items.filter((item) => {
    const key = `${item.objectType}:${item.primaryKey}`;
    if (seen.has(key)) {
      return false;
    }
    seen.add(key);
    return true;
  });
}

function metricValue(value: unknown): number {
  return numberValue(value);
}

function moneyAmount(value: unknown): number {
  if (value && typeof value === "object") {
    const amount = (value as { amount?: unknown }).amount;
    return numberValue(amount);
  }
  return numberValue(value);
}

function quantityValue(value: unknown): number {
  if (value && typeof value === "object") {
    const quantity = (value as { value?: unknown }).value;
    return numberValue(quantity);
  }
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
