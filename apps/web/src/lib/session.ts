/**
 * Session cookie helpers for the auth BFF (E4-T8).
 *
 * Tokens never reach the browser's JS surface: the BFF route handlers store
 * the access/refresh pair in httpOnly cookies and attach the bearer header
 * server-side. SameSite=Lax keeps top-level navigation flows simple while
 * blocking cross-site form posts.
 */

import type { NextRequest } from "next/server";

export const ACCESS_COOKIE = "odp_at";
export const REFRESH_COOKIE = "odp_rt";

/** Last project path the user opened, used as the post-login landing target. */
export const LAST_WORKSPACE_COOKIE = "odp_last_workspace";
export const LAST_WORKSPACE_MAX_AGE_SECONDS = 2_592_000;

/** Matches the backend default ``jwt_refresh_ttl`` (30 days). */
export const REFRESH_MAX_AGE_SECONDS = 2_592_000;

type CookieOptions = {
  maxAge: number;
};

function cookieAttributes({ maxAge }: CookieOptions): string {
  const parts = [
    `Path=/`,
    `HttpOnly`,
    `SameSite=Lax`,
    `Max-Age=${Math.max(0, Math.floor(maxAge))}`,
  ];
  if (process.env.NODE_ENV === "production") {
    parts.push("Secure");
  }
  return parts.join("; ");
}

export function accessCookie(token: string, maxAgeSeconds: number): string {
  return `${ACCESS_COOKIE}=${token}; ${cookieAttributes({ maxAge: maxAgeSeconds })}`;
}

export function refreshCookie(token: string): string {
  return `${REFRESH_COOKIE}=${token}; ${cookieAttributes({ maxAge: REFRESH_MAX_AGE_SECONDS })}`;
}

export function clearAccessCookie(): string {
  return `${ACCESS_COOKIE}=; ${cookieAttributes({ maxAge: 0 })}`;
}

export function clearRefreshCookie(): string {
  return `${REFRESH_COOKIE}=; ${cookieAttributes({ maxAge: 0 })}`;
}

export function readCookie(request: NextRequest, name: string): string | null {
  return request.cookies.get(name)?.value ?? null;
}

/**
 * Auth enforcement for the middleware. ``AUTH_MODE=jwt`` (or an explicit
 * ``AUTH_ENFORCE=1``) protects ``/w/**`` and ``/onboarding``; dev/none modes
 * keep the demo browsing flow open, matching the backend's ``AUTH_MODE``.
 */
export function authEnforced(): boolean {
  return process.env.AUTH_ENFORCE === "1" || process.env.AUTH_MODE === "jwt";
}
