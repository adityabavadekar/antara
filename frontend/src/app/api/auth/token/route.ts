import { NextResponse, type NextRequest } from "next/server";

import { SESSION_COOKIE, tokenExpiry } from "@/lib/session";

/** Same-origin only: browser code needs the token for direct API calls such as uploads. */
export function GET(request: NextRequest) {
  const token = request.cookies.get(SESSION_COOKIE)?.value;
  const exp = token ? tokenExpiry(token) : null;
  if (!token || !exp || exp * 1000 <= Date.now()) {
    return NextResponse.json({ detail: "signed out" }, { status: 401, headers: { "Cache-Control": "no-store" } });
  }
  let email: string | null = null;
  try {
    email = JSON.parse(atob(token.split(".")[1].replace(/-/g, "+").replace(/_/g, "/"))).sub ?? null;
  } catch {}
  return NextResponse.json({ token, email, exp }, { headers: { "Cache-Control": "no-store" } });
}
