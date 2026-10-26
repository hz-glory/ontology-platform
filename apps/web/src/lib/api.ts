export type ApiHealth = {
  status: "ok" | "error" | "unreachable";
  service?: string;
  version?: string;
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
};

export type ObjectTypeConfig = {
  apiName: string;
  displayName?: string;
  pluralDisplayName?: string;
  description?: string;
  status?: string;
  primaryKey?: string;
  titleKey?: string;
  properties?: ObjectProperty[];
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
  autonomy?: {
    maxLevel?: string;
    requiresHumanApproval?: boolean;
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

export async function fetchActionTypes(projectId: string): Promise<ActionTypeListResponse> {
  return requestJson<ActionTypeListResponse>(
    `/api/v1/projects/${encodeURIComponent(projectId)}/action-types`,
  );
}

export async function fetchVersions(projectId: string): Promise<VersionListResponse> {
  return requestJson<VersionListResponse>(
    `/api/v1/projects/${encodeURIComponent(projectId)}/ontology/versions`,
  );
}

async function requestJson<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`${apiBaseUrl()}${path}`, {
      cache: "no-store",
      ...init,
      signal: init?.signal ?? AbortSignal.timeout(5000),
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
