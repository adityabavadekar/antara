"use client";

import { usePathname } from "next/navigation";

import { PageInfo } from "@/components/layout/page-info";
import { isActive, nav } from "@/lib/nav";

export function PageTitle() {
  const pathname = usePathname();
  const item = [...nav].sort((a, b) => b.href.length - a.href.length).find((n) => isActive(pathname, n.href));
  if (!item) return null;
  return (
    <div className="flex min-w-0 items-center gap-1.5">
      <h1 className="truncate text-base font-semibold">{item.title}</h1>
      <PageInfo />
      <p className="hidden truncate text-sm text-muted-foreground lg:block">{item.description}</p>
    </div>
  );
}
