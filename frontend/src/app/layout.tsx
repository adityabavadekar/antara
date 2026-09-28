import type { Metadata } from "next";
import { Geist } from "next/font/google";

import { ConfigProvider } from "@/components/config-provider";
import { Unavailable } from "@/components/layout/panel";
import { contrastBootScript } from "@/lib/contrast";
import { getConfig } from "@/lib/config";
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

export default async function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  const config = await getConfig();
  return (
    <html lang="en" className={cn("font-sans", geist.variable)} suppressHydrationWarning>
      <head>
        {/* Applies a saved high-contrast choice before first paint. */}
        <script dangerouslySetInnerHTML={{ __html: contrastBootScript }} />
      </head>
      <body className="antialiased">
        <ThemeProvider>
          <ConfigProvider value={config}>
            <SkipToMain />
            <Shell>
              {config ? (
                children
              ) : (
                <div className="p-4 sm:p-6">
                  <Unavailable className="rounded-xl border bg-card">
                    API config unavailable: GET /v1/config did not answer. Update or start the API, then reload.
                  </Unavailable>
                </div>
              )}
            </Shell>
          </ConfigProvider>
        </ThemeProvider>
      </body>
    </html>
  );
}
