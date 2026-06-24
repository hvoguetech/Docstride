import { getCurrentUser } from '@/lib/auth';
import { MainNav } from '@/components/navigation/main-nav';
import { Avatar, AvatarFallback } from '@/components/ui/avatar';
import { LogoutButton } from './logout-button';
import { NotificationBell } from '@/components/navigation/notification-bell';
import { ThemeToggle } from '@/components/theme-toggle';

export default async function AppLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  // Get current user - demo mode returns mock user
  const user = await getCurrentUser();

  // For demo, use mock user if not authenticated
  const displayUser = user || {
    id: 'demo-user-id',
    username: 'alice',
    email: 'alice@example.com',
    createdAt: '2024-01-01T00:00:00Z',
    updatedAt: '2024-01-20T00:00:00Z'
  };

  return (
    <div className="min-h-screen bg-background">
      {/* Top Navigation */}
      <header className="sticky top-0 z-50 w-full border-b bg-background/95 backdrop-blur supports-[backdrop-filter]:bg-background/60">
        <div className="container flex h-16 items-center">
          {/* Logo and main nav */}
          <div className="flex items-center space-x-8">
            <div className="flex items-center space-x-2">
              <div className="h-8 w-8 rounded bg-primary flex items-center justify-center">
                <span className="text-primary-foreground font-bold text-sm">GH</span>
              </div>
              <span className="hidden font-bold sm:inline-block">
                GitHub Projects Clone
              </span>
            </div>
            <MainNav />
          </div>

          {/* User menu */}
          <div className="flex flex-1 items-center justify-between space-x-2 md:justify-end">
            <div className="flex items-center space-x-4">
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
        </div>
      </header>

      {/* Main content area */}
      <div className="flex-1">
        {children}
      </div>
    </div>
  );
}