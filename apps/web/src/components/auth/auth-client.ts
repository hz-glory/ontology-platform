"use client";

/** Shared BFF POST helper for the auth client components (E4-T8/T10). */

export type BffError = { error?: { code?: string; message?: string } };

export async function postJson(
  path: string,
  body: unknown,
): Promise<{ ok: boolean; payload: BffError | Record<string, unknown> }> {
  const response = await fetch(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  let payload: BffError | Record<string, unknown> = {};
  try {
    payload = (await response.json()) as BffError | Record<string, unknown>;
  } catch {
    payload = {};
  }
  return { ok: response.ok, payload };
}

export function errorMessage(payload: BffError | Record<string, unknown>, fallback: string): string {
  const error = (payload as BffError).error;
  return error?.message ?? fallback;
}
