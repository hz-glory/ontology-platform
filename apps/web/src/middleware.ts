/**
 * Auth route protection (E4-T8).
 *
 * With enforcement on (``AUTH_ENFORCE=1`` or ``AUTH_MODE=jwt``) the workspace
 * and onboarding areas require a session cookie; auth pages redirect logged-in
 * users away. Dev/none auth modes keep the demo browsing flow open.
 */

import { NextResponse, type NextRequest } from "next/server";

import { ACCESS_COOKIE, REFRESH_COOKIE, authEnforced } from "@/lib/session";

const AUTH_PAGES = new Set(["/login", "/register"]);
const PROTECTED_PREFIXES = ["/w/", "/onboarding"];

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

  return NextResponse.next();
}

export const config = {
  matcher: ["/w/:path*", "/onboarding", "/login", "/register"],
};
