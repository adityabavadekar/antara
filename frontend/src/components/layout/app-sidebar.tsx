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
import { isActive, navGroups } from "@/lib/nav";

const DEFAULT_REPO = "https://github.com/adityabavadekar/antara";

export function AppSidebar() {
  const pathname = usePathname();
  const { setOpenMobile } = useSidebar();
  const tools = [
    { title: "MLflow runs", href: "/recordings/mlflow-runs.png", icon: FlaskConical },
    { title: "Model registry", href: "/recordings/mlflow-registry.png", icon: BookOpen },
    { title: "Grafana", href: "/recordings/grafana-operations.png", icon: ChartLine },
    { title: "Source", href: DEFAULT_REPO, icon: GitBranch },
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
          <SidebarGroupLabel>Snapshots &amp; source</SidebarGroupLabel>
          <SidebarMenu>
            {tools.map(({ title, href, icon: Icon }) => (
              <SidebarMenuItem key={title}>
                <SidebarMenuButton asChild size="sm" tooltip={title}>
                  <a href={href} target="_blank" rel="noreferrer">
                    <Icon aria-hidden />
                    <span>{title}</span>
                    <span className="sr-only"> (opens in a new tab)</span>
                  </a>
                </SidebarMenuButton>
              </SidebarMenuItem>
            ))}
          </SidebarMenu>
        </SidebarGroup>
      </SidebarFooter>
      <SidebarRail />
    </Sidebar>
  );
}
