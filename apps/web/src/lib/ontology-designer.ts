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

export type OntologySpec = {
  objectTypes?: ObjectTypeDefinition[];
  linkTypes?: unknown[];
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
