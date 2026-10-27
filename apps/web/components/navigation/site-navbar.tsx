'use client';

import Link from 'next/link';
import { usePathname } from 'next/navigation';
import { ArrowRight } from 'lucide-react';

import { cn } from '@/lib/utils';
import { NotificationBell } from '@/components/navigation/notification-bell';
import { UserMenu } from '@/components/navigation/user-menu';
import { APP_NAME, DocstrideMark } from '@/components/brand/docstride-logo';

export interface SiteNavbarUser {
  username: string;
  email?: string | null;
}

// Full-screen auth flows keep their own split layout — no global bar there.
const HIDDEN_PREFIXES = ['/login', '/register', '/callback', '/logout'];

// In-page anchors for the marketing landing page (`/`).
const LANDING_LINKS = [
  { href: '#how', label: 'How it works' },
  { href: '#features', label: 'Platform' },
  { href: '#accountability', label: 'Accountability' },
  { href: '/user-guide.html', label: 'Docs' },
];

/**
 * The one top bar for the whole app, rendered from the root layout. Auth-aware: a signed-in
 * user gets notifications + the account menu; a visitor gets Sign in / Start free. On the
 * landing page it adds the section links and is forced dark (the landing page is
 * always-dark). Height stays h-12 — page layouts size themselves with calc(100vh-3rem).
 */
export function SiteNavbar({ user }: { user: SiteNavbarUser | null }) {
  const pathname = usePathname() || '/';
  if (HIDDEN_PREFIXES.some((p) => pathname === p || pathname.startsWith(`${p}/`))) return null;

  const isLanding = pathname === '/';

  return (
    <header
      className={cn(
        'sticky top-0 z-50 w-full border-b',
        isLanding
          // `.dark` scopes the dark theme tokens to the bar so it matches the dark landing page.
          ? 'dark bg-background/95 text-foreground backdrop-blur supports-[backdrop-filter]:bg-background/60'
          // In the app: the navy chrome bar (same in light and dark), joined to the navy side rail.
          : 'chrome-scope',
      )}
    >
      <div className="flex h-12 items-center gap-4 px-4">
        {/* Logo */}
        <Link
          href={user ? '/dashboard' : '/'}
          aria-label={`${APP_NAME} home`}
          className="flex items-center gap-2 rounded-md outline-none focus-visible:ring-2 focus-visible:ring-ring"
        >
          <DocstrideMark size={30} />
          <span className="hidden text-[15px] font-bold tracking-tight sm:inline-block">{APP_NAME}</span>
        </Link>

        {isLanding && (
          <nav className="hidden items-center gap-6 text-sm text-muted-foreground md:flex">
            {LANDING_LINKS.map((l) => (
              <a key={l.href} href={l.href} className="transition-colors hover:text-foreground">
                {l.label}
              </a>
            ))}
          </nav>
        )}

        <div className="ml-auto flex items-center gap-1 text-sm">
          {user ? (
            <>
              {isLanding && (
                <Link
                  href="/builder"
                  className="mr-2 inline-flex items-center gap-1.5 rounded-md bg-primary px-3 py-1.5 font-medium text-primary-foreground transition-colors hover:bg-primary/90"
                >
                  Open app <ArrowRight className="h-4 w-4" />
                </Link>
              )}
              {/* Global actions: notifications, then the account menu (profile, appearance, sign out). */}
              <NotificationBell />
              <UserMenu username={user.username} email={user.email} />
            </>
          ) : (
            <>
              <Link
                href="/login"
                className="px-3 py-1.5 text-muted-foreground transition-colors hover:text-foreground"
              >
                Sign in
              </Link>
              <Link
                href="/register"
                className="rounded-md bg-primary px-3 py-1.5 font-medium text-primary-foreground transition-colors hover:bg-primary/90"
              >
                Start free
              </Link>
            </>
          )}
        </div>
      </div>
    </header>
  );
}
