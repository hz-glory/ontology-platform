/**
 * Server-side session context (E4-T8).
 *
 * Server Components under ``/w/**`` resolve the workspace from the session
 * cookies instead of the dev-context endpoint once auth is enforced: the
 * bearer from the ``odp_at`` cookie lists the caller's projects and the
 * slugs in the URL select the tenant/project pair. The returned shape is the
 * same ``DevContext`` the dev endpoint produces, so the read chains keep
 * working unchanged.
 */

import { cookies } from "next/headers";

import { apiBaseUrl, ApiRequestError, type DevContext } from "@/lib/api";
import { ACCESS_COOKIE, authEnforced } from "@/lib/session";

export type SessionMe = {
  id: string;
  email: string;
  displayName: string | null;
  status: string;
  tenantId: string | null;
  emailVerifiedAt: string | null;
};

type ProjectSummary = {
  id: string;
  tenantId: string;
  tenantSlug: string;
  tenantName: string;
  slug: string;
  name: string;
  status: string;
};

async function bearerFromCookies(): Promise<string | null> {
  const store = await cookies();
  return store.get(ACCESS_COOKIE)?.value ?? null;
}

function errorFrom(status: number, code: string, message: string): ApiRequestError {
  return new ApiRequestError(message, { status, code });
}

/** The backend ``/me`` payload for the session, or null when unauthenticated. */
export async function fetchSessionMe(): Promise<SessionMe | null> {
  const bearer = await bearerFromCookies();
  if (!bearer) {
    return null;
  }
  const response = await fetch(`${apiBaseUrl()}/api/v1/auth/me`, {
    headers: { Authorization: `Bearer ${bearer}` },
    cache: "no-store",
    signal: AbortSignal.timeout(10000),
  });
  if (!response.ok) {
    return null;
  }
  const payload = (await response.json()) as Record<string, unknown>;
  return {
    id: String(payload.id ?? ""),
    email: String(payload.email ?? ""),
    displayName: payload.display_name != null ? String(payload.display_name) : null,
    status: String(payload.status ?? ""),
    tenantId: payload.tenant_id != null ? String(payload.tenant_id) : null,
    emailVerifiedAt: payload.email_verified_at != null ? String(payload.email_verified_at) : null,
  };
}

/**
 * Resolve the workspace context from the session: the caller's project list
 * matched against the URL slugs. Raises 401 without a session and 404 when
 * the slugs do not match a project the caller can see.
 */
export async function fetchSessionContext(
  tenantSlug: string,
  projectSlug: string,
): Promise<DevContext> {
  const bearer = await bearerFromCookies();
  if (!bearer) {
    throw errorFrom(401, "AUTH_REQUIRED", "authentication required");
  }
  const response = await fetch(`${apiBaseUrl()}/api/v1/projects`, {
    headers: { Authorization: `Bearer ${bearer}` },
    cache: "no-store",
    signal: AbortSignal.timeout(10000),
  });
  if (!response.ok) {
    if (response.status === 401) {
      throw errorFrom(401, "AUTH_REQUIRED", "session expired");
    }
    throw errorFrom(502, "API_UPSTREAM", "failed to load session projects");
  }
  const projects = (await response.json()) as ProjectSummary[];
  const match = projects.find(
    (project) => project.tenantSlug === tenantSlug && project.slug === projectSlug,
  );
  if (!match) {
    throw errorFrom(404, "PROJECT_NOT_FOUND", "tenant or project not found");
  }
  return {
    mode: "dev",
    tenant: { id: match.tenantId, slug: match.tenantSlug, name: match.tenantName },
    project: { id: match.id, slug: match.slug, name: match.name },
  };
}

/** True when the SSR read chain should resolve context from the session. */
export function usingSessionContext(): boolean {
  return authEnforced();
}
