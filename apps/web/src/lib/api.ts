export type ApiHealth = {
  status: "ok" | "error" | "unreachable";
  service?: string;
  version?: string;
  environment?: string;
  checks?: Record<string, string>;
  error?: string;
};

export type ApiErrorPayload = {
  code: string;
  message: string;
  details?: unknown[];
  requestId?: string;
  hint?: string;
};

type ApiErrorEnvelope = {
  error: ApiErrorPayload;
};

export class ApiRequestError extends Error {
  readonly status: number;
  readonly code: string;
  readonly requestId?: string;
  readonly details: unknown[];

  constructor(
    message: string,
    options: {
      status: number;
      code: string;
      requestId?: string;
      details?: unknown[];
    },
  ) {
    super(message);
    this.name = "ApiRequestError";
    this.status = options.status;
    this.code = options.code;
    this.requestId = options.requestId;
    this.details = options.details ?? [];
  }
}

export function isApiError(error: unknown, code?: string): error is ApiRequestError {
  return error instanceof ApiRequestError && (code === undefined || error.code === code);
}

export function apiBaseUrl(): string {
  return (
    process.env.API_INTERNAL_URL ??
    process.env.NEXT_PUBLIC_API_URL ??
    "http://localhost:8000"
  );
}

export function apiPublicBaseUrl(): string {
  return process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";
}

export type DevTenant = {
  id: string;
  slug: string;
  name: string;
  timezone: string;
  locale: string;
};

export type DevProject = {
  id: string;
  slug: string;
  name: string;
};

export type DevContext = {
  mode: "dev";
  tenant: DevTenant;
  project: DevProject;
};

export type DataType = {
  type: string;
  objectType?: string;
  sharedPropertyType?: string;
  values?: string[];
  fields?: Record<string, DataType>;
  itemType?: DataType;
  precision?: number;
  scale?: number;
  format?: string;
};

export type ObjectProperty = {
  apiName: string;
  displayName?: string;
  description?: string;
  dataType?: DataType;
  required?: boolean;
  unique?: boolean;
  sensitive?: boolean;
  classification?: string;
  default?: unknown;
  valueType?: string;
  valueFormatting?: string;
  editOnly?: boolean;
  conditionalFormatting?: Array<{ when: string; tone: string }>;
  _valueTypeConfig?: {
    apiName?: string;
    baseType?: string;
    unit?: string;
    precision?: number;
    scale?: number;
    minimum?: number;
    maximum?: number;
    displayFormat?: string;
  };
  derived?: {
    language?: string;
    expression?: string;
    materialized?: boolean;
  };
  projections?: {
    form?: boolean;
    [key: string]: unknown;
  };
};

export type FulfillmentRiskInvestigation = {
  salesOrder: ObjectEntry | null;
  customer: ObjectEntry | null;
  lines: ObjectEntry[];
  productionOrders: ObjectEntry[];
  workOrders: ObjectEntry[];
  batches: ObjectEntry[];
  inspections: ObjectEntry[];
  defects: ObjectEntry[];
  fulfillment: Record<string, unknown> | null;
  risk: ObjectEntry | null;
  timeline: Array<Record<string, unknown>>;
  actions: Array<Record<string, unknown>>;
  audits: Array<Record<string, unknown>>;
  checklist: Array<{ step: string; label: string; done: boolean }>;
  closurePct: number;
};

export async function fetchFulfillmentRiskInvestigation(
  projectId: string,
  salesOrder: string,
): Promise<FulfillmentRiskInvestigation> {
  return requestJson<FulfillmentRiskInvestigation>(
    `/api/v1/projects/${encodeURIComponent(projectId)}/fulfillment-risks/investigate?salesOrder=${encodeURIComponent(salesOrder)}`,
  );
}

export async function fetchFulfillmentRisks(projectId: string): Promise<ObjectEntry[]> {
  const payload = await requestJson<{ items: ObjectEntry[] }>(
    `/api/v1/projects/${encodeURIComponent(projectId)}/fulfillment-risks`,
  );
  return payload.items ?? [];
}

export type EquipmentRiskInvestigation = {
  machine: ObjectEntry | null;
  risk: ObjectEntry | null;
  downtime: ObjectEntry[];
  maintenance: ObjectEntry[];
  reports: ObjectEntry[];
  maintenanceOrder: ObjectEntry | null;
  oee: Record<string, unknown> | null;
  timeline: Array<Record<string, unknown>>;
  actions: Array<Record<string, unknown>>;
  audits: Array<Record<string, unknown>>;
  checklist: Array<{ step: string; label: string; done: boolean }>;
  closurePct: number;
};

export async function fetchEquipmentRiskInvestigation(
  projectId: string,
  machine: string,
): Promise<EquipmentRiskInvestigation> {
  return requestJson<EquipmentRiskInvestigation>(
    `/api/v1/projects/${encodeURIComponent(projectId)}/equipment-risks/investigate?machine=${encodeURIComponent(machine)}`,
  );
}

export async function fetchEquipmentRisks(projectId: string): Promise<ObjectEntry[]> {
  const payload = await requestJson<{ items: ObjectEntry[] }>(
    `/api/v1/projects/${encodeURIComponent(projectId)}/equipment-risks`,
  );
  return payload.items ?? [];
}

export type SupplyRiskInvestigation = {
  purchaseOrder: ObjectEntry | null;
  supplier: ObjectEntry | null;
  lines: ObjectEntry[];
  materials: ObjectEntry[];
  inventory: ObjectEntry[];
  products: ObjectEntry[];
  productionOrders: ObjectEntry[];
  salesOrders: ObjectEntry[];
  scorecard: Record<string, unknown> | null;
  incident: ObjectEntry | null;
  delayDays: number;
  timeline: Array<Record<string, unknown>>;
  actions: Array<Record<string, unknown>>;
  audits: Array<Record<string, unknown>>;
  checklist: Array<{ step: string; label: string; done: boolean }>;
  closurePct: number;
};

export async function fetchSupplyRiskInvestigation(
  projectId: string,
  purchaseOrder: string,
): Promise<SupplyRiskInvestigation> {
  return requestJson<SupplyRiskInvestigation>(
    `/api/v1/projects/${encodeURIComponent(projectId)}/supply-risk-incidents/investigate?purchaseOrder=${encodeURIComponent(purchaseOrder)}`,
  );
}

export async function fetchSupplyRiskIncidents(projectId: string): Promise<ObjectEntry[]> {
  const payload = await requestJson<{ items: ObjectEntry[] }>(
    `/api/v1/projects/${encodeURIComponent(projectId)}/supply-risk-incidents`,
  );
  return payload.items ?? [];
}

export type IncidentInvestigation = {
  inspection: ObjectEntry | null;
  defects: ObjectEntry[];
  batch: ObjectEntry | null;
  workOrder: ObjectEntry | null;
  machine: ObjectEntry | null;
  incident: ObjectEntry | null;
  attachments: Array<{ id: string; filename: string; contentType: string; objectType?: string }>;
  timeline: Array<Record<string, unknown>>;
  actions: Array<Record<string, unknown>>;
  audits: Array<Record<string, unknown>>;
  checklist: Array<{ step: string; label: string; done: boolean }>;
  closurePct: number;
};

export async function fetchIncidentInvestigation(
  projectId: string,
  inspectionKey: string,
): Promise<IncidentInvestigation> {
  return requestJson<IncidentInvestigation>(
    `/api/v1/projects/${encodeURIComponent(projectId)}/quality-incidents/investigate?inspection=${encodeURIComponent(inspectionKey)}`,
  );
}

export async function fetchQualityIncidents(projectId: string): Promise<ObjectEntry[]> {
  const payload = await requestJson<{ items: ObjectEntry[] }>(
    `/api/v1/projects/${encodeURIComponent(projectId)}/quality-incidents`,
  );
  return payload.items ?? [];
}

export type QuarantineRecord = {
  id: string;
  objectType: string;
  primaryKey: string | null;
  data: Record<string, unknown>;
  violations: Array<{
    rule: string;
    property: string;
    kind: string;
    message: string;
    enforcement: string;
  }>;
  source: string;
  status: "pending" | "resolved" | "discarded";
  createdBy: string;
  createdAt: string;
  resolvedAt: string | null;
};

export async function fetchQuarantine(projectId: string): Promise<QuarantineRecord[]> {
  const payload = await requestJson<{ items: QuarantineRecord[] }>(
    `/api/v1/projects/${encodeURIComponent(projectId)}/quality/quarantine?status=pending`,
  );
  return payload.items ?? [];
}

export type TypeGroup = {
  apiName: string;
  displayName: string;
  description?: string;
  objectTypes: string[];
};

export type InterfaceView = {
  apiName: string;
  displayName: string;
  description?: string;
  properties: Array<{ apiName: string; displayName?: string; dataType?: DataType; required?: boolean }>;
  implementers: string[];
};

export async function fetchInterfaces(projectId: string): Promise<InterfaceView[]> {
  const payload = await requestJson<{ items: InterfaceView[] }>(
    `/api/v1/projects/${encodeURIComponent(projectId)}/interfaces`,
  );
  return payload.items ?? [];
}

export async function fetchTypeGroups(projectId: string): Promise<TypeGroup[]> {
  const payload = await requestJson<{ items: TypeGroup[] }>(
    `/api/v1/projects/${encodeURIComponent(projectId)}/type-groups`,
  );
  return payload.items ?? [];
}

export type ObjectTypeConfig = {
  apiName: string;
  displayName?: string;
  pluralDisplayName?: string;
  description?: string;
  status?: string;
  primaryKey?: string;
  titleKey?: string;
  properties?: ObjectProperty[];
  interfaces?: string[];
  governance?: {
    riskTier?: string;
  };
};

export type ObjectTypeIndex = {
  apiName: string;
  primaryKey: string;
  titleKey: string;
  config: ObjectTypeConfig;
};

export type ForeignKeyConfig = {
  fromProperty?: string;
  toProperty?: string;
};

export type JoinConfig = {
  dataset?: string;
  fromProperty?: string;
  toProperty?: string;
  fromColumn?: string;
  toColumn?: string;
};

export type LinkTypeConfig = {
  apiName: string;
  displayName?: string;
  description?: string;
  status?: string;
  from?: string;
  to?: string;
  cardinality?: string;
  foreignKey?: ForeignKeyConfig;
  join?: JoinConfig;
};

export type LinkTypeIndex = {
  apiName: string;
  fromType: string;
  toType: string;
  cardinality: string;
  config: LinkTypeConfig;
};

export type ActionParameter = {
  name: string;
  displayName?: string;
  description?: string;
  dataType?: DataType;
  required?: boolean;
  multiple?: boolean;
  schema?: Record<string, unknown>;
  validation?: Record<string, unknown> | null;
};

export type ActionApprovalStageRequirement = {
  name?: string;
  requiredRoles?: string[];
  requiredGroups?: string[];
  requiredUsers?: string[];
  quorum?: number;
  timeout?: string | null;
};

export type ActionApprovalRequirement = {
  requiredRoles?: string[];
  requiredGroups?: string[];
  requiredUsers?: string[];
  quorum?: number;
  timeout?: string | null;
  stages?: ActionApprovalStageRequirement[];
  stageCount?: number;
};

export type SubmissionCriterion = {
  engine?: string;
  expression?: string;
  message?: string;
  severity?: string;
};

export type ActionRule = {
  type?: string;
  object?: string;
  objectType?: string;
};

export type SideEffect = {
  type?: string;
  topic?: string;
  template?: string;
  url?: string;
  connection?: string;
  operation?: string;
  schema?: string;
  table?: string;
  keys?: string[];
  values?: Record<string, unknown>;
  procedure?: string;
  arguments?: Record<string, unknown>;
  idempotencyColumn?: string;
  delivery?: string;
};

export type ActionPermissions = {
  execute?: {
    roles?: string[];
    groups?: string[];
  };
};

export type ActionGovernance = {
  riskTier?: string;
  reversible?: boolean;
  dryRun?: boolean;
  compensation?: {
    action: string;
    window?: string;
    mode?: "automatic" | "manual";
  };
  autonomy?: {
    maxLevel?: string;
    requiresHumanApproval?: boolean;
    approval?: ActionApprovalRequirement;
  };
};

export type ActionTypeConfig = {
  apiName: string;
  displayName?: string;
  description?: string;
  status?: string;
  parameters?: ActionParameter[];
  rules?: ActionRule[];
  submissionCriteria?: SubmissionCriterion[];
  sideEffects?: SideEffect[];
  permissions?: ActionPermissions;
  governance?: ActionGovernance;
};

export type ActionTypeIndex = {
  apiName: string;
  targetObjectType: string | null;
  config: ActionTypeConfig;
};

export type ActionTarget = {
  id: string;
  objectType: string;
  primaryKey: string;
  title: string;
  revision: number;
};

export type ActionContract = {
  actionType: string;
  displayName: string;
  description: string | null;
  version: number;
  targetParameter: string | null;
  targetObjectType: string | null;
  parameterSchema: Record<string, unknown>;
  parameters: ActionParameter[];
  rules: Record<string, unknown>[];
  submissionCriteria: Record<string, unknown>[];
  sideEffects: Record<string, unknown>[];
  permissions: ActionPermissions;
  requiresApproval: boolean;
  approval: ActionApprovalRequirement | null;
  riskTier: string | null;
  compensation: {
    action: string;
    window?: string;
    mode?: "automatic" | "manual";
  } | null;
};

export type PublishProposal = {
  id: string;
  projectId: string;
  draftRevision: number;
  status: string;
  submittedBy: string;
  submittedByActorType: string;
  note: string | null;
  decisionNote: string | null;
  decidedAt: string | null;
  publishedVersion: number | null;
  changeSummary: { summary: Record<string, number>; changes: Array<{ kind?: string; apiName?: string; changeType?: string }> };
  createdAt: string;
  grantId: string | null;
};

export type SearchHit = {
  kind: "object" | "object_type" | "action_type" | "link_type" | string;
  id: string;
  title: string;
  subtitle: string | null;
  objectType: string | null;
  primaryKey: string | null;
  apiName: string | null;
};

export type SearchResult = {
  query: string;
  objects: SearchHit[];
  objectTypes: SearchHit[];
  actionTypes: SearchHit[];
  linkTypes: SearchHit[];
  total: number;
};

export type ActionImpact = {
  objects: Array<{
    ruleIndex: number;
    operation: "create" | "update" | "delete" | string;
    objectType: string;
    primaryKey: string;
    revisionBefore: number;
    revisionAfter: number;
    changes: Record<string, { before: unknown; after: unknown }>;
  }>;
  links: Array<{
    ruleIndex: number;
    operation: "create" | "delete" | string;
    linkType: string;
    from: { objectType: string; primaryKey: string };
    to: { objectType: string; primaryKey: string };
  }>;
  sideEffects: Array<{
    index: number;
    type: string;
    delivery: string;
    topic: string;
    idempotencyKey: string;
    payload: Record<string, unknown>;
  }>;
  warnings: string[];
};

export type ActionPreview = ActionContract & {
  valid: true;
  target: ActionTarget | null;
  input: Record<string, unknown>;
  warnings?: unknown[];
  impact: ActionImpact | null;
};

export type ActionApprovalVote = {
  voterSubject: string;
  decision: string;
  comment: string | null;
  createdAt: string;
  stageIndex: number;
  stageName: string | null;
  delegatedFrom?: string | null;
};

export type ActionApprovalStage = {
  index: number;
  name: string;
  status: string;
  requiredRoles: string[];
  requiredGroups: string[];
  requiredUsers: string[];
  quorum: number;
  approvalCount: number;
  timeout: string | null;
};

export type ActionApproval = {
  id: string;
  status: string;
  requiredRoles: string[];
  requiredGroups: string[];
  requiredUsers: string[];
  quorum: number;
  approvalCount: number;
  timeout: string | null;
  requestedBy: string;
  decidedAt: string | null;
  riskTier: string | null;
  currentStage: number;
  stageCount: number;
  stageStartedAt: string | null;
  stageRemindedAt: string | null;
  stageEscalatedAt: string | null;
  stages: ActionApprovalStage[];
  votes: ActionApprovalVote[];
};

export type ActionCompensationEligibility = {
  action: string | null;
  window: string | null;
  mode: string;
  expiredAt: string | null;
  available: boolean;
  reason: string | null;
  reasonRequired: boolean;
};

export type ActionExecution = {
  id: string;
  actionType: string;
  actionVersion: number;
  status: string;
  target: ActionTarget | null;
  parameters: Record<string, unknown>;
  result: Record<string, unknown> | null;
  error: Record<string, unknown> | null;
  auditEventIds: string[];
  approval: ActionApproval | null;
  requestedBy: string;
  createdAt: string;
  updatedAt: string;
  compensatesExecutionId: string | null;
  compensatedByExecutionId: string | null;
  compensationReason: string | null;
  compensation: ActionCompensationEligibility | null;
  revertsExecutionId: string | null;
  revertedByExecutionId: string | null;
};

export type ActionBatchFailure = {
  primaryKey: string;
  code: string;
  message: string;
};

export type ActionBatchResult = {
  total: number;
  succeeded: number;
  failed: number;
  executions: ActionExecution[];
  failures: ActionBatchFailure[];
};

export type ActionExecutionListResponse = {
  items: ActionExecution[];
  total: number;
  limit: number;
  offset: number;
};

export type OutboxEvent = {
  id: string;
  projectId: string;
  topic: string;
  payload: Record<string, unknown>;
  status: string;
  attempts: number;
  availableAt: string;
  idempotencyKey: string | null;
  lastError: string | null;
  processedAt: string | null;
  createdAt: string;
  updatedAt: string;
  deliveryResponse: Record<string, unknown> | null;
  deliveryDurationMs: number | null;
};

export type OutboxEventListResponse = {
  items: OutboxEvent[];
  total: number;
  limit: number;
  offset: number;
};

export type ActionExecutionOptions = {
  status?: string;
  actionType?: string;
  actor?: string;
  targetObjectType?: string;
  targetPrimaryKey?: string;
  createdFrom?: string;
  createdTo?: string;
  limit?: number;
  offset?: number;
};

export type ObjectEntry = {
  id: string;
  objectType: string;
  primaryKey: string;
  title: string;
  data: Record<string, unknown>;
  revision: number;
  deletedAt: string | null;
  createdAt: string;
  updatedAt: string;
  maskedFields?: string[];
  displayValues?: Record<string, { text?: string; tone?: string }>;
};

export type ObjectSummary = {
  id: string;
  objectType: string;
  primaryKey: string;
  title: string;
  revision: number;
};

export type ObjectLink = {
  linkId: string;
  linkType: string;
  direction: "outgoing" | "incoming";
  object: ObjectSummary;
};

export type ObjectAuditEvent = {
  id: string;
  eventType: string;
  actorType: string;
  actorId: string | null;
  before: Record<string, unknown> | null;
  after: Record<string, unknown> | null;
  metadata: Record<string, unknown> | null;
  createdAt: string;
};

export type ObjectListResponse = {
  items: ObjectEntry[];
  total: number;
  limit: number;
  offset: number;
};

export type KpiValue = {
  apiName: string;
  displayName: string;
  description: string;
  value: number | null;
  unit: string;
  target: number | null;
  direction: "higher" | "lower";
  formula: string;
  objectTypes: string[];
  numerator: number | null;
  denominator: number | null;
  sampleSize: number;
  available: boolean;
  reason: string | null;
  status: string;
  breakdown: Record<string, number>;
};

export type KpiListResponse = {
  kpis: KpiValue[];
};

export type ObjectAggregateFunction = "count" | "sum" | "avg" | "min" | "max";

export type ObjectAggregateFilter = {
  property: string;
  operator: "eq" | "neq" | "in" | "contains" | "gt" | "gte" | "lt" | "lte";
  value: string;
};

export type ObjectAggregateMetricRequest = {
  function: ObjectAggregateFunction;
  property?: string | null;
  alias?: string | null;
};

export type ObjectAggregateRequest = {
  filters?: ObjectAggregateFilter[];
  groupBy?: string[];
  metrics?: ObjectAggregateMetricRequest[];
  limit?: number;
  offset?: number;
};

export type ObjectAggregateMetricSpec = {
  function: string;
  property: string | null;
  alias: string;
};

export type ObjectAggregateRow = {
  group: Record<string, unknown>;
  metrics: Record<string, number | null>;
};

export type ObjectAggregateResponse = {
  objectType: string;
  total: number;
  groupBy: string[];
  metrics: ObjectAggregateMetricSpec[];
  rows: ObjectAggregateRow[];
  limit: number;
  offset: number;
};

export type ObjectLinkListResponse = {
  links: ObjectLink[];
  total: number;
  limit: number;
  offset: number;
};

export type ObjectAuditListResponse = {
  events: ObjectAuditEvent[];
};

export type ObjectListOptions = {
  query?: string;
  filters?: string[];
  sorts?: string[];
  limit?: number;
  offset?: number;
  includeArchived?: boolean;
};

export type ObjectSetFilter = {
  property: string;
  operator: "eq" | "neq" | "in" | "contains" | "gt" | "gte" | "lt" | "lte";
  value: string;
};

export type ObjectSetSort = {
  property: string;
  direction: "asc" | "desc";
};

export type ObjectSetDefinition = {
  query: string;
  filters: ObjectSetFilter[];
  sorts: ObjectSetSort[];
  columns: string[];
};

export type ObjectSet = {
  id: string;
  projectId: string;
  apiName: string;
  displayName: string;
  description: string | null;
  objectType: string;
  definition: ObjectSetDefinition;
  revision: number;
  createdBy: string | null;
  updatedBy: string | null;
  createdAt: string;
  updatedAt: string;
};

export type ObjectSetListResponse = {
  items: ObjectSet[];
};

export type ObjectSetCreateInput = {
  apiName?: string;
  displayName: string;
  description?: string | null;
  objectType: string;
  definition: ObjectSetDefinition;
};

export type ObjectSetRunResponse = {
  objectSet: ObjectSet;
  items: ObjectEntry[];
  total: number;
  limit: number;
  offset: number;
};

export type ObjectFacetValue = {
  value: string;
  count: number;
  lower?: number | null;
  upper?: number | null;
  upperInclusive?: boolean;
};

export type ObjectFacet = {
  property: string;
  kind?: string;
  values: ObjectFacetValue[];
};

export type ObjectFacetResponse = {
  objectType: string;
  total: number;
  facets: ObjectFacet[];
  limit: number;
};

export type ObjectFacetOptions = {
  query?: string;
  filters?: string[];
  facets: string[];
  limit?: number;
};

export type VersionSummary = {
  id: string;
  version: number;
  revision: number;
  status: string;
  changeSummary: Record<string, unknown> | null;
  publishedAt: string | null;
  createdAt: string;
  updatedAt: string;
};

export type DraftVersion = VersionSummary & {
  schema: Record<string, unknown>;
};

export type ValidationIssue = {
  code: string;
  message: string;
  path?: string;
  severity?: string;
  stage?: string;
  suggestion?: string | null;
};

export type ValidationResult = {
  ok: boolean;
  errors: ValidationIssue[];
  warnings: ValidationIssue[];
};

export type FieldChange = {
  path: string;
  changeType: string;
  before?: unknown;
  after?: unknown;
};

export type DiffItem = {
  kind: string;
  apiName: string;
  changeType: string;
  changes: FieldChange[];
  before?: Record<string, unknown>;
  after?: Record<string, unknown>;
};

export type DiffGroup = {
  added: DiffItem[];
  removed: DiffItem[];
  changed: DiffItem[];
};

export type DiffSummary = {
  added: number;
  removed: number;
  changed: number;
  total: number;
};

export type OntologyDiff = {
  summary: DiffSummary;
  objectTypes: DiffGroup;
  linkTypes: DiffGroup;
  actionTypes: DiffGroup;
  sharedPropertyTypes: DiffGroup;
  interfaces: DiffGroup;
  queryTypes: DiffGroup;
};

export type PublishResult = {
  published: DraftVersion;
  draft: DraftVersion;
  validation: ValidationResult;
  diff: OntologyDiff;
};

export type Connection = {
  id: string;
  projectId: string;
  name: string;
  type: string;
  config: Record<string, unknown>;
  secretRef: string | null;
  status: string;
  lastTestedAt: string | null;
  lastError: string | null;
  createdAt: string;
  updatedAt: string;
};

export type ConnectionListResponse = {
  items: Connection[];
};

export type ConnectionInput = {
  name: string;
  type: string;
  config: Record<string, unknown>;
  secretRef?: string | null;
};

export type DatasetColumn = {
  id: string;
  name: string;
  dataType: string;
  nullable: boolean;
  ordinal: number;
  isPrimaryKey: boolean;
  nullCount: number;
  distinctCount: number;
  sampleValues: unknown[] | null;
  classification: string | null;
};

export type Dataset = {
  id: string;
  projectId: string;
  connectionId: string;
  name: string;
  kind: string;
  physicalRef: string;
  config: Record<string, unknown>;
  status: string;
  rowCount: number;
  lastProfiledAt: string | null;
  lastError: string | null;
  createdAt: string;
  updatedAt: string;
  columns: DatasetColumn[];
};

export type DatasetListResponse = {
  items: Dataset[];
};

export type DatasetInput = {
  connectionId: string;
  name: string;
  kind: string;
  physicalRef: string;
  config?: Record<string, unknown>;
};

export type PropertyMapping = {
  id: string;
  propertyName: string;
  columnName: string | null;
  expression: string | null;
  transform: Record<string, unknown>;
  defaultValue: unknown;
};

export type LinkMapping = {
  id: string;
  linkType: string;
  fromProperty: string;
  toProperty: string | null;
};

export type ObjectMapping = {
  id: string;
  projectId: string;
  datasetId: string;
  name: string;
  objectType: string;
  mode: string;
  keyColumn: string;
  watermarkColumn: string | null;
  tombstoneColumn: string | null;
  batchSize: number;
  conflictPolicy: string;
  lastWatermark: string | null;
  lastSyncedAt: string | null;
  lastRunId: string | null;
  schedule: string;
  scheduleEnabled: boolean;
  nextRunAt: string | null;
  lastScheduledAt: string | null;
  status: string;
  createdAt: string;
  updatedAt: string;
  properties: PropertyMapping[];
  links: LinkMapping[];
};

export type ObjectMappingListResponse = {
  items: ObjectMapping[];
};

export type PropertyMappingInput = {
  propertyName: string;
  columnName?: string | null;
  transform?: Record<string, unknown>;
  defaultValue?: unknown;
};

export type LinkMappingInput = {
  linkType: string;
  fromProperty: string;
  toProperty?: string | null;
};

export type ObjectMappingInput = {
  name?: string;
  objectType: string;
  datasetId: string;
  mode: "full" | "incremental";
  keyColumn: string;
  watermarkColumn?: string | null;
  tombstoneColumn?: string | null;
  batchSize?: number;
  conflictPolicy?: string;
  schedule?: "manual" | "hourly" | "daily";
  scheduleEnabled?: boolean;
  properties: PropertyMappingInput[];
  links?: LinkMappingInput[];
};

export type MappingIssue = {
  path?: string;
  code?: string;
  message?: string;
  hint?: string;
  [key: string]: unknown;
};

export type MappingValidation = {
  mappingId: string;
  ok: boolean;
  issues: MappingIssue[];
};

export type MappingPreviewRow = {
  rowNumber: number;
  primaryKey: string | null;
  data: Record<string, unknown>;
  tombstone: boolean;
  issues: MappingIssue[];
};

export type MappingPreview = {
  mappingId: string;
  rows: MappingPreviewRow[];
};

export type SyncRunStats = {
  read: number;
  created: number;
  updated: number;
  skipped: number;
  deleted: number;
  errors: number;
  linksCreated: number;
  linksDeleted: number;
};

export type SyncRun = {
  id: string;
  projectId: string;
  mappingId: string;
  mode: string;
  status: string;
  watermarkBefore: string | null;
  watermarkAfter: string | null;
  stats: SyncRunStats;
  error: string | null;
  trigger: string;
  attempt: number;
  retryOf: string | null;
  jobId: string | null;
  startedAt: string;
  finishedAt: string | null;
  createdAt: string;
};

export type SyncRunListResponse = {
  items: SyncRun[];
  total: number;
  limit: number;
  offset: number;
};

export type AgentEvalReport = {
  suite: string;
  ok: boolean;
  total: number;
  passed: number;
  failed: number;
  results: Array<{
    id: string;
    passed: boolean;
    failures: string[];
    runId: string | null;
    status: string | null;
    errorCode: string | null;
    toolNames: string[];
    citationKeys: string[];
    proposalCount: number;
    content: string;
    durationMs: number;
  }>;
};

export type ProjectModelConfig = {
  id: string | null;
  projectId: string;
  provider: string;
  model: string;
  baseUrl: string | null;
  secretRef: string | null;
  timeoutSeconds: number;
  maxSteps: number;
  maxOutputTokens: number;
  temperature: number;
  inputCostPerMillion: number;
  outputCostPerMillion: number;
  budgetUsd: number | null;
  budgetWindowDays: number;
  degradeModel: string | null;
  enabled: boolean;
  revision: number;
  configured: boolean;
  secretConfigured: boolean;
  updatedBy: string | null;
  createdAt: string | null;
  updatedAt: string | null;
};

export type ModelUsage = {
  days: number;
  totals: {
    calls: number;
    succeeded: number;
    failed: number;
    promptTokens: number;
    completionTokens: number;
    totalTokens: number;
    costUsd: number;
  };
  models: Array<{
    provider: string;
    model: string;
    calls: number;
    succeeded: number;
    failed: number;
    promptTokens: number;
    completionTokens: number;
    totalTokens: number;
    costUsd: number;
    avgLatencyMs: number;
  }>;
};

export type SyncFailure = SyncRun & {
  projectName: string;
  mappingName: string;
  objectType: string;
  connectionName: string;
  errorCount: number;
};

export type SyncFailureListResponse = {
  items: SyncFailure[];
  total: number;
  limit: number;
  offset: number;
};

export type SyncError = {
  id: string;
  rowNumber: number;
  primaryKey: string | null;
  column: string | null;
  property: string | null;
  code: string;
  message: string;
  rawValue: string | null;
};

export type SyncErrorListResponse = {
  items: SyncError[];
};

export type IntegrationListOptions = {
  limit?: number;
  offset?: number;
};

type DevContextResponse = DevContext;

type ObjectTypeListResponse = {
  objectTypes: ObjectTypeIndex[];
};

type LinkTypeListResponse = {
  linkTypes: LinkTypeIndex[];
};

type ActionTypeListResponse = {
  actionTypes: ActionTypeIndex[];
};

type VersionListResponse = {
  versions: VersionSummary[];
};

export async function fetchApiHealth(): Promise<ApiHealth> {
  try {
    const response = await fetch(`${apiBaseUrl()}/healthz`, {
      cache: "no-store",
      signal: AbortSignal.timeout(1500),
    });

    if (!response.ok) {
      return {
        status: "error",
        error: `API returned HTTP ${response.status}`,
      };
    }

    return (await response.json()) as ApiHealth;
  } catch (error) {
    return {
      status: "unreachable",
      error: error instanceof Error ? error.message : "API request failed",
    };
  }
}

/** Readiness probe used by the settings runtime panel (database check). */
export async function fetchApiReadiness(): Promise<ApiHealth> {
  try {
    const response = await fetch(`${apiBaseUrl()}/readyz`, {
      cache: "no-store",
      signal: AbortSignal.timeout(2000),
    });
    const payload = (await response.json().catch(() => ({}))) as Partial<ApiHealth>;
    return {
      status: response.ok ? "ok" : "error",
      checks: payload.checks,
      error: response.ok ? undefined : `API returned HTTP ${response.status}`,
    };
  } catch (error) {
    return {
      status: "unreachable",
      error: error instanceof Error ? error.message : "API request failed",
    };
  }
}

export async function fetchDevContext(
  tenantSlug: string,
  projectSlug: string,
): Promise<DevContext> {
  return requestJson<DevContextResponse>(
    `/api/v1/dev/context/${encodeURIComponent(tenantSlug)}/${encodeURIComponent(projectSlug)}`,
  );
}

export async function fetchObjectTypes(projectId: string): Promise<ObjectTypeListResponse> {
  return requestJson<ObjectTypeListResponse>(
    `/api/v1/projects/${encodeURIComponent(projectId)}/object-types`,
  );
}

export async function fetchLinkTypes(projectId: string): Promise<LinkTypeListResponse> {
  return requestJson<LinkTypeListResponse>(
    `/api/v1/projects/${encodeURIComponent(projectId)}/link-types`,
  );
}

export async function fetchProjectModelConfig(projectId: string): Promise<ProjectModelConfig> {
  return requestJson<ProjectModelConfig>(
    `/api/v1/projects/${encodeURIComponent(projectId)}/model-config`,
  );
}

export async function updateProjectModelConfig(
  projectId: string,
  revision: number,
  body: Partial<ProjectModelConfig>,
): Promise<ProjectModelConfig> {
  return requestJson<ProjectModelConfig>(
    `/api/v1/projects/${encodeURIComponent(projectId)}/model-config`,
    {
      method: "PUT",
      headers: { "Content-Type": "application/json", "If-Match": `"${revision}"` },
      body: JSON.stringify(body),
    },
  );
}

export async function runAgentEval(projectId: string): Promise<AgentEvalReport> {
  return requestJson<AgentEvalReport>(
    `/api/v1/projects/${encodeURIComponent(projectId)}/agent/eval/run`,
    { method: "POST" },
  );
}

export async function fetchModelUsage(projectId: string, days = 30): Promise<ModelUsage> {
  return requestJson<ModelUsage>(
    `/api/v1/projects/${encodeURIComponent(projectId)}/model-usage?days=${days}`,
  );
}

export async function fetchPublishProposals(projectId: string): Promise<PublishProposal[]> {
  const payload = await requestJson<{ items: PublishProposal[] }>(
    `/api/v1/projects/${encodeURIComponent(projectId)}/ontology/publish-proposals`,
  );
  return payload.items;
}

export async function submitPublishProposal(
  projectId: string,
  revision: number,
  note?: string,
): Promise<PublishProposal> {
  return requestJson<PublishProposal>(
    `/api/v1/projects/${encodeURIComponent(projectId)}/ontology/publish-proposals`,
    {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "If-Match": `"${revision}"`,
      },
      body: JSON.stringify({ note: note || undefined }),
    },
  );
}

export async function decidePublishProposal(
  projectId: string,
  proposalId: string,
  decision: "approve" | "reject",
  note?: string,
): Promise<PublishProposal> {
  return requestJson<PublishProposal>(
    `/api/v1/projects/${encodeURIComponent(projectId)}/ontology/publish-proposals/${encodeURIComponent(
      proposalId,
    )}/${decision}`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ note: note || undefined }),
    },
  );
}

export async function fetchGlobalSearch(
  projectId: string,
  query: string,
  limit = 50,
): Promise<SearchResult> {
  return requestJson<SearchResult>(
    `/api/v1/projects/${encodeURIComponent(projectId)}/search?q=${encodeURIComponent(
      query,
    )}&limit=${limit}`,
  );
}

export async function fetchActionTypes(projectId: string): Promise<ActionTypeListResponse> {
  return requestJson<ActionTypeListResponse>(
    `/api/v1/projects/${encodeURIComponent(projectId)}/action-types`,
  );
}

export async function fetchKpis(projectId: string): Promise<KpiListResponse> {
  return requestJson<KpiListResponse>(
    `/api/v1/projects/${encodeURIComponent(projectId)}/kpis`,
  );
}

export async function fetchObjectAggregate(
  projectId: string,
  objectType: string,
  body: ObjectAggregateRequest,
): Promise<ObjectAggregateResponse> {
  return requestJson<ObjectAggregateResponse>(
    `/api/v1/projects/${encodeURIComponent(
      projectId,
    )}/objects/${encodeURIComponent(objectType)}/aggregate`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    },
  );
}

export async function fetchActionContract(
  projectId: string,
  actionType: string,
): Promise<ActionContract> {
  return requestJson<ActionContract>(
    `/api/v1/projects/${encodeURIComponent(projectId)}/actions/${encodeURIComponent(
      actionType,
    )}/contract`,
  );
}

export async function previewAction(
  projectId: string,
  actionType: string,
  parameters: Record<string, unknown>,
): Promise<ActionPreview> {
  return requestJson<ActionPreview>(
    `/api/v1/projects/${encodeURIComponent(projectId)}/actions/${encodeURIComponent(
      actionType,
    )}/test`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ parameters }),
    },
  );
}

export async function executeAction(
  projectId: string,
  actionType: string,
  parameters: Record<string, unknown>,
  idempotencyKey: string,
): Promise<ActionExecution> {
  return requestJson<ActionExecution>(
    `/api/v1/projects/${encodeURIComponent(projectId)}/actions/${encodeURIComponent(
      actionType,
    )}/execute`,
    {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "Idempotency-Key": idempotencyKey,
      },
      body: JSON.stringify({ parameters }),
    },
  );
}

export async function executeActionBatch(
  projectId: string,
  actionType: string,
  primaryKeys: string[],
  parameters: Record<string, unknown>,
  idempotencyKey: string,
): Promise<ActionBatchResult> {
  return requestJson<ActionBatchResult>(
    `/api/v1/projects/${encodeURIComponent(projectId)}/actions/${encodeURIComponent(
      actionType,
    )}/batch`,
    {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "Idempotency-Key": idempotencyKey,
      },
      body: JSON.stringify({ primaryKeys, parameters }),
    },
  );
}

export async function compensateExecution(
  projectId: string,
  executionId: string,
  reason: string | undefined,
  idempotencyKey: string,
): Promise<ActionExecution> {
  return requestJson<ActionExecution>(
    `/api/v1/projects/${encodeURIComponent(
      projectId,
    )}/action-executions/${encodeURIComponent(executionId)}/compensate`,
    {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "Idempotency-Key": idempotencyKey,
      },
      body: JSON.stringify({ parameters: {}, reason: reason || undefined }),
    },
  );
}

export async function fetchActionExecutions(
  projectId: string,
  options: ActionExecutionOptions = {},
): Promise<ActionExecutionListResponse> {
  const params = new URLSearchParams();
  if (options.status) {
    params.set("status", options.status);
  }
  if (options.actionType) {
    params.set("action_type", options.actionType);
  }
  if (options.actor) {
    params.set("actor", options.actor);
  }
  if (options.targetObjectType) {
    params.set("target_object_type", options.targetObjectType);
  }
  if (options.targetPrimaryKey) {
    params.set("target_primary_key", options.targetPrimaryKey);
  }
  if (options.createdFrom) {
    params.set("created_from", options.createdFrom);
  }
  if (options.createdTo) {
    params.set("created_to", options.createdTo);
  }
  params.set("limit", String(options.limit ?? 50));
  params.set("offset", String(options.offset ?? 0));
  return requestJson<ActionExecutionListResponse>(
    `/api/v1/projects/${encodeURIComponent(projectId)}/action-executions?${params.toString()}`,
  );
}

export async function fetchActionExecution(
  projectId: string,
  executionId: string,
): Promise<ActionExecution> {
  return requestJson<ActionExecution>(
    `/api/v1/projects/${encodeURIComponent(projectId)}/action-executions/${encodeURIComponent(
      executionId,
    )}`,
  );
}

export async function fetchTenantOutboxEvents(
  tenantId: string,
  options: {
    projectId?: string;
    status?: string;
    topic?: string;
    dlq?: boolean;
    limit?: number;
    offset?: number;
  } = {},
): Promise<OutboxEventListResponse> {
  const params = new URLSearchParams();
  if (options.projectId) params.set("projectId", options.projectId);
  if (options.status) params.set("status", options.status);
  if (options.topic) params.set("topic", options.topic);
  if (options.dlq) params.set("dlq", "true");
  params.set("limit", String(options.limit ?? 50));
  params.set("offset", String(options.offset ?? 0));
  return requestJson<OutboxEventListResponse>(
    `/api/v1/tenants/${encodeURIComponent(tenantId)}/outbox-events?${params.toString()}`,
  );
}

export async function fetchExecutionOutboxEvents(
  projectId: string,
  executionId: string,
): Promise<OutboxEventListResponse> {
  return requestJson<OutboxEventListResponse>(
    `/api/v1/projects/${encodeURIComponent(
      projectId,
    )}/action-executions/${encodeURIComponent(executionId)}/outbox-events`,
  );
}

export async function replayOutboxEvent(
  projectId: string,
  eventId: string,
): Promise<OutboxEvent> {
  return requestJson<OutboxEvent>(
    `/api/v1/projects/${encodeURIComponent(projectId)}/outbox-events/${encodeURIComponent(
      eventId,
    )}/replay`,
    { method: "POST" },
  );
}

export async function fetchApprovalInbox(
  projectId: string,
  options: { limit?: number; offset?: number } = {},
): Promise<ActionExecutionListResponse> {
  const params = new URLSearchParams();
  params.set("limit", String(options.limit ?? 50));
  params.set("offset", String(options.offset ?? 0));
  return requestJson<ActionExecutionListResponse>(
    `/api/v1/projects/${encodeURIComponent(
      projectId,
    )}/action-executions/inbox?${params.toString()}`,
  );
}

export type ActionDecisionRequest = {
  comment?: string;
};

export async function approveExecution(
  projectId: string,
  executionId: string,
  request: ActionDecisionRequest = {},
): Promise<ActionExecution> {
  return requestJson<ActionExecution>(
    `/api/v1/projects/${encodeURIComponent(
      projectId,
    )}/action-executions/${encodeURIComponent(executionId)}/approve`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(request),
    },
  );
}

export async function rejectExecution(
  projectId: string,
  executionId: string,
  request: ActionDecisionRequest = {},
): Promise<ActionExecution> {
  return requestJson<ActionExecution>(
    `/api/v1/projects/${encodeURIComponent(
      projectId,
    )}/action-executions/${encodeURIComponent(executionId)}/reject`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(request),
    },
  );
}

export async function fetchObjectEntries(
  projectId: string,
  objectType: string,
  options: ObjectListOptions = {},
): Promise<ObjectListResponse> {
  const params = new URLSearchParams();
  if (options.query) {
    params.set("q", options.query);
  }
  for (const filter of options.filters ?? []) {
    params.append("filter", filter);
  }
  for (const sort of options.sorts ?? []) {
    params.append("sort", sort);
  }
  params.set("limit", String(options.limit ?? 50));
  params.set("offset", String(options.offset ?? 0));
  if (options.includeArchived) {
    params.set("includeArchived", "true");
  }

  return requestJson<ObjectListResponse>(
    `/api/v1/projects/${encodeURIComponent(projectId)}/objects/${encodeURIComponent(
      objectType,
    )}?${params.toString()}`,
  );
}

export type ObjectView = {
  apiName: string;
  displayName: string;
  description: string | null;
  objectType: string;
  kind: string;
  columns: string[];
  filters: string[];
  sort: string | null;
  actions: string[];
  linkTypes: string[];
};

export async function fetchObjectViews(projectId: string): Promise<ObjectView[]> {
  const payload = await requestJson<{ items: ObjectView[] }>(
    `/api/v1/projects/${encodeURIComponent(projectId)}/object-views`,
  );
  return payload.items;
}

export async function fetchObjectView(projectId: string, name: string): Promise<ObjectView> {
  return requestJson<ObjectView>(
    `/api/v1/projects/${encodeURIComponent(projectId)}/object-views/${encodeURIComponent(name)}`,
  );
}

export async function fetchObjectSets(
  projectId: string,
  objectType?: string,
): Promise<ObjectSetListResponse> {
  const params = new URLSearchParams();
  if (objectType) {
    params.set("objectType", objectType);
  }
  const suffix = params.toString();
  return requestJson<ObjectSetListResponse>(
    `/api/v1/projects/${encodeURIComponent(projectId)}/object-sets${
      suffix ? `?${suffix}` : ""
    }`,
  );
}

export async function fetchObjectSet(
  projectId: string,
  objectSetId: string,
): Promise<ObjectSet> {
  return requestJson<ObjectSet>(
    `/api/v1/projects/${encodeURIComponent(projectId)}/object-sets/${encodeURIComponent(
      objectSetId,
    )}`,
  );
}

export async function createObjectSet(
  projectId: string,
  input: ObjectSetCreateInput,
): Promise<ObjectSet> {
  return requestJson<ObjectSet>(
    `/api/v1/projects/${encodeURIComponent(projectId)}/object-sets`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(input),
    },
  );
}

export async function updateObjectSet(
  projectId: string,
  objectSetId: string,
  input: Omit<ObjectSetCreateInput, "apiName">,
  revision: number,
): Promise<ObjectSet> {
  return requestJson<ObjectSet>(
    `/api/v1/projects/${encodeURIComponent(projectId)}/object-sets/${encodeURIComponent(
      objectSetId,
    )}`,
    {
      method: "PUT",
      headers: {
        "Content-Type": "application/json",
        "If-Match": `"${revision}"`,
      },
      body: JSON.stringify(input),
    },
  );
}

export async function deleteObjectSet(
  projectId: string,
  objectSetId: string,
  revision: number,
): Promise<void> {
  await request(
    `/api/v1/projects/${encodeURIComponent(projectId)}/object-sets/${encodeURIComponent(
      objectSetId,
    )}`,
    {
      method: "DELETE",
      headers: { "If-Match": `"${revision}"` },
    },
  );
}

export async function runObjectSet(
  projectId: string,
  objectSetId: string,
  options: { limit?: number; offset?: number } = {},
): Promise<ObjectSetRunResponse> {
  const params = new URLSearchParams();
  params.set("limit", String(options.limit ?? 50));
  params.set("offset", String(options.offset ?? 0));
  return requestJson<ObjectSetRunResponse>(
    `/api/v1/projects/${encodeURIComponent(projectId)}/object-sets/${encodeURIComponent(
      objectSetId,
    )}/run?${params.toString()}`,
  );
}

type ParsedFilter = { property: string; operator: string; value: string };

export async function fetchObjectFacets(
  projectId: string,
  objectType: string,
  options: ObjectFacetOptions,
): Promise<ObjectFacetResponse> {
  const filters = (options.filters ?? [])
    .map(parseFilterString)
    .filter((value): value is ParsedFilter => value !== null);
  return requestJson<ObjectFacetResponse>(
    `/api/v1/projects/${encodeURIComponent(projectId)}/objects/${encodeURIComponent(
      objectType,
    )}/facets`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        query: options.query || null,
        filters,
        facets: options.facets,
        limit: options.limit ?? 5,
      }),
    },
  );
}

function parseFilterString(raw: string): ParsedFilter | null {
  const first = raw.indexOf(":");
  const second = first < 0 ? -1 : raw.indexOf(":", first + 1);
  if (first <= 0 || second <= first + 1) {
    return null;
  }
  return {
    property: raw.slice(0, first),
    operator: raw.slice(first + 1, second),
    value: raw.slice(second + 1),
  };
}

export async function fetchObjectEntry(
  projectId: string,
  objectType: string,
  primaryKey: string,
): Promise<ObjectEntry> {
  return requestJson<ObjectEntry>(
    `/api/v1/projects/${encodeURIComponent(projectId)}/objects/${encodeURIComponent(
      objectType,
    )}/${encodeURIComponent(primaryKey)}`,
  );
}

export async function fetchObjectLinks(
  projectId: string,
  objectType: string,
  primaryKey: string,
  linkType: string,
  options: {
    limit?: number;
    offset?: number;
    direction?: "outgoing" | "incoming";
  } = {},
): Promise<ObjectLinkListResponse> {
  const params = new URLSearchParams();
  params.set("limit", String(options.limit ?? 50));
  params.set("offset", String(options.offset ?? 0));
  if (options.direction) {
    params.set("direction", options.direction);
  }

  return requestJson<ObjectLinkListResponse>(
    `/api/v1/projects/${encodeURIComponent(projectId)}/objects/${encodeURIComponent(
      objectType,
    )}/${encodeURIComponent(primaryKey)}/links/${encodeURIComponent(
      linkType,
    )}?${params.toString()}`,
  );
}

export async function fetchObjectAudit(
  projectId: string,
  objectType: string,
  primaryKey: string,
  limit = 50,
): Promise<ObjectAuditListResponse> {
  return requestJson<ObjectAuditListResponse>(
    `/api/v1/projects/${encodeURIComponent(projectId)}/objects/${encodeURIComponent(
      objectType,
    )}/${encodeURIComponent(primaryKey)}/audit?limit=${limit}`,
  );
}

export async function createObjectEntry(
  projectId: string,
  objectType: string,
  data: Record<string, unknown>,
  idempotencyKey: string,
): Promise<ObjectEntry> {
  return requestJson<ObjectEntry>(
    `/api/v1/projects/${encodeURIComponent(projectId)}/objects/${encodeURIComponent(objectType)}`,
    {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "Idempotency-Key": idempotencyKey,
      },
      body: JSON.stringify({ data }),
    },
  );
}

export async function updateObjectEntry(
  projectId: string,
  objectType: string,
  primaryKey: string,
  data: Record<string, unknown>,
  revision: number,
  idempotencyKey: string,
): Promise<ObjectEntry> {
  return requestJson<ObjectEntry>(
    `/api/v1/projects/${encodeURIComponent(projectId)}/objects/${encodeURIComponent(
      objectType,
    )}/${encodeURIComponent(primaryKey)}`,
    {
      method: "PATCH",
      headers: {
        "Content-Type": "application/json",
        "If-Match": `"${revision}"`,
        "Idempotency-Key": idempotencyKey,
      },
      body: JSON.stringify({ data }),
    },
  );
}

export async function archiveObjectEntry(
  projectId: string,
  objectType: string,
  primaryKey: string,
  revision: number,
  idempotencyKey: string,
): Promise<ObjectEntry> {
  return requestJson<ObjectEntry>(
    `/api/v1/projects/${encodeURIComponent(projectId)}/objects/${encodeURIComponent(
      objectType,
    )}/${encodeURIComponent(primaryKey)}`,
    {
      method: "DELETE",
      headers: {
        "If-Match": `"${revision}"`,
        "Idempotency-Key": idempotencyKey,
      },
    },
  );
}

export async function restoreObjectEntry(
  projectId: string,
  objectType: string,
  primaryKey: string,
  revision: number,
  idempotencyKey: string,
): Promise<ObjectEntry> {
  return requestJson<ObjectEntry>(
    `/api/v1/projects/${encodeURIComponent(projectId)}/objects/${encodeURIComponent(
      objectType,
    )}/${encodeURIComponent(primaryKey)}/restore`,
    {
      method: "POST",
      headers: {
        "If-Match": `"${revision}"`,
        "Idempotency-Key": idempotencyKey,
      },
    },
  );
}

export async function fetchVersions(projectId: string): Promise<VersionListResponse> {
  return requestJson<VersionListResponse>(
    `/api/v1/projects/${encodeURIComponent(projectId)}/ontology/versions`,
  );
}

export async function fetchConnections(projectId: string): Promise<ConnectionListResponse> {
  return requestJson<ConnectionListResponse>(
    `/api/v1/projects/${encodeURIComponent(projectId)}/connections`,
  );
}

export async function createConnection(
  projectId: string,
  input: ConnectionInput,
): Promise<Connection> {
  return requestJson<Connection>(
    `/api/v1/projects/${encodeURIComponent(projectId)}/connections`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(input),
    },
  );
}

export async function testConnection(
  projectId: string,
  connectionId: string,
): Promise<Connection> {
  return requestJson<Connection>(
    `/api/v1/projects/${encodeURIComponent(projectId)}/connections/${encodeURIComponent(
      connectionId,
    )}/test`,
    { method: "POST" },
  );
}

export async function fetchDatasets(projectId: string): Promise<DatasetListResponse> {
  return requestJson<DatasetListResponse>(
    `/api/v1/projects/${encodeURIComponent(projectId)}/datasets`,
  );
}

export async function createDataset(
  projectId: string,
  input: DatasetInput,
): Promise<Dataset> {
  return requestJson<Dataset>(
    `/api/v1/projects/${encodeURIComponent(projectId)}/datasets`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(input),
    },
  );
}

export async function profileDataset(
  projectId: string,
  datasetId: string,
): Promise<Dataset> {
  return requestJson<Dataset>(
    `/api/v1/projects/${encodeURIComponent(projectId)}/datasets/${encodeURIComponent(
      datasetId,
    )}/profile`,
    { method: "POST" },
  );
}

export async function fetchObjectMappings(
  projectId: string,
): Promise<ObjectMappingListResponse> {
  return requestJson<ObjectMappingListResponse>(
    `/api/v1/projects/${encodeURIComponent(projectId)}/object-mappings`,
  );
}

export type LineageAction = {
  apiName: string;
  displayName: string;
  targetObjectType: string;
};

export type LineageObjectType = {
  apiName: string;
  displayName: string;
  primaryKey: string;
  mappingId: string;
  mode: string;
  schedule: string;
  scheduleEnabled: boolean;
  lastSyncedAt: string | null;
  lastRunStatus: string | null;
  objectCount: number;
  propertyCount: number;
  linkCount: number;
  actionTypes: LineageAction[];
};

export type LineageDataset = {
  id: string;
  name: string;
  connectionId: string;
  kind: string;
  physicalRef: string;
  status: string;
  rowCount: number;
  lastProfiledAt: string | null;
  columnCount: number;
  objectTypes: LineageObjectType[];
};

export type LineageConnection = {
  id: string;
  name: string;
  type: string;
  status: string;
  lastTestedAt: string | null;
  lastError: string | null;
  datasets: LineageDataset[];
};

export type LineageUnmappedObjectType = {
  apiName: string;
  displayName: string;
  primaryKey: string;
};

export type LineageSummary = {
  connections: number;
  datasets: number;
  mappedObjectTypes: number;
  unmappedObjectTypes: number;
  objectTypes: number;
  actionTypes: number;
};

export type LineageResponse = {
  connections: LineageConnection[];
  unmappedObjectTypes: LineageUnmappedObjectType[];
  summary: LineageSummary;
};

export async function fetchLineage(projectId: string): Promise<LineageResponse> {
  return requestJson<LineageResponse>(
    `/api/v1/projects/${encodeURIComponent(projectId)}/lineage`,
  );
}

export async function createObjectMapping(
  projectId: string,
  input: ObjectMappingInput,
): Promise<ObjectMapping> {
  return requestJson<ObjectMapping>(
    `/api/v1/projects/${encodeURIComponent(projectId)}/object-mappings`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(input),
    },
  );
}

export async function updateObjectMapping(
  projectId: string,
  mappingId: string,
  input: ObjectMappingInput,
): Promise<ObjectMapping> {
  return requestJson<ObjectMapping>(
    `/api/v1/projects/${encodeURIComponent(projectId)}/object-mappings/${encodeURIComponent(
      mappingId,
    )}`,
    {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(input),
    },
  );
}

export async function validateObjectMapping(
  projectId: string,
  mappingId: string,
): Promise<MappingValidation> {
  return requestJson<MappingValidation>(
    `/api/v1/projects/${encodeURIComponent(projectId)}/object-mappings/${encodeURIComponent(
      mappingId,
    )}/validate`,
    { method: "POST" },
  );
}

export async function previewObjectMapping(
  projectId: string,
  mappingId: string,
  limit = 10,
): Promise<MappingPreview> {
  return requestJson<MappingPreview>(
    `/api/v1/projects/${encodeURIComponent(projectId)}/object-mappings/${encodeURIComponent(
      mappingId,
    )}/preview?limit=${limit}`,
    { method: "POST" },
  );
}

export async function syncObjectMapping(
  projectId: string,
  mappingId: string,
  mode: "full" | "incremental",
): Promise<SyncRun> {
  return requestJson<SyncRun>(
    `/api/v1/projects/${encodeURIComponent(projectId)}/object-mappings/${encodeURIComponent(
      mappingId,
    )}/sync`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ mode }),
    },
  );
}

export async function fetchSyncRuns(
  projectId: string,
  mappingId: string,
  options: IntegrationListOptions = {},
): Promise<SyncRunListResponse> {
  const limit = options.limit ?? 10;
  const offset = options.offset ?? 0;
  return requestJson<SyncRunListResponse>(
    `/api/v1/projects/${encodeURIComponent(projectId)}/object-mappings/${encodeURIComponent(
      mappingId,
    )}/runs?limit=${limit}&offset=${offset}`,
  );
}

export async function fetchSyncRun(
  projectId: string,
  runId: string,
): Promise<SyncRun> {
  return requestJson<SyncRun>(
    `/api/v1/projects/${encodeURIComponent(projectId)}/sync-runs/${encodeURIComponent(
      runId,
    )}`,
  );
}

export async function fetchSyncFailures(
  tenantId: string,
  options: { projectId?: string; mappingId?: string; limit?: number; offset?: number } = {},
): Promise<SyncFailureListResponse> {
  const params = new URLSearchParams();
  if (options.projectId) params.set("projectId", options.projectId);
  if (options.mappingId) params.set("mappingId", options.mappingId);
  params.set("limit", String(options.limit ?? 50));
  params.set("offset", String(options.offset ?? 0));
  return requestJson<SyncFailureListResponse>(
    `/api/v1/tenants/${encodeURIComponent(tenantId)}/sync-failures?${params.toString()}`,
  );
}

export async function retrySyncFailure(
  tenantId: string,
  runId: string,
): Promise<SyncRun> {
  return requestJson<SyncRun>(
    `/api/v1/tenants/${encodeURIComponent(tenantId)}/sync-failures/${encodeURIComponent(
      runId,
    )}/retry`,
    { method: "POST" },
  );
}

export async function fetchSyncErrors(
  projectId: string,
  runId: string,
  options: IntegrationListOptions = {},
): Promise<SyncErrorListResponse> {
  const limit = options.limit ?? 100;
  const offset = options.offset ?? 0;
  return requestJson<SyncErrorListResponse>(
    `/api/v1/projects/${encodeURIComponent(projectId)}/sync-runs/${encodeURIComponent(
      runId,
    )}/errors?limit=${limit}&offset=${offset}`,
  );
}

export async function fetchVersion(projectId: string, version: number): Promise<DraftVersion> {
  return requestJson<DraftVersion>(
    `/api/v1/projects/${encodeURIComponent(projectId)}/ontology/versions/${version}`,
  );
}

export async function rollbackVersion(
  projectId: string,
  version: number,
  revision: number | null,
): Promise<DraftVersion> {
  return requestJson<DraftVersion>(
    `/api/v1/projects/${encodeURIComponent(projectId)}/ontology/versions/${version}/rollback`,
    {
      method: "POST",
      headers:
        revision === null ? undefined : { "If-Match": `"${revision}"` },
    },
  );
}

export async function fetchDraft(projectId: string): Promise<DraftVersion> {
  return requestJson<DraftVersion>(
    `/api/v1/projects/${encodeURIComponent(projectId)}/ontology/draft`,
  );
}

export async function putDraft(
  projectId: string,
  revision: number,
  pack: Record<string, unknown>,
): Promise<DraftVersion> {
  return requestJson<DraftVersion>(
    `/api/v1/projects/${encodeURIComponent(projectId)}/ontology/draft`,
    {
      method: "PUT",
      headers: {
        "Content-Type": "application/json",
        "If-Match": `"${revision}"`,
      },
      body: JSON.stringify(pack),
    },
  );
}

export async function validateDraft(projectId: string): Promise<ValidationResult> {
  return requestJson<ValidationResult>(
    `/api/v1/projects/${encodeURIComponent(projectId)}/ontology/draft/validate`,
    { method: "POST" },
  );
}

export async function diffDraft(projectId: string): Promise<OntologyDiff> {
  return requestJson<OntologyDiff>(
    `/api/v1/projects/${encodeURIComponent(projectId)}/ontology/draft/diff`,
  );
}

export async function publishDraft(
  projectId: string,
  revision: number,
): Promise<PublishResult> {
  return requestJson<PublishResult>(
    `/api/v1/projects/${encodeURIComponent(projectId)}/ontology/draft/publish`,
    {
      method: "POST",
      headers: { "If-Match": `"${revision}"` },
    },
  );
}

export async function discardDraft(projectId: string, revision: number): Promise<void> {
  await request(
    `/api/v1/projects/${encodeURIComponent(projectId)}/ontology/draft/discard`,
    {
      method: "POST",
      headers: { "If-Match": `"${revision}"` },
    },
  );
}

export async function importDraft(
  projectId: string,
  pack: Record<string, unknown>,
): Promise<DraftVersion> {
  return requestJson<DraftVersion>(
    `/api/v1/projects/${encodeURIComponent(projectId)}/ontology/import`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        content: JSON.stringify(pack),
        format: "json",
      }),
    },
  );
}

async function request(path: string, init?: RequestInit): Promise<Response> {
  let response: Response;
  try {
    response = await fetch(`${apiBaseUrl()}${path}`, {
      cache: "no-store",
      ...init,
      signal: init?.signal ?? AbortSignal.timeout(10000),
    });
  } catch (error) {
    if (error instanceof Error && error.name === "TimeoutError") {
      throw new ApiRequestError("API request timed out", {
        status: 0,
        code: "API_TIMEOUT",
      });
    }
    throw new ApiRequestError("API request failed", {
      status: 0,
      code: "API_UNREACHABLE",
    });
  }

  if (!response.ok) {
    const error = await readErrorPayload(response);
    throw new ApiRequestError(error?.message ?? `API returned HTTP ${response.status}`, {
      status: response.status,
      code: error?.code ?? "HTTP_ERROR",
      requestId: error?.requestId,
      details: error?.details,
    });
  }

  return response;
}

export type ExportJob = {
  id: string;
  tenantId: string;
  projectId: string | null;
  scope: string;
  status: string;
  requestedBy: string;
  artifactName: string | null;
  stats: Record<string, unknown>;
  error: string | null;
  startedAt: string | null;
  finishedAt: string | null;
  createdAt: string;
  updatedAt: string;
};

export type ActionLogItem = {
  primaryKey: string;
  data: Record<string, unknown>;
  links: Array<{ linkType: string; objectType: string; primaryKey: string }>;
};

export async function fetchActionLogs(
  projectId: string,
  limit = 20,
): Promise<{ items: ActionLogItem[]; total: number }> {
  return requestJson<{ items: ActionLogItem[]; total: number }>(
    `/api/v1/projects/${encodeURIComponent(projectId)}/action-logs?limit=${limit}`,
  );
}

export async function aggregateActionLogs(
  projectId: string,
  groupBy: string,
): Promise<{ rows: Array<{ group: Record<string, unknown>; metrics: { value: unknown } }> }> {
  return requestJson<{ rows: Array<{ group: Record<string, unknown>; metrics: { value: unknown } }> }>(
    `/api/v1/projects/${encodeURIComponent(projectId)}/action-logs/aggregate`,
    { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ groupBy: [groupBy], function: "count" }) },
  );
}

export type AssistSuggestion = {
  kind: string;
  apiName: string;
  reason: string;
  confidence: number;
};
export type AssistResult = {
  pack: Record<string, unknown>;
  spec: Record<string, unknown>;
  suggestions: AssistSuggestion[];
  warnings: Array<Record<string, unknown>>;
  applicable: boolean;
  sourceTables: number;
};

export async function suggestOntology(
  projectId: string,
  ddl: string,
): Promise<AssistResult> {
  return requestJson<AssistResult>(
    `/api/v1/projects/${encodeURIComponent(projectId)}/ontology/assist/suggest`,
    { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ ddl }) },
  );
}

export async function applyOntologyAssist(
  projectId: string,
  pack: Record<string, unknown>,
  expectedRevision: number,
): Promise<Record<string, unknown>> {
  return requestJson<Record<string, unknown>>(
    `/api/v1/projects/${encodeURIComponent(projectId)}/ontology/assist/apply`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json", "If-Match": `"${expectedRevision}"` },
      body: JSON.stringify({ pack, expectedRevision }),
    },
  );
}

export type ExplorerChartPoint = { label: unknown; value: unknown };
export type ExplorerChart = {
  apiName: string;
  displayName: string;
  kind: "bar" | "line" | "pie";
  points: ExplorerChartPoint[];
  total: number;
};
export type ExplorerPivot = {
  apiName: string;
  displayName: string;
  rows: string;
  columns: string;
  rowKeys: string[];
  columnKeys: string[];
  cells: Record<string, Record<string, unknown>>;
  total: number;
};

export async function fetchExplorerPivot(
  projectId: string,
  name: string,
): Promise<ExplorerPivot> {
  return requestJson<ExplorerPivot>(
    `/api/v1/projects/${encodeURIComponent(projectId)}/explorer/pivots/${encodeURIComponent(name)}`,
  );
}

export type ExplorerComparison = {
  apiName: string;
  displayName: string;
  fields: string[];
  summary: { added: number; removed: number; changed: number };
  items: Array<{
    primaryKey: string;
    change: "added" | "removed" | "changed";
    before: Record<string, unknown> | null;
    after: Record<string, unknown> | null;
  }>;
};

export type ExplorerPanel = {
  apiName: string;
  displayName: string;
  panelType: "chart" | "comparison" | "pivot";
  kind?: "bar" | "line" | "pie";
  objectType: string;
};

export async function fetchExplorerPanels(projectId: string): Promise<ExplorerPanel[]> {
  const payload = await requestJson<{ items: ExplorerPanel[] }>(
    `/api/v1/projects/${encodeURIComponent(projectId)}/explorer/panels`,
  );
  return payload.items ?? [];
}

export async function fetchExplorerChart(
  projectId: string,
  name: string,
): Promise<ExplorerChart> {
  return requestJson<ExplorerChart>(
    `/api/v1/projects/${encodeURIComponent(projectId)}/explorer/charts/${encodeURIComponent(name)}`,
  );
}

export async function fetchExplorerComparison(
  projectId: string,
  name: string,
): Promise<ExplorerComparison> {
  return requestJson<ExplorerComparison>(
    `/api/v1/projects/${encodeURIComponent(projectId)}/explorer/compare/${encodeURIComponent(name)}`,
  );
}

export type AutomationRuntime = { paused: boolean; silenced: boolean };

export type AutomationConfig = {
  apiName: string;
  displayName: string;
  objectType: string;
  enabled?: boolean;
  condition: { kind: string; [key: string]: unknown };
  effects: Array<{ type: string; action?: string; function?: string; title?: string }>;
  fallback?: Array<{ type: string; action?: string; function?: string; title?: string }>;
  runtime?: AutomationRuntime;
};

export type AutomationHistoryEvent = {
  eventType: string;
  createdAt: string;
  triggeredBy?: string;
  reason?: string;
  effect?: string;
  error?: string;
};

export async function fetchAutomations(projectId: string): Promise<AutomationConfig[]> {
  const payload = await requestJson<{ items: AutomationConfig[] }>(
    `/api/v1/projects/${encodeURIComponent(projectId)}/automations`,
  );
  return payload.items ?? [];
}

export async function fetchAutomationHistory(
  projectId: string,
  name: string,
): Promise<AutomationHistoryEvent[]> {
  const payload = await requestJson<{ items: AutomationHistoryEvent[] }>(
    `/api/v1/projects/${encodeURIComponent(projectId)}/automations/${encodeURIComponent(
      name,
    )}/history`,
  );
  return payload.items ?? [];
}

async function automationAction<T>(
  projectId: string,
  name: string,
  action: "run" | "pause" | "resume",
  init?: RequestInit,
): Promise<T> {
  return requestJson<T>(
    `/api/v1/projects/${encodeURIComponent(projectId)}/automations/${encodeURIComponent(
      name,
    )}/${action}`,
    { method: "POST", ...init },
  );
}

export function runAutomation(projectId: string, name: string): Promise<unknown> {
  return automationAction(projectId, name, "run");
}

export function pauseAutomation(projectId: string, name: string): Promise<unknown> {
  return automationAction(projectId, name, "pause");
}

export function resumeAutomation(projectId: string, name: string): Promise<unknown> {
  return automationAction(projectId, name, "resume");
}

export async function listTenantExports(tenantId: string): Promise<ExportJob[]> {
  const payload = await requestJson<{ items: ExportJob[] }>(
    `/api/v1/tenants/${encodeURIComponent(tenantId)}/exports`,
  );
  return payload.items;
}

export async function requestJson<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await request(path, init);
  try {
    return (await response.json()) as T;
  } catch {
    throw new ApiRequestError("API returned invalid JSON", {
      status: response.status,
      code: "INVALID_API_RESPONSE",
    });
  }
}

async function readErrorPayload(response: Response): Promise<ApiErrorPayload | null> {
  try {
    const payload = (await response.json()) as Partial<ApiErrorEnvelope>;
    if (payload.error && typeof payload.error.code === "string") {
      return payload.error as ApiErrorPayload;
    }
  } catch {
    return null;
  }
  return null;
}
