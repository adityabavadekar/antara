"use client";

import { BookOpen, ChartLine, FlaskConical, GitBranch, Satellite } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";

import {
  Sidebar,
  SidebarContent,
  SidebarFooter,
  SidebarGroup,
  SidebarGroupLabel,
  SidebarHeader,
  SidebarMenu,
  SidebarMenuButton,
  SidebarMenuItem,
  SidebarRail,
  useSidebar,
} from "@/components/ui/sidebar";
import { apiUrl, type Links } from "@/lib/api";
import { isActive, navGroups } from "@/lib/nav";
import { usePoll } from "@/lib/use-poll";

const DEFAULT_REPO = "https://github.com/adityabavadekar/antara";

export function AppSidebar() {
  const pathname = usePathname();
  const { setOpenMobile } = useSidebar();
  const links = usePoll<Links>("/v1/links", 0);
  const l = links.result?.state === "ok" ? links.result.data : null;
  const loaded = links.result !== null;

  const tools = [
    { title: "MLflow", href: l?.mlflow ?? null, icon: FlaskConical },
    { title: "Grafana", href: l?.grafana ?? null, icon: ChartLine },
    { title: "API reference", href: apiUrl(l?.api_docs ?? "/docs"), icon: BookOpen },
    { title: "Source", href: l?.repo ?? DEFAULT_REPO, icon: GitBranch },
  ];

  return (
    <Sidebar collapsible="icon" className="print-hidden">
      <SidebarHeader>
        <SidebarMenu>
          <SidebarMenuItem>
            <SidebarMenuButton size="lg" asChild tooltip="Antara">
              <Link href="/" onClick={() => setOpenMobile(false)}>
                <span className="flex aspect-square size-8 items-center justify-center rounded-lg bg-sidebar-primary text-sidebar-primary-foreground">
                  <Satellite aria-hidden className="size-4" />
                </span>
                <span className="grid flex-1 text-left text-sm leading-tight">
                  <span className="truncate font-semibold">Antara</span>
                  <span className="truncate text-xs text-muted-foreground">Thermal IR densification</span>
                </span>
              </Link>
            </SidebarMenuButton>
          </SidebarMenuItem>
        </SidebarMenu>
      </SidebarHeader>

      <SidebarContent>
        <nav aria-label="Sections">
          {navGroups.map((group) => (
            <SidebarGroup key={group.title}>
              <SidebarGroupLabel>{group.title}</SidebarGroupLabel>
              <SidebarMenu>
                {group.items.map(({ title, href, icon: Icon }) => {
                  const active = isActive(pathname, href);
                  return (
                    <SidebarMenuItem key={href}>
                      <SidebarMenuButton asChild isActive={active} tooltip={title}>
                        <Link href={href} aria-current={active ? "page" : undefined} onClick={() => setOpenMobile(false)}>
                          <Icon aria-hidden />
                          <span>{title}</span>
                        </Link>
                      </SidebarMenuButton>
                    </SidebarMenuItem>
                  );
                })}
              </SidebarMenu>
            </SidebarGroup>
          ))}
        </nav>
      </SidebarContent>

      <SidebarFooter>
        <SidebarGroup className="p-0">
          <SidebarGroupLabel>Tools</SidebarGroupLabel>
          <SidebarMenu>
            {tools.map(({ title, href, icon: Icon }) => (
              <SidebarMenuItem key={title}>
                {href ? (
                  <SidebarMenuButton asChild size="sm" tooltip={title}>
                    <a href={href} target="_blank" rel="noreferrer">
                      <Icon aria-hidden />
                      <span>{title}</span>
                      <span className="sr-only"> (opens in a new tab)</span>
                    </a>
                  </SidebarMenuButton>
                ) : (
                  <SidebarMenuButton size="sm" disabled aria-disabled tooltip={loaded ? `${title}: not set` : title}>
                    <Icon aria-hidden />
                    <span>{title}</span>
                    {loaded ? <span className="ml-auto text-xs text-muted-foreground">not set</span> : null}
                  </SidebarMenuButton>
                )}
              </SidebarMenuItem>
            ))}
          </SidebarMenu>
        </SidebarGroup>
      </SidebarFooter>
      <SidebarRail />
    </Sidebar>
  );
}
