import type { LucideIcon } from "lucide-react";
import { Activity, Boxes, Clock, CloudLightning, Database, LayoutDashboard, Wand2 } from "lucide-react";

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
      { title: "Overview", href: "/", icon: LayoutDashboard, description: "Served model, its accuracy, the data behind it and live health" },
      {
        title: "Nowcast",
        href: "/nowcast",
        icon: CloudLightning,
        description: "Storm cells whose cloud tops are cooling fast, from the 15-minute series",
      },
      { title: "Corpus", href: "/corpus", icon: Database, description: "What data exists, how complete it is and how many training triplets it yields" },
    ],
  },
  {
    title: "Workspaces",
    items: [
      { title: "Inference", href: "/inference", icon: Wand2, description: "Synthesize the frame between two observations and check it against the real one" },
      { title: "Timeline", href: "/timeline", icon: Clock, description: "A sequence with model frames inserted between observations" },
    ],
  },
  {
    title: "Quality",
    items: [
      { title: "Evaluation", href: "/evaluation", icon: Activity, description: "Held-out accuracy per sensor and gap, against the linear blend" },
      { title: "Model", href: "/model", icon: Boxes, description: "What is served, how it was trained and when to trust it" },
    ],
  },
];

export const nav: NavItem[] = navGroups.flatMap((g) => g.items);

export function isActive(pathname: string, href: string): boolean {
  return href === "/" ? pathname === "/" : pathname === href || pathname.startsWith(`${href}/`);
}
