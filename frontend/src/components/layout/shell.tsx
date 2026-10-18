import { cookies } from "next/headers";

import { AppHeader } from "@/components/layout/app-header";
import { AppSidebar } from "@/components/layout/app-sidebar";
import { SidebarInset, SidebarProvider } from "@/components/ui/sidebar";
import { TooltipProvider } from "@/components/ui/tooltip";
import { SESSION_COOKIE } from "@/lib/session";

function sessionEmail(token: string | undefined): string | null {
  try {
    return token ? (JSON.parse(atob(token.split(".")[1].replace(/-/g, "+").replace(/_/g, "/"))).sub ?? null) : null;
  } catch {
    return null;
  }
}

/** Sidebar state lives in a cookie so the server renders it as the user left it. */
export async function Shell({ children }: { children: React.ReactNode }) {
  const jar = await cookies();
  const email = sessionEmail(jar.get(SESSION_COOKIE)?.value);
  // Signed out means the sign-in page (the proxy redirects everything else): no shell, no polling.
  if (!email) return <main id="main">{children}</main>;
  const defaultOpen = jar.get("sidebar_state")?.value !== "false";
  return (
    <TooltipProvider delayDuration={200}>
      <SidebarProvider defaultOpen={defaultOpen}>
        <AppSidebar />
        <SidebarInset className="min-w-0">
          <AppHeader email={email} />
          <main id="main" tabIndex={-1} className="min-w-0 flex-1 outline-none">
            {children}
          </main>
        </SidebarInset>
      </SidebarProvider>
    </TooltipProvider>
  );
}
