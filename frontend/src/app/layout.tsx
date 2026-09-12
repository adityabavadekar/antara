import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "Antara",
  description:
    "Temporal densification of geostationary thermal-infrared satellite imagery",
};

export default function RootLayout({
  children,
}: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en">
      <body className="antialiased">
        <a
          href="#main"
          className="sr-only focus:not-sr-only focus:absolute focus:z-50 focus:bg-surface focus:p-3 focus:text-primary"
        >
          Skip to main content
        </a>
        {children}
      </body>
    </html>
  );
}
