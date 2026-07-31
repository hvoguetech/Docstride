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
      {/* Top bar — branding + global actions only. The section navigation now lives in the
          vertical left rail (<AppNav />) below. */}
      <header className="sticky top-0 z-50 w-full border-b bg-background/95 backdrop-blur supports-[backdrop-filter]:bg-background/60">
        <div className="flex h-16 items-center gap-4 px-4">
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

      {/* Body: vertical section rail (left) + page content. Flex row so the rail's width
          pushes the content column rather than overlaying it. */}
      <div className="flex">
        <AppNav />
        <main className="min-w-0 flex-1">{children}</main>
      </div>
    </div>
  );
}
