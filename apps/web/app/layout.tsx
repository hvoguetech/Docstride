import type { Metadata } from "next";
import { Geist, Geist_Mono } from "next/font/google";
import "./globals.css";
import { Providers } from "./providers";
import { PALETTE_INIT_SCRIPT } from "@/components/theme/palette-provider";
import { APP_NAME } from "@/components/brand/docstride-logo";

// ROS design system uses Geist (UI/display) + Geist Mono. Exposed as CSS vars so
// Tailwind's font-sans / font-mono (and the app-wide body font) resolve to them.
const geistSans = Geist({ subsets: ["latin"], variable: "--font-geist-sans" });
const geistMono = Geist_Mono({ subsets: ["latin"], variable: "--font-geist-mono" });

export const metadata: Metadata = {
  title: APP_NAME,
  description: `${APP_NAME} — spec-driven project management for humans and agents`,
};

export default function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <html lang="en" suppressHydrationWarning>
      <body className={`${geistSans.variable} ${geistMono.variable} font-sans`} suppressHydrationWarning>
        {/* Apply the saved accent palette before paint to avoid a flash of the default theme. */}
        <script dangerouslySetInnerHTML={{ __html: PALETTE_INIT_SCRIPT }} />
        <Providers>{children}</Providers>
      </body>
    </html>
  );
}