import { PageTitle } from "@/components/layout/page-title";
import { ContrastToggle, ThemeMenu } from "@/components/layout/theme-menu";
import { Separator } from "@/components/ui/separator";
import { SidebarTrigger } from "@/components/ui/sidebar";

export function AppHeader() {
  return (
    <header className="sticky top-0 z-20 flex h-14 shrink-0 items-center gap-3 border-b bg-background/95 px-4 backdrop-blur supports-[backdrop-filter]:bg-background/80 print-hidden">
      <SidebarTrigger variant="outline" className="size-8" />
      <Separator orientation="vertical" className="data-vertical:h-5 data-vertical:self-center" />
      <PageTitle />
      <div className="ml-auto flex min-w-0 items-center gap-2">
        <span className="rounded-full bg-secondary px-3 py-1 text-xs font-medium whitespace-nowrap">Recorded demo</span>
        <ContrastToggle />
        <ThemeMenu />
      </div>
    </header>
  );
}
