"use client";

import { useState } from "react";

import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { setUrlParams } from "@/lib/url-state";

export type ModelTab = { value: string; label: string; content: React.ReactNode };

/** Model page tabs; the open tab is mirrored into `?tab=` so a view can be shared. */
export function ModelTabs({ tabs, initial }: { tabs: ModelTab[]; initial: string | undefined }) {
  const first = tabs[0]?.value;
  const [tab, setTab] = useState(tabs.some((t) => t.value === initial) ? initial! : first);
  return (
    <Tabs
      value={tab}
      onValueChange={(v) => {
        setTab(v);
        setUrlParams({ tab: v === first ? null : v });
      }}
      className="gap-4"
    >
      <div className="w-full overflow-x-auto pb-1">
        <TabsList aria-label="Model sections">
          {tabs.map((t) => (
            <TabsTrigger key={t.value} value={t.value} className="px-3">
              {t.label}
            </TabsTrigger>
          ))}
        </TabsList>
      </div>
      {tabs.map((t) => (
        <TabsContent key={t.value} value={t.value} className="space-y-4">
          {t.content}
        </TabsContent>
      ))}
    </Tabs>
  );
}
