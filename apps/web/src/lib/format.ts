import type { DataType } from "@/lib/api";

const CARDINALITY_LABELS: Record<string, string> = {
  one_to_one: "一对一",
  one_to_many: "一对多",
  many_to_one: "多对一",
  many_to_many: "多对多",
};

const STATUS_LABELS: Record<string, string> = {
  published: "已发布",
  draft: "草稿",
  archived: "已归档",
  active: "启用",
  inactive: "停用",
  pending: "待执行",
  pending_approval: "待审批",
  queued: "排队中",
  running: "执行中",
  succeeded: "成功",
  partial: "部分成功",
  failed: "失败",
  approved: "已批准",
  rejected: "已拒绝",
  cancelled: "已取消",
};

export function formatDateTime(
  value?: string | null,
  timeZone: string = "UTC",
): string {
  if (!value) {
    return "—";
  }
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) {
    return value;
  }
  let zone = timeZone || "UTC";
  try {
    new Intl.DateTimeFormat("zh-CN", { timeZone: zone }).format(date);
  } catch {
    zone = "UTC";
  }
  const formatted = new Intl.DateTimeFormat("zh-CN", {
    dateStyle: "medium",
    timeStyle: "short",
    timeZone: zone,
  }).format(date);
  if (zone === "UTC") {
    return `${formatted} UTC`;
  }
  const zoneName = new Intl.DateTimeFormat("en-US", {
    timeZone: zone,
    timeZoneName: "short",
  })
    .formatToParts(date)
    .find((part) => part.type === "timeZoneName")?.value;
  return `${formatted} ${zoneName ?? zone}`;
}

export function formatCardinality(value?: string): string {
  if (!value) {
    return "未声明";
  }
  return CARDINALITY_LABELS[value] ?? value;
}

export function formatStatus(value?: string): string {
  if (!value) {
    return "未声明";
  }
  return STATUS_LABELS[value] ?? value;
}

export function formatDataType(dataType?: DataType): string {
  if (!dataType) {
    return "未声明";
  }
  if (dataType.type === "objectRef" && dataType.objectType) {
    return `对象引用 · ${dataType.objectType}`;
  }
  if (dataType.type === "shared" && dataType.sharedPropertyType) {
    return `共享属性 · ${dataType.sharedPropertyType}`;
  }
  if (dataType.type === "enum" && dataType.values?.length) {
    return `枚举 · ${dataType.values.join(" / ")}`;
  }
  return dataType.type;
}

export function formatChangeSummary(summary?: Record<string, unknown> | null): string {
  if (!summary) {
    return "—";
  }
  if (typeof summary.rollbackFromVersion === "number") {
    return `回滚自 v${summary.rollbackFromVersion}`;
  }

  const labels: Array<[string, string]> = [
    ["objectTypes", "对象"],
    ["linkTypes", "关系"],
    ["actionTypes", "动作"],
    ["sharedPropertyTypes", "共享属性"],
    ["interfaces", "接口"],
    ["queryTypes", "查询"],
  ];
  const parts: string[] = [];
  for (const [key, label] of labels) {
    const value = summary[key];
    if (typeof value === "number" && value > 0) {
      parts.push(`${label} +${value}`);
    }
  }
  if (parts.length > 0) {
    return parts.join(" · ");
  }

  const changes = summary.changes;
  if (Array.isArray(changes)) {
    const kindLabels: Record<string, string> = {
      ObjectType: "对象",
      LinkType: "关系",
      ActionType: "动作",
      SharedPropertyType: "共享属性",
      Interface: "接口",
      QueryType: "查询",
    };
    const verbLabels: Record<string, string> = {
      added: "+",
      removed: "−",
      changed: "~",
    };
    const grouped = new Map<string, number>();
    for (const change of changes) {
      if (!change || typeof change !== "object") {
        continue;
      }
      const record = change as { kind?: unknown; changeType?: unknown };
      const kind =
        typeof record.kind === "string" ? kindLabels[record.kind] ?? record.kind : "变更";
      const verb =
        typeof record.changeType === "string"
          ? verbLabels[record.changeType] ?? record.changeType
          : "";
      const key = `${kind} ${verb}`.trim();
      grouped.set(key, (grouped.get(key) ?? 0) + 1);
    }
    if (grouped.size > 0) {
      return [...grouped.entries()]
        .map(([key, count]) => `${key}${count}`)
        .join(" · ");
    }
  }

  return "—";
}
