"use client";

/**
 * Client-side write helpers for the settings managers (E4-T9).
 *
 * All writes go through the ``/api/backend`` BFF proxy so tokens stay in
 * httpOnly cookies; errors surface as the backend's stable error codes.
 */

export type ApiFailure = { code: string; message: string; status: number };

async function request(
  path: string,
  init: { method: "POST" | "PATCH" | "PUT" | "DELETE"; body?: unknown; ifMatch?: string },
): Promise<{ ok: true } | { ok: false; failure: ApiFailure }> {
  const headers: Record<string, string> = { "Content-Type": "application/json" };
  if (init.ifMatch) {
    headers["If-Match"] = init.ifMatch;
  }
  const response = await fetch(`/api/backend/${path}`, {
    method: init.method,
    headers,
    body: init.body !== undefined ? JSON.stringify(init.body) : undefined,
  });
  if (response.ok) {
    return { ok: true };
  }
  let code = "HTTP_ERROR";
  let message = `请求失败（HTTP ${response.status}）`;
  try {
    const payload = (await response.json()) as { error?: { code?: string; message?: string } };
    if (payload.error?.code) {
      code = payload.error.code;
      message = payload.error.message ?? message;
    }
  } catch {
    // keep defaults
  }
  return { ok: false, failure: { code, message, status: response.status } };
}

export function apiPost(path: string, body: unknown, ifMatch?: string) {
  return request(path, { method: "POST", body, ifMatch });
}

export function apiPatch(path: string, body: unknown) {
  return request(path, { method: "PATCH", body });
}

export function apiPut(path: string, body: unknown, ifMatch?: string) {
  return request(path, { method: "PUT", body, ifMatch });
}

export function apiDelete(path: string) {
  return request(path, { method: "DELETE" });
}
