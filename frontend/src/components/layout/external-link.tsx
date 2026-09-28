import { ExternalLink as ExternalIcon } from "lucide-react";

import { cn } from "@/lib/utils";

/** Unconfigured links render as plain text with the reason, so the gap is visible. */
export function ExternalLink({
  href,
  children,
  missing,
  className,
}: {
  href: string | null | undefined;
  children: React.ReactNode;
  /** Tooltip when href is empty, e.g. "Not configured". */
  missing?: string;
  className?: string;
}) {
  if (!href) {
    return (
      <span className={cn("text-ink-muted", className)} title={missing}>
        {children}
      </span>
    );
  }
  return (
    <a
      href={href}
      target="_blank"
      rel="noreferrer"
      className={cn("print-url inline-flex items-center gap-1 text-primary underline-offset-2 hover:underline", className)}
    >
      {children}
      <ExternalIcon aria-hidden className="size-3 shrink-0" />
      <span className="sr-only"> (opens in a new tab)</span>
    </a>
  );
}
