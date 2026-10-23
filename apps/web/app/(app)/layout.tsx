import { requireAuth } from '@/lib/auth';
import { AppNav } from '@/components/navigation/main-nav';

export default async function AppLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  // Resolve the real signed-in user from the session cookie. If there is no valid
  // session, requireAuth() redirects to /login — we never fall back to a demo user,
  // which previously made every visitor (incl. Google sign-ins) appear as "alice".
  // The top bar (notifications + account menu) is the global SiteNavbar in the root layout.
  await requireAuth();

  // Fill the viewport under the 3rem top bar (not 100vh, which added a top bar's worth of empty
  // scroll and let full-height pages slide under the bar).
  return (
    <div className="min-h-[calc(100vh-3rem)] bg-background">
      {/* Body: vertical section rail (left) + page content. Flex row so the rail's width
          pushes the content column rather than overlaying it. */}
      <div className="flex">
        <AppNav />
        <main className="min-w-0 flex-1">{children}</main>
      </div>
    </div>
  );
}
