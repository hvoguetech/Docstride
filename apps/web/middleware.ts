import { NextResponse } from 'next/server';
import type { NextRequest } from 'next/server';

// Routes reachable without an auth cookie. The OAuth callback in particular MUST be
// public: it receives the token in the URL fragment and only then writes the cookie
// (see app/(auth)/callback/page.tsx), so it can't itself require the cookie.
const PUBLIC_PATHS = ['/login', '/register', '/callback'];

function isPublicPath(pathname: string): boolean {
  // The marketing landing at `/` is public — matched EXACTLY (a `/` prefix would make
  // every route public). The authed app lives under `/dashboard`, `/fleet`, etc.
  if (pathname === '/') return true;
  return PUBLIC_PATHS.some((p) => pathname === p || pathname.startsWith(`${p}/`));
}

/**
 * Edge auth guard. Defense-in-depth / UX only — the real security boundary is the
 * API, which authenticates every route server-side. This just keeps signed-out
 * visitors out of the app shell and sends them to /login.
 *
 * Gates on the httpOnly `authToken` cookie, which establishSessionAction writes on
 * BOTH sign-in paths (password form and Google OAuth callback). Its absence means
 * "not signed in".
 */
export function middleware(request: NextRequest) {
  const { pathname } = request.nextUrl;

  if (isPublicPath(pathname)) {
    return NextResponse.next();
  }

  const token = request.cookies.get('authToken')?.value;
  if (!token) {
    const loginUrl = new URL('/login', request.url);
    // Preserve where the user was headed so login can send them back.
    loginUrl.searchParams.set('next', pathname);
    return NextResponse.redirect(loginUrl);
  }

  return NextResponse.next();
}

export const config = {
  matcher: [
    /*
     * Match all request paths except for the ones starting with:
     * - api (API routes)
     * - _next/static (static files)
     * - _next/image (image optimization files)
     * - favicon.ico (favicon file)
     * - public folder
     */
    '/((?!api|_next/static|_next/image|favicon.ico|public).*)',
  ],
};
