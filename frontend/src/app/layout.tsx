import type { Metadata } from "next";
import { Geist } from "next/font/google";

import { contrastBootScript } from "@/lib/contrast";
import { Shell } from "@/components/layout/shell";
import { SkipToMain } from "@/components/layout/skip-to-main";
import { ThemeProvider } from "@/components/layout/theme-provider";
import { cn } from "@/lib/utils";
import "./globals.css";

const geist = Geist({ subsets: ["latin"], variable: "--font-sans" });

export const metadata: Metadata = {
  title: "Antara",
  description: "Temporal densification of geostationary thermal-infrared satellite imagery",
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en" className={cn("font-sans", geist.variable)} suppressHydrationWarning>
      <head>
        {/* Applies a saved high-contrast choice before first paint. */}
        <script dangerouslySetInnerHTML={{ __html: contrastBootScript }} />
      </head>
      <body className="antialiased">
        <ThemeProvider>
          <SkipToMain />
          <Shell>{children}</Shell>
        </ThemeProvider>
      </body>
    </html>
  );
}
