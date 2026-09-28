import { ExternalLink as ExternalIcon } from "lucide-react";

import { cn } from "@/lib/utils";

/** A link out to an operator tool. When the URL is not configured it renders as plain text
 *  with the reason, so a missing link is visible rather than silently absent. */
export function ExternalLink({
  href,
  children,
  missing,
  className,
}: {
  href: string | null | undefined;
  children: React.ReactNode;
  /** Shown when href is empty, e.g. "set ANTARA_MLFLOW_PUBLIC_URL". */
  missing?: string;
  className?: string;
}) {
  if (!href) {
    return (
      <span className={cn("text-ink-muted", className)} title={missing}>
        {children}
        {missing ? <span className="text-xs"> (not linked: {missing})</span> : null}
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
