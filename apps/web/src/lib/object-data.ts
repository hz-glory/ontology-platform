import type { DataType, ObjectProperty, ObjectTypeIndex } from "@/lib/api";

export type SharedPropertyType = {
  apiName: string;
  displayName?: string;
  description?: string;
  dataType?: DataType;
};

export type FieldInputKind =
  | "text"
  | "integer"
  | "number"
  | "boolean"
  | "enum"
  | "date"
  | "timestamp"
  | "time"
  | "json";

export type ObjectField = {
  apiName: string;
  label: string;
  description?: string;
  required: boolean;
  unique: boolean;
  sensitive: boolean;
  classification?: string;
  dataType?: DataType;
  resolvedType?: DataType;
  inputKind: FieldInputKind;
  values: string[];
  formVisible: boolean;
  derived?: boolean;
  defaultValue?: unknown;
  group: "identity" | "business" | "restricted";
};

export type FilterValue = {
  property: string;
  operator: string;
  value: string;
};

export type SortValue = {
  property: string;
  direction: "asc" | "desc";
};

const OPERATOR_LABELS: Record<string, string> = {
  eq: "等于",
  neq: "不等于",
  in: "属于",
  contains: "包含",
  gt: "大于",
  gte: "大于等于",
  lt: "小于",
  lte: "小于等于",
};

export function resolveDataType(
  dataType: DataType | undefined,
  sharedTypes: SharedPropertyType[],
  depth = 0,
): DataType | undefined {
  if (!dataType || depth > 20) {
    return undefined;
  }
  if (dataType.type !== "shared") {
    return dataType;
  }
  const shared = sharedTypes.find(
    (candidate) => candidate.apiName === dataType.sharedPropertyType,
  );
  return resolveDataType(shared?.dataType, sharedTypes, depth + 1);
}

export function inputKindFor(dataType: DataType | undefined): FieldInputKind {
  switch (dataType?.type) {
    case "integer":
    case "long":
      return "integer";
    case "double":
    case "decimal":
      return "number";
    case "boolean":
      return "boolean";
    case "enum":
      return "enum";
    case "date":
      return "date";
    case "timestamp":
      return "timestamp";
    case "time":
      return "time";
    case "struct":
    case "array":
    case "objectSet":
    case "json":
    case "attachment":
    case "geopoint":
      return "json";
    default:
      return "text";
  }
}

function isRestricted(property: ObjectProperty): boolean {
  if (property.sensitive) {
    return true;
  }
  return ["confidential", "restricted", "secret"].includes(
    (property.classification ?? "").toLowerCase(),
  );
}

export function objectFields(
  objectType: ObjectTypeIndex,
  sharedTypes: SharedPropertyType[],
): ObjectField[] {
  return (objectType.config.properties ?? []).map((property) => {
    const resolvedType = resolveDataType(property.dataType, sharedTypes);
    const group =
      property.apiName === objectType.primaryKey ||
      property.apiName === objectType.titleKey
        ? "identity"
        : isRestricted(property)
          ? "restricted"
          : "business";
    return {
      apiName: property.apiName,
      label: property.displayName ?? property.apiName,
      description: property.description,
      required: Boolean(property.required),
      unique: Boolean(property.unique),
      sensitive: Boolean(property.sensitive),
      classification: property.classification,
      dataType: property.dataType,
      resolvedType,
      inputKind: inputKindFor(resolvedType),
      values: resolvedType?.values ?? [],
      formVisible: property.projections?.form !== false && !property.derived,
      derived: Boolean(property.derived),
      defaultValue: property.default,
      group,
    };
  });
}

export function groupObjectFields(
  fields: ObjectField[],
): Array<{ key: ObjectField["group"]; label: string; fields: ObjectField[] }> {
  const groups: Array<{ key: ObjectField["group"]; label: string }> = [
    { key: "identity", label: "标识属性" },
    { key: "business", label: "业务属性" },
    { key: "restricted", label: "受限属性" },
  ];
  return groups
    .map((group) => ({
      ...group,
      fields: fields.filter((field) => field.group === group.key),
    }))
    .filter((group) => group.fields.length > 0);
}

export function listColumnFields(
  objectType: ObjectTypeIndex,
  sharedTypes: SharedPropertyType[] = [],
): ObjectField[] {
  return (objectType.config.properties ?? [])
    .filter(
      (property) =>
        property.apiName !== objectType.primaryKey &&
        property.apiName !== objectType.titleKey,
    )
    .map((property) => {
      const resolvedType = resolveDataType(property.dataType, sharedTypes);
      return {
        apiName: property.apiName,
        label: property.displayName ?? property.apiName,
        description: property.description,
        required: Boolean(property.required),
        unique: Boolean(property.unique),
        sensitive: Boolean(property.sensitive),
        classification: property.classification,
        dataType: property.dataType,
        resolvedType,
        inputKind: inputKindFor(resolvedType),
        values: resolvedType?.values ?? [],
        formVisible: property.projections?.form !== false && !property.derived,
        derived: Boolean(property.derived),
        defaultValue: property.default,
        group: "business" as const,
      };
    });
}

export function defaultListColumns(fields: ObjectField[]): string[] {
  const simple = fields.filter((field) => field.inputKind !== "json");
  const complex = fields.filter((field) => field.inputKind === "json");
  return [...simple, ...complex].slice(0, 5).map((field) => field.apiName);
}

export function filterableFields(fields: ObjectField[]): ObjectField[] {
  return fields.filter((field) => field.inputKind !== "json" && !field.derived);
}

const SCALAR_ITEM_TYPES = new Set([
  "string",
  "enum",
  "integer",
  "long",
  "double",
  "decimal",
  "boolean",
  "date",
  "timestamp",
  "time",
]);

/** 标量数组字段（array + 标量 itemType），支持 eq/neq/in 过滤与分面（§9.55）。 */
export function isScalarArrayField(field: ObjectField): boolean {
  const type = field.resolvedType ?? field.dataType;
  if (type?.type !== "array") {
    return false;
  }
  const itemType = type.itemType?.type;
  return !!itemType && SCALAR_ITEM_TYPES.has(itemType);
}

const NUMERIC_INPUT_KINDS = new Set(["integer", "number"]);

/** 分面候选字段：枚举/布尔、数值（区间分面）、标量数组（§9.55）。 */
export function facetCandidateFields(fields: ObjectField[]): ObjectField[] {
  const rank = (field: ObjectField): number => {
    if (field.values.length > 0 || field.inputKind === "boolean") {
      return 0;
    }
    if (isScalarArrayField(field)) {
      return 1;
    }
    return 2;
  };
  return fields
    .filter(
      (field) =>
        !field.sensitive &&
        !field.derived &&
        (field.values.length > 0 ||
          field.inputKind === "boolean" ||
          NUMERIC_INPUT_KINDS.has(field.inputKind) ||
          isScalarArrayField(field)),
    )
    .map((field, index) => ({ field, index }))
    .sort((a, b) => rank(a.field) - rank(b.field) || a.index - b.index)
    .map((item) => item.field);
}

export function operatorsForField(field: ObjectField): Array<{
  value: string;
  label: string;
}> {
  let operators: string[];
  if (field.inputKind === "boolean") {
    operators = ["eq", "neq"];
  } else if (
    ["integer", "number", "date", "timestamp", "time"].includes(field.inputKind)
  ) {
    operators = ["eq", "neq", "in", "gt", "gte", "lt", "lte"];
  } else if (isScalarArrayField(field)) {
    operators = ["eq", "neq", "in"];
  } else {
    operators = ["eq", "neq", "in", "contains", "gt", "lt"];
  }
  return operators.map((value) => ({
    value,
    label: OPERATOR_LABELS[value] ?? value,
  }));
}

export function parseFilters(values: string[]): FilterValue[] {
  return values
    .map((raw) => raw.split(":", 3))
    .filter((parts) => parts.length === 3 && parts[0] && parts[1])
    .map(([property, operator, value]) => ({ property, operator, value }));
}

export function parseSorts(values: string[]): SortValue[] {
  return values
    .map((raw) => raw.split(":", 2))
    .filter(
      (parts) =>
        parts.length === 2 && parts[0] && (parts[1] === "asc" || parts[1] === "desc"),
    )
    .map(([property, direction]) => ({
      property,
      direction: direction as "asc" | "desc",
    }));
}

export function formatFilter(filter: FilterValue): string {
  return `${filter.property}:${filter.operator}:${filter.value}`;
}

export function formatSort(sort: SortValue): string {
  return `${sort.property}:${sort.direction}`;
}

export function formatObjectValue(value: unknown): string {
  if (value === null || value === undefined || value === "") {
    return "—";
  }
  if (typeof value === "boolean") {
    return value ? "是" : "否";
  }
  if (typeof value === "object") {
    const text = JSON.stringify(value);
    return text.length > 140 ? `${text.slice(0, 137)}…` : text;
  }
  return String(value);
}

export function riskTier(objectType: ObjectTypeIndex): string {
  return objectType.config.governance?.riskTier ?? "low";
}

export function canWriteObjectType(objectType: ObjectTypeIndex): boolean {
  return !["high", "critical"].includes(riskTier(objectType));
}

export function objectTypeLabel(objectType: ObjectTypeIndex): string {
  return objectType.config.displayName ?? objectType.apiName;
}

export function auditChangeSummary(
  before: Record<string, unknown> | null,
  after: Record<string, unknown> | null,
): string {
  if (!before) {
    return "创建对象";
  }
  if (!after) {
    return "归档对象";
  }
  const keys = new Set([...Object.keys(before), ...Object.keys(after)]);
  const changed = [...keys].filter(
    (key) => JSON.stringify(before[key]) !== JSON.stringify(after[key]),
  );
  if (changed.length === 0) {
    return "无字段变化";
  }
  const shown = changed.slice(0, 4).join(", ");
  return changed.length > 4 ? `${shown} 等 ${changed.length} 个字段` : shown;
}
