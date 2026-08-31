import { requireAuth } from '@/lib/auth';
import { AppShell } from '@/components/shell/app-shell';

export default async function AppLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  // Enforce auth server-side: no valid session → requireAuth() redirects to /login. The shell
  // itself resolves the signed-in user on the client (useCurrentUser) for the rail avatar/menu.
  await requireAuth();

  // The redesign shell — full-height dark rail + optional contextual side panel + page content
  // on the tinted canvas. Replaces the old sticky top bar + AppNav rail.
  return <AppShell>{children}</AppShell>;
}
