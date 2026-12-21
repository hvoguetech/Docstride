'use client';

/**
 * Issue IDs (DP-9): the project's identifier and the issue number, like Linear's team key + number.
 *
 *   const key = useIssueKey();          // inside /[owner]/[repo]/… pages (reads the route)
 *   key(9)                              // "DP-9" — or "#9" until the project's identifier has loaded
 *
 * The identifier is fetched once per project and shared by every component on the page.
 */
import { useCallback, useEffect, useState } from 'react';
import { useParams } from 'next/navigation';
import { apiFetch } from './use-api';
import { PROJECT_SECTIONS, RESERVED_TOP, nameIsAddressable, titleSlug } from './project-sections';

const cache = new Map<string, string | null>();
const pending = new Map<string, Promise<string | null>>();
const listeners = new Set<() => void>();

export function issueKey(identifier: string | null | undefined, number: number | string): string {
  return identifier ? `${identifier}-${number}` : `#${number}`;
}

/** A git branch for an issue: feature/dp-9-fix-memory-leak (lower-case, at most ~60 characters). */
export function branchNameFor(identifier: string | null | undefined, number: number, title: string): string {
  const words = (title || '').toLowerCase().normalize('NFKD').replace(/[^a-z0-9\s-]/g, ' ').split(/[\s-]+/).filter(Boolean);
  let slug = '';
  for (const w of words) { if ((slug + '-' + w).length > 44) break; slug = slug ? `${slug}-${w}` : w; }
  const id = identifier ? `${identifier.toLowerCase()}-${number}` : String(number);
  return `feature/${id}${slug ? '-' + slug : ''}`;
}

/** Tell every open view a project's identifier changed (after renaming it in settings). */
export function setRepoIdentifier(owner: string, repo: string, identifier: string | null) {
  cache.set(`${owner}/${repo}`, identifier);
  listeners.forEach((l) => l());
}

function load(owner: string, repo: string): Promise<string | null> {
  const k = `${owner}/${repo}`;
  if (cache.has(k)) return Promise.resolve(cache.get(k) ?? null);
  if (!pending.has(k)) {
    pending.set(k, apiFetch<{ identifier?: string | null }>(`/repos/${owner}/${repo}`)
      .then((r) => { const v = r?.identifier ?? null; cache.set(k, v); listeners.forEach((l) => l()); return v; })
      .catch(() => null)
      .finally(() => pending.delete(k)));
  }
  return pending.get(k)!;
}

export function useRepoIdentifier(owner?: string, repo?: string): string | null {
  const params = useParams<{ owner?: string; repo?: string }>();
  const o = owner ?? params?.owner;
  const r = repo ?? params?.repo;
  const k = o && r ? `${o}/${r}` : '';
  const [, tick] = useState(0);
  useEffect(() => {
    const l = () => tick((x) => x + 1);
    listeners.add(l);
    if (o && r) void load(o, r);
    return () => { listeners.delete(l); };
  }, [o, r]);
  return k ? cache.get(k) ?? null : null;
}

/** `key(9)` → "DP-9" for the current project (or the given one). */
export function useIssueKey(owner?: string, repo?: string): (n: number | string) => string {
  const ident = useRepoIdentifier(owner, repo);
  return useCallback((n: number | string) => issueKey(ident, n), [ident]);
}

// ── Short addresses ───────────────────────────────────────────────────────────────────────────────────────────
// A project page is /demo-project/issues (no owner); an issue is /demo-project/issue/DP-9. Project names are unique
// per owner only, so a name two of your projects share keeps the long /{owner}/{repo}/… form. We learn which
// names are shared from your project list (loaded once, in the background); until then names count as unique.
const shared = new Set<string>();
let sharedLoad: Promise<void> | null = null;
function loadSharedNames() {
  if (sharedLoad || typeof window === 'undefined') return;
  sharedLoad = apiFetch<{ repositories?: { name: string }[] }>('/repos?limit=200')
    .then((r) => {
      const seen = new Set<string>();
      for (const repo of r?.repositories ?? []) (seen.has(repo.name) ? shared.add(repo.name) : seen.add(repo.name));
      if (shared.size) listeners.forEach((l) => l());
    })
    .catch(() => { sharedLoad = null; });
}
function shortOk(repo: string): boolean {
  loadSharedNames();
  return nameIsAddressable(repo) && !shared.has(repo);
}
const encSeg = (x: string) => encodeURIComponent(x);

/** A project page: projectPath('alice', 'demo-project', '/board') → "/demo-project/board". */
export function projectPath(owner: string, repo: string, rest = ''): string {
  return shortOk(repo) ? `/${encSeg(repo)}${rest}` : `/${encSeg(owner)}/${encSeg(repo)}${rest}`;
}

/**
 * Turn a long project address into its short form: "/alice/demo-project/issues" → "/demo-project/issues",
 * "/alice/demo-project/issues/9" → "/demo-project/issue/DP-9" (once the ID is known). Anything else is returned
 * as is. Used by the app's Link, so every link to a project page shows the short address.
 */
export function publicPath(href: string): string {
  if (!href.startsWith('/') || href.startsWith('//')) return href;
  const cut = href.search(/[?#]/);
  const path = cut < 0 ? href : href.slice(0, cut);
  const suffix = cut < 0 ? '' : href.slice(cut);
  let segs: string[];
  try { segs = path.split('/').filter(Boolean).map(decodeURIComponent); } catch { return href; }
  if (segs.length < 2) return href;
  const [owner, repo, ...rest] = segs;
  if (RESERVED_TOP.has(owner) || PROJECT_SECTIONS.has(repo) || !shortOk(repo)) return href;
  if (rest[0] === 'issues' && rest.length === 2 && /^\d+$/.test(rest[1])) {
    const k = `${owner}/${repo}`;
    if (!cache.has(k)) void load(owner, repo);
    const ident = cache.get(k);
    if (ident) return `/${encSeg(repo)}/issue/${ident}-${rest[1]}${suffix}`;
  }
  return `/${[repo, ...rest].map(encSeg).join('/')}${suffix}`;
}

/**
 * An issue's page: /demo-project/issue/DP-9/fix-memory-leak. The title part is only for reading (the ID finds the
 * issue); without a title the link still works and the server adds it. Until the project's ID is known this is
 * /demo-project/issues/9, which redirects.
 */
export function issuePath(identifier: string | null | undefined, owner: string, repo: string, number: number | string,
                          title?: string | null): string {
  if (!identifier) return projectPath(owner, repo, `/issues/${number}`);
  const slug = titleSlug(title);
  const key = `${identifier}-${number}${slug ? `/${slug}` : ''}`;
  return shortOk(repo) ? `/${encSeg(repo)}/issue/${key}` : `/issue/${identifier}-${number}`;
}

/** `href(9)` → "/demo-project/issue/DP-9" for the current project (or the given one). */
export function useIssueHref(owner?: string, repo?: string): (n: number | string) => string {
  const params = useParams<{ owner?: string; repo?: string }>();
  const o = owner ?? params?.owner ?? '';
  const r = repo ?? params?.repo ?? '';
  const ident = useRepoIdentifier(o || undefined, r || undefined);
  return useCallback((n: number | string) => issuePath(ident, o, r, n), [ident, o, r]);
}

/**
 * `issueHref(owner, repo, 9)` → "/demo-project/issue/DP-9", using the project's identifier if any open view has loaded it
 * (every project page does). Not a hook, so it works anywhere — in callbacks and helper components too. If the
 * identifier isn't loaded yet it starts loading it and returns /demo-project/issues/9, which redirects to the ID form.
 */
export function issueHref(owner: string, repo: string, number: number | string, title?: string | null): string {
  const k = `${owner}/${repo}`;
  if (!cache.has(k) && owner && repo) void load(owner, repo);
  return issuePath(cache.get(k) ?? null, owner, repo, number, title);
}

/** Re-render when a project's identifier (or the shared-names list) loads, so links switch to their short form. */
export function useIssueLinkUpdates(): void {
  const [, tick] = useState(0);
  useEffect(() => {
    const l = () => tick((x) => x + 1);
    listeners.add(l);
    return () => { listeners.delete(l); };
  }, []);
}
