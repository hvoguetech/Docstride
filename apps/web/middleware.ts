import { NextResponse } from 'next/server';
import type { NextRequest } from 'next/server';
import { PROJECT_SECTIONS, RESERVED_TOP, nameIsAddressable, titleSlug } from './lib/project-sections';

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
// ── Project and issue addresses ──────────────────────────────────────────────────────────────────────────────
//   /demo-project/issues         a project page, by the project's name alone (no owner's username)
//   /demo-project/issue/DP-9/fix-memory-leak   an issue: its ID, then its title (only for reading — the ID finds it)
// The pages still live at /{owner}/{repo}/…: we look the name (or ID) up and REWRITE to it, so the address bar
// keeps the short form while the existing page renders. Older forms REDIRECT to the short one:
//   /alice/demo-project/issues → /demo-project/issues,   /alice/demo-project/issues/9 → /demo-project/issue/DP-9,
//   /issue/DP-9 → /demo-project/issue/DP-9.
// Project names are unique per owner only: a name two projects share (for this user) keeps the long form, and a
// short link to it opens /choose-project/<name>. If the API can't be reached, requests pass through unchanged.
const ISSUE_KEY_RE = /^[A-Za-z][A-Za-z0-9]{1,5}-\d+$/;
const API_BASE = process.env.API_INTERNAL_URL || process.env.NEXT_PUBLIC_API_URL || 'http://localhost:4000';

type ProjectHit = { owner: string; repo: string; identifier: string | null };
type IssueHit = { owner: string; repo: string; number: number; title?: string };

// A short per-person cache (30 s), so prefetches and quick navigation don't each ask the API again.
const cache = new Map<string, { at: number; value: unknown }>();
async function apiGet<T>(path: string, token: string): Promise<T | null> {
  const k = `${token.slice(-24)}|${path}`;
  const hit = cache.get(k);
  if (hit && Date.now() - hit.at < 30_000) return hit.value as T | null;
  let value: T | null = null;
  try {
    const res = await fetch(`${API_BASE}/api/v1${path}`, { headers: { Authorization: `Bearer ${token}` }, cache: 'no-store' });
    value = res.ok ? ((await res.json()) as T) : null;
    if (!res.ok && res.status >= 500) return null;   // don't remember server errors
  } catch {
    return null;
  }
  if (cache.size > 500) cache.clear();
  cache.set(k, { at: Date.now(), value });
  return value;
}

const projectsNamed = async (name: string, token: string) =>
  (await apiGet<{ projects: ProjectHit[] }>(`/project-names/${encodeURIComponent(name)}`, token))?.projects ?? null;
const issueByKey = (key: string, token: string) =>
  apiGet<IssueHit>(`/issue-keys/${encodeURIComponent(key)}`, token);

function to(request: NextRequest, pathname: string, kind: 'rewrite' | 'redirect'): NextResponse {
  const url = request.nextUrl.clone();
  url.pathname = pathname;
  // Temporary redirects: a project's name or identifier can change, so browsers mustn't cache the hop.
  return kind === 'rewrite' ? NextResponse.rewrite(url) : NextResponse.redirect(url, 307);
}
const enc = encodeURIComponent;
const internal = (p: { owner: string; repo: string }, rest: string[]) =>
  `/${enc(p.owner)}/${enc(p.repo)}${rest.length ? '/' + rest.map(enc).join('/') : ''}`;
/** ['issue', 'DP-9', 'fix-memory-leak'] — the title part only when we know the title. */
const issueParts = (key: string, hit: { title?: string } | null) => {
  const slug = titleSlug(hit?.title);
  return slug ? ['issue', key, slug] : ['issue', key];
};
const short = (repo: string, rest: string[]) => `/${enc(repo)}${rest.length ? '/' + rest.map(enc).join('/') : ''}`;

async function projectRoute(request: NextRequest, pathname: string, token: string): Promise<NextResponse | null> {
  let segs: string[];
  try { segs = pathname.split('/').filter(Boolean).map(decodeURIComponent); } catch { return null; }
  if (segs.length === 0) return null;

  // /issue/DP-9 → /demo-project/issue/DP-9
  if (segs[0] === 'issue') {
    if (segs.length !== 2 || !ISSUE_KEY_RE.test(segs[1])) return null;
    const key = segs[1].toUpperCase();
    const hit = await issueByKey(key, token);
    if (!hit) return null;   // the /issue/[key] page says it isn't available
    const named = await projectsNamed(hit.repo, token);
    if (named?.length === 1 && nameIsAddressable(hit.repo)) return to(request, short(hit.repo, issueParts(key, hit)), 'redirect');
    if (key !== segs[1]) return to(request, `/issue/${key}`, 'redirect');
    return to(request, internal(hit, ['issues', String(hit.number)]), 'rewrite');
  }
  if (RESERVED_TOP.has(segs[0]) || segs[0].includes('.')) return null;

  // The short form: /demo-project, /demo-project/<section>/…
  if (segs.length === 1 || PROJECT_SECTIONS.has(segs[1])) {
    const name = segs[0];
    const named = nameIsAddressable(name) ? await projectsNamed(name, token) : [];
    if (named && named.length === 1) {
      const p = named[0];
      const rest = segs.slice(1);
      // /demo-project/issue/DP-9[/title] — the title part is only for reading; when it's missing we add it.
      if (rest[0] === 'issue' && (rest.length === 2 || rest.length === 3) && ISSUE_KEY_RE.test(rest[1])) {
        const key = rest[1].toUpperCase();
        const hit = await issueByKey(key, token);
        if (!hit) return to(request, `/issue/${key}`, 'rewrite');   // "isn't available"
        if (hit.repo !== p.repo || hit.owner !== p.owner || key !== rest[1]) return to(request, `/issue/${key}`, 'redirect');
        if (rest.length === 2 && titleSlug(hit.title)) return to(request, short(p.repo, issueParts(key, hit)), 'redirect');
        return to(request, internal(hit, ['issues', String(hit.number)]), 'rewrite');
      }
      // /demo-project/issues/9 → /demo-project/issue/DP-9/title
      if (rest[0] === 'issues' && rest.length === 2 && /^\d+$/.test(rest[1]) && p.identifier) {
        const key = `${p.identifier}-${rest[1]}`;
        return to(request, short(p.repo, issueParts(key, await issueByKey(key, token))), 'redirect');
      }
      return to(request, internal(p, rest), 'rewrite');
    }
    if (named && named.length > 1) {
      const url = request.nextUrl.clone();
      // The page they asked for rides along, so picking a project opens it (/alice/demo-project/issues).
      url.pathname = `/choose-project/${[name, ...segs.slice(1)].map(enc).join('/')}`;
      return NextResponse.rewrite(url);
    }
    // No project by that name. It may still be the long form of a project whose name is a section word
    // (/alice/issues/board); if not, say there's no such project rather than opening an empty page.
    if (named && named.length === 0) {
      const asLong = segs.length >= 2 ? await projectsNamed(segs[1], token) : [];
      if (asLong?.some((p) => p.owner === segs[0])) return null;
      const url = request.nextUrl.clone();
      url.pathname = `/choose-project/${enc(name)}`;
      url.search = '';
      return NextResponse.rewrite(url);
    }
  }

  // The long form /{owner}/{repo}/… → the short form, when that name is unique for this person.
  if (segs.length >= 2) {
    const [owner, repo, ...rest] = segs;
    if (!nameIsAddressable(repo)) return null;
    const named = await projectsNamed(repo, token);
    if (!named || named.length !== 1 || named[0].owner !== owner) return null;
    if (rest[0] === 'issues' && rest.length === 2 && /^\d+$/.test(rest[1]) && named[0].identifier) {
      const key = `${named[0].identifier}-${rest[1]}`;
      return to(request, short(repo, issueParts(key, await issueByKey(key, token))), 'redirect');
    }
    return to(request, short(repo, rest), 'redirect');
  }
  return null;
}

export async function middleware(request: NextRequest) {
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

  const project = await projectRoute(request, pathname, token);
  if (project) return project;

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
