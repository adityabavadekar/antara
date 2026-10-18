"use client";

import { Info } from "lucide-react";
import { usePathname } from "next/navigation";

import { useConfig } from "@/components/config-provider";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle, DialogTrigger } from "@/components/ui/dialog";
import { isActive, nav } from "@/lib/nav";
import { pageHelp } from "@/lib/page-help";

export function PageInfo() {
  const pathname = usePathname();
  const cfg = useConfig();
  const item = [...nav].sort((a, b) => b.href.length - a.href.length).find((n) => isActive(pathname, n.href));
  const help = item ? pageHelp(item.href, cfg) : null;
  if (!item || !help) return null;
  return (
    <Dialog>
      <DialogTrigger asChild>
        <Button variant="ghost" size="icon" className="size-8 rounded-full" aria-label={`About ${item.title}`} title={`About ${item.title}`}>
          <Info aria-hidden />
        </Button>
      </DialogTrigger>
      <DialogContent className="max-h-[85svh] overflow-y-auto sm:max-w-2xl">
        <DialogHeader>
          <DialogTitle>{item.title}</DialogTitle>
          <DialogDescription className="leading-relaxed">{help.lead}</DialogDescription>
        </DialogHeader>
        <dl className="grid gap-x-6 gap-y-3 text-sm sm:grid-cols-2">
          {help.how.map((h) => (
            <div key={h.term}>
              <dt className="font-medium">{h.term}</dt>
              <dd className="text-muted-foreground">{h.text}</dd>
            </div>
          ))}
        </dl>
      </DialogContent>
    </Dialog>
  );
}
