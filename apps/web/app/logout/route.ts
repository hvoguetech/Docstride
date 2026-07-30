import { NextResponse } from 'next/server';

// Session teardown as a Route Handler — the one place allowed to clear the httpOnly
// `authToken` cookie for the client. apiFetch navigates here (not straight to /login)
// whenever the client session drops, so the COOKIE and the localStorage token are cleared
// together. Otherwise the login page would still see the valid cookie ("already logged in")
// and redirect back into the app, while the client has no token — an infinite bounce that
// froze every authenticated page (cookie ↔ localStorage desync).
export const dynamic = 'force-dynamic';

export async function GET(req: Request) {
  const res = NextResponse.redirect(new URL('/login', req.url));
  res.cookies.delete('authToken');
  return res;
}
