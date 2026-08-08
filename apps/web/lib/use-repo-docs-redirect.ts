'use client';

import { useEffect, useState } from 'react';
import { useRouter } from 'next/navigation';
import { apiFetch } from '@/lib/use-api';

/**
 * Docs now live at the workspace level (Workspace › Documents). This resolves a repo's workspace
 * slug and redirects a repo-scoped docs URL there — to `/workspaces/{slug}/docs` (or
 * `/workspaces/{slug}/docs/{docId}` when a doc is given). If the repo has no workspace (or lookup
 * fails), it does NOT redirect and returns `pending: false` so the caller can fall back (e.g. render
 * the legacy repo page). While resolving or redirecting it returns `pending: true` — render a loader.
 */
export function useRepoDocsRedirect(owner: string, repo: string, docId?: string): { pending: boolean } {
  const router = useRouter();
  const [pending, setPending] = useState(true);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const r = await apiFetch<{ workspace_id?: string | null }>(`/repos/${owner}/${repo}`);
        if (!r?.workspace_id) { if (!cancelled) setPending(false); return; }
        const { workspaces } = await apiFetch<{ workspaces: Array<{ id: string; slug: string }> }>('/workspaces');
        const ws = (workspaces || []).find((w) => w.id === r.workspace_id);
        if (cancelled) return;
        if (!ws) { setPending(false); return; }
        router.replace(docId ? `/workspaces/${ws.slug}/docs/${docId}` : `/workspaces/${ws.slug}/docs`);
        // leave pending=true: a redirect is in flight, keep showing the loader
      } catch {
        if (!cancelled) setPending(false); // fall through to the caller's fallback
      }
    })();
    return () => { cancelled = true; };
  }, [owner, repo, docId, router]);

  return { pending };
}
