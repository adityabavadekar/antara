"use client";

import { KeyRound, Satellite } from "lucide-react";
import { useRef, useState } from "react";

import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { API_BASE } from "@/lib/api";

export function LoginForm({
  next,
  expired,
  demo,
}: {
  next: string;
  expired: boolean;
  demo: { email: string; password: string } | null;
}) {
  const email = useRef<HTMLInputElement>(null);
  const password = useRef<HTMLInputElement>(null);
  const [error, setError] = useState<string | null>(expired ? "Your session ended. Sign in again." : null);
  const [busy, setBusy] = useState(false);

  async function submit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = new FormData(e.currentTarget);
    setBusy(true);
    setError(null);
    try {
      const res = await fetch(`${API_BASE}/v1/auth/login`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ email: form.get("email"), password: form.get("password") }),
      });
      const body = (await res.json().catch(() => ({}))) as { access_token?: string; detail?: string };
      if (!res.ok || !body.access_token) {
        setError(body.detail ?? `Sign-in failed (${res.status})`);
        return;
      }
      const saved = await fetch("/api/auth/session", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ token: body.access_token }),
      });
      if (!saved.ok) {
        setError("Could not start the session.");
        return;
      }
      location.assign(next);
    } catch {
      setError("API unreachable.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="flex min-h-svh items-center justify-center bg-muted/40 p-4">
      <Card className="w-full max-w-sm">
        <CardHeader>
          <div className="mb-2 flex size-9 items-center justify-center rounded-lg bg-primary text-primary-foreground">
            <Satellite className="size-5" aria-hidden />
          </div>
          <CardTitle>Sign in to Antara</CardTitle>
          <CardDescription>Accounts are issued by the administrator.</CardDescription>
        </CardHeader>
        <CardContent>
          <form onSubmit={submit} className="space-y-4">
            <label className="block space-y-1.5 text-sm">
              <span>Email</span>
              <Input ref={email} name="email" type="email" autoComplete="username" required autoFocus />
            </label>
            <label className="block space-y-1.5 text-sm">
              <span>Password</span>
              <Input ref={password} name="password" type="password" autoComplete="current-password" required />
            </label>
            {error ? (
              <p role="alert" className="text-sm text-error">
                {error}
              </p>
            ) : null}
            <Button type="submit" className="w-full" disabled={busy}>
              {busy ? "Signing in…" : "Sign in"}
            </Button>
          </form>
          {demo ? (
            <button
              type="button"
              onClick={() => {
                if (email.current) email.current.value = demo.email;
                if (password.current) password.current.value = demo.password;
                setError(null);
                password.current?.focus();
              }}
              className="mt-4 flex w-full items-center gap-3 rounded-lg border border-dashed px-3 py-2.5 text-left text-sm transition-colors hover:border-primary hover:bg-primary/5"
            >
              <KeyRound aria-hidden className="size-4 shrink-0 text-primary" />
              <span className="min-w-0">
                <span className="block font-medium">Fill demo credentials</span>
                <span className="block truncate font-mono text-xs text-muted-foreground">{demo.email}</span>
              </span>
            </button>
          ) : null}
        </CardContent>
      </Card>
    </div>
  );
}
