/**
 * Server-side data helpers for the settings pages (E4-T9).
 *
 * SSR reads go straight to the API: without session enforcement the dev
 * principal answers for every tenant; under enforcement the request carries
 * the cookie bearer and non-members get uniform 404s. Client components
 * perform the writes through the ``/api/backend`` BFF proxy.
 */

import { apiBaseUrl, ApiRequestError, requestJson } from "@/lib/api";
import { ACCESS_COOKIE, authEnforced } from "@/lib/session";
import { cookies } from "next/headers";

export type SettingsTenant = {
  id: string;
  slug: string;
  name: string;
  timezone: string;
  locale: string;
  role: string;
};

export type SettingsMember = {
  userId: string;
  email: string;
  displayName: string | null;
  status: string;
  role: string;
  membershipStatus: string;
  joinedAt: string;
  lastSeenAt: string | null;
};

export type ApprovalDelegation = {
  id: string;
  tenantId: string;
  fromUserId: string;
  fromEmail: string;
  fromDisplayName: string | null;
  toUserId: string;
  toEmail: string;
  toDisplayName: string | null;
  startsAt: string;
  endsAt: string;
  reason: string | null;
  revokedAt: string | null;
  createdAt: string;
  active: boolean;
};

export async function getScimTokens(tenantId: string): Promise<ScimToken[]> {
  const payload = await requestJson<{ items: ScimToken[] }>(
    `/api/v1/tenants/${tenantId}/scim-tokens`,
  );
  return payload.items;
}

export type SettingsWebhookDelivery = {
  id: string;
  subscriptionId: string;
  subscriptionName: string;
  outboxEventId: string;
  topic: string;
  status: string;
  attempts: number;
  responseStatus: number | null;
  lastError: string | null;
  availableAt: string;
  createdAt: string;
  updatedAt: string;
  dlq: boolean;
};

export type SamlConfig = {
  entityId: string;
  ssoUrl: string;
  idpEntityId: string;
  certificateFingerprint: string;
  attributeMap: Record<string, string>;
  defaultRole: string;
  enabled: boolean;
};

export type ScimToken = {
  id: string;
  name: string;
  prefix: string;
  lastUsedAt: string | null;
  revokedAt: string | null;
  createdAt: string;
};

export type SettingsGroup = {
  id: string;
  name: string;
  memberIds: string[];
  createdAt: string;
  updatedAt: string;
};

export type SettingsGroupMember = {
  userId: string;
  email: string;
  displayName: string | null;
  status: string;
  role: string;
  membershipStatus: string;
  joinedAt: string;
  lastSeenAt: string | null;
};

export type SettingsProject = {
  id: string;
  tenantId: string;
  tenantSlug: string;
  tenantName: string;
  slug: string;
  name: string;
  description: string | null;
  status: string;
  templateSource: string | null;
  role: string;
};

export type AccountSession = {
  id: string;
  tenantId: string | null;
  status: string;
  createdAt: string;
  lastSeenAt: string | null;
  lastIp: string | null;
  userAgent: string | null;
  expiresAt: string;
};

export type AccountProfile = {
  id: string;
  email: string;
  displayName: string | null;
  status: string;
  emailVerifiedAt: string | null;
  mfaEnabled: boolean;
  oidcLinked: boolean;
};

export type MfaStatus = {
  enabled: boolean;
  recoveryCodesRemaining: number;
};

export type OidcIdentity = {
  id: string;
  issuer: string;
  subject: string;
  boundEmail: string | null;
  createdAt: string;
};

export type SupportGrant = {
  id: string;
  tenantId: string;
  projectId: string;
  email: string;
  userId: string | null;
  scopes: string[];
  expiresAt: string;
  status: string;
  createdAt: string;
  revokedAt: string | null;
  inviteToken: string | null;
};

export type WebhookSubscription = {
  id: string;
  tenantId: string;
  projectId: string | null;
  name: string;
  url: string;
  secretMasked: string;
  topics: string[];
  status: string;
  failureCount: number;
  lastDeliveredAt: string | null;
  createdAt: string;
};

export type ApiKey = {
  id: string;
  name: string;
  keyPrefix: string;
  scopes: string[];
  status: string;
  expiresAt: string | null;
  lastUsedAt: string | null;
  createdAt: string;
};

export type AuditEvent = {
  id: string;
  projectId: string | null;
  actorType: string;
  actorId: string | null;
  eventType: string;
  resourceType: string;
  resourceId: string | null;
  before: Record<string, unknown> | null;
  after: Record<string, unknown> | null;
  metadata: Record<string, unknown> | null;
  grantId: string | null;
  ip: string | null;
  userAgent: string | null;
  createdAt: string;
};

export type AuditFacetValue = {
  value: string;
  count: number;
};

export type AuditFacets = {
  eventTypes: AuditFacetValue[];
  actorTypes: AuditFacetValue[];
  resourceTypes: AuditFacetValue[];
};

export type AuditEventPage = {
  items: AuditEvent[];
  total: number;
  limit: number;
  offset: number;
  facets: AuditFacets;
};

/** Roles that may manage members/groups/projects; others read-only. */
export const MANAGE_ROLES = new Set(["owner", "admin"]);

export function canManage(role: string | undefined): boolean {
  return role !== undefined && MANAGE_ROLES.has(role);
}

/** Roles that may read the tenant-wide audit trail (PRD §11.6.2). */
export const AUDIT_ROLES = new Set(["owner", "admin", "auditor"]);

export function canAudit(role: string | undefined): boolean {
  return role !== undefined && AUDIT_ROLES.has(role);
}

async function bearerFromCookies(): Promise<string | null> {
  const store = await cookies();
  return store.get(ACCESS_COOKIE)?.value ?? null;
}

/** GET an API path with session auth when enforcement requires it. */
export async function settingsGet<T>(path: string): Promise<T> {
  const headers: Record<string, string> = {};
  if (authEnforced()) {
    const bearer = await bearerFromCookies();
    if (!bearer) {
      throw new ApiRequestError("authentication required", {
        status: 401,
        code: "AUTH_REQUIRED",
      });
    }
    headers.Authorization = `Bearer ${bearer}`;
  }
  const response = await fetch(`${apiBaseUrl()}${path}`, {
    headers,
    cache: "no-store",
    signal: AbortSignal.timeout(10000),
  });
  if (!response.ok) {
    let code = "HTTP_ERROR";
    let message = `API returned HTTP ${response.status}`;
    try {
      const payload = (await response.json()) as { error?: { code?: string; message?: string } };
      if (payload.error?.code) {
        code = payload.error.code;
        message = payload.error.message ?? message;
      }
    } catch {
      // keep defaults
    }
    throw new ApiRequestError(message, { status: response.status, code });
  }
  return (await response.json()) as T;
}

/**
 * Resolve the tenant for the settings area from the URL slug. Dev mode lists
 * every tenant for the dev principal; jwt mode only the caller's memberships.
 */
export async function getSettingsTenant(tenantSlug: string): Promise<SettingsTenant> {
  const tenants = await settingsGet<SettingsTenant[]>("/api/v1/tenants");
  const match = tenants.find((tenant) => tenant.slug === tenantSlug);
  if (!match) {
    throw new ApiRequestError("tenant not found", { status: 404, code: "TENANT_NOT_FOUND" });
  }
  return match;
}

export async function getMembers(tenantId: string): Promise<SettingsMember[]> {
  return settingsGet<SettingsMember[]>(`/api/v1/tenants/${tenantId}/members`);
}

export async function getApprovalDelegations(
  tenantId: string,
): Promise<ApprovalDelegation[]> {
  return settingsGet<ApprovalDelegation[]>(
    `/api/v1/tenants/${tenantId}/approval-delegations`,
  );
}

export async function getWebhookDeliveries(
  tenantId: string,
  options: { status?: string; dlq?: boolean; subscriptionId?: string; limit?: number; offset?: number } = {},
): Promise<{ items: SettingsWebhookDelivery[]; total: number; limit: number; offset: number }> {
  const params = new URLSearchParams();
  if (options.status) params.set("status", options.status);
  if (options.dlq) params.set("dlq", "true");
  if (options.subscriptionId) params.set("subscriptionId", options.subscriptionId);
  params.set("limit", String(options.limit ?? 50));
  params.set("offset", String(options.offset ?? 0));
  return settingsGet<{
    items: SettingsWebhookDelivery[];
    total: number;
    limit: number;
    offset: number;
  }>(`/api/v1/tenants/${tenantId}/webhook-deliveries?${params.toString()}`);
}

export async function getGroups(tenantId: string): Promise<SettingsGroup[]> {
  return settingsGet<SettingsGroup[]>(`/api/v1/tenants/${tenantId}/groups`);
}

export async function getGroupMembers(
  tenantId: string,
  groupId: string,
): Promise<SettingsGroupMember[]> {
  return settingsGet<SettingsGroupMember[]>(
    `/api/v1/tenants/${tenantId}/groups/${groupId}/members`,
  );
}

export async function getProjects(tenantId: string): Promise<SettingsProject[]> {
  const all = await settingsGet<SettingsProject[]>("/api/v1/projects");
  return all.filter((project) => project.tenantId === tenantId);
}

export async function getAccountProfile(): Promise<AccountProfile> {
  return settingsGet<AccountProfile>("/api/v1/auth/me");
}

export async function getAccountSessions(): Promise<AccountSession[]> {
  return settingsGet<AccountSession[]>("/api/v1/auth/me/sessions");
}

export async function getMfaStatus(): Promise<MfaStatus> {
  return settingsGet<MfaStatus>("/api/v1/auth/mfa/status");
}

export async function getOidcIdentities(): Promise<OidcIdentity[]> {
  return settingsGet<OidcIdentity[]>("/api/v1/auth/oidc/identities");
}

export async function getOidcStatus(): Promise<{ enabled: boolean }> {
  return settingsGet<{ enabled: boolean }>("/api/v1/auth/oidc/status");
}

export async function getSupportGrants(tenantId: string): Promise<SupportGrant[]> {
  const response = await settingsGet<{ grants: SupportGrant[] }>(
    `/api/v1/tenants/${tenantId}/support-grants`,
  );
  return response.grants;
}

export async function getWebhooks(tenantId: string): Promise<WebhookSubscription[]> {
  const response = await settingsGet<{ webhooks: WebhookSubscription[] }>(
    `/api/v1/tenants/${tenantId}/webhooks`,
  );
  return response.webhooks;
}

export async function getApiKeys(tenantId: string): Promise<ApiKey[]> {
  return settingsGet<ApiKey[]>(`/api/v1/tenants/${tenantId}/api-keys`);
}

export async function getAuditEvents(
  tenantId: string,
  query: string,
): Promise<AuditEventPage> {
  const suffix = query ? `?${query}` : "";
  return settingsGet<AuditEventPage>(
    `/api/v1/tenants/${tenantId}/audit-events${suffix}`,
  );
}
