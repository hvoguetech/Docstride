'use client';

/**
 * The per-repo Specs board was consolidated into the workspace-level Specs view
 * (/workspaces/{slug}/docs → Specs tab), which rolls up specs across every project. This route
 * now redirects there — resolving the repo's workspace slug — and falls back to the repo Docs page
 * (which carries per-spec decomposition coverage) when the repo isn't in a workspace.
 */

import { useEffect } from 'react';
import { useParams, useRouter } from 'next/navigation';
import { apiFetch } from '@/lib/use-api';

export default function SpecsRedirect() {
  const { owner, repo } = useParams<{ owner: string; repo: string }>();
  const router = useRouter();

  useEffect(() => {
    let cancelled = false;
    (async () => {
      const fallback = `/${owner}/${repo}/docs`;
      try {
        const r = await apiFetch<{ workspace_id?: string | null }>(`/repos/${owner}/${repo}`);
        if (!r?.workspace_id) return void (!cancelled && router.replace(fallback));
        const { workspaces } = await apiFetch<{ workspaces: Array<{ id: string; slug: string }> }>('/workspaces');
        const ws = (workspaces || []).find((w) => w.id === r.workspace_id);
        if (!cancelled) router.replace(ws ? `/workspaces/${ws.slug}/docs?view=specs` : fallback);
      } catch {
        if (!cancelled) router.replace(fallback);
      }
    })();
    return () => { cancelled = true; };
  }, [owner, repo, router]);

  return null;
}
