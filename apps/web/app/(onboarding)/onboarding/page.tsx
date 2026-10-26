'use client';

// First-run onboarding. Triggered by the shell only when the account has NO workspace (see
// components/shell/app-shell.tsx). Workspace-only: resolve (or create) the workspace, optionally
// invite teammates, seed the getting-started docs, then land on the dashboard. Repositories are
// added afterwards from the Repositories page.

import { useCallback, useEffect, useState } from 'react';
import { useRouter } from 'next/navigation';
import { useQueryClient } from '@tanstack/react-query';
import { toast } from 'sonner';
import { apiFetch } from '@/lib/use-api';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { useCurrentUser } from '@/lib/use-current-user';
import { seedGettingStartedDocs } from '@/lib/getting-started-docs';
import { Loader2, Plus } from 'lucide-react';

interface Ws { id?: string; slug: string; name?: string; owner_id?: string }

const ACTIVE_WS_KEY = 'settings.workspaceSlug';

function slugify(v: string): string {
  return v.toLowerCase().trim().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '') || 'workspace';
}

export default function OnboardingPage() {
  const router = useRouter();
  const qc = useQueryClient();
  const { user } = useCurrentUser();

  // Onboarding creates the workspace via apiFetch, which doesn't touch the shell's React Query
  // caches. Drop them before leaving so the AppShell refetches fresh on landing — otherwise its
  // first-run gate reads the stale (empty, for a brand-new account) workspace list and bounces the
  // user right back here. Key must match app-shell.tsx (`workspaces-shell`).
  const dropShellCaches = useCallback(() => {
    qc.removeQueries({ queryKey: ['workspaces-shell'] });
  }, [qc]);

  const [ready, setReady] = useState(false);
  const [ws, setWs] = useState<Ws | null>(null);
  const [busy, setBusy] = useState(false);
  const [invites, setInvites] = useState<string[]>(['', '']);

  // Pick the active workspace the same way the shell does (remembered → owned → first). If the
  // account has none (e.g. a password signup that never got an auto-provisioned workspace), create
  // a personal one — sending BOTH name and slug, which POST /workspaces requires. Null on failure.
  const pickWorkspace = useCallback(async (): Promise<Ws | null> => {
    try {
      const r = await apiFetch<{ workspaces: Ws[] }>('/workspaces');
      const list = r?.workspaces ?? [];
      if (!list.length) {
        const nm = user?.username ? `${user.username}'s workspace` : 'My workspace';
        try { return await apiFetch<Ws>('/workspaces', { method: 'POST', body: JSON.stringify({ name: nm, slug: slugify(nm) }) }); }
        catch { return null; }
      }
      let saved = '';
      try { saved = localStorage.getItem(ACTIVE_WS_KEY) || ''; } catch { /* ignore */ }
      return list.find((w) => w.slug === saved)
        || (user?.id ? list.find((w) => w.owner_id === user.id) : undefined)
        || list[0]
        || null;
    } catch { return null; }
  }, [user?.id, user?.username]);

  useEffect(() => {
    let cancel = false;
    (async () => {
      const picked = await pickWorkspace();
      if (cancel) return;
      if (picked?.slug) setWs(picked);
      setReady(true);
    })();
    return () => { cancel = true; };
  }, [pickWorkspace]);

  // Finish: send invites (best-effort), seed the getting-started guides so the workspace opens on a
  // real doc explaining how things work (best-effort), then land on the dashboard.
  async function finish(sendInvites: boolean) {
    if (busy) return;
    setBusy(true);
    let workspace = ws;
    if (!workspace?.slug) { workspace = await pickWorkspace(); if (workspace) setWs(workspace); }
    if (!workspace?.slug) { toast.error('Couldn’t load your workspace — reload the page and try again.'); setBusy(false); return; }
    try { localStorage.setItem(ACTIVE_WS_KEY, workspace.slug); } catch { /* ignore */ }
    if (sendInvites) {
      for (const em of invites.map((s) => s.trim()).filter(Boolean)) {
        try { await apiFetch(`/workspaces/${workspace.slug}/invitations`, { method: 'POST', body: JSON.stringify({ email: em, role: 'member' }) }); }
        catch { /* best-effort */ }
      }
    }
    try { await seedGettingStartedDocs(workspace.slug); } catch { /* best-effort */ }
    toast.success(`${workspace.name || 'Your workspace'} is ready`);
    dropShellCaches();
    router.replace('/dashboard');
  }

  if (!ready) {
    return (
      <div className="flex min-h-screen items-center justify-center">
        <Loader2 className="h-5 w-5 animate-spin text-muted-foreground" />
      </div>
    );
  }

  return (
    <div className="flex min-h-screen flex-col">
      <header className="flex h-14 shrink-0 items-center justify-between border-b px-6">
        <div className="flex items-center gap-2">
          <div className="flex h-7 w-7 items-center justify-center rounded-md bg-primary text-sm font-bold text-primary-foreground">R</div>
          <span className="font-semibold tracking-tight">Ramanaos</span>
        </div>
        <div className="text-right text-xs text-muted-foreground">
          <div>{user?.email ?? ''}</div>
          {ws?.name && <div className="mono-sm text-muted-foreground/70">{ws.name}</div>}
        </div>
      </header>

      <main className="flex-1 overflow-auto">
        <div className="mx-auto flex min-h-full w-full max-w-md flex-col justify-center px-6 py-12">
          <div className="space-y-6">
            <div className="space-y-1.5 text-center">
              <h1 className="t-display-lg">Welcome{ws?.name ? ` to ${ws.name}` : ''}</h1>
              <p className="t-body text-muted-foreground">
                Invite your team — optional, you can add people later in settings. Add repositories anytime
                from Repositories.
              </p>
            </div>
            <div className="space-y-2">
              {invites.map((v, i) => (
                <Input key={i} value={v} placeholder="teammate@company.com" disabled={busy}
                  onChange={(e) => setInvites((p) => p.map((x, j) => (j === i ? e.target.value : x)))} />
              ))}
              <Button variant="ghost" size="sm" className="text-muted-foreground" disabled={busy} onClick={() => setInvites((p) => [...p, ''])}>
                <Plus className="mr-1.5 h-4 w-4" /> Add another
              </Button>
            </div>
            <div className="flex items-center justify-end gap-2">
              <Button variant="ghost" size="sm" disabled={busy} onClick={() => finish(false)}>Skip</Button>
              <Button size="sm" disabled={busy} onClick={() => finish(true)}>
                {busy && <Loader2 className="mr-1.5 h-4 w-4 animate-spin" />} Get started
              </Button>
            </div>
          </div>
        </div>
      </main>
    </div>
  );
}
