"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

import { nav } from "@/lib/nav";
import { cn } from "@/lib/utils";

/** Third header tier: the six routes, in the order an operator works. Scrolls sideways on
 *  narrow screens rather than wrapping into an unreadable block. */
export function RouteNav() {
  const pathname = usePathname();

  return (
    <nav aria-label="Sections" className="border-b border-rule bg-primary print-hidden">
      <ul className="mx-auto flex max-w-screen-2xl overflow-x-auto px-2 sm:px-4">
        {nav.map(({ title, href, icon: Icon }) => {
          const active = href === "/" ? pathname === "/" : pathname === href || pathname.startsWith(`${href}/`);
          return (
            <li key={href} className="shrink-0">
              <Link
                href={href}
                aria-current={active ? "page" : undefined}
                className={cn(
                  "flex items-center gap-2 border-b-[3px] px-3 py-2.5 text-sm text-primary-foreground",
                  "focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-primary-foreground",
                  active ? "border-saffron font-semibold" : "border-transparent hover:bg-primary-hover",
                )}
              >
                <Icon aria-hidden className="size-4 shrink-0" />
                {title}
              </Link>
            </li>
          );
        })}
      </ul>
    </nav>
  );
}
