'use client';

/**
 * Favourites — the issues and projects you starred, shared by every place that shows or toggles them
 * (sidebar, issue page, projects list) so they stay in step without a reload. Changes show at once and are
 * undone if the server refuses.
 */
import { useEffect, useState } from 'react';
import { apiFetch } from '@/lib/use-api';

export type Favorite = {
  id: string;
  kind: 'issue' | 'repository' | 'view';
  position: number;
  repository: { owner: string | null; name: string | null };
  view?: { id: string; name: string };
  issue?: {
    number: number; identifier?: string | null; title: string; state: string; status: string;
    status_label: string | null; status_color: string | null; status_predefined: boolean;
  };
};

let cache: Favorite[] | null = null;
let loading: Promise<void> | null = null;
const listeners = new Set<(f: Favorite[] | null) => void>();
const emit = () => listeners.forEach((l) => l(cache));

export function loadFavorites(force = false): Promise<void> {
  if (loading && !force) return loading;
  loading = apiFetch<{ favorites: Favorite[] }>('/favorites')
    .then((r) => { cache = r?.favorites ?? []; emit(); })
    .catch(() => { if (cache === null) { cache = []; emit(); } })
    .finally(() => { loading = null; });
  return loading;
}

const sameRepo = (f: Favorite, owner: string, repo: string) => f.repository.owner === owner && f.repository.name === repo;
export const findIssue = (owner: string, repo: string, n: number) =>
  (cache ?? []).find((f) => f.kind === 'issue' && sameRepo(f, owner, repo) && f.issue?.number === n);
export const findRepo = (owner: string, repo: string) =>
  (cache ?? []).find((f) => f.kind === 'repository' && sameRepo(f, owner, repo));

export const findView = (id: string) => (cache ?? []).find((f) => f.kind === 'view' && f.view?.id === id);

async function add(body: Record<string, unknown>, temp: Favorite) {
  cache = [...(cache ?? []), temp]; emit();
  try {
    const saved = await apiFetch<Favorite>('/favorites', { method: 'POST', body: JSON.stringify(body) });
    cache = (cache ?? []).map((f) => (f.id === temp.id ? saved : f)); emit();
  } catch (e) {
    cache = (cache ?? []).filter((f) => f.id !== temp.id); emit();
    throw e;
  }
}

export async function removeFavorite(id: string) {
  const before = cache;
  cache = (cache ?? []).filter((f) => f.id !== id); emit();
  if (id.startsWith('tmp-')) return;
  try { await apiFetch(`/favorites/${id}`, { method: 'DELETE' }); } catch (e) { cache = before; emit(); throw e; }
}

export async function toggleIssueFavorite(owner: string, repo: string, issue: { number: number; title: string; state?: string; status?: string | null }) {
  const hit = findIssue(owner, repo, issue.number);
  if (hit) return removeFavorite(hit.id);
  const status = issue.state === 'closed' ? 'closed' : (issue.status || 'open');
  return add({ kind: 'issue', owner, repo, number: issue.number }, {
    id: `tmp-${Date.now()}`, kind: 'issue', position: 1e9, repository: { owner, name: repo },
    issue: { number: issue.number, title: issue.title, state: issue.state || 'open', status, status_label: null, status_color: null, status_predefined: true },
  });
}

export async function toggleRepoFavorite(owner: string, repo: string) {
  const hit = findRepo(owner, repo);
  if (hit) return removeFavorite(hit.id);
  return add({ kind: 'repository', owner, repo }, {
    id: `tmp-${Date.now()}`, kind: 'repository', position: 1e9, repository: { owner, name: repo },
  });
}

export async function toggleViewFavorite(owner: string, repo: string, view: { id: string; name: string }) {
  const hit = findView(view.id);
  if (hit) return removeFavorite(hit.id);
  return add({ kind: 'view', owner, repo, view_id: view.id }, {
    id: `tmp-${Date.now()}`, kind: 'view', position: 1e9, repository: { owner, name: repo }, view: { id: view.id, name: view.name },
  });
}

export async function reorderFavorites(ids: string[]) {
  const before = cache;
  const byId = new Map((cache ?? []).map((f) => [f.id, f]));
  cache = ids.map((id) => byId.get(id)).filter((f): f is Favorite => !!f); emit();
  try { await apiFetch('/favorites/order', { method: 'PUT', body: JSON.stringify({ ids }) }); }
  catch { cache = before; emit(); }
}

/** Your favourites (loaded once, then kept in step everywhere). */
export function useFavorites(): Favorite[] | null {
  const [favs, setFavs] = useState<Favorite[] | null>(cache);
  useEffect(() => {
    listeners.add(setFavs);
    if (cache === null) void loadFavorites(); else setFavs(cache);
    return () => { listeners.delete(setFavs); };
  }, []);
  return favs;
}
