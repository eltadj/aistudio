import type { Metadata } from "next";
import type { ReactNode } from "react";
// Inter is bundled with the app (no font CDN), so captures are identical everywhere.
import "@fontsource-variable/inter/wght.css";
import "./globals.css";

export const metadata: Metadata = {
  title: "AI Animation Studio",
  description: "Console du studio d'animation natif IA",
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="fr" className="dark">
      <body>{children}</body>
    </html>
  );
}
