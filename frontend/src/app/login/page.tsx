import { LoginForm } from "@/app/login/login-form";

export const metadata = { title: "Sign in · Antara" };

export default async function Page({ searchParams }: { searchParams: Promise<Record<string, string | string[]>> }) {
  const sp = await searchParams;
  const next = typeof sp.next === "string" && sp.next.startsWith("/") && !sp.next.startsWith("//") ? sp.next : "/";
  const { ANTARA_DEMO_EMAIL: email, ANTARA_DEMO_PASSWORD: password } = process.env;
  const demo = email && password ? { email, password } : null;
  return <LoginForm next={next} expired={sp.expired === "1"} demo={demo} />;
}
