import type { LucideIcon } from "lucide-react";
import { Activity, Boxes, Clock, Database, LayoutDashboard, Wand2 } from "lucide-react";

export type NavItem = {
  title: string;
  href: string;
  icon: LucideIcon;
  description: string;
};

export type NavGroup = { title: string; items: NavItem[] };

/** Sidebar order follows an operator's workflow. */
export const navGroups: NavGroup[] = [
  {
    title: "Operations",
    items: [
      { title: "Overview", href: "/", icon: LayoutDashboard, description: "Served model, pipeline and health" },
      { title: "Corpus", href: "/corpus", icon: Database, description: "Coverage, validation and triplet yield" },
    ],
  },
  {
    title: "Workspaces",
    items: [
      { title: "Inference", href: "/inference", icon: Wand2, description: "Interpolate a frame pair" },
      { title: "Timeline", href: "/timeline", icon: Clock, description: "Densified sequence, native and interpolated" },
    ],
  },
  {
    title: "Quality",
    items: [
      { title: "Evaluation", href: "/evaluation", icon: Activity, description: "Test metrics per sensor and gap" },
      { title: "Model", href: "/model", icon: Boxes, description: "Model card, performance, lineage, history" },
    ],
  },
];

export const nav: NavItem[] = navGroups.flatMap((g) => g.items);

export function isActive(pathname: string, href: string): boolean {
  return href === "/" ? pathname === "/" : pathname === href || pathname.startsWith(`${href}/`);
}
