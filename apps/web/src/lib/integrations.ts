import type {
  DataType,
  Dataset,
  LinkMappingInput,
  LinkTypeIndex,
  ObjectMapping,
  ObjectMappingInput,
  ObjectTypeIndex,
  PropertyMappingInput,
} from "@/lib/api";

export type IntegrationActionContext = {
  tenant: string;
  project: string;
};

export type ActionFailure = {
  ok: false;
  code: string;
  message: string;
  details: unknown[];
  requestId?: string;
};

export type ActionResult<T> = { ok: true; data: T } | ActionFailure;

export type PropertyRow = {
  propertyName: string;
  displayName: string;
  dataType?: DataType;
  required: boolean;
  columnName: string;
  transformKind: string;
  enumMappingText: string;
  defaultValueText: string;
};

export type LinkRow = {
  linkType: string;
  displayName: string;
  fromProperty: string;
  toProperty: string;
  enabled: boolean;
};

export const TRANSFORM_KINDS = [
  { value: "", label: "直接映射" },
  { value: "trim", label: "trim" },
  { value: "upper", label: "upper" },
  { value: "lower", label: "lower" },
  { value: "integer", label: "integer" },
  { value: "decimal", label: "decimal" },
  { value: "boolean", label: "boolean" },
  { value: "date", label: "date" },
  { value: "timestamp", label: "timestamp" },
  { value: "time", label: "time" },
  { value: "json", label: "json" },
  { value: "enum", label: "enum 枚举" },
] as const;

export function propertyRowsFor(
  objectType: ObjectTypeIndex,
  dataset: Dataset | undefined,
  mapping?: ObjectMapping,
): PropertyRow[] {
  const existing = new Map(
    (mapping?.properties ?? []).map((item) => [item.propertyName, item]),
  );
  const columns = new Set((dataset?.columns ?? []).map((column) => column.name));
  return (objectType.config.properties ?? []).map((property) => {
    const current = existing.get(property.apiName);
    const transform = current?.transform ?? {};
    const kind = typeof transform.kind === "string" ? transform.kind : "";
    const enumMapping = transform.mapping;
    const defaultValue = current?.defaultValue;
    return {
      propertyName: property.apiName,
      displayName: property.displayName ?? property.apiName,
      dataType: property.dataType,
      required: Boolean(property.required),
      columnName:
        current?.columnName ??
        (columns.has(property.apiName) ? property.apiName : ""),
      transformKind: kind,
      enumMappingText:
        kind === "enum" && enumMapping && typeof enumMapping === "object"
          ? JSON.stringify(enumMapping, null, 2)
          : kind === "enum"
            ? "{}"
            : "",
      defaultValueText:
        defaultValue === undefined || defaultValue === null
          ? ""
          : typeof defaultValue === "string"
            ? defaultValue
            : JSON.stringify(defaultValue),
    };
  });
}

export function linkRowsFor(
  objectType: ObjectTypeIndex,
  linkTypes: LinkTypeIndex[],
  objectTypes: ObjectTypeIndex[],
  mapping?: ObjectMapping,
): LinkRow[] {
  const existing = new Map(
    (mapping?.links ?? []).map((item) => [item.linkType, item]),
  );
  const primaryKeys = new Map(
    objectTypes.map((item) => [item.apiName, item.primaryKey]),
  );
  return linkTypes
    .filter((link) => link.fromType === objectType.apiName)
    .map((link) => {
      const current = existing.get(link.apiName);
      return {
        linkType: link.apiName,
        displayName: link.config.displayName ?? link.apiName,
        fromProperty:
          current?.fromProperty ??
          link.config.foreignKey?.fromProperty ??
          objectType.primaryKey,
        toProperty:
          current?.toProperty ??
          link.config.foreignKey?.toProperty ??
          primaryKeys.get(link.toType) ??
          "",
        enabled: Boolean(current),
      };
    });
}

export function parseDefaultValue(text: string): unknown {
  const trimmed = text.trim();
  if (!trimmed) {
    return undefined;
  }
  try {
    return JSON.parse(trimmed);
  } catch {
    return trimmed;
  }
}

export function buildMappingInput(input: {
  objectType: ObjectTypeIndex;
  dataset: Dataset;
  existing?: ObjectMapping;
  mode: "full" | "incremental";
  keyColumn: string;
  watermarkColumn: string;
  tombstoneColumn: string;
  batchSize: number;
  conflictPolicy: string;
  schedule: "manual" | "hourly" | "daily";
  scheduleEnabled: boolean;
  propertyRows: PropertyRow[];
  linkRows: LinkRow[];
}): { ok: true; value: ObjectMappingInput } | { ok: false; message: string } {
  const properties: PropertyMappingInput[] = [];
  for (const row of input.propertyRows) {
    const hasDefault = row.defaultValueText.trim().length > 0;
    if (!row.columnName && !hasDefault) {
      continue;
    }
    const transform: Record<string, unknown> = {};
    if (row.transformKind === "enum") {
      let mapping: unknown;
      try {
        mapping = row.enumMappingText.trim()
          ? JSON.parse(row.enumMappingText)
          : {};
      } catch {
        return {
          ok: false,
          message: `属性 ${row.propertyName} 的枚举映射不是合法 JSON`,
        };
      }
      if (!mapping || typeof mapping !== "object" || Array.isArray(mapping)) {
        return {
          ok: false,
          message: `属性 ${row.propertyName} 的枚举映射必须是 JSON 对象`,
        };
      }
      transform.kind = "enum";
      transform.mapping = mapping;
    } else if (row.transformKind) {
      transform.kind = row.transformKind;
    }
    properties.push({
      propertyName: row.propertyName,
      columnName: row.columnName || null,
      transform,
      defaultValue: parseDefaultValue(row.defaultValueText),
    });
  }

  if (!input.keyColumn) {
    return { ok: false, message: "请为主键属性选择源列" };
  }

  const links: LinkMappingInput[] = input.linkRows
    .filter((row) => row.enabled)
    .map((row) => ({
      linkType: row.linkType,
      fromProperty: row.fromProperty,
      toProperty: row.toProperty || null,
    }));

  return {
    ok: true,
    value: {
      name: input.existing?.name ?? `${input.objectType.apiName} sync`,
      objectType: input.objectType.apiName,
      datasetId: input.dataset.id,
      mode: input.mode,
      keyColumn: input.keyColumn,
      watermarkColumn: input.watermarkColumn || null,
      tombstoneColumn: input.tombstoneColumn || null,
      batchSize: input.batchSize,
      conflictPolicy: input.conflictPolicy,
      schedule: input.schedule,
      scheduleEnabled: input.schedule === "manual" ? false : input.scheduleEnabled,
      properties,
      links,
    },
  };
}

export function formatSchedule(
  schedule: string,
  enabled: boolean,
): string {
  if (!enabled || schedule === "manual") {
    return "手动";
  }
  return schedule === "hourly" ? "每小时" : "每日";
}

export function formatStats(stats: Record<string, number> | undefined): string {
  if (!stats) {
    return "—";
  }
  return `读 ${stats.read ?? 0} · 新建 ${stats.created ?? 0} · 更新 ${
    stats.updated ?? 0
  } · 跳过 ${stats.skipped ?? 0} · 删除 ${stats.deleted ?? 0} · 错误 ${
    stats.errors ?? 0
  }`;
}
