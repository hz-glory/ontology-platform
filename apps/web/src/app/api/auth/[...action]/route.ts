/**
 * Auth BFF route handler (E4-T8).
 *
 * Proxies ``/api/auth/*`` to the backend ``/api/v1/auth/*`` endpoints and
 * keeps both tokens in httpOnly cookies — the browser never sees a token.
 * ``login`` / ``register`` / ``accept-invite`` / ``refresh`` set the cookie
 * pair; ``logout`` revokes the refresh token and clears them.
 */

import { NextResponse, type NextRequest } from "next/server";

import { apiBaseUrl } from "@/lib/api";
import {
  ACCESS_COOKIE,
  REFRESH_COOKIE,
  accessCookie,
  clearAccessCookie,
  clearRefreshCookie,
  readCookie,
  refreshCookie,
} from "@/lib/session";

type TokenResponse = {
  access_token: string;
  refresh_token: string;
  access_expires_in: number;
};
/** Backend path and whether a success response issues a session. */
/** Backend responses issuing a session (BFF then seeds the cookie pair). */
const SESSION_ISSUING = new Set([
  "register",
  "login",
  "accept-invite",
  "refresh",
  "oidc/complete",
  "mfa/verify",
  "saml/acs",
]);

/** ``accept-invite`` wraps the token pair in ``session``; the others are flat.
 *  Backend responses are camelCase (ApiModel alias generator). */
function extractTokens(payload: unknown): TokenResponse | null {
  if (typeof payload !== "object" || payload === null) {
    return null;
  }
  const record = payload as Record<string, unknown>;
  const source =
    typeof record.session === "object" && record.session !== null ? record.session : record;
  const candidate = source as Record<string, unknown>;
  const accessToken = candidate.access_token ?? candidate.accessToken;
  const refreshToken = candidate.refresh_token ?? candidate.refreshToken;
  const expiresIn = candidate.access_expires_in ?? candidate.accessExpiresIn;
  if (
    typeof accessToken === "string" &&
    typeof refreshToken === "string" &&
    typeof expiresIn === "number"
  ) {
    return {
      access_token: accessToken,
      refresh_token: refreshToken,
      access_expires_in: expiresIn,
    };
  }
  return null;
}

function backendUrl(action: string): string {
  return `${apiBaseUrl()}/api/v1/auth/${action}`;
}

function withSessionCookies(
  backend: Response,
  payload: unknown,
): NextResponse {
  const tokens = extractTokens(payload);
  const response = NextResponse.json(payload, { status: backend.status });
  if (tokens) {
    response.headers.append(
      "Set-Cookie",
      accessCookie(tokens.access_token, tokens.access_expires_in),
    );
    response.headers.append("Set-Cookie", refreshCookie(tokens.refresh_token));
  }
  return response;
}

function withSessionRedirect(
  request: NextRequest,
  backend: Response,
  payload: unknown,
): NextResponse {
  const tokens = extractTokens(payload);
  const response = NextResponse.redirect(new URL("/", request.url), { status: 303 });
  if (tokens) {
    response.headers.append(
      "Set-Cookie",
      accessCookie(tokens.access_token, tokens.access_expires_in),
    );
    response.headers.append("Set-Cookie", refreshCookie(tokens.refresh_token));
  }
  return response;
}

async function forward(
  request: NextRequest,
  action: string,
  options: { method: "GET" | "POST"; bearerFrom?: string },
): Promise<Response> {
  const headers: Record<string, string> = {
    "Content-Type":
      action === "saml/acs"
        ? "application/x-www-form-urlencoded"
        : "application/json",
  };
  const bearerSource =
    options.bearerFrom === "cookie" ? readCookie(request, ACCESS_COOKIE) : null;
  if (bearerSource) {
    headers.Authorization = `Bearer ${bearerSource}`;
  }
  const body = options.method === "POST" ? await request.text() : undefined;
  return fetch(backendUrl(action), {
    method: options.method,
    headers,
    body: body && body.length > 0 ? body : undefined,
    cache: "no-store",
  });
}

/** POST actions the BFF forwards; ``logout`` is special-cased below. Multi-segment
 *  actions (``oidc/complete``) join the path segments for the whitelist. */
const FORWARDED_POST_ACTIONS = new Set([
  "login",
  "register",
  "accept-invite",
  "refresh",
  "logout",
  "oidc/complete",
  "mfa/verify",
  "mfa/setup",
  "mfa/enable",
  "mfa/disable",
  "mfa/recovery-codes",
  "change-password",
  "oidc/bind",
  "saml/acs",
]);

/** Identity actions that need the user's bearer, not the MFA challenge token. */
const BEARER_POST_ACTIONS = new Set([
  "mfa/setup",
  "mfa/enable",
  "mfa/disable",
  "mfa/recovery-codes",
  "change-password",
  "oidc/bind",
]);

async function handlePost(
  request: NextRequest,
  action: string,
): Promise<Response> {
  if (action === "logout") {
    const refreshToken = readCookie(request, REFRESH_COOKIE);
    const backend = await fetch(backendUrl("logout"), {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ refresh_token: refreshToken ?? "" }),
      cache: "no-store",
    });
    const response = new NextResponse(null, { status: backend.status === 204 ? 204 : backend.status });
    response.headers.append("Set-Cookie", clearAccessCookie());
    response.headers.append("Set-Cookie", clearRefreshCookie());
    return response;
  }

  const backend =
    action === "refresh"
      ? await forwardRefresh(request)
      : await forward(request, action, {
          method: "POST",
          bearerFrom: BEARER_POST_ACTIONS.has(action) ? "cookie" : undefined,
        });
  if (!backend.ok) {
    return NextResponse.json(await backend.json().catch(() => ({})), {
      status: backend.status,
    });
  }
  if (!SESSION_ISSUING.has(action)) {
    if (backend.status === 204) {
      return new NextResponse(null, { status: 204 });
    }
    return NextResponse.json(await backend.json().catch(() => ({})), {
      status: backend.status,
    });
  }
  const payload = await backend.json();
  if (action === "saml/acs") {
    return withSessionRedirect(request, backend, payload);
  }
  return withSessionCookies(backend, payload);
}

/** Forward with the refresh token injected from the cookie when absent. */
async function forwardRefresh(request: NextRequest): Promise<Response> {
  let body: Record<string, unknown> = {};
  try {
    body = (await request.json()) as Record<string, unknown>;
  } catch {
    body = {};
  }
  if (typeof body.refresh_token !== "string" || body.refresh_token.length < 16) {
    body.refresh_token = readCookie(request, REFRESH_COOKIE) ?? "";
  }
  return fetch(backendUrl("refresh"), {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
    cache: "no-store",
  });
}

async function handleMe(request: NextRequest): Promise<Response> {
  const backend = await forward(request, "me", { method: "GET", bearerFrom: "cookie" });
  if (backend.status !== 401) {
    return NextResponse.json(await backend.json().catch(() => ({})), {
      status: backend.status,
    });
  }
  // Access cookie expired: rotate once with the refresh cookie, retry /me.
  const refreshBackend = await fetch(backendUrl("refresh"), {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ refresh_token: readCookie(request, REFRESH_COOKIE) ?? "" }),
    cache: "no-store",
  });
  if (!refreshBackend.ok) {
    const response = NextResponse.json(await refreshBackend.json().catch(() => ({})), {
      status: refreshBackend.status,
    });
    response.headers.append("Set-Cookie", clearAccessCookie());
    response.headers.append("Set-Cookie", clearRefreshCookie());
    return response;
  }
  const rotated = extractTokens(await refreshBackend.json());
  if (!rotated) {
    const response = NextResponse.json(
      { error: { code: "INVALID_API_RESPONSE", message: "refresh returned no tokens", details: [] } },
      { status: 502 },
    );
    response.headers.append("Set-Cookie", clearAccessCookie());
    response.headers.append("Set-Cookie", clearRefreshCookie());
    return response;
  }
  const retry = await fetch(backendUrl("me"), {
    method: "GET",
    headers: { Authorization: `Bearer ${rotated.access_token}` },
    cache: "no-store",
  });
  const response = NextResponse.json(await retry.json().catch(() => ({})), {
    status: retry.status,
  });
  response.headers.append(
    "Set-Cookie",
    accessCookie(rotated.access_token, rotated.access_expires_in),
  );
  response.headers.append("Set-Cookie", refreshCookie(rotated.refresh_token));
  return response;
}

export async function POST(
  request: NextRequest,
  context: { params: Promise<{ action: string[] }> },
): Promise<Response> {
  const { action } = await context.params;
  const path = action.join("/");
  if (!path || !FORWARDED_POST_ACTIONS.has(path)) {
    return NextResponse.json(
      { error: { code: "NOT_FOUND", message: "Not Found", details: [] } },
      { status: 404 },
    );
  }
  if (path === "oidc/complete") {
    // Forward with session seeding (SESSION_ISSUING) but no bearer injection.
    const backend = await forward(request, path, { method: "POST" });
    if (!backend.ok) {
      return NextResponse.json(await backend.json().catch(() => ({})), {
        status: backend.status,
      });
    }
    const payload = await backend.json();
    return withSessionCookies(backend, payload);
  }
  return handlePost(request, path);
}

export async function GET(
  request: NextRequest,
  context: { params: Promise<{ action: string[] }> },
): Promise<Response> {
  const { action } = await context.params;
  const path = action.join("/");
  if (path === "me") {
    return handleMe(request);
  }
  if (path === "mfa/status" || path === "oidc/identities") {
    const backend = await forward(request, path, { method: "GET", bearerFrom: "cookie" });
    return NextResponse.json(await backend.json().catch(() => ({})), {
      status: backend.status,
    });
  }
  return NextResponse.json(
    { error: { code: "NOT_FOUND", message: "Not Found", details: [] } },
    { status: 404 },
  );
}
