import type { Metadata } from "next";
import { Inter } from "next/font/google";
import "./globals.css";
import { Providers } from "./providers";
import { PALETTE_INIT_SCRIPT } from "@/components/theme/palette-provider";
import { SiteNavbar } from "@/components/navigation/site-navbar";
import { getCurrentUser } from "@/lib/auth";

const inter = Inter({ subsets: ["latin"] });

export const metadata: Metadata = {
  title: "Docstride",
  description: "Docstride — spec-driven project management for humans and agents",
};

export default async function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  // Session user for the global navbar (null for visitors / unreachable API — getCurrentUser
  // never throws). Auth gating stays in (app)/layout via requireAuth().
  const user = await getCurrentUser();
  const navUser = user ? { username: user.username, email: user.email } : null;

  return (
    <html lang="en" suppressHydrationWarning>
      <body className={inter.className} suppressHydrationWarning>
        {/* Apply the saved accent palette before paint to avoid a flash of the default theme. */}
        <script dangerouslySetInnerHTML={{ __html: PALETTE_INIT_SCRIPT }} />
        <Providers>
          <SiteNavbar user={navUser} />
          {children}
        </Providers>
      </body>
    </html>
  );
}