"use client";

import { Printer } from "lucide-react";

/** Opens the browser print dialog; "Save as PDF" there produces the report file. */
export function PrintButton() {
  return (
    <button
      type="button"
      onClick={() => window.print()}
      className="inline-flex h-9 items-center gap-2 border border-primary bg-primary px-3 text-sm text-primary-foreground hover:bg-primary-hover"
    >
      <Printer aria-hidden className="size-4" />
      Print or save as PDF
    </button>
  );
}
