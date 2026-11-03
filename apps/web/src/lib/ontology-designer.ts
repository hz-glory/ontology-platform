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

export type InterfacePropertyDefinition = ObjectPropertyDefinition;

export type InterfaceDefinition = {
  apiName: string;
  displayName: string;
  description?: string;
  properties: InterfacePropertyDefinition[];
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

export type PrincipalSetDefinition = {
  roles?: string[];
  groups?: string[];
  users?: string[];
  [key: string]: unknown;
};

export type ActionParameterDefinition = {
  name: string;
  displayName: string;
  description?: string;
  dataType: DataTypeDefinition;
  required?: boolean;
  multiple?: boolean;
  sensitive?: boolean;
  classification?: string;
  defaultFrom?: string;
  validation?: {
    engine?: string;
    expression?: string;
    message?: string;
    [key: string]: unknown;
  };
  form?: {
    hidden?: boolean;
    helpText?: string;
    placeholder?: string;
    [key: string]: unknown;
  };
  options?: unknown;
  default?: unknown;
  [key: string]: unknown;
};

export type ActionRuleDefinition = {
  type: string;
  [key: string]: unknown;
};

export type SubmissionCriterionDefinition = {
  engine: "cel" | "opa";
  expression?: string;
  policy?: string;
  query?: string;
  message: string;
  severity: "error" | "warning";
  [key: string]: unknown;
};

export type SideEffectDefinition = {
  type: "event" | "webhook" | "notification" | "postgres";
  topic?: string;
  url?: string;
  template?: string;
  connection?: string;
  operation?: "insert" | "update" | "upsert" | "call";
  schema?: string;
  table?: string;
  keys?: string[];
  values?: Record<string, unknown>;
  procedure?: string;
  arguments?: Record<string, unknown>;
  idempotencyColumn?: string;
  payload?: Record<string, unknown>;
  delivery: "outbox" | "at_least_once" | "exactly_once";
  idempotencyKey: string;
  retry?: {
    maxAttempts?: number;
    backoff?: string;
    [key: string]: unknown;
  };
  [key: string]: unknown;
};

export type ApprovalDefinition = {
  roles?: string[];
  groups?: string[];
  users?: string[];
  quorum?: number;
  timeout?: string;
  [key: string]: unknown;
};

export type AutonomyDefinition = {
  maxLevel?: string;
  requiresHumanApproval?: boolean;
  approval?: ApprovalDefinition;
  [key: string]: unknown;
};

export type GovernanceDefinition = {
  riskTier?: string;
  autonomy?: AutonomyDefinition;
  reversible?: boolean;
  compensation?: {
    action: string;
    window?: string;
    mode?: string;
    [key: string]: unknown;
  };
  budget?: {
    maxCostUsd?: number;
    maxDuration?: string;
    [key: string]: unknown;
  };
  dryRun?: boolean;
  [key: string]: unknown;
};

export type ActionTypeDefinition = {
  apiName: string;
  displayName: string;
  description?: string;
  status: string;
  parameters: ActionParameterDefinition[];
  rules: ActionRuleDefinition[];
  submissionCriteria?: SubmissionCriterionDefinition[];
  sideEffects?: SideEffectDefinition[];
  permissions: {
    execute: PrincipalSetDefinition;
    read?: PrincipalSetDefinition;
    write?: PrincipalSetDefinition;
    [key: string]: unknown;
  };
  governance?: GovernanceDefinition;
  execution?: unknown;
  projections?: unknown;
  audit?: unknown;
  [key: string]: unknown;
};

export type OntologySpec = {
  objectTypes?: ObjectTypeDefinition[];
  linkTypes?: LinkTypeDefinition[];
  actionTypes?: ActionTypeDefinition[];
  sharedPropertyTypes?: SharedPropertyTypeDefinition[];
  interfaces?: InterfaceDefinition[];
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

export const ACTION_RULE_TYPES = [
  "createObject",
  "modifyObject",
  "deleteObject",
  "createLink",
  "deleteLink",
  "function",
] as const;

export const RISK_TIERS = ["low", "medium", "high", "critical"] as const;

export const AUTONOMY_LEVELS = ["L0", "L1", "L2", "L3", "L4", "L5"] as const;

export const SIDE_EFFECT_TYPES = [
  "event",
  "webhook",
  "notification",
  "postgres",
] as const;

export const DELIVERY_MODES = ["outbox", "at_least_once", "exactly_once"] as const;

export const CRITERION_ENGINES = ["cel", "opa"] as const;

export const CRITERION_SEVERITIES = ["error", "warning"] as const;

export const PRINCIPAL_FIELDS = ["roles", "groups", "users"] as const;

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

export function getActionTypes(pack: OntologyPack): ActionTypeDefinition[] {
  const actionTypes = pack.spec?.actionTypes;
  return Array.isArray(actionTypes) ? actionTypes : [];
}

export function getInterfaces(pack: OntologyPack): InterfaceDefinition[] {
  const interfaces = pack.spec?.interfaces;
  return Array.isArray(interfaces) ? interfaces : [];
}

export function actionReferenceIssues(
  pack: OntologyPack,
  action: ActionTypeDefinition,
): string[] {
  const issues: string[] = [];
  const actionNames = new Set(getActionTypes(pack).map((item) => item.apiName));
  const objectNames = new Set(getObjectTypes(pack).map((item) => item.apiName));
  const linkNames = new Set(getLinkTypes(pack).map((item) => item.apiName));
  const sharedNames = new Set(
    getSharedPropertyTypes(pack).map((item) => item.apiName),
  );
  const parameterNames = new Set(action.parameters.map((item) => item.name));

  if (!action.displayName.trim()) {
    issues.push("display name 不能为空");
  }
  if (!action.permissions?.execute) {
    issues.push("permissions.execute 缺失");
  }
  if (action.governance?.compensation) {
    const compensationAction = action.governance.compensation.action;
    if (!compensationAction) {
      issues.push("compensation.action 不能为空");
    } else if (!actionNames.has(compensationAction)) {
      issues.push(`compensation.action ${compensationAction} 不存在`);
    }
  }

  for (const parameter of action.parameters) {
    if (!parameter.name) {
      issues.push("存在没有 name 的参数");
    }
    if (!parameter.displayName?.trim()) {
      issues.push(`参数 ${parameter.name || "—"} 缺少 display name`);
    }
    if (
      (parameter.dataType?.type === "objectRef" ||
        parameter.dataType?.type === "objectSet") &&
      !objectNames.has(parameter.dataType.objectType ?? "")
    ) {
      issues.push(
        `参数 ${parameter.name} 引用不存在的对象类型 ${parameter.dataType.objectType || "—"}`,
      );
    }
    if (
      parameter.dataType?.type === "shared" &&
      !sharedNames.has(parameter.dataType.sharedPropertyType ?? "")
    ) {
      issues.push(
        `参数 ${parameter.name} 引用不存在的共享属性 ${parameter.dataType.sharedPropertyType || "—"}`,
      );
    }
    if (parameter.dataType?.type === "enum" && (parameter.dataType.values?.length ?? 0) === 0) {
      issues.push(`enum 参数 ${parameter.name} 没有枚举值`);
    }
  }

  for (const rule of action.rules) {
    if (rule.type === "createObject") {
      if (!objectNames.has(String(rule.objectType ?? ""))) {
        issues.push(`createObject 规则引用不存在的对象 ${String(rule.objectType ?? "—")}`);
      }
      if (!hasEntries(rule.assignments)) {
        issues.push("createObject 规则至少需要一个 assignment");
      }
    }
    if (rule.type === "modifyObject" || rule.type === "deleteObject") {
      const referenced = parameterReference(rule.object);
      if (!referenced) {
        issues.push(`${rule.type} 规则的 object 必须形如 $parameter`);
      } else if (!parameterNames.has(referenced)) {
        issues.push(`${rule.type} 规则引用不存在的参数 $${referenced}`);
      }
      if (rule.type === "modifyObject" && !hasEntries(rule.assignments)) {
        issues.push("modifyObject 规则至少需要一个 assignment");
      }
    }
    if (rule.type === "createLink" || rule.type === "deleteLink") {
      if (!linkNames.has(String(rule.linkType ?? ""))) {
        issues.push(`${rule.type} 规则引用不存在的关系 ${String(rule.linkType ?? "—")}`);
      }
      if (!String(rule.from ?? "").trim() || !String(rule.to ?? "").trim()) {
        issues.push(`${rule.type} 规则需要 from/to 表达式`);
      }
    }
    if (rule.type === "function" && !String(rule.function ?? "").trim()) {
      issues.push("function 规则缺少 function 名称");
    }
  }

  for (const criterion of action.submissionCriteria ?? []) {
    if (!criterion.message?.trim()) {
      issues.push("submission criterion 缺少 message");
    }
    if (criterion.engine === "cel" && !criterion.expression?.trim()) {
      issues.push("CEL submission criterion 缺少 expression");
    }
    if (criterion.engine === "opa" && (!criterion.policy?.trim() || !criterion.query?.trim())) {
      issues.push("OPA submission criterion 缺少 policy/query");
    }
  }

  for (const effect of action.sideEffects ?? []) {
    if (!effect.delivery) {
      issues.push("side effect 缺少 delivery");
    }
    if (!effect.idempotencyKey?.trim()) {
      issues.push("side effect 缺少 idempotencyKey");
    }
    if (effect.type === "event" && !effect.topic?.trim()) {
      issues.push("event side effect 缺少 topic");
    }
    if (effect.type === "webhook" && !effect.url?.trim()) {
      issues.push("webhook side effect 缺少 url");
    }
    if (effect.type === "notification" && !effect.template?.trim()) {
      issues.push("notification side effect 缺少 template");
    }
  }

  return issues;
}

export function sharedPropertyReferenceIssues(
  pack: OntologyPack,
  shared: SharedPropertyTypeDefinition,
): string[] {
  const issues: string[] = [];
  if (!shared.displayName.trim()) {
    issues.push("display name 不能为空");
  }
  issues.push(
    ...dataTypeReferenceIssues(
      pack,
      shared.dataType,
      `shared ${shared.apiName || "—"}`,
    ),
  );
  return issues;
}

export function interfaceReferenceIssues(
  pack: OntologyPack,
  iface: InterfaceDefinition,
): string[] {
  const issues: string[] = [];
  if (!iface.displayName.trim()) {
    issues.push("display name 不能为空");
  }
  if (iface.properties.length === 0) {
    issues.push("接口至少需要一个属性");
  }
  const names = new Set<string>();
  for (const property of iface.properties) {
    if (!property.apiName) {
      issues.push("存在没有 apiName 的接口属性");
    } else if (names.has(property.apiName)) {
      issues.push(`接口属性 ${property.apiName} 重复`);
    } else {
      names.add(property.apiName);
    }
    if (!property.displayName?.trim()) {
      issues.push(`接口属性 ${property.apiName || "—"} 缺少 display name`);
    }
    issues.push(
      ...dataTypeReferenceIssues(
        pack,
        property.dataType,
        `interface ${iface.apiName || "—"}.${property.apiName || "—"}`,
      ),
    );
  }
  return issues;
}

function dataTypeReferenceIssues(
  pack: OntologyPack,
  dataType: DataTypeDefinition | undefined,
  where: string,
): string[] {
  if (!dataType) {
    return [`${where} 缺少 dataType`];
  }
  const issues: string[] = [];
  const objectNames = new Set(getObjectTypes(pack).map((item) => item.apiName));
  const sharedNames = new Set(
    getSharedPropertyTypes(pack).map((item) => item.apiName),
  );

  if (
    (dataType.type === "objectRef" || dataType.type === "objectSet") &&
    !objectNames.has(dataType.objectType ?? "")
  ) {
    issues.push(
      `${where} 引用不存在的对象类型 ${dataType.objectType || "—"}`,
    );
  }
  if (dataType.type === "shared" && !sharedNames.has(dataType.sharedPropertyType ?? "")) {
    issues.push(
      `${where} 引用不存在的共享属性 ${dataType.sharedPropertyType || "—"}`,
    );
  }
  if (dataType.type === "enum" && (dataType.values?.length ?? 0) === 0) {
    issues.push(`${where} 的 enum 没有枚举值`);
  }
  if (dataType.type === "array") {
    if (!dataType.itemType) {
      issues.push(`${where} 的 array 缺少 itemType`);
    } else {
      issues.push(
        ...dataTypeReferenceIssues(pack, dataType.itemType, `${where}.itemType`),
      );
    }
  }
  if (dataType.type === "struct") {
    const fields = dataType.fields ?? {};
    if (Object.keys(fields).length === 0) {
      issues.push(`${where} 的 struct 缺少 fields`);
    } else {
      for (const [name, fieldType] of Object.entries(fields)) {
        issues.push(
          ...dataTypeReferenceIssues(pack, fieldType, `${where}.${name}`),
        );
      }
    }
  }
  return issues;
}

function hasEntries(value: unknown): boolean {
  return typeof value === "object" && value !== null && Object.keys(value).length > 0;
}

function parameterReference(value: unknown): string | null {
  if (typeof value !== "string" || !value.startsWith("$")) {
    return null;
  }
  const match = value.slice(1).match(/^[A-Za-z_][A-Za-z0-9_]*/);
  return match?.[0] ?? null;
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
