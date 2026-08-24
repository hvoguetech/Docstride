import Link from 'next/link';
import { requireAuth } from '@/lib/auth';
import { AppNav } from '@/components/navigation/main-nav';
import { Avatar, AvatarFallback } from '@/components/ui/avatar';
import { LogoutButton } from './logout-button';
import { NotificationBell } from '@/components/navigation/notification-bell';
import { ThemeToggle } from '@/components/theme-toggle';

export default async function AppLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  // Resolve the real signed-in user from the session cookie. If there is no valid
  // session, requireAuth() redirects to /login — we never fall back to a demo user,
  // which previously made every visitor (incl. Google sign-ins) appear as "alice".
  const displayUser = await requireAuth();

  return (
    <div className="min-h-screen bg-background">
      {/* Top bar — a floating panel on the tinted canvas (ROS shell). Kept at a total
          height of h-16 (pt-2 gutter + 56px panel) so the rails' `top-16` / `h-[calc(100vh-4rem)]`
          geometry is unchanged. */}
      <header className="sticky top-0 z-50 h-16 bg-background px-2 pt-2">
        <div className="panel flex h-full items-center gap-4 px-4">
          {/* Logo */}
          <Link href="/dashboard" className="flex items-center space-x-2">
            <div className="h-8 w-8 rounded bg-primary flex items-center justify-center">
              <span className="text-primary-foreground font-bold text-sm">R</span>
            </div>
            <span className="hidden font-bold sm:inline-block">
              Ramanaos
            </span>
          </Link>

          {/* User menu / global actions */}
          <div className="ml-auto flex items-center space-x-4">
            <ThemeToggle />
            <NotificationBell />
            <div className="flex items-center space-x-3">
              <Avatar className="h-8 w-8">
                <AvatarFallback>
                  {displayUser.username.charAt(0).toUpperCase()}
                </AvatarFallback>
              </Avatar>
              <div className="hidden md:block">
                <p className="text-sm font-medium">{displayUser.username}</p>
                <p className="text-xs text-muted-foreground">{displayUser.email}</p>
              </div>
            </div>
            <LogoutButton />
          </div>
        </div>
      </header>

      {/* Body: floating rail + page content on the tinted canvas. Horizontal gutters
          (pl/pr) + gap create the canvas gutters; no vertical padding so content height
          math (e.g. the Builder's h-[calc(100vh-4rem)]) is unchanged. */}
      <div className="flex gap-2 pl-2 pr-2">
        <AppNav />
        <main className="min-w-0 flex-1">{children}</main>
      </div>
    </div>
  );
}
