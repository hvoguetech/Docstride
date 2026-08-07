'use client';

/**
 * Documents entry (atlas #445) — resolves the active workspace and redirects to its workspace-scoped
 * Documents view (/workspaces/{slug}/docs), so the URL always carries the workspace (shareable +
 * refresh-safe) and matches the two-pane tree/spec surface. The nav keeps one workspace-agnostic
 * `/documents` entry; this lands it on the right workspace (the remembered one, else the first).
 * The browse/organize/manage actions the old hub had now live on the destination (the explorer
 * toolbar), so nothing was lost.
 */

import { useEffect, useState } from 'react';
import { useRouter } from 'next/navigation';
import { apiFetch } from '@/lib/use-api';
import { Loader2 } from 'lucide-react';

const ACTIVE_WS_KEY = 'settings.workspaceSlug';

export default function DocumentsRedirectPage() {
  const router = useRouter();
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const r = await apiFetch<{ workspaces: { slug: string }[] }>('/workspaces');
        const list = r?.workspaces ?? [];
        const saved = typeof window !== 'undefined' ? localStorage.getItem(ACTIVE_WS_KEY) : null;
        const chosen = list.find((w) => w.slug === saved) ?? list[0];
        if (cancelled) return;
        if (chosen?.slug) router.replace(`/workspaces/${chosen.slug}/docs`);
        else setError('You have no workspaces yet.');
      } catch (e: unknown) {
        if (!cancelled) setError((e as Error)?.message || 'Failed to load workspaces');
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
