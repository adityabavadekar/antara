import type { LucideIcon } from "lucide-react";
import {
  Activity,
  Boxes,
  Clock,
  Database,
  LayoutDashboard,
  Wand2,
} from "lucide-react";

export type NavItem = {
  title: string;
  href: string;
  icon: LucideIcon;
  description: string;
};

/** Sidebar order is the order an operator works in: what is running, what data exists,
 *  then inference, its output, its quality, and finally governance. */
export const nav: NavItem[] = [
  {
    title: "Overview",
    href: "/",
    icon: LayoutDashboard,
    description: "Model in production, pipeline state, health, recent activity",
  },
  {
    title: "Corpus",
    href: "/corpus",
    icon: Database,
    description: "Coverage, gaps, triplet yield, validation state",
  },
  {
    title: "Inference",
    href: "/inference",
    icon: Wand2,
    description: "Interpolate a frame pair and inspect the result",
  },
  {
    title: "Timeline",
    href: "/timeline",
    icon: Clock,
    description: "A densified sequence, original against interpolated",
  },
  {
    title: "Evaluation",
    href: "/evaluation",
    icon: Activity,
    description: "Metrics per sensor, regime and gap duration",
  },
  {
    title: "Model",
    href: "/model",
    icon: Boxes,
    description: "Model card, promotion history, lineage",
  },
];
