'use client';

/**
 * Migrate entry — a top-level home in the main nav for the repo-import/migration flow (it used to
 * be buried in the project nav). Migrations are keyed by (owner, repo), so this resolves the active
 * workspace and lands on one of its projects' migrate view (the remembered workspace, else the
 * first). From there you can see existing migrations and start a new one (paste an external repo).
 * If the workspace has no projects yet, it points you to create one first.
 */

import { useEffect, useState } from 'react';
import { useRouter } from 'next/navigation';
import Link from '@/components/app-link';
import { apiFetch } from '@/lib/use-api';
import { Loader2 } from 'lucide-react';

const ACTIVE_WS_KEY = 'settings.workspaceSlug';

interface Repo { name: string; workspace_id?: string | null; owner?: { username: string } | null }
interface Workspace { id: string; slug: string }

export default function MigrateRedirectPage() {
  const router = useRouter();
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const [wsR, repoR] = await Promise.all([
          apiFetch<{ workspaces: Workspace[] }>('/workspaces'),
          apiFetch<{ repositories: Repo[] }>('/repos'),
        ]);
        if (cancelled) return;
        const workspaces = wsR?.workspaces ?? [];
        const saved = typeof window !== 'undefined' ? localStorage.getItem(ACTIVE_WS_KEY) : null;
        const ws = workspaces.find((w) => w.slug === saved) ?? workspaces[0];
        const repos = (repoR?.repositories ?? []).filter((r) => r.owner?.username);
        // A project in the active workspace hosts the migrations; fall back to any project.
        const target = repos.find((r) => ws && r.workspace_id === ws.id) ?? repos[0];
        if (target?.owner?.username) {
          router.replace(`/${target.owner.username}/${target.name}/migrate`);
        } else {
          setError('Create a project first, then start a migration from it.');
        }
      } catch (e: unknown) {
        if (!cancelled) setError((e as Error)?.message || 'Failed to load your workspaces');
      }
    })();
    return () => { cancelled = true; };
  }, [router]);

  return (
    <div className="flex flex-col items-center justify-center gap-3 py-24 text-sm text-muted-foreground">
      {error ? (
        <>
          <span>{error}</span>
          <Link href="/repositories" className="font-medium text-primary hover:underline">Go to Repositories →</Link>
        </>
      ) : (
        <Loader2 className="h-5 w-5 animate-spin" />
      )}
    </div>
  );
}
