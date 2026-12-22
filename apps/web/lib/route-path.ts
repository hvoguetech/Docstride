'use client';

/**
 * useRoutePath — the path the app is really showing, in its long /{owner}/{repo}/… form, for code that works out
 * "which project am I in" from the URL (sidebar, shell, Assistant, project nav).
 *
 * People see short addresses — /demo-project/issues, /demo-project/issue/DP-9 — which the middleware serves from
 * the long-form pages. usePathname() returns the short address, but the route's params still carry owner/repo
 * (and the issue number), so here we rebuild the long path. Everywhere else this is just usePathname().
 */
import { useParams, usePathname } from 'next/navigation';

export function useRoutePath(): string {
  const pathname = usePathname() || '';
  const params = useParams<{ owner?: string; repo?: string; number?: string }>();
  const owner = params?.owner ? decodeURIComponent(params.owner) : '';
  const repo = params?.repo ? decodeURIComponent(params.repo) : '';
  if (!owner || !repo) return pathname;
  const base = `/${owner}/${repo}`;
  let segs: string[];
  try { segs = pathname.split('/').filter(Boolean).map(decodeURIComponent); } catch { return pathname; }
  if (segs[0] === owner && segs[1] === repo) return pathname;                       // already long
  if (params?.number && (segs[0] === 'issue' || segs[1] === 'issue')) return `${base}/issues/${params.number}`;
  if (segs[0] === repo) return segs.length > 1 ? `${base}/${segs.slice(1).join('/')}` : base;
  return pathname;
}
