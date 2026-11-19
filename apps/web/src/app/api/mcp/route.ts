/**
 * MCP tool test bench proxy (P0-3).
 *
 * The browser never talks to the MCP service directly: this same-origin route
 * attaches either the pasted API key or the httpOnly session bearer, plus the
 * project scope header. Only JSON-RPC payloads are forwarded.
 */

import { NextResponse, type NextRequest } from "next/server";

import { ACCESS_COOKIE, readCookie } from "@/lib/session";

const MCP_URL =
  process.env.MCP_INTERNAL_URL ??
  process.env.NEXT_PUBLIC_MCP_URL ??
  "http://localhost:8001/mcp";

type ProxyBody = {
  projectId?: string;
  apiKey?: string;
  payload?: unknown;
};

export async function POST(request: NextRequest): Promise<Response> {
  let body: ProxyBody;
  try {
    body = (await request.json()) as ProxyBody;
  } catch {
    return NextResponse.json(
      { error: { code: "INVALID_JSON", message: "request body must be JSON" } },
      { status: 400 },
    );
  }

  if (!body.payload || typeof body.payload !== "object") {
    return NextResponse.json(
      { error: { code: "INVALID_PAYLOAD", message: "payload must be a JSON-RPC object" } },
      { status: 400 },
    );
  }

  const headers = new Headers({ "Content-Type": "application/json" });
  if (body.projectId) {
    headers.set("X-Project-Id", body.projectId);
  }
  if (body.apiKey) {
    headers.set("X-API-Key", body.apiKey);
  } else {
    const token = readCookie(request, ACCESS_COOKIE);
    if (token) {
      headers.set("Authorization", `Bearer ${token}`);
    }
  }

  let backend: Response;
  try {
    backend = await fetch(MCP_URL, {
      method: "POST",
      headers,
      body: JSON.stringify(body.payload),
      cache: "no-store",
      signal: AbortSignal.timeout(20000),
    });
  } catch {
    return NextResponse.json(
      {
        error: {
          code: "MCP_UNREACHABLE",
          message: "MCP service is unreachable; check MCP_INTERNAL_URL",
        },
      },
      { status: 502 },
    );
  }

  const text = await backend.text();
  return new NextResponse(text, {
    status: backend.status,
    headers: {
      "Content-Type": backend.headers.get("content-type") ?? "application/json",
    },
  });
}
