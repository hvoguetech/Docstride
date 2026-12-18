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
