import Link from "next/link";

import { SidebarNav } from "@/components/layout/sidebar-nav";
import { ThemeToggle } from "@/components/layout/theme-toggle";

export function Shell({ children }: { children: React.ReactNode }) {
  return (
    <div className="flex min-h-svh">
      <aside className="hidden w-56 shrink-0 flex-col border-r border-rule bg-surface md:flex">
        <Link href="/" className="block border-b border-rule px-4 py-4">
          <span className="text-sm font-semibold tracking-tight text-ink">Antara</span>
          <span className="mt-0.5 block text-xs text-ink-muted">Temporal densification</span>
        </Link>
        <SidebarNav />
        <div className="mt-auto border-t border-rule p-2">
          <ThemeToggle />
        </div>
      </aside>
      <main id="main" className="min-w-0 flex-1">
        {children}
      </main>
    </div>
  );
}
