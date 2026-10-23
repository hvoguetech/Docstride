'use client';

/**
 * Documents entry (/documents) — the main sidebar's Documents link. Opens the same page a project
 * opens on (/documents/{owner}/{repo}): the project last used in Documents, with its open tabs;
 * else the last project visited; else the first project in the active workspace. With no projects
 * at all it falls back to the workspace's own Documents (/workspaces/{slug}/docs).
 */

import { useEffect, useState } from 'react';
import { useRouter } from 'next/navigation';
import { Loader2 } from 'lucide-react';
import { apiFetch } from '@/lib/use-api';
import { ROUTES } from '@/lib/routes';
import { DOCUMENTS_LAST_PROJECT_KEY } from '@/features/documents/keys';
import { LAST_PROJECT_KEY } from '@/components/navigation/project-switcher';

const ACTIVE_WS_KEY = 'settings.workspaceSlug';
interface Repo { name: string; owner?: { username: string } | null; workspace_id?: string | null }
interface Workspace { id: string; slug: string }

const read = (key: string) => {
  try { return window.localStorage.getItem(key) || ''; } catch { return ''; }
};

export default function DocumentsEntryPage() {
  const router = useRouter();
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      const remembered = [read(DOCUMENTS_LAST_PROJECT_KEY), read(LAST_PROJECT_KEY)].filter(Boolean);
      try {
        const [reposRes, wsRes] = await Promise.all([
          apiFetch<{ repositories: Repo[] }>('/repos'),
          apiFetch<{ workspaces: Workspace[] }>('/workspaces').catch(() => ({ workspaces: [] as Workspace[] })),
        ]);
        if (cancelled) return;
        const repos = (reposRes?.repositories ?? []).filter((r) => r.owner?.username);
        const key = (r: Repo) => `${r.owner!.username}/${r.name}`;
        const workspaces = wsRes?.workspaces ?? [];
        const activeWs = workspaces.find((w) => w.slug === read(ACTIVE_WS_KEY)) ?? workspaces[0];

        const pick =
          remembered.map((k) => repos.find((r) => key(r) === k)).find(Boolean) ??
          repos.find((r) => activeWs && r.workspace_id === activeWs.id) ??
          repos[0];
        if (pick) {
          router.replace(ROUTES.documentsProject(pick.owner!.username, pick.name));
        } else if (activeWs) {
          router.replace(ROUTES.workspace.docs(activeWs.slug));
        } else {
          setError('You have no projects or workspaces yet.');
        }
      } catch (e: unknown) {
        if (cancelled) return;
        // Offline / API error: still reopen the remembered project if there is one.
        const [owner, repo] = (remembered[0] || '').split('/');
        if (owner && repo) router.replace(ROUTES.documentsProject(owner, repo));
        else setError((e as Error)?.message || 'Failed to load your projects');
      }
    })();
    return () => { cancelled = true; };
  }, [router]);

  return (
    <div className="flex items-center justify-center py-24 text-sm text-muted-foreground">
      {error ? <span>{error}</span> : <Loader2 className="h-5 w-5 animate-spin" />}
    </div>
  );
}
