import { NextResponse, type NextRequest } from "next/server";

import { SESSION_COOKIE, tokenExpiry } from "@/lib/session";

/** Signed-out visitors go to /login. The API still verifies the token on every call. */
export function proxy(request: NextRequest) {
  const token = request.cookies.get(SESSION_COOKIE)?.value;
  const exp = token ? tokenExpiry(token) : null;
  if (exp && exp * 1000 > Date.now()) return NextResponse.next();
  const url = new URL("/login", request.url);
  const next = request.nextUrl.pathname + request.nextUrl.search;
  if (next !== "/") url.searchParams.set("next", next);
  const res = NextResponse.redirect(url);
  if (token) res.cookies.delete(SESSION_COOKIE);
  return res;
}

export const config = {
  matcher: ["/((?!login|api/auth|_next/static|_next/image|favicon.ico).*)"],
};
