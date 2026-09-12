"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

import { nav } from "@/lib/nav";
import { cn } from "@/lib/utils";

export function SidebarNav() {
  const pathname = usePathname();

  return (
    <nav aria-label="Sections" className="flex flex-col gap-px p-2">
      {nav.map(({ title, href, icon: Icon }) => {
        const active = href === "/" ? pathname === "/" : pathname.startsWith(href);
        return (
          <Link
            key={href}
            href={href}
            aria-current={active ? "page" : undefined}
            className={cn(
              "flex items-center gap-2 px-3 py-2 text-sm",
              active
                ? "bg-primary text-primary-foreground"
                : "text-ink-muted hover:bg-page hover:text-ink",
            )}
          >
            <Icon aria-hidden className="size-4 shrink-0" />
            {title}
          </Link>
        );
      })}
    </nav>
  );
}
