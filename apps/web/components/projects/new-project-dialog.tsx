'use client';

/**
 * "New project" as a dialog over the current page instead of a separate page. Mounted once in the app shell and opened with openNewProject() from the
 * Projects page, the sidebar's +, the project switcher and the Dashboard. /repositories/new still
 * works for direct links.
 */

import { useEffect, useRef, useState } from 'react';
import { useRouter } from 'next/navigation';
import * as Dialog from '@radix-ui/react-dialog';
import { useQueryClient } from '@tanstack/react-query';
import { toast } from 'sonner';
import { Building2, ChevronRight, FolderOpen, Github, Globe, Loader2, Lock, Search, User, X } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { apiFetch } from '@/lib/use-api';
import { useCurrentUser } from '@/lib/use-current-user';
import { OPEN_NEW_PROJECT_EVENT } from '@/lib/new-project-events';
import { cn } from '@/lib/utils';

interface GhRepo {
  id: number;
  full_name: string;
  owner: string;
  name: string;
  private: boolean;
  description?: string | null;
  html_url?: string | null;
}

const NAME_RE = /^[a-zA-Z0-9_-]+$/;
const sanitizeName = (s: string) => s.replace(/[^a-zA-Z0-9_-]+/g, '-').replace(/^-+|-+$/g, '') || 'project';

const PropRow = ({ label, children }: { label: string; children: React.ReactNode }) => (
  <div className="grid grid-cols-[88px_minmax(0,1fr)] items-start gap-2 py-1">
    <span className="pt-1.5 text-[12.5px] text-muted-foreground">{label}</span>
    <div className="min-w-0">{children}</div>
  </div>
);

export function NewProjectDialog() {
  const [open, setOpen] = useState(false);
  const router = useRouter();
  const queryClient = useQueryClient();
  const { user } = useCurrentUser();
  const nameRef = useRef<HTMLInputElement>(null);

  const [name, setName] = useState('');
  const [description, setDescription] = useState('');
  const [visibility, setVisibility] = useState<'private' | 'public'>('private');
  const [error, setError] = useState('');
  const [saving, setSaving] = useState(false);

  // Where the project lives: in a workspace you can add projects to (everyone in it can open it — the
  // default), or personal (only you). Without a workspace, projects were silently personal.
  const [placeWs, setPlaceWs] = useState<{ id: string; name: string } | null>(null);
  const [place, setPlace] = useState<'workspace' | 'personal'>('workspace');

  // Import from GitHub (via the workspace's GitHub App) — hidden when there is nothing to import.
  const [wsId, setWsId] = useState<string | null>(null);
  const [ghRepos, setGhRepos] = useState<GhRepo[]>([]);
  const [ghLoading, setGhLoading] = useState(false);
  const [ghLoaded, setGhLoaded] = useState(false);
  const [ghSearch, setGhSearch] = useState('');
  const [selected, setSelected] = useState<GhRepo | null>(null);
  // Identifier: the prefix of this project's issue IDs (CP in CP-12). Suggested from the name until edited.
  const [identifier, setIdentifier] = useState('');
  const [identEdited, setIdentEdited] = useState(false);
  const [identCheck, setIdentCheck] = useState<{ valid: boolean; available: boolean } | null>(null);

  const reset = () => {
    setName(''); setDescription(''); setVisibility('private'); setError(''); setPlace('workspace');
    setSelected(null); setGhSearch(''); setIdentifier(''); setIdentEdited(false); setIdentCheck(null);
  };

  useEffect(() => {
    const onOpen = () => { reset(); setOpen(true); };
    window.addEventListener(OPEN_NEW_PROJECT_EVENT, onOpen);
    return () => window.removeEventListener(OPEN_NEW_PROJECT_EVENT, onOpen);
  }, []);

  // Load the importable GitHub repos the first time the panel opens.
  useEffect(() => {
    if (!open || ghLoaded || !user) return;
    let cancelled = false;
    setGhLoading(true);
    (async () => {
      try {
        const res = await apiFetch<{ workspaces: { id: string; slug: string; name: string; owner_id: string; can_add_projects?: boolean }[] }>('/workspaces');
        const arr = Array.isArray(res?.workspaces) ? res.workspaces : [];
        const placeable = arr.find((w) => w.can_add_projects && w.owner_id === user.id) || arr.find((w) => w.can_add_projects);
        if (!cancelled && placeable) setPlaceWs({ id: placeable.id, name: placeable.name });
        const ws = arr.find((w) => w.owner_id === user.id) || arr[0];
        if (!ws || cancelled) return;
        setWsId(ws.id);
        const repos = await apiFetch<GhRepo[]>(`/workspaces/${encodeURIComponent(ws.slug)}/github/repos`).catch(() => [] as GhRepo[]);
        if (!cancelled) setGhRepos(Array.isArray(repos) ? repos : []);
      } catch { /* no workspace / no integration → no import section */ }
      finally { if (!cancelled) { setGhLoading(false); setGhLoaded(true); } }
    })();
    return () => { cancelled = true; };
  }, [open, ghLoaded, user]);

  const pick = (r: GhRepo) => {
    setSelected(r);
    setName(sanitizeName(r.name));
    setDescription(r.description || '');
    setVisibility(r.private ? 'private' : 'public');
    setError('');
  };

  const filtered = ghSearch.trim()
    ? ghRepos.filter((r) => r.full_name.toLowerCase().includes(ghSearch.trim().toLowerCase()))
    : ghRepos;

  // Suggest (or check) the identifier as the name, the place or the identifier changes.
  const identScopeWs = selected ? wsId : (place === 'workspace' && placeWs ? placeWs.id : null);
  useEffect(() => {
    if (!open) return;
    const n = name.trim();
    if (!n && !identEdited) { setIdentifier(''); setIdentCheck(null); return; }
    const t = setTimeout(async () => {
      try {
        const q = new URLSearchParams({ name: n || identifier });
        if (identScopeWs) q.set('workspace_id', identScopeWs);
        if (identEdited) q.set('identifier', identifier);
        const r = await apiFetch<{ suggestion: string; identifier: string; valid: boolean; available: boolean }>(
          `/repo-identifiers/suggest?${q.toString()}`);
        if (!identEdited) setIdentifier(r.suggestion);
        setIdentCheck({ valid: r.valid, available: r.available });
      } catch { setIdentCheck(null); }
    }, 250);
    return () => clearTimeout(t);
  }, [open, name, identifier, identEdited, identScopeWs]);

  async function submit() {
    if (saving || !user) return;
    const n = name.trim();
    if (!n) { setError('Project name is required'); nameRef.current?.focus(); return; }
    if (!NAME_RE.test(n)) { setError('Project name can only contain letters, numbers, underscores, and hyphens'); nameRef.current?.focus(); return; }
    setSaving(true); setError('');
    try {
      const body: Record<string, unknown> = { name: n, description, visibility };
      if (identifier) {
        if (identCheck && (!identCheck.valid || !identCheck.available)) {
          setError(identCheck.valid ? `${identifier} is already taken. Try another.` : 'Identifier must be 2–6 letters or digits and start with a letter');
          setSaving(false); return;
        }
        body.identifier = identifier;
      }
      if (selected) {
        body.github_owner = selected.owner;
        body.github_repo = selected.name;
        if (selected.html_url) body.github_url = selected.html_url;
        if (wsId) body.workspace_id = wsId;   // an import lives in the workspace whose GitHub App it came from
      }
      if (!selected && place === 'workspace' && placeWs) body.workspace_id = placeWs.id;
      const result = await apiFetch<{ name: string }>('/repos', { method: 'POST', body: JSON.stringify(body) });
      await queryClient.invalidateQueries({ queryKey: ['rail-repos'] });
      setOpen(false);
      toast.success(`Project ${result.name} created`);
      router.push(`/${user.username}/${result.name}`);
      router.refresh();
    } catch (err: any) {
      setError(err?.message || 'Failed to create project. Please try again.');
    } finally {
      setSaving(false);
    }
  }

  const mod = typeof navigator !== 'undefined' && /Mac|iP(hone|ad)/.test(navigator.platform) ? '⌘' : 'Ctrl';
  const showImport = ghLoading || ghRepos.length > 0;

  return (
    <Dialog.Root open={open} onOpenChange={setOpen}>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-50 bg-black/40 data-[state=open]:animate-in data-[state=closed]:animate-out data-[state=closed]:fade-out-0 data-[state=open]:fade-in-0 dark:bg-black/60" />
        <Dialog.Content
          aria-describedby={undefined}
          onOpenAutoFocus={(e) => { e.preventDefault(); nameRef.current?.focus(); }}
          onKeyDown={(e) => { if ((e.metaKey || e.ctrlKey) && e.key === 'Enter') { e.preventDefault(); submit(); } }}
          className="fixed left-1/2 top-1/2 z-50 flex max-h-[85vh] w-[calc(100%-2rem)] max-w-[560px] -translate-x-1/2 -translate-y-1/2 flex-col overflow-hidden rounded-xl border border-border bg-card text-foreground shadow-2xl outline-none data-[state=open]:animate-in data-[state=closed]:animate-out data-[state=closed]:fade-out-0 data-[state=open]:fade-in-0 data-[state=closed]:zoom-out-95 data-[state=open]:zoom-in-95"
        >
          <header className="flex h-[52px] shrink-0 items-center gap-2 border-b border-border pl-4 pr-2">
            <span className="inline-flex h-7 items-center gap-1.5 rounded-md bg-muted px-2 text-[12.5px] font-medium">
              <FolderOpen aria-hidden className="h-3.5 w-3.5 text-muted-foreground" />
              Projects
            </span>
            <ChevronRight aria-hidden className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />
            <Dialog.Title className="text-[13px] font-semibold">New project</Dialog.Title>
            <Dialog.Close
              aria-label="Close"
              className="ml-auto grid h-8 w-8 place-items-center rounded-md text-muted-foreground outline-none transition-colors hover:bg-muted hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring"
            >
              <X aria-hidden className="h-4 w-4" />
            </Dialog.Close>
          </header>

          <div className="relative min-h-0 flex-1 overflow-y-auto px-5 pb-5 pt-4">
            <label htmlFor="new-project-name" className="sr-only">Project name (required)</label>
            <input
              id="new-project-name"
              ref={nameRef}
              value={name}
              onChange={(e) => { setName(e.target.value); if (error) setError(''); }}
              onKeyDown={(e) => { if (e.key === 'Enter' && !e.metaKey && !e.ctrlKey) { e.preventDefault(); submit(); } }}
              placeholder="Project name"
              autoComplete="off"
              aria-required="true"
              aria-invalid={!!error}
              className="w-full bg-transparent text-[20px] font-bold leading-7 tracking-tight outline-none placeholder:font-semibold placeholder:text-muted-foreground"
            />
            <p className="mt-1 text-[12px] text-muted-foreground">
              Letters, numbers, hyphens and underscores.
              {user && NAME_RE.test(name.trim()) && <> It will live at <span className="font-mono text-foreground/80">{user.username}/{name.trim()}</span>.</>}
            </p>

            <label htmlFor="new-project-description" className="sr-only">Description</label>
            <textarea
              id="new-project-description"
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              placeholder="Add a description (optional)…"
              rows={4}
              className="mt-3 w-full resize-none rounded-xl border border-border bg-transparent px-3 py-2.5 text-[13.5px] leading-5 outline-none placeholder:text-muted-foreground focus-visible:ring-2 focus-visible:ring-ring"
            />

            <section aria-labelledby="new-project-properties" className="mt-5">
              <h3 id="new-project-properties" className="mb-1.5 text-[11px] font-semibold uppercase tracking-[0.06em] text-muted-foreground">
                Properties
              </h3>
              <PropRow label="Identifier">
                <div className="flex items-center gap-2.5">
                  <input
                    value={identifier}
                    onChange={(e) => { setIdentEdited(true); setIdentifier(e.target.value.toUpperCase().replace(/[^A-Z0-9]/g, '').slice(0, 6)); }}
                    placeholder="CP"
                    aria-label="Identifier"
                    aria-describedby="new-project-identifier-hint"
                    className="h-8 w-24 rounded-lg border border-border bg-transparent px-2.5 text-[13.5px] font-semibold tracking-[0.06em] outline-none focus-visible:border-primary/60 focus-visible:ring-2 focus-visible:ring-ring/30"
                  />
                  {identifier && identCheck && (
                    identCheck.valid && identCheck.available
                      ? <span className="text-[12.5px] text-emerald-700 dark:text-emerald-400">✓ Available</span>
                      : <span className="text-[12.5px] text-red-600 dark:text-red-400">
                          {identCheck.valid ? `${identifier} is already taken. Try another.` : '2–6 letters or digits, starting with a letter'}
                        </span>
                  )}
                </div>
                <p id="new-project-identifier-hint" className="mt-1.5 text-[12px] text-muted-foreground">
                  {identifier
                    ? <>Prefix for this project&apos;s issues: <span className="font-semibold text-foreground">{identifier}-1</span>, {identifier}-2 … Suggested from the name; you can change it.</>
                    : 'Prefix for this project’s issues, suggested from the name.'}
                </p>
              </PropRow>
              <PropRow label="Visibility">
                <div role="radiogroup" aria-label="Visibility" className="grid grid-cols-2 gap-2">
                  {([
                    { id: 'private', Icon: Lock, label: 'Private', hint: placeWs && (selected || place === 'workspace') ? 'Only people in the workspace' : 'Only you and people you invite' },
                    { id: 'public', Icon: Globe, label: 'Public', hint: 'Anyone can see it' },
                  ] as const).map((v) => {
                    const on = visibility === v.id;
                    return (
                      <button
                        key={v.id}
                        type="button"
                        role="radio"
                        aria-checked={on}
                        onClick={() => setVisibility(v.id)}
                        className={cn(
                          'flex items-start gap-2 rounded-lg border px-2.5 py-2 text-left outline-none transition-colors focus-visible:ring-2 focus-visible:ring-ring',
                          on ? 'border-primary bg-primary/5' : 'border-border hover:bg-muted/60',
                        )}
                      >
                        <v.Icon aria-hidden className={cn('mt-0.5 h-4 w-4 shrink-0', on ? 'text-primary' : 'text-muted-foreground')} />
                        <span className="min-w-0">
                          <span className="block text-[13px] font-medium">{v.label}</span>
                          <span className="block text-[11.5px] leading-4 text-muted-foreground">{v.hint}</span>
                        </span>
                      </button>
                    );
                  })}
                </div>
              </PropRow>

              {placeWs && (
                <PropRow label="Where">
                  <div role="radiogroup" aria-label="Where the project lives" className="grid grid-cols-2 gap-2">
                    {([
                      { id: 'workspace', Icon: Building2, label: placeWs.name, hint: 'Everyone in the workspace can open it' },
                      { id: 'personal', Icon: User, label: 'Personal', hint: 'Only you' },
                    ] as const).map((v) => {
                      // An imported GitHub repo always goes in the workspace its GitHub App belongs to.
                      const on = selected ? v.id === 'workspace' : place === v.id;
                      const disabled = !!selected && v.id === 'personal';
                      return (
                        <button
                          key={v.id}
                          type="button"
                          role="radio"
                          aria-checked={on}
                          disabled={disabled}
                          onClick={() => setPlace(v.id)}
                          className={cn(
                            'flex items-start gap-2 rounded-lg border px-2.5 py-2 text-left outline-none transition-colors focus-visible:ring-2 focus-visible:ring-ring disabled:cursor-not-allowed disabled:opacity-50',
                            on ? 'border-primary bg-primary/5' : 'border-border hover:bg-muted/60',
                          )}
                        >
                          <v.Icon aria-hidden className={cn('mt-0.5 h-4 w-4 shrink-0', on ? 'text-primary' : 'text-muted-foreground')} />
                          <span className="min-w-0">
                            <span className="block truncate text-[13px] font-medium">{v.label}</span>
                            <span className="block text-[11.5px] leading-4 text-muted-foreground">{v.hint}</span>
                          </span>
                        </button>
                      );
                    })}
                  </div>
                </PropRow>
              )}

              {showImport && (
                <PropRow label="GitHub">
                  {ghLoading ? (
                    <div className="flex items-center gap-2 py-1.5 text-[13px] text-muted-foreground">
                      <Loader2 aria-hidden className="h-4 w-4 animate-spin" /> Loading your repositories…
                    </div>
                  ) : selected ? (
                    <div className="flex items-center gap-2 rounded-lg border border-border bg-muted/40 px-2.5 py-1.5 text-[13px]">
                      <Github aria-hidden className="h-4 w-4 shrink-0" />
                      <span className="min-w-0 flex-1 truncate">Importing <span className="font-medium">{selected.full_name}</span></span>
                      <button type="button" onClick={() => setSelected(null)} className="text-[12px] text-muted-foreground hover:text-foreground">Clear</button>
                    </div>
                  ) : (
                    <div className="overflow-hidden rounded-lg border border-border">
                      <div className="flex items-center gap-2 border-b border-border px-2.5">
                        <Search aria-hidden className="h-3.5 w-3.5 text-muted-foreground" />
                        <input
                          value={ghSearch}
                          onChange={(e) => setGhSearch(e.target.value)}
                          placeholder="Import from GitHub (optional)…"
                          aria-label="Search GitHub repositories"
                          className="h-8 w-full bg-transparent text-[13px] outline-none placeholder:text-muted-foreground"
                        />
                      </div>
                      <ul className="max-h-40 overflow-y-auto py-1">
                        {filtered.length === 0 && <li className="px-2.5 py-1.5 text-[12.5px] text-muted-foreground">No matching repositories</li>}
                        {filtered.map((r) => (
                          <li key={r.id}>
                            <button type="button" onClick={() => pick(r)} className="flex w-full items-center gap-2 px-2.5 py-1.5 text-left text-[13px] hover:bg-muted">
                              <Github aria-hidden className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />
                              <span className="min-w-0 flex-1 truncate">{r.full_name}</span>
                              {r.private && <Lock aria-label="private" className="h-3 w-3 shrink-0 text-muted-foreground" />}
                            </button>
                          </li>
                        ))}
                      </ul>
                    </div>
                  )}
                </PropRow>
              )}
            </section>
          </div>

          {error && (
            <p role="alert" className="mx-5 mb-2 rounded-md border border-red-200 bg-red-50 px-3 py-2 text-[12.5px] text-red-800 dark:border-red-900/60 dark:bg-red-950/40 dark:text-red-300">
              {error}
            </p>
          )}

          <footer className="flex shrink-0 items-center gap-2 border-t border-border px-4 py-3">
            <Button type="button" variant="outline" size="sm" className="ml-auto h-8" onClick={() => setOpen(false)}>
              Cancel
            </Button>
            <Button type="button" size="sm" className="h-8 gap-2" disabled={saving || !user} onClick={submit} aria-keyshortcuts="Meta+Enter Control+Enter">
              {saving ? 'Creating…' : selected ? 'Import project' : 'Create project'}
              <kbd aria-hidden className="rounded border border-white/25 bg-white/15 px-1 font-sans text-[10.5px] font-semibold leading-4">{mod}↵</kbd>
            </Button>
          </footer>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
