import type { ValidationResult } from "@/lib/api";

export type JsonObject = Record<string, unknown>;

export type DataTypeDefinition = {
  type: string;
  objectType?: string;
  sharedPropertyType?: string;
  values?: string[];
  itemType?: DataTypeDefinition;
  fields?: Record<string, DataTypeDefinition>;
  precision?: number;
  scale?: number;
  format?: string;
  [key: string]: unknown;
};

export type ObjectPropertyDefinition = {
  apiName: string;
  displayName: string;
  description?: string;
  dataType: DataTypeDefinition;
  required?: boolean;
  unique?: boolean;
  sensitive?: boolean;
  classification?: string;
  default?: unknown;
  validation?: unknown;
  projections?: unknown;
  [key: string]: unknown;
};

export type ObjectTypeDefinition = {
  apiName: string;
  displayName: string;
  pluralDisplayName: string;
  description?: string;
  status: string;
  primaryKey: string;
  titleKey: string;
  properties: ObjectPropertyDefinition[];
  interfaces?: string[];
  backing?: unknown;
  projections?: unknown;
  governance?: unknown;
  [key: string]: unknown;
};

export type SharedPropertyTypeDefinition = {
  apiName: string;
  displayName: string;
  description?: string;
  dataType: DataTypeDefinition;
  [key: string]: unknown;
};

export type ForeignKeyDefinition = {
  fromProperty: string;
  toProperty: string;
};

export type JoinDefinition = {
  dataset: string;
  fromProperty: string;
  toProperty: string;
  fromColumn?: string;
  toColumn?: string;
};

export type LinkCardinality =
  | "one_to_one"
  | "one_to_many"
  | "many_to_one"
  | "many_to_many";

export type LinkTypeDefinition = {
  apiName: string;
  displayName: string;
  description?: string;
  status: string;
  from: string;
  to: string;
  cardinality: LinkCardinality;
  foreignKey?: ForeignKeyDefinition;
  join?: JoinDefinition;
  projections?: unknown;
  [key: string]: unknown;
};

export type OntologySpec = {
  objectTypes?: ObjectTypeDefinition[];
  linkTypes?: LinkTypeDefinition[];
  actionTypes?: unknown[];
  sharedPropertyTypes?: SharedPropertyTypeDefinition[];
  interfaces?: unknown[];
  [key: string]: unknown;
};

export type OntologyPack = {
  apiVersion?: string;
  kind?: string;
  metadata?: JsonObject;
  spec: OntologySpec;
  [key: string]: unknown;
};

export type DesignerIntent = "save" | "publish" | "reload";

export type PackRequest = {
  tenant: string;
  project: string;
  revision: number;
  pack: Record<string, unknown>;
};

export type ReloadPackRequest = {
  tenant: string;
  project: string;
};

export type PackActionResult = {
  ok: boolean;
  intent: DesignerIntent;
  message: string;
  code?: string;
  requestId?: string;
  details?: unknown[];
  status?: number;
  revision?: number;
  version?: number;
  updatedAt?: string;
  pack?: Record<string, unknown>;
  validation?: ValidationResult;
  publishedVersion?: number;
  saved?: boolean;
  conflict?: boolean;
  emptyDraft?: boolean;
};

export const OBJECT_STATUSES = ["active", "experimental", "endorsed", "deprecated"] as const;

export const CLASSIFICATIONS = [
  "public",
  "internal",
  "confidential",
  "restricted",
] as const;

export const LINK_CARDINALITIES = [
  "one_to_one",
  "one_to_many",
  "many_to_one",
  "many_to_many",
] as const;

export const CARDINALITY_LABELS: Record<LinkCardinality, string> = {
  one_to_one: "1 : 1",
  one_to_many: "1 : N",
  many_to_one: "N : 1",
  many_to_many: "N : N",
};

export const DATA_TYPE_OPTIONS = [
  "string",
  "integer",
  "long",
  "double",
  "decimal",
  "boolean",
  "date",
  "timestamp",
  "time",
  "duration",
  "json",
  "geopoint",
  "attachment",
  "objectRef",
  "objectSet",
  "enum",
  "array",
  "struct",
  "shared",
] as const;

export function clonePack(pack: OntologyPack): OntologyPack {
  return JSON.parse(JSON.stringify(pack)) as OntologyPack;
}

export function getObjectTypes(pack: OntologyPack): ObjectTypeDefinition[] {
  const objectTypes = pack.spec?.objectTypes;
  return Array.isArray(objectTypes) ? objectTypes : [];
}

export function getLinkTypes(pack: OntologyPack): LinkTypeDefinition[] {
  const linkTypes = pack.spec?.linkTypes;
  return Array.isArray(linkTypes) ? linkTypes : [];
}

export function getObjectType(
  pack: OntologyPack,
  apiName: string,
): ObjectTypeDefinition | undefined {
  return getObjectTypes(pack).find((item) => item.apiName === apiName);
}

export function linkReferenceIssues(pack: OntologyPack, link: LinkTypeDefinition): string[] {
  const issues: string[] = [];
  const fromObject = getObjectType(pack, link.from);
  const toObject = getObjectType(pack, link.to);

  if (!fromObject) {
    issues.push(`from 对象 ${link.from || "—"} 不存在`);
  }
  if (!toObject) {
    issues.push(`to 对象 ${link.to || "—"} 不存在`);
  }
  if (!link.displayName.trim()) {
    issues.push("display name 不能为空");
  }

  if (link.cardinality === "many_to_many") {
    if (!link.join) {
      issues.push("many_to_many 关系必须配置 join");
      return issues;
    }
    if (!link.join.dataset.trim()) {
      issues.push("join.dataset 不能为空");
    }
    if (
      fromObject &&
      !fromObject.properties.some((item) => item.apiName === link.join?.fromProperty)
    ) {
      issues.push(`join.fromProperty ${link.join.fromProperty || "—"} 不在 ${link.from} 上`);
    }
    if (
      toObject &&
      !toObject.properties.some((item) => item.apiName === link.join?.toProperty)
    ) {
      issues.push(`join.toProperty ${link.join.toProperty || "—"} 不在 ${link.to} 上`);
    }
    return issues;
  }

  if (!link.foreignKey) {
    issues.push(`${link.cardinality} 关系必须配置 foreignKey`);
    return issues;
  }
  if (
    fromObject &&
    !fromObject.properties.some(
      (item) => item.apiName === link.foreignKey?.fromProperty,
    )
  ) {
    issues.push(
      `foreignKey.fromProperty ${link.foreignKey.fromProperty || "—"} 不在 ${link.from} 上`,
    );
  }
  if (
    toObject &&
    !toObject.properties.some(
      (item) => item.apiName === link.foreignKey?.toProperty,
    )
  ) {
    issues.push(
      `foreignKey.toProperty ${link.foreignKey.toProperty || "—"} 不在 ${link.to} 上`,
    );
  }

  return issues;
}

export function getSharedPropertyTypes(pack: OntologyPack): SharedPropertyTypeDefinition[] {
  const shared = pack.spec?.sharedPropertyTypes;
  return Array.isArray(shared) ? shared : [];
}

export function uniqueTypeName(base: string, existing: string[]): string {
  let name = base;
  let index = 2;
  while (existing.includes(name)) {
    name = `${base}${index}`;
    index += 1;
  }
  return name;
}

export function uniquePropertyName(existing: string[]): string {
  let index = existing.length + 1;
  let name = `property${index}`;
  while (existing.includes(name)) {
    index += 1;
    name = `property${index}`;
  }
  return name;
}

export function dataTypeSummary(dataType: DataTypeDefinition): string {
  if (!dataType) {
    return "—";
  }
  if (dataType.type === "objectRef" || dataType.type === "objectSet") {
    return `${dataType.type}<${dataType.objectType ?? "?"}>`;
  }
  if (dataType.type === "shared") {
    return `shared<${dataType.sharedPropertyType ?? "?"}>`;
  }
  if (dataType.type === "enum") {
    return `enum(${dataType.values?.length ?? 0})`;
  }
  if (dataType.type === "array") {
    return `array<${dataType.itemType?.type ?? "?"}>`;
  }
  return dataType.type;
}
