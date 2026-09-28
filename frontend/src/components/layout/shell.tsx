import Link from "next/link";

import { ContrastToggle } from "@/components/layout/contrast-toggle";
import { NoticeLine } from "@/components/layout/notice-line";
import { RouteNav } from "@/components/layout/route-nav";
import { SidebarNav } from "@/components/layout/sidebar-nav";
import { SiteFooter } from "@/components/layout/site-footer";
import { ThemeToggle } from "@/components/layout/theme-toggle";

/** Sidebar navigation beside a column holding the live pipeline notice, the page and the footer.
 *  Below md the sidebar gives way to the horizontal route bar, so phones keep navigation. The skip
 *  link precedes all of it (layout.tsx). */
export function Shell({ children }: { children: React.ReactNode }) {
  return (
    <div className="flex min-h-svh">
      <aside className="sticky top-0 hidden h-svh w-56 shrink-0 flex-col border-r border-rule bg-surface md:flex print-hidden">
        <Link href="/" className="block border-b border-rule px-4 py-4">
          <span className="text-sm font-semibold tracking-tight text-ink">Antara</span>
          <span className="mt-0.5 block text-xs text-ink-muted">Temporal densification</span>
        </Link>
        <SidebarNav />
        <div className="mt-auto flex flex-col gap-2 border-t border-rule p-2">
          <ContrastToggle />
          <ThemeToggle />
        </div>
      </aside>
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-20 print-hidden">
          <div className="md:hidden">
            <div className="flex items-center justify-between gap-2 border-b border-rule bg-surface px-4 py-2">
              <Link href="/" className="text-sm font-semibold text-ink">
                Antara
              </Link>
              <div className="flex items-center gap-2">
                <ContrastToggle />
                <ThemeToggle />
              </div>
            </div>
            <RouteNav />
          </div>
          <NoticeLine />
        </header>
        <main id="main" tabIndex={-1} className="min-w-0 flex-1 outline-none">
          {children}
        </main>
        <SiteFooter />
      </div>
    </div>
  );
}
