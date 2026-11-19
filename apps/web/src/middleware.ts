/**
 * Auth route protection (E4-T8).
 *
 * With enforcement on (``AUTH_ENFORCE=1`` or ``AUTH_MODE=jwt``) the workspace
 * and onboarding areas require a session cookie; auth pages redirect logged-in
 * users away. Dev/none auth modes keep the demo browsing flow open.
 */

import { NextResponse, type NextRequest } from "next/server";

import {
  ACCESS_COOKIE,
  LAST_WORKSPACE_COOKIE,
  LAST_WORKSPACE_MAX_AGE_SECONDS,
  REFRESH_COOKIE,
  authEnforced,
} from "@/lib/session";

const AUTH_PAGES = new Set(["/login", "/register"]);
const PROTECTED_PREFIXES = ["/w/", "/onboarding"];
const PROJECT_PATH = /^\/w\/([^/]+)\/p\/([^/]+)/;

export function middleware(request: NextRequest) {
  const { pathname, search } = request.nextUrl;
  const hasSession =
    request.cookies.has(ACCESS_COOKIE) || request.cookies.has(REFRESH_COOKIE);

  const isProtected = PROTECTED_PREFIXES.some(
    (prefix) => pathname === prefix || pathname.startsWith(prefix),
  );
  if (authEnforced() && isProtected && !hasSession) {
    const login = new URL("/login", request.url);
    login.searchParams.set("next", `${pathname}${search}`);
    return NextResponse.redirect(login);
  }

  if (authEnforced() && AUTH_PAGES.has(pathname) && hasSession) {
    const next = request.nextUrl.searchParams.get("next");
    const target = next && next.startsWith("/") ? next : "/";
    return NextResponse.redirect(new URL(target, request.url));
  }

  const response = NextResponse.next();

  // Remember the last project workspace so /login can return users to it.
  const projectMatch = PROJECT_PATH.exec(pathname);
  if (projectMatch) {
    response.cookies.set({
      name: LAST_WORKSPACE_COOKIE,
      value: `/w/${projectMatch[1]}/p/${projectMatch[2]}`,
      path: "/",
      maxAge: LAST_WORKSPACE_MAX_AGE_SECONDS,
      sameSite: "lax",
      httpOnly: true,
    });
  }

  return response;
}

export const config = {
  matcher: ["/w/:path*", "/onboarding", "/login", "/register"],
};
