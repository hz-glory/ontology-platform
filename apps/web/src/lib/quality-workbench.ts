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
import { demoToday, parseTimestamp, statusLabel } from "@/lib/order-360";

export type QualityLevel = "critical" | "high" | "medium" | "low";
export type QualitySliceDimension = "machine" | "shift" | "qualification" | "batch";
export type QualityHypothesisCategory =
  | "machine"
  | "shift"
  | "qualification"
  | "batch"
  | "defect"
  | "data";

export type QualityRef = {
  objectType: string;
  primaryKey: string;
  title: string;
};

export type QualityDefectCodeRow = {
  code: string;
  description: string;
  records: number;
  quantity: number;
  share: number;
};

export type QualitySeverityRow = {
  severity: string;
  records: number;
  quantity: number;
};

export type QualityResultRow = {
  result: string;
  count: number;
  defectCount: number;
  sampleCount: number;
  defectRate: number;
};

export type QualityTopDefect = {
  code: string;
  description: string;
  records: number;
  quantity: number;
};

export type QualitySlice = {
  key: string;
  label: string;
  detail: string;
  ref: QualityRef | null;
  status: string | null;
  inspections: number;
  nonconforming: number;
  failed: number;
  defectCount: number;
  sampleCount: number;
  defectQuantity: number;
  defectRate: number;
  nonconformanceRate: number;
  topDefect: QualityTopDefect | null;
};

export type QualityInspectionRow = {
  inspection: ObjectEntry;
  batch: ObjectEntry | null;
  workOrder: ObjectEntry | null;
  machine: ObjectEntry | null;
  operator: ObjectEntry | null;
  shift: ObjectEntry | null;
  qualification: ObjectEntry | null;
  qualificationLabel: string;
  qualificationDetail: string;
  defects: ObjectEntry[];
  defectQuantity: number;
};

export type QualityHypothesis = {
  id: string;
  level: QualityLevel;
  category: QualityHypothesisCategory;
  title: string;
  detail: string;
  evidence: string[];
  recommendation: string;
  ref: QualityRef | null;
};

export type QualityActionCandidate = {
  target: ActionTarget;
  title: string;
  detail: string;
};

export type QualitySummary = {
  inspections: number;
  pass: number;
  conditional: number;
  failed: number;
  nonconformanceRate: number;
  defectCount: number;
  sampleCount: number;
  defectRate: number;
  defectRecords: number;
  criticalDefects: number;
  quarantinedBatches: number;
  machinesAtRisk: number;
  cohortSize: number;
  cohortTotal: number;
  cohortTruncated: boolean;
};

export type QualityWorkbenchData = {
  summary: QualitySummary;
  resultRows: QualityResultRow[];
  defectCodes: QualityDefectCodeRow[];
  severityRows: QualitySeverityRow[];
  machineSlices: QualitySlice[];
  shiftSlices: QualitySlice[];
  qualificationSlices: QualitySlice[];
  batchSlices: QualitySlice[];
  recentNonconforming: QualityInspectionRow[];
  hypotheses: QualityHypothesis[];
  quarantineCandidates: QualityActionCandidate[];
  maintenanceCandidates: QualityActionCandidate[];
  warnings: string[];
  missingTypes: string[];
};

export const QUALITY_TYPES = [
  "QualityInspection",
  "Defect",
  "Batch",
  "WorkOrder",
  "ProductionReport",
  "Machine",
  "Employee",
  "Shift",
  "Certification",
  "Skill",
] as const;

export const QUALITY_COHORT_LIMIT = 300;

const LEVEL_RANK: Record<QualityLevel, number> = {
  critical: 4,
  high: 3,
  medium: 2,
  low: 1,
};

const NONCONFORMING_RESULTS = new Set(["fail", "conditional"]);
const INACTIVE_BATCH_STATUSES = new Set(["quarantined", "scrapped", "consumed"]);

type LoadContext = {
  projectId: string;
  available: Set<string>;
  warnings: string[];
};

type SliceAccumulator = {
  key: string;
  label: string;
  detail: string;
  ref: QualityRef | null;
  status: string | null;
  inspections: number;
  nonconforming: number;
  failed: number;
  defectCount: number;
  sampleCount: number;
  defectQuantity: number;
  defects: Map<string, QualityTopDefect>;
};

export async function loadQualityWorkbench(
  projectId: string,
  available: Set<string>,
): Promise<QualityWorkbenchData> {
  const ctx: LoadContext = { projectId, available, warnings: [] };
  const missingTypes = QUALITY_TYPES.filter((type) => !available.has(type));

  if (!available.has("QualityInspection")) {
    return emptyWorkbench(missingTypes, ctx.warnings);
  }

  const today = demoToday();
  const [resultAggregate, defectCodeAggregate, severityAggregate, batchAggregate] =
    await Promise.all([
      aggregate(ctx, "QualityInspection", {
        groupBy: ["result"],
        metrics: [
          { function: "count", alias: "count" },
          { function: "sum", property: "defectCount", alias: "defects" },
          { function: "sum", property: "sampleSize", alias: "samples" },
        ],
        limit: 20,
      }),
      aggregate(ctx, "Defect", {
        groupBy: ["defectCode"],
        metrics: [
          { function: "count", alias: "count" },
          { function: "sum", property: "quantity", alias: "quantity" },
        ],
        limit: 50,
      }),
      aggregate(ctx, "Defect", {
        groupBy: ["severity"],
        metrics: [
          { function: "count", alias: "count" },
          { function: "sum", property: "quantity", alias: "quantity" },
        ],
        limit: 20,
      }),
      aggregate(ctx, "Batch", {
        filters: [{ property: "status", operator: "eq", value: "quarantined" }],
        metrics: [{ function: "count", alias: "count" }],
        limit: 10,
      }),
    ]);

  const cohortPage = await listPage(ctx, "QualityInspection", {
    sorts: ["inspectedAt:desc"],
    limit: Math.min(QUALITY_COHORT_LIMIT, 200),
  });
  const inspections = [...cohortPage.items];
  if (
    inspections.length < QUALITY_COHORT_LIMIT &&
    cohortPage.total > inspections.length
  ) {
    const remaining = await listAll(ctx, "QualityInspection", {
      sorts: ["inspectedAt:desc"],
      limit: QUALITY_COHORT_LIMIT - inspections.length,
      offset: inspections.length,
    });
    inspections.push(...remaining);
  }

  const resultRows = buildResultRows(resultAggregate);
  let defectCodes = buildDefectCodeRows(defectCodeAggregate);
  const severityRows = buildSeverityRows(severityAggregate);
  const summary = buildSummary({
    resultRows,
    defectCodes,
    severityRows,
    cohortSize: inspections.length,
    cohortTotal: cohortPage.total,
    quarantinedBatches: metricNumber(batchAggregate?.rows[0]?.metrics.count),
    machinesAtRisk: 0,
  });

  if (inspections.length === 0) {
    return {
      ...emptyWorkbench(missingTypes, ctx.warnings),
      resultRows,
      defectCodes,
      severityRows,
      summary,
    };
  }

  const inspectionIds = inspections.map((inspection) => inspection.primaryKey);
  const batchIds = uniqueStrings(
    inspections.map((inspection) => text(inspection.data.batchId)),
  );
  const workOrderIds = uniqueStrings(
    inspections.map((inspection) => text(inspection.data.workOrderId)),
  );

  const [defects, batches, workOrders] = await Promise.all([
    listAllByKeys(ctx, "Defect", "qualityInspectionId", inspectionIds, {
      sorts: ["detectedAt:asc"],
      limit: 1500,
    }),
    listAllByKeys(ctx, "Batch", "batchId", batchIds, { limit: 500 }),
    listAllByKeys(ctx, "WorkOrder", "workOrderId", workOrderIds, { limit: 500 }),
  ]);
  defectCodes = buildDefectCodeRows(
    defectCodeAggregate,
    defectDescriptionMap(defects),
  );

  const reports = await listAllByKeys(
    ctx,
    "ProductionReport",
    "workOrderId",
    workOrderIds,
    { sorts: ["reportedAt:asc"], limit: 1000 },
  );

  const machineIds = uniqueStrings(
    reports.map((report) => text(report.data.machineId)),
  );
  const operatorIds = uniqueStrings(
    reports.map((report) => text(report.data.operatorId)),
  );

  const [machines, employees] = await Promise.all([
    listAllByKeys(ctx, "Machine", "machineId", machineIds, { limit: 100 }),
    listAllByKeys(ctx, "Employee", "employeeId", operatorIds, { limit: 500 }),
  ]);

  const shiftIds = uniqueStrings(
    employees.map((employee) => text(employee.data.shiftId)),
  );
  const certifications = await listAllByKeys(
    ctx,
    "Certification",
    "employeeId",
    operatorIds,
    { sorts: ["issuedAt:desc"], limit: 500 },
  );
  const skillIds = uniqueStrings(
    certifications.map((certification) => text(certification.data.skillId)),
  );
  const [shifts, skills] = await Promise.all([
    listAllByKeys(ctx, "Shift", "shiftId", shiftIds, { limit: 100 }),
    listAllByKeys(ctx, "Skill", "skillId", skillIds, { limit: 100 }),
  ]);

  const defectsByInspection = groupBy(defects, (defect) =>
    text(defect.data.qualityInspectionId),
  );
  const batchMap = mapBy(batches, (batch) => text(batch.data.batchId));
  const workOrderMap = mapBy(workOrders, (workOrder) =>
    text(workOrder.data.workOrderId),
  );
  const machineMap = mapBy(machines, (machine) => text(machine.data.machineId));
  const employeeMap = mapBy(employees, (employee) =>
    text(employee.data.employeeId),
  );
  const shiftMap = mapBy(shifts, (shift) => text(shift.data.shiftId));
  const skillMap = mapBy(skills, (skill) => text(skill.data.skillId));
  const certificationByEmployee = firstBy(certifications, (certification) =>
    text(certification.data.employeeId),
  );
  const firstReportByWorkOrder = firstBy(reports, (report) =>
    text(report.data.workOrderId),
  );

  const rows: QualityInspectionRow[] = inspections.map((inspection) => {
    const defectList = defectsByInspection.get(inspection.primaryKey) ?? [];
    const batch = batchMap.get(text(inspection.data.batchId)) ?? null;
    const workOrder = workOrderMap.get(text(inspection.data.workOrderId)) ?? null;
    const report = workOrder
      ? firstReportByWorkOrder.get(text(workOrder.data.workOrderId)) ?? null
      : null;
    const operator = report
      ? employeeMap.get(text(report.data.operatorId)) ?? null
      : null;
    const machine = report
      ? machineMap.get(text(report.data.machineId)) ?? null
      : null;
    const shift = operator
      ? shiftMap.get(text(operator.data.shiftId)) ?? null
      : null;
    const certification = operator
      ? certificationByEmployee.get(text(operator.data.employeeId)) ?? null
      : null;
    const skill = certification
      ? skillMap.get(text(certification.data.skillId)) ?? null
      : null;
    const qualificationLabel =
      (skill ? text(skill.data.name) || skill.title : certification?.title) ||
      "未认证";
    const qualificationDetail = certification
      ? `${certification.title}${isExpired(certification, today) ? " · 已过期" : ""}`
      : operator
        ? "该操作员没有资质记录"
        : "未关联操作员";

    return {
      inspection,
      batch,
      workOrder,
      machine,
      operator,
      shift,
      qualification: skill ?? certification,
      qualificationLabel,
      qualificationDetail,
      defects: defectList,
      defectQuantity: defectList.reduce(
        (total, defect) => total + numberValue(defect.data.quantity),
        0,
      ),
    };
  });

  const machineSlices = buildSlices(rows, "machine", (row) => {
    const machine = row.machine;
    if (!machine) {
      return {
        key: "machine:unlinked",
        label: "未关联设备",
        detail: "缺少生产报工或设备关联",
        ref: null,
      };
    }
    return {
      key: `machine:${machine.primaryKey}`,
      label: machine.title || machine.primaryKey,
      detail: `${machine.primaryKey} · ${statusLabel(
        text(machine.data.status),
      )}`,
      ref: refOf(machine),
    };
  });

  const shiftSlices = buildSlices(rows, "shift", (row) => {
    const shift = row.shift;
    if (!shift) {
      return {
        key: "shift:unlinked",
        label: "未关联班次",
        detail: "缺少操作员或班次指派",
        ref: null,
      };
    }
    return {
      key: `shift:${shift.primaryKey}`,
      label: shift.title || shift.primaryKey,
      detail: `${text(shift.data.name) || shift.title} · ${text(
        shift.data.startTime,
      )}-${text(shift.data.endTime)}`,
      ref: refOf(shift),
    };
  });

  const qualificationSlices = buildSlices(rows, "qualification", (row) => {
    const qualification = row.qualification;
    if (!qualification) {
      return {
        key: "qualification:uncertified",
        label: "未认证",
        detail: "操作员没有资质记录",
        ref: row.operator ? refOf(row.operator) : null,
      };
    }
    return {
      key: `qualification:${qualification.primaryKey}`,
      label: row.qualificationLabel,
      detail: row.qualificationDetail,
      ref: refOf(qualification),
    };
  });

  const batchSlices = buildSlices(rows, "batch", (row) => {
    const batch = row.batch;
    if (!batch) {
      return {
        key: "batch:unlinked",
        label: "未关联批次",
        detail: "检验没有批次号",
        ref: null,
      };
    }
    return {
      key: `batch:${batch.primaryKey}`,
      label: batch.title || batch.primaryKey,
      detail: `${batch.primaryKey} · ${statusLabel(text(batch.data.status))}${
        text(batch.data.quarantineReason)
          ? ` · ${text(batch.data.quarantineReason)}`
          : ""
      }`,
      ref: refOf(batch),
      status: text(batch.data.status),
    };
  });

  const hypotheses = buildHypotheses({
    rows,
    summary,
    machineSlices,
    shiftSlices,
    qualificationSlices,
    batchSlices,
    defectCodes,
  });
  const quarantineCandidates = buildQuarantineCandidates(rows);
  const maintenanceCandidates = buildMaintenanceCandidates(
    machineSlices,
    machineMap,
  );
  const machinesAtRisk = machineSlices.filter((slice) =>
    isAnomalousSlice(slice, summary, 2),
  ).length;

  return {
    summary: { ...summary, machinesAtRisk },
    resultRows,
    defectCodes,
    severityRows,
    machineSlices,
    shiftSlices,
    qualificationSlices,
    batchSlices,
    recentNonconforming: rows
      .filter((row) => NONCONFORMING_RESULTS.has(text(row.inspection.data.result)))
      .sort(
        (left, right) =>
          (parseTimestamp(text(right.inspection.data.inspectedAt)) ?? 0) -
          (parseTimestamp(text(left.inspection.data.inspectedAt)) ?? 0),
      )
      .slice(0, 12),
    hypotheses,
    quarantineCandidates,
    maintenanceCandidates,
    warnings: uniqueStrings(ctx.warnings),
    missingTypes,
  };
}

function buildSummary(input: {
  resultRows: QualityResultRow[];
  defectCodes: QualityDefectCodeRow[];
  severityRows: QualitySeverityRow[];
  cohortSize: number;
  cohortTotal: number;
  quarantinedBatches: number;
  machinesAtRisk: number;
}): QualitySummary {
  const byResult = new Map(input.resultRows.map((row) => [row.result, row]));
  const pass = byResult.get("pass")?.count ?? 0;
  const conditional = byResult.get("conditional")?.count ?? 0;
  const failed = byResult.get("fail")?.count ?? 0;
  const inspections = input.resultRows.reduce((total, row) => total + row.count, 0);
  const defectCount = input.resultRows.reduce(
    (total, row) => total + row.defectCount,
    0,
  );
  const sampleCount = input.resultRows.reduce(
    (total, row) => total + row.sampleCount,
    0,
  );
  const criticalDefects =
    input.severityRows.find((row) => row.severity === "critical")?.records ?? 0;

  return {
    inspections,
    pass,
    conditional,
    failed,
    nonconformanceRate:
      inspections > 0 ? (conditional + failed) / inspections : 0,
    defectCount,
    sampleCount,
    defectRate: sampleCount > 0 ? defectCount / sampleCount : 0,
    defectRecords: input.defectCodes.reduce((total, row) => total + row.records, 0),
    criticalDefects,
    quarantinedBatches: input.quarantinedBatches,
    machinesAtRisk: input.machinesAtRisk,
    cohortSize: input.cohortSize,
    cohortTotal: input.cohortTotal,
    cohortTruncated: input.cohortTotal > input.cohortSize,
  };
}

function buildResultRows(
  aggregate: ObjectAggregateResponse | null,
): QualityResultRow[] {
  return (aggregate?.rows ?? [])
    .map((row) => {
      const defectCount = metricNumber(row.metrics.defects);
      const sampleCount = metricNumber(row.metrics.samples);
      return {
        result: text(row.group.result),
        count: metricNumber(row.metrics.count),
        defectCount,
        sampleCount,
        defectRate: sampleCount > 0 ? defectCount / sampleCount : 0,
      };
    })
    .filter((row) => row.result !== "")
    .sort((left, right) => resultIndex(left.result) - resultIndex(right.result));
}

function buildDefectCodeRows(
  aggregate: ObjectAggregateResponse | null,
  descriptions?: Map<string, string>,
): QualityDefectCodeRow[] {
  const rows = (aggregate?.rows ?? [])
    .map((row) => ({
      code: text(row.group.defectCode),
      description: "",
      records: metricNumber(row.metrics.count),
      quantity: metricNumber(row.metrics.quantity),
      share: 0,
    }))
    .filter((row) => row.code !== "");
  const totalRecords = rows.reduce((total, row) => total + row.records, 0);
  const catalog = defectCatalog();
  return rows
    .map((row) => ({
      ...row,
      description:
        descriptions?.get(row.code) ?? catalog[row.code] ?? "",
      share: totalRecords > 0 ? row.records / totalRecords : 0,
    }))
    .sort(
      (left, right) =>
        right.quantity - left.quantity ||
        right.records - left.records ||
        left.code.localeCompare(right.code),
    );
}

function defectDescriptionMap(defects: ObjectEntry[]): Map<string, string> {
  const descriptions = new Map<string, string>();
  for (const defect of defects) {
    const code = text(defect.data.defectCode);
    const description = text(defect.data.description);
    if (code !== "" && description !== "" && !descriptions.has(code)) {
      descriptions.set(code, description);
    }
  }
  return descriptions;
}

function buildSeverityRows(
  aggregate: ObjectAggregateResponse | null,
): QualitySeverityRow[] {
  return (aggregate?.rows ?? [])
    .map((row) => ({
      severity: text(row.group.severity),
      records: metricNumber(row.metrics.count),
      quantity: metricNumber(row.metrics.quantity),
    }))
    .filter((row) => row.severity !== "")
    .sort(
      (left, right) =>
        severityIndex(left.severity) - severityIndex(right.severity),
    );
}

function buildSlices(
  rows: QualityInspectionRow[],
  dimension: QualitySliceDimension,
  describe: (row: QualityInspectionRow) => {
    key: string;
    label: string;
    detail: string;
    ref: QualityRef | null;
    status?: string | null;
  },
): QualitySlice[] {
  const accumulators = new Map<string, SliceAccumulator>();

  for (const row of rows) {
    const descriptor = describe(row);
    let accumulator = accumulators.get(descriptor.key);
    if (!accumulator) {
      accumulator = {
        key: descriptor.key,
        label: descriptor.label,
        detail: descriptor.detail,
        ref: descriptor.ref,
        status: descriptor.status ?? null,
        inspections: 0,
        nonconforming: 0,
        failed: 0,
        defectCount: 0,
        sampleCount: 0,
        defectQuantity: 0,
        defects: new Map(),
      };
      accumulators.set(descriptor.key, accumulator);
    }

    const result = text(row.inspection.data.result);
    accumulator.inspections += 1;
    accumulator.defectCount += numberValue(row.inspection.data.defectCount);
    accumulator.sampleCount += numberValue(row.inspection.data.sampleSize);
    accumulator.defectQuantity += row.defectQuantity;
    if (NONCONFORMING_RESULTS.has(result)) {
      accumulator.nonconforming += 1;
    }
    if (result === "fail") {
      accumulator.failed += 1;
    }

    for (const defect of row.defects) {
      const code = text(defect.data.defectCode) || "未知";
      const entry = accumulator.defects.get(code) ?? {
        code,
        description: text(defect.data.description),
        records: 0,
        quantity: 0,
      };
      entry.records += 1;
      entry.quantity += numberValue(defect.data.quantity);
      accumulator.defects.set(code, entry);
    }
  }

  return [...accumulators.values()]
    .map((accumulator) => ({
      key: accumulator.key,
      label: accumulator.label,
      detail: accumulator.detail,
      ref: accumulator.ref,
      status: accumulator.status,
      inspections: accumulator.inspections,
      nonconforming: accumulator.nonconforming,
      failed: accumulator.failed,
      defectCount: accumulator.defectCount,
      sampleCount: accumulator.sampleCount,
      defectQuantity: accumulator.defectQuantity,
      defectRate:
        accumulator.sampleCount > 0
          ? accumulator.defectCount / accumulator.sampleCount
          : 0,
      nonconformanceRate:
        accumulator.inspections > 0
          ? accumulator.nonconforming / accumulator.inspections
          : 0,
      topDefect:
        [...accumulator.defects.values()].sort(
          (left, right) =>
            right.quantity - left.quantity ||
            right.records - left.records ||
            left.code.localeCompare(right.code),
        )[0] ?? null,
    }))
    .sort(
      (left, right) =>
        right.defectQuantity - left.defectQuantity ||
        right.defectRate - left.defectRate ||
        right.inspections - left.inspections ||
        left.label.localeCompare(right.label),
    )
    .slice(0, dimension === "batch" ? 8 : 10);
}

function buildHypotheses(input: {
  rows: QualityInspectionRow[];
  summary: QualitySummary;
  machineSlices: QualitySlice[];
  shiftSlices: QualitySlice[];
  qualificationSlices: QualitySlice[];
  batchSlices: QualitySlice[];
  defectCodes: QualityDefectCodeRow[];
}): QualityHypothesis[] {
  const hypotheses: QualityHypothesis[] = [];
  const baselineRate = input.summary.defectRate;
  const cohortDefectQuantity = input.rows.reduce(
    (total, row) => total + row.defectQuantity,
    0,
  );

  const pushSliceHypothesis = (
    dimension: QualitySliceDimension,
    slices: QualitySlice[],
    options: {
      minInspections: number;
      recommendedAction: string;
      prefix: string;
      emphasis?: (slice: QualitySlice) => string[];
      levelBump?: (slice: QualitySlice) => boolean;
    },
  ) => {
    const candidate = pickAnomalousSlice(
      slices,
      baselineRate,
      options.minInspections,
    );
    if (!candidate) {
      return;
    }
    const ratio =
      baselineRate > 0 ? candidate.defectRate / baselineRate : Infinity;
    const level: QualityLevel =
      ratio >= 3 || (candidate.failed >= 3 && candidate.defectRate >= 0.05)
        ? options.levelBump?.(candidate)
          ? "critical"
          : "high"
        : ratio >= 2
          ? "medium"
          : "low";
    const share =
      cohortDefectQuantity > 0
        ? candidate.defectQuantity / cohortDefectQuantity
        : 0;
    const evidence = [
      `样本：${formatNumber(candidate.inspections)} 条检验 / ${formatNumber(
        candidate.sampleCount,
      )} 件`,
      `缺陷：${formatNumber(candidate.defectCount)} 件，占调查窗口 ${(
        share * 100
      ).toFixed(1)}%`,
      `非合格检验：${formatNumber(candidate.nonconforming)} 条（其中不合格 ${formatNumber(
        candidate.failed,
      )} 条）`,
    ];
    if (candidate.topDefect) {
      evidence.push(
        `主要缺陷：${candidate.topDefect.code} ${
          candidate.topDefect.description
        }（${formatNumber(candidate.topDefect.quantity)} 件 / ${formatNumber(
          candidate.topDefect.records,
        )} 条记录）`,
      );
    }
    evidence.push(...(options.emphasis?.(candidate) ?? []));

    hypotheses.push({
      id: `${dimension}-cluster:${candidate.key}`,
      level,
      category: dimension,
      title: `${options.prefix}聚集：${candidate.label}`,
      detail: `调查窗口内整体不良率 ${formatPercent(
        baselineRate,
      )}；${candidate.label} 为 ${formatPercent(
        candidate.defectRate,
      )}${Number.isFinite(ratio) ? `（${ratio.toFixed(1)} 倍）` : ""}，${
        candidate.detail
      }。`,
      evidence,
      recommendation: options.recommendedAction,
      ref: candidate.ref,
    });
  };

  pushSliceHypothesis("machine", input.machineSlices, {
    minInspections: 2,
    prefix: "设备",
    recommendedAction:
      "复核该设备的工艺参数、点检记录与近期维修工单；若设备处于故障/维护状态，优先安排纠正性维修。",
    emphasis: (slice) => {
      const detail = slice.detail.toLowerCase();
      const evidence: string[] = [];
      if (detail.includes("故障") || detail.includes("faulted")) {
        evidence.push("设备当前状态为故障，设备因素优先级最高。");
      } else if (
        detail.includes("维护") ||
        detail.includes("maintenance")
      ) {
        evidence.push("设备处于维护状态，需确认维护后首件确认是否完成。");
      }
      return evidence;
    },
    levelBump: (slice) =>
      slice.detail.includes("故障") || slice.detail.includes("faulted"),
  });

  pushSliceHypothesis("shift", input.shiftSlices, {
    minInspections: 3,
    prefix: "班次",
    recommendedAction:
      "对比不同班次的首件确认、换型记录与交接班记录，复核高缺陷班次的工艺纪律和人员配置。",
  });

  pushSliceHypothesis("qualification", input.qualificationSlices, {
    minInspections: 3,
    prefix: "资质",
    recommendedAction:
      "核对该资质组的人员持证、证书有效期与技能等级；对未认证或证书过期人员安排复训并限制关键工序上岗。",
    emphasis: (slice) => {
      const evidence: string[] = [];
      if (slice.label === "未认证") {
        evidence.push("该组操作员没有资质记录，属于明确的资质缺口。");
      } else if (slice.detail.includes("已过期")) {
        evidence.push("该组资质存在已过期证书。");
      }
      return evidence;
    },
    levelBump: (slice) =>
      slice.label === "未认证" || slice.detail.includes("已过期"),
  });

  const activeBatchCandidate = input.batchSlices.find(
    (slice) =>
      slice.failed > 0 &&
      slice.defectQuantity >= 2 &&
      !INACTIVE_BATCH_STATUSES.has(slice.status ?? ""),
  );
  const batchCandidate =
    activeBatchCandidate ??
    input.batchSlices.find(
      (slice) => slice.failed > 0 && slice.defectQuantity >= 2,
    );
  if (batchCandidate) {
    const alreadyContained = INACTIVE_BATCH_STATUSES.has(
      batchCandidate.status ?? "",
    );
    const share =
      cohortDefectQuantity > 0
        ? batchCandidate.defectQuantity / cohortDefectQuantity
        : 0;
    hypotheses.push({
      id: `batch-cluster:${batchCandidate.key}`,
      level: batchCandidate.failed >= 2 ? "high" : "medium",
      category: "batch",
      title: alreadyContained
        ? `批次异常（已隔离）：${batchCandidate.label}`
        : `批次集中性异常：${batchCandidate.label}`,
      detail: `批次 ${batchCandidate.label} 在 ${formatNumber(
        batchCandidate.inspections,
      )} 条检验中产生 ${formatNumber(
        batchCandidate.defectQuantity,
      )} 件缺陷（占窗口 ${(share * 100).toFixed(
        1,
      )}%），${batchCandidate.detail}。`,
      evidence: [
        `不合格检验：${formatNumber(batchCandidate.failed)} 条`,
        `缺陷数量：${formatNumber(batchCandidate.defectQuantity)} 件 / 样本 ${formatNumber(
          batchCandidate.sampleCount,
        )} 件`,
        ...(alreadyContained
          ? ["该批次已处于隔离/报废/消耗状态，重点转为追溯与范围确认。"]
          : []),
        ...(batchCandidate.topDefect
          ? [
              `主要缺陷：${batchCandidate.topDefect.code} ${batchCandidate.topDefect.description}`,
            ]
          : []),
      ],
      recommendation: alreadyContained
        ? "该批次已隔离；追溯同工单、同设备、同班次的其他批次，确认是否需要扩大隔离范围。"
        : "优先隔离该批次并冻结后续消耗；追溯同工单、同设备、同班次的其他批次，确认是否需要扩大隔离范围。",
      ref: batchCandidate.ref,
    });
  }

  const topDefect = input.defectCodes[0];
  if (topDefect && topDefect.records >= 3 && topDefect.share >= 0.25) {
    hypotheses.push({
      id: `defect-pattern:${topDefect.code}`,
      level: topDefect.records >= 20 ? "high" : "medium",
      category: "defect",
      title: `缺陷模式集中在 ${topDefect.code}`,
      detail: `${topDefect.code} ${
        topDefect.description || ""
      } 占全部缺陷记录的 ${(topDefect.share * 100).toFixed(
        1,
      )}%，累计 ${formatNumber(topDefect.quantity)} 件。`,
      evidence: [
        `缺陷记录：${formatNumber(topDefect.records)} 条`,
        `缺陷数量：${formatNumber(topDefect.quantity)} 件`,
        "该模式可用于缩小根因方向，但仍需结合设备、批次、班次和资质切片验证。",
      ],
      recommendation:
        "针对该缺陷代码建立专项检查表，优先复核对应工位的参数、来料批次、工装夹具与人员资质。",
      ref: null,
    });
  }

  if (input.summary.cohortTruncated) {
    hypotheses.push({
      id: "data-window",
      level: "low",
      category: "data",
      title: "调查窗口已截断",
      detail: `本次只分析最近 ${formatNumber(
        input.summary.cohortSize,
      )} 条检验，占全部 ${formatNumber(
        input.summary.cohortTotal,
      )} 条检验的一部分；切片结论代表最近窗口，不等同于全量历史。`,
      evidence: ["全量聚合指标来自对象聚合 API；切片与根因假设基于最近窗口。"],
      recommendation:
        "如需覆盖更长周期，可在后续版本增加时间范围筛选，或扩大调查窗口后重新计算。",
      ref: null,
    });
  }

  return hypotheses
    .sort(
      (left, right) =>
        LEVEL_RANK[right.level] - LEVEL_RANK[left.level] ||
        left.id.localeCompare(right.id),
    )
    .slice(0, 6);
}

function pickAnomalousSlice(
  slices: QualitySlice[],
  baselineRate: number,
  minInspections: number,
): QualitySlice | null {
  const candidates = slices
    .filter(
      (slice) =>
        slice.inspections >= minInspections &&
        slice.sampleCount > 0 &&
        slice.defectCount >= 2 &&
        slice.defectRate >= Math.max(baselineRate * 1.5, baselineRate + 0.01),
    )
    .sort(
      (left, right) =>
        right.defectRate - left.defectRate ||
        right.defectQuantity - left.defectQuantity,
    );
  return candidates[0] ?? null;
}

function isAnomalousSlice(
  slice: QualitySlice,
  summary: QualitySummary,
  minInspections: number,
): boolean {
  return (
    slice.inspections >= minInspections &&
    slice.sampleCount > 0 &&
    slice.defectCount >= 2 &&
    slice.defectRate >=
      Math.max(summary.defectRate * 1.5, summary.defectRate + 0.01)
  );
}

function buildQuarantineCandidates(
  rows: QualityInspectionRow[],
): QualityActionCandidate[] {
  const candidates = new Map<string, QualityActionCandidate & { quantity: number }>();
  for (const row of rows) {
    const batch = row.batch;
    if (!batch || text(row.inspection.data.result) !== "fail") {
      continue;
    }
    if (INACTIVE_BATCH_STATUSES.has(text(batch.data.status))) {
      continue;
    }
    if (row.defects.length === 0) {
      continue;
    }
    const existing = candidates.get(batch.primaryKey);
    const quantity = row.defectQuantity;
    if (existing) {
      existing.quantity += quantity;
      existing.detail = `${batch.primaryKey} · ${statusLabel(
        text(batch.data.status),
      )} · 累计 ${formatNumber(existing.quantity)} 件缺陷`;
      continue;
    }
    candidates.set(batch.primaryKey, {
      target: actionTargetOf(batch),
      title: batch.title || batch.primaryKey,
      detail: `${batch.primaryKey} · ${statusLabel(
        text(batch.data.status),
      )} · ${formatNumber(quantity)} 件缺陷`,
      quantity,
    });
  }

  return [...candidates.values()]
    .sort(
      (left, right) =>
        right.quantity - left.quantity || left.title.localeCompare(right.title),
    )
    .slice(0, 3);
}

function buildMaintenanceCandidates(
  slices: QualitySlice[],
  machineMap: Map<string, ObjectEntry>,
): QualityActionCandidate[] {
  return slices
    .filter((slice) => {
      const machine = machineMap.get(slice.key.replace(/^machine:/, ""));
      if (!machine || slice.defectQuantity === 0) {
        return false;
      }
      return !["retired"].includes(text(machine.data.status));
    })
    .sort(
      (left, right) =>
        right.defectRate - left.defectRate ||
        right.defectQuantity - left.defectQuantity,
    )
    .slice(0, 2)
    .map((slice) => {
      const machine = machineMap.get(slice.key.replace(/^machine:/, ""))!;
      return {
        target: actionTargetOf(machine),
        title: machine.title || machine.primaryKey,
        detail: `${machine.primaryKey} · ${statusLabel(
          text(machine.data.status),
        )} · 不良率 ${formatPercent(slice.defectRate)} · ${formatNumber(
          slice.defectQuantity,
        )} 件缺陷`,
      };
    });
}

function emptyWorkbench(
  missingTypes: string[],
  warnings: string[],
): QualityWorkbenchData {
  return {
    summary: {
      inspections: 0,
      pass: 0,
      conditional: 0,
      failed: 0,
      nonconformanceRate: 0,
      defectCount: 0,
      sampleCount: 0,
      defectRate: 0,
      defectRecords: 0,
      criticalDefects: 0,
      quarantinedBatches: 0,
      machinesAtRisk: 0,
      cohortSize: 0,
      cohortTotal: 0,
      cohortTruncated: false,
    },
    resultRows: [],
    defectCodes: [],
    severityRows: [],
    machineSlices: [],
    shiftSlices: [],
    qualificationSlices: [],
    batchSlices: [],
    recentNonconforming: [],
    hypotheses: [],
    quarantineCandidates: [],
    maintenanceCandidates: [],
    warnings: uniqueStrings(warnings),
    missingTypes,
  };
}

async function aggregate(
  ctx: LoadContext,
  objectType: string,
  body: Parameters<typeof fetchObjectAggregate>[2],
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
      limit: Math.min(options.limit ?? 200, 200),
    });
  } catch (error) {
    addWarning(ctx, `${objectType} 读取失败：${errorMessage(error)}`);
    return fallback;
  }
}

async function listAll(
  ctx: LoadContext,
  objectType: string,
  options: {
    query?: string;
    filters?: string[];
    sorts?: string[];
    limit: number;
    offset?: number;
  },
): Promise<ObjectEntry[]> {
  const items: ObjectEntry[] = [];
  let offset = options.offset ?? 0;
  const cap = options.limit;
  while (items.length < cap) {
    const page = await listPage(ctx, objectType, {
      ...options,
      limit: Math.min(200, cap - items.length),
      offset,
    });
    items.push(...page.items);
    if (page.items.length === 0 || offset + page.items.length >= page.total) {
      break;
    }
    offset += page.items.length;
  }
  return items.slice(0, cap);
}

async function listAllByKeys(
  ctx: LoadContext,
  objectType: string,
  property: string,
  keys: string[],
  options: {
    filters?: string[];
    sorts?: string[];
    limit?: number;
  } = {},
): Promise<ObjectEntry[]> {
  const uniqueKeys = uniqueStrings(keys);
  if (uniqueKeys.length === 0) {
    return [];
  }
  return listAll(ctx, objectType, {
    ...options,
    filters: [...(options.filters ?? []), `${property}:in:${uniqueKeys.join(",")}`],
    limit: options.limit ?? 1000,
  });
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

function refOf(object: ObjectEntry): QualityRef {
  return {
    objectType: object.objectType,
    primaryKey: object.primaryKey,
    title: object.title,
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

function isExpired(object: ObjectEntry, today: string): boolean {
  const expiresAt = text(object.data.expiresAt);
  return expiresAt !== "" && expiresAt < today;
}

function resultIndex(value: string): number {
  const order = ["pass", "conditional", "fail"];
  const index = order.indexOf(value);
  return index < 0 ? order.length : index;
}

function severityIndex(value: string): number {
  const order = ["critical", "major", "minor"];
  const index = order.indexOf(value);
  return index < 0 ? order.length : index;
}

function defectCatalog(): Record<string, string> {
  return {
    "D-DIM": "尺寸超出公差范围",
    "D-WELD": "焊缝存在气孔",
    "D-FIT": "装配间隙超差",
    "D-SURF": "表面划伤",
    "D-ELEC": "电气接线错误",
  };
}

function metricNumber(value: unknown): number {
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

function mapBy<T>(items: T[], key: (item: T) => string): Map<string, T> {
  const map = new Map<string, T>();
  for (const item of items) {
    const value = key(item);
    if (value !== "" && !map.has(value)) {
      map.set(value, item);
    }
  }
  return map;
}

function firstBy<T>(items: T[], key: (item: T) => string): Map<string, T> {
  const map = new Map<string, T>();
  for (const item of items) {
    const value = key(item);
    if (value !== "" && !map.has(value)) {
      map.set(value, item);
    }
  }
  return map;
}

function formatNumber(value: number): string {
  return value.toLocaleString("zh-CN", { maximumFractionDigits: 0 });
}

function formatPercent(value: number): string {
  return `${(value * 100).toFixed(1)}%`;
}
