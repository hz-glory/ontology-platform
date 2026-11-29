/**
 * Generic backend proxy (E4-T8).
 *
 * Client components call ``/api/backend/<path>`` instead of the API directly:
 * the proxy attaches the bearer token from the ``odp_at`` cookie so tokens
 * never reach browser JS. Only same-origin app code can reach it (the cookie
 * is httpOnly), and the allow-list keeps the surface to API v1 endpoints.
 */

import { NextResponse, type NextRequest } from "next/server";

import { apiBaseUrl } from "@/lib/api";
import { ACCESS_COOKIE, readCookie } from "@/lib/session";

const ALLOWED_METHODS = new Set(["GET", "POST", "PATCH", "PUT", "DELETE"]);
const HOP_BY_HOP = new Set(["connection", "keep-alive", "transfer-encoding", "content-length"]);

async function proxy(request: NextRequest, segments: string[]): Promise<Response> {
  if (segments.length === 0 || segments[0] !== "v1") {
    return NextResponse.json(
      { error: { code: "NOT_FOUND", message: "Not Found", details: [] } },
      { status: 404 },
    );
  }
  if (!ALLOWED_METHODS.has(request.method)) {
    return NextResponse.json(
      { error: { code: "METHOD_NOT_ALLOWED", message: "Method Not Allowed", details: [] } },
      { status: 405 },
    );
  }

  const url = new URL(request.url);
  const target = `${apiBaseUrl()}/api/${segments.join("/")}${url.search}`;
  const contentType = request.headers.get("content-type") ?? "";
  const isMultipart = contentType.toLowerCase().startsWith("multipart/form-data");
  const headers = new Headers();
  if (!isMultipart) {
    headers.set("Content-Type", "application/json");
  }
  const token = readCookie(request, ACCESS_COOKIE);
  if (token) {
    headers.set("Authorization", `Bearer ${token}`);
  }
  if (request.headers.get("If-Match")) {
    headers.set("If-Match", request.headers.get("If-Match") as string);
  }
  if (request.headers.get("Idempotency-Key")) {
    headers.set("Idempotency-Key", request.headers.get("Idempotency-Key") as string);
  }

  let backend: Response;
  try {
    if (isMultipart) {
      // CSV uploads: let fetch set the multipart boundary from the FormData.
      const form = await request.formData();
      backend = await fetch(target, {
        method: request.method,
        headers,
        body: form,
        cache: "no-store",
      });
    } else {
      const body =
        ALLOWED_METHODS.has(request.method) &&
        request.method !== "GET" &&
        request.method !== "DELETE"
          ? await request.text()
          : undefined;
      backend = await fetch(target, {
        method: request.method,
        headers,
        body: body && body.length > 0 ? body : undefined,
        cache: "no-store",
      });
    }
  } catch {
    return NextResponse.json(
      { error: { code: "API_UNREACHABLE", message: "API request failed", details: [] } },
      { status: 502 },
    );
  }

  // CSV/ZIP exports, images and PDF attachments are streamed through instead of
  // buffered, keeping memory footprint constant for potentially large files.
  const backendContentType = (backend.headers.get("content-type") ?? "").toLowerCase();
  const canStream =
    backendContentType.startsWith("text/csv") ||
    backendContentType.startsWith("application/zip") ||
    backendContentType.startsWith("image/") ||
    backendContentType.startsWith("application/pdf");
  // 204/304 must not carry a body (NextResponse rejects that combination).
  const hasBody = backend.status !== 204 && backend.status !== 304;
  let payload: BodyInit | null = null;
  if (hasBody) {
    if (canStream) {
      payload = backend.body;
    } else {
      const buffer = await backend.arrayBuffer();
      payload = buffer.byteLength > 0 ? buffer : null;
    }
  }
  const response = new NextResponse(payload, {
    status: backend.status,
    statusText: backend.statusText,
  });
  backend.headers.forEach((value, name) => {
    if (!HOP_BY_HOP.has(name.toLowerCase()) && name.toLowerCase() !== "set-cookie") {
      response.headers.set(name, value);
    }
  });
  return response;
}

type RouteContext = { params: Promise<{ path: string[] }> };

async function handle(request: NextRequest, context: RouteContext): Promise<Response> {
  const { path } = await context.params;
  return proxy(request, path);
}

export async function GET(request: NextRequest, context: RouteContext): Promise<Response> {
  return handle(request, context);
}

export async function POST(request: NextRequest, context: RouteContext): Promise<Response> {
  return handle(request, context);
}

export async function PATCH(request: NextRequest, context: RouteContext): Promise<Response> {
  return handle(request, context);
}

export async function PUT(request: NextRequest, context: RouteContext): Promise<Response> {
  return handle(request, context);
}

export async function DELETE(request: NextRequest, context: RouteContext): Promise<Response> {
  return handle(request, context);
}
