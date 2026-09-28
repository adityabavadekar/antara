"use client";

import { PanelLeftClose, PanelLeftOpen, PanelRightClose, PanelRightOpen } from "lucide-react";
import { useState } from "react";

import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";

type Rail = { title: string; content: React.ReactNode };

/** The workspace frame shared by Inference and Timeline: controls left, subject centre,
 *  measurements right, either rail collapsible. Below `lg` the columns stack in reading order
 *  and a collapsed rail keeps only its header, so the control that restores it stays put. */
export function WorkspaceColumns({
  id,
  left,
  right,
  children,
}: {
  id: string;
  left: Rail;
  right: Rail;
  children: React.ReactNode;
}) {
  const [leftOpen, setLeftOpen] = useState(true);
  const [rightOpen, setRightOpen] = useState(true);

  return (
    <div
      className="grid gap-4 lg:grid-cols-[var(--ws-l)_minmax(0,1fr)_var(--ws-r)]"
      style={
        {
          "--ws-l": leftOpen ? "minmax(15rem,18rem)" : "2.75rem",
          "--ws-r": rightOpen ? "minmax(16rem,21rem)" : "2.75rem",
        } as React.CSSProperties
      }
    >
      <RailBox id={`${id}-left`} side="left" rail={left} open={leftOpen} onToggle={() => setLeftOpen((o) => !o)} />
      <div className="min-w-0 space-y-4">{children}</div>
      <RailBox id={`${id}-right`} side="right" rail={right} open={rightOpen} onToggle={() => setRightOpen((o) => !o)} />
    </div>
  );
}

function RailBox({
  id,
  side,
  rail,
  open,
  onToggle,
}: {
  id: string;
  side: "left" | "right";
  rail: Rail;
  open: boolean;
  onToggle: () => void;
}) {
  const Icon =
    side === "left" ? (open ? PanelLeftClose : PanelLeftOpen) : open ? PanelRightClose : PanelRightOpen;
  const action = `${open ? "Collapse" : "Expand"} ${rail.title.toLowerCase()}`;
  return (
    <aside
      aria-labelledby={`${id}-title`}
      className={cn("min-w-0 border border-rule bg-surface", side === "left" ? "lg:order-first" : "lg:order-last")}
    >
      <div
        className={cn(
          "flex items-center justify-between gap-2 border-b border-rule px-3 py-2",
          !open && "lg:flex-col lg:border-b-0 lg:px-1",
        )}
      >
        <h2
          id={`${id}-title`}
          className={cn("text-sm font-semibold text-ink", !open && "lg:[writing-mode:vertical-rl] lg:order-last")}
        >
          {rail.title}
        </h2>
        <Button
          type="button"
          variant="ghost"
          size="icon-sm"
          aria-expanded={open}
          aria-controls={`${id}-body`}
          aria-label={action}
          title={action}
          onClick={onToggle}
        >
          <Icon aria-hidden />
        </Button>
      </div>
      <div id={`${id}-body`} hidden={!open}>
        {rail.content}
      </div>
    </aside>
  );
}
