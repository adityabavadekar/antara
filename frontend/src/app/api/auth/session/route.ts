import { NextResponse, type NextRequest } from "next/server";

import { API_BASE } from "@/lib/api";
import { SESSION_COOKIE, tokenExpiry } from "@/lib/session";

/** Store a token the browser got from the API, after the API confirms it is valid. */
export async function POST(request: NextRequest) {
  const body = (await request.json().catch(() => null)) as { token?: unknown } | null;
  const token = typeof body?.token === "string" ? body.token : "";
  const exp = token ? tokenExpiry(token) : null;
  if (!exp || exp * 1000 <= Date.now()) return NextResponse.json({ detail: "invalid token" }, { status: 400 });
  const me = await fetch(`${API_BASE}/v1/auth/me`, {
    headers: { Authorization: `Bearer ${token}` },
    cache: "no-store",
  }).catch(() => null);
  if (!me?.ok) return NextResponse.json({ detail: "token rejected by the API" }, { status: 401 });
  const res = NextResponse.json({ ok: true });
  res.cookies.set(SESSION_COOKIE, token, {
    httpOnly: true,
    secure: request.nextUrl.protocol === "https:",
    sameSite: "lax",
    path: "/",
    maxAge: Math.max(0, exp - Math.floor(Date.now() / 1000)),
  });
  return res;
}

export async function DELETE() {
  const res = NextResponse.json({ ok: true });
  res.cookies.delete(SESSION_COOKIE);
  return res;
}
