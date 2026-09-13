'use client';

// First-run onboarding (atlas — first Product). Triggered by the shell only when the active
// workspace has NO product yet (see components/shell/app-shell.tsx). AI-first, but the user picks
// how to start. Wired to the real product endpoints — it creates the Product and (best-effort)
// drafts its Product Model server-side, optionally uploads docs / binds a repo / invites the team.
// The drafted model is reviewed & confirmed later in the product's Knowledge tab, not in onboarding.

import { useCallback, useEffect, useRef, useState } from 'react';
import { useRouter, useSearchParams } from 'next/navigation';
import { useQueryClient } from '@tanstack/react-query';
import { toast } from 'sonner';
import { apiFetch, getToken, API_URL } from '@/lib/use-api';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Textarea } from '@/components/ui/textarea';
import { Label } from '@/components/ui/label';
import { useCurrentUser } from '@/lib/use-current-user';
import { seedGettingStartedDocs } from '@/lib/getting-started-docs';
import { seedProductStarterSpec } from '@/lib/product-starter-spec';
import {
  PenLine, Github, FileUp, Plus, ArrowLeft, ArrowRight, Loader2, Upload, X, FileText, Boxes,
} from 'lucide-react';

const STEPS = ['Describe', 'Name', 'Invite'] as const;
type Path = 'describe' | 'repo' | 'upload' | 'blank';

interface Ws { id?: string; slug: string; name?: string; owner_id?: string }
interface Repo { id: string; name: string; owner?: { username?: string } | null }

const CHOICES: { id: Path; icon: typeof PenLine; title: string }[] = [
  { id: 'describe', icon: PenLine, title: 'Describe it' },
  { id: 'repo', icon: Github, title: 'Import a repo' },
  { id: 'upload', icon: FileUp, title: 'Upload a doc' },
  { id: 'blank', icon: Plus, title: 'Start blank' },
];

const ACTIVE_WS_KEY = 'settings.workspaceSlug';
const MAX_BYTES = 5 * 1024 * 1024;

function slugify(v: string): string {
  return v.toLowerCase().trim().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '') || 'product';
}

function usePrefersReducedMotion(): boolean {
  const [reduced, setReduced] = useState(false);
  useEffect(() => {
    const m = window.matchMedia('(prefers-reduced-motion: reduce)');
    const on = () => setReduced(m.matches);
    on();
    m.addEventListener?.('change', on);
    return () => m.removeEventListener?.('change', on);
  }, []);
  return reduced;
}

// Rotating "typewriter": types a phrase, holds, deletes, advances to the next — looping —
// with a caret trailing the text. Used for the hero sub-line so the examples read as a
// slideshow. Falls back to the first phrase (no animation) under prefers-reduced-motion.
function Typewriter({ words, className }: { words: string[]; className?: string }) {
  const reduced = usePrefersReducedMotion();
  const [wi, setWi] = useState(0);
  const [len, setLen] = useState(0);
  const [deleting, setDeleting] = useState(false);

  useEffect(() => {
    if (reduced) return;
    const word = words[wi % words.length];
    if (!deleting && len === word.length) {
      const t = setTimeout(() => setDeleting(true), 1500);
      return () => clearTimeout(t);
    }
    if (deleting && len === 0) {
      setDeleting(false);
      setWi((p) => (p + 1) % words.length);
      return;
    }
    const t = setTimeout(() => setLen((p) => p + (deleting ? -1 : 1)), deleting ? 35 : 65);
    return () => clearTimeout(t);
  }, [len, deleting, wi, words, reduced]);

  const text = reduced ? words[0] : words[wi % words.length].slice(0, len);
  return (
    <span className={className}>
      {text}
      <span
        aria-hidden
        className={`ml-0.5 inline-block h-[1em] w-px translate-y-[0.12em] bg-current align-baseline ${reduced ? '' : 'tw-caret'}`}
      />
    </span>
  );
}

// While the product is created + its model is drafted, cycle through short status lines
// so the wait shows *what's happening* rather than a bare spinner. Lines fade/slide in.
function SetupStatus() {
  const LINES = ['Creating your product', 'Adding your context', 'Drafting the product model', 'Getting your workspace ready'];
  const reduced = usePrefersReducedMotion();
  const [i, setI] = useState(0);
  useEffect(() => {
    if (reduced) return;
    const t = setInterval(() => setI((p) => (p + 1) % LINES.length), 1700);
    return () => clearInterval(t);
  }, [reduced]);
  return (
    <div className="flex flex-col items-center justify-center gap-5 py-16 text-center">
      <Loader2 className="h-6 w-6 animate-spin text-primary" />
      <div className="h-5 overflow-hidden">
        <p key={i} className="t-body text-muted-foreground animate-in fade-in slide-in-from-bottom-2 duration-500">
          {reduced ? 'Setting up your product' : LINES[i]}…
        </p>
      </div>
    </div>
  );
}

export default function OnboardingPage() {
  const router = useRouter();
  const qc = useQueryClient();
  const { user } = useCurrentUser();

  // Onboarding creates the workspace/product via apiFetch, which doesn't touch the shell's React
  // Query caches. Drop them before leaving so the AppShell refetches fresh on landing — otherwise its
  // first-run gate reads the stale (empty, for a brand-new account) workspace list and bounces the
  // user right back here. Keys must match app-shell.tsx (`workspaces-shell`, `products-shell`).
  const dropShellCaches = useCallback(() => {
    qc.removeQueries({ queryKey: ['workspaces-shell'] });
    qc.removeQueries({ queryKey: ['products-shell'] });
  }, [qc]);

  const [ready, setReady] = useState(false);         // workspace resolved + not-already-onboarded
  const [ws, setWs] = useState<Ws | null>(null);
  // First-run fork: choose to set up a product, or start with documentation (products are OPTIONAL —
  // a workspace can be documentation-only). 'product' reveals the existing Describe→Name→Invite flow.
  // `+ New product` from an existing workspace links with ?product=1 to skip straight to it.
  const searchParams = useSearchParams();
  const [mode, setMode] = useState<'fork' | 'product'>(searchParams.get('product') ? 'product' : 'fork');
  const [step, setStep] = useState(0);
  const [path, setPath] = useState<Path>('describe');
  const [desc, setDesc] = useState('');
  const [name, setName] = useState('');
  const [busy, setBusy] = useState(false);
  const [productId, setProductId] = useState<string | null>(null);
  const [starterSpecId, setStarterSpecId] = useState<string | null>(null);  // product path: the seeded "how it works" spec
  const [forking, setForking] = useState(false);                            // docs path: seeding the starter docs

  const [files, setFiles] = useState<File[]>([]);
  const fileRef = useRef<HTMLInputElement | null>(null);
  const nameRef = useRef<HTMLInputElement | null>(null);
  const [repos, setRepos] = useState<Repo[]>([]);
  const [selRepos, setSelRepos] = useState<Set<string>>(new Set());
  const [invites, setInvites] = useState<string[]>(['', '']);

  // Pick the active workspace the same way the shell does (remembered → owned → first). If the
  // account somehow has none (e.g. a password signup that never got an auto-provisioned workspace),
  // create a personal one — sending BOTH name and slug, which POST /workspaces requires. Null on failure.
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

  // On load: resolve the workspace. Onboarding is RE-ENTERABLE now (+ New product reuses it), and
  // products are optional, so we no longer bounce away when the workspace already has products.
  useEffect(() => {
    let cancel = false;
    (async () => {
      const picked = await pickWorkspace();
      if (!picked?.slug) { if (!cancel) setReady(true); return; }
      if (cancel) return;
      setWs(picked);
      setReady(true);
      try {
        const rr = await apiFetch<{ repositories: Repo[] }>('/repos?limit=200');
        if (!cancel) setRepos(rr?.repositories ?? []);
      } catch { /* repo path just shows empty */ }
    })();
    return () => { cancel = true; };
  }, [pickWorkspace, router]);

  function toggleRepo(id: string) {
    setSelRepos((p) => { const n = new Set(p); n.has(id) ? n.delete(id) : n.add(id); return n; });
  }
  function addFiles(list: FileList | null) {
    if (!list) return;
    setFiles((p) => [...p, ...Array.from(list).filter((f) => f.size <= MAX_BYTES)]);
    if (fileRef.current) fileRef.current.value = '';
  }

  // Documentation path (the fork's "Start with documentation"). Seed the getting-started guides into
  // the workspace so a brand-new, product-less workspace opens on a real demo doc that explains how
  // documentation works — then land on the Documents explorer with that "Welcome" doc pre-selected.
  // Best-effort seeding: if it fails we still open the (empty) Documents surface rather than block.
  async function startWithDocs() {
    if (forking) return;
    setForking(true);
    let workspace = ws;
    if (!workspace?.slug) { workspace = await pickWorkspace(); if (workspace) setWs(workspace); }
    if (!workspace?.slug) { toast.error('Couldn’t load your workspace — reload the page and try again.'); setForking(false); return; }
    let welcomeId: string | null = null;
    try { welcomeId = await seedGettingStartedDocs(workspace.slug); } catch { /* best-effort — open docs anyway */ }
    dropShellCaches();
    router.replace(`/workspaces/${workspace.slug}/docs${welcomeId ? `?doc=${welcomeId}` : ''}`);
  }

  // Name → create the product, attach sources, draft the model. Reuses the products/new endpoints.
  async function createAndProcess() {
    // Read the name from the live input as well as state — defeats any state/closure desync (a stale
    // hot-reload, or an autofill that didn't fire onChange) that would make a filled field look empty.
    const finalName = (nameRef.current?.value ?? name).trim();
    if (!finalName) { toast.error('Give the product a name.'); return; }
    setBusy(true);
    try {
      // Ensure a workspace even if the initial resolve was slow or failed — don't blame the name.
      let workspace = ws;
      if (!workspace?.slug) { workspace = await pickWorkspace(); if (workspace) setWs(workspace); }
      if (!workspace?.slug) { toast.error('Couldn’t load your workspace — reload the page and try again.'); setBusy(false); return; }
      const slug = workspace.slug;
      if (finalName !== name) setName(finalName);

      let pid = productId;
      if (!pid) {
        const p = await apiFetch<{ id: string }>(`/workspaces/${slug}/products`, {
          method: 'POST',
          body: JSON.stringify({ name: finalName, description: path === 'describe' ? desc.trim() || undefined : undefined }),
        });
        pid = p.id;
        setProductId(pid);
        // Seed one visible starter spec that explains the product model (specs · knowledge ·
        // review→approve→build), so the Specs tab opens on a real doc rather than an empty tree.
        // Best-effort — never blocks finishing onboarding.
        try {
          const specId = await seedProductStarterSpec(slug, pid, finalName);
          if (specId) setStarterSpecId(specId);
        } catch { /* the product is still fine without the starter spec */ }
      }

      const docIds: string[] = [];
      if (path === 'upload' && files.length) {
        const token = getToken();
        const auth: Record<string, string> = token ? { Authorization: `Bearer ${token}` } : {};
        for (const f of files) {
          const fd = new FormData(); fd.append('file', f); fd.append('product_id', pid);
          try {
            const up = await fetch(`${API_URL}/api/v1/workspaces/${slug}/documents/from-upload`, { method: 'POST', headers: auth, body: fd });
            if (!up.ok) continue;
            const j = await up.json();
            for (let i = 0; i < 30; i++) {
              try {
                const s = await apiFetch<{ status: string }>(`/workspaces/${slug}/documents/${j.id}/parse-status`);
                if (s.status === 'ready') { docIds.push(j.id); break; }
                if (s.status === 'failed') break;
              } catch { /* keep polling */ }
              await new Promise((r) => setTimeout(r, 1200));
            }
          } catch { /* skip this file */ }
        }
      }
      if (path === 'repo' && selRepos.size) {
        for (const rid of selRepos) {
          try { await apiFetch(`/workspaces/${slug}/products/${pid}/projects`, { method: 'POST', body: JSON.stringify({ repository_id: rid }) }); }
          catch { /* a bind failure shouldn't block onboarding */ }
        }
      }
      if (path === 'describe' || path === 'upload') {
        // Draft the Product Model server-side (saved as the product's model_draft; a human reviews &
        // confirms it later in the product's Knowledge tab). Best-effort — never blocks finishing.
        try {
          await apiFetch(`/workspaces/${slug}/products/${pid}/onboard`, {
            method: 'POST',
            body: JSON.stringify({ text: path === 'describe' ? (desc.trim() || undefined) : undefined, document_ids: docIds }),
          });
        } catch { /* AI writer not configured / failed — the draft can be created later */ }
      }
      setStep(2);
    } catch (e: any) {
      toast.error(e?.message || 'Could not create the product.');
    } finally {
      setBusy(false);
    }
  }

  async function finish() {
    if (ws) {
      for (const em of invites.map((s) => s.trim()).filter(Boolean)) {
        try { await apiFetch(`/workspaces/${ws.slug}/invitations`, { method: 'POST', body: JSON.stringify({ email: em, role: 'member' }) }); }
        catch { /* best-effort */ }
      }
    }
    toast.success(`${name || 'Your product'} is ready`);
    dropShellCaches();
    if (ws && productId) {
      // Open the Specs tab on the seeded starter spec (how the product works); fall back to the
      // product overview if the spec couldn't be seeded.
      router.replace(starterSpecId
        ? `/workspaces/${ws.slug}/products/${productId}/specs?doc=${starterSpecId}`
        : `/workspaces/${ws.slug}/products/${productId}`);
    } else router.replace('/dashboard');
  }

  const blank = path === 'blank';

  if (!ready) {
    return (
      <div className="flex min-h-screen items-center justify-center">
        <Loader2 className="h-5 w-5 animate-spin text-muted-foreground" />
      </div>
    );
  }

  // First-run fork — set up a product, or start with documentation (products are optional).
  if (mode === 'fork') {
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
          <div className="mx-auto flex min-h-full w-full max-w-lg flex-col justify-center px-6 py-12">
            <div className="mb-8 space-y-2 text-center">
              <h1 className="t-display-lg">Welcome{ws?.name ? ` to ${ws.name}` : ''}</h1>
              <p className="t-body text-muted-foreground">How do you want to start?</p>
            </div>
            <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
              <button
                type="button" onClick={() => setMode('product')} disabled={forking}
                className="flex items-center justify-center gap-2 whitespace-nowrap rounded-lg border border-muted-foreground/20 px-3 py-2.5 text-sm font-medium text-foreground transition-colors hover:border-primary hover:bg-accent/40 disabled:opacity-60"
              >
                <Boxes className="h-4 w-4 shrink-0 text-primary" /> Set up a product
              </button>
              <button
                type="button" onClick={startWithDocs} disabled={forking}
                className="flex items-center justify-center gap-2 whitespace-nowrap rounded-lg border border-muted-foreground/20 px-3 py-2.5 text-sm font-medium text-foreground transition-colors hover:border-primary hover:bg-accent/40 disabled:opacity-60"
              >
                {forking
                  ? <Loader2 className="h-4 w-4 shrink-0 animate-spin text-primary" />
                  : <FileText className="h-4 w-4 shrink-0 text-primary" />}
                {forking ? 'Setting up…' : 'Start with documentation'}
              </button>
            </div>
            <p className="mt-3 text-center text-[12.5px] text-muted-foreground">
              A product organizes specs, knowledge &amp; access for a team or area. Documentation is shared
              across all products — you can add a product anytime.
            </p>
          </div>
        </main>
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
          <nav aria-label="Progress" className="mb-10 flex justify-center">
            <ol className="flex flex-wrap items-center justify-center gap-y-2 text-xs">
              {STEPS.map((s, i) => {
                const done = i < step;
                const current = i === step;
                return (
                  <li key={s} className="flex items-center">
                    <span
                      className={`flex h-7 w-7 items-center justify-center rounded-full border text-xs font-semibold transition-colors ${
                        done
                          ? 'border-primary bg-primary text-primary-foreground'
                          : current
                          ? 'border-primary bg-background text-primary ring-4 ring-primary/10'
                          : 'border-muted-foreground/25 text-muted-foreground'
                      }`}
                    >
                      {i + 1}
                    </span>
                    <span className={`ml-2 ${current ? 'font-semibold text-foreground' : done ? 'text-foreground/70' : 'text-muted-foreground'}`}>{s}</span>
                    {i < STEPS.length - 1 && <span className={`mx-3 h-px w-8 sm:w-10 ${done ? 'bg-primary' : 'bg-muted-foreground/25'}`} />}
                  </li>
                );
              })}
            </ol>
          </nav>

          {busy ? (
            <SetupStatus />
          ) : step === 0 ? (
            <div className="space-y-6">
              <div className="space-y-2 text-center">
                <h1 className="t-display-lg">What are you building?</h1>
                <p className="t-body text-muted-foreground">
                  e.g.{' '}
                  <Typewriter
                    className="font-medium text-primary"
                    words={['a payments platform', 'an orders service', 'a customer portal', 'a mobile banking app', 'an internal admin tool']}
                  />
                </p>
              </div>

              <div className="grid grid-cols-2 gap-2">
                {CHOICES.map((c) => {
                  const Icon = c.icon;
                  const active = path === c.id;
                  return (
                    <button
                      key={c.id}
                      type="button"
                      onClick={() => setPath(c.id)}
                      aria-pressed={active}
                      className={`group flex items-center justify-center gap-2 rounded-lg border px-3 py-2 text-sm font-medium transition-colors ${
                        active
                          ? 'border-primary bg-accent text-primary'
                          : 'border-muted-foreground/20 text-foreground hover:border-muted-foreground/40 hover:bg-muted/40'
                      }`}
                    >
                      <Icon className={`h-4 w-4 shrink-0 ${active ? 'text-primary' : 'text-muted-foreground group-hover:text-foreground'}`} />
                      {c.title}
                    </button>
                  );
                })}
              </div>

              {path === 'describe' && (
                <Textarea value={desc} onChange={(e) => setDesc(e.target.value)} rows={4} placeholder="Describe what you're building…" autoFocus />
              )}
              {path === 'upload' && (
                <div className="space-y-2">
                  <input ref={fileRef} type="file" multiple hidden onChange={(e) => addFiles(e.target.files)} />
                  <button type="button" onClick={() => fileRef.current?.click()}
                    className="flex w-full flex-col items-center justify-center gap-1 rounded-lg border border-dashed p-6 text-center transition-colors hover:border-primary">
                    <Upload className="h-4 w-4 text-muted-foreground" />
                    <span className="text-sm font-medium">Choose files</span>
                    <span className="text-xs text-muted-foreground">PDF, Word or Markdown · up to 5&nbsp;MB</span>
                  </button>
                  {files.map((f, i) => (
                    <div key={i} className="flex items-center gap-2 rounded-md border px-3 py-1.5 text-sm">
                      <FileText className="h-4 w-4 shrink-0 text-muted-foreground" />
                      <span className="truncate">{f.name}</span>
                      <button type="button" onClick={() => setFiles((p) => p.filter((_, j) => j !== i))} className="ml-auto text-muted-foreground hover:text-foreground"><X className="h-3.5 w-3.5" /></button>
                    </div>
                  ))}
                </div>
              )}
              {path === 'repo' && (
                repos.length ? (
                  <div className="max-h-52 space-y-1 overflow-y-auto rounded-lg border p-2">
                    {repos.map((r) => (
                      <label key={r.id} className="flex cursor-pointer items-center gap-2 rounded-md px-2 py-1.5 text-sm hover:bg-muted/50">
                        <input type="checkbox" checked={selRepos.has(r.id)} onChange={() => toggleRepo(r.id)} className="accent-primary" />
                        <span className="truncate">{r.owner?.username ? `${r.owner.username}/` : ''}{r.name}</span>
                      </label>
                    ))}
                  </div>
                ) : (
                  <p className="text-sm text-muted-foreground">No repositories yet — you can connect GitHub later in the Builder.</p>
                )
              )}
              {blank && (
                <p className="text-center text-sm text-muted-foreground">We'll create an empty product; add context anytime in the Builder.</p>
              )}

              <div className="flex justify-center pt-1">
                <Button size="sm" onClick={() => setStep(1)} className="min-w-32 gap-1.5">Continue <ArrowRight className="h-4 w-4" /></Button>
              </div>
            </div>
          ) : step === 1 ? (
            <div className="space-y-6">
              <div className="space-y-1.5 text-center">
                <h1 className="t-display-lg">Name your product</h1>
                <p className="t-body text-muted-foreground">You can rename it anytime.</p>
              </div>
              <div className="space-y-2">
                <Label htmlFor="pname">Product name</Label>
                <Input id="pname" ref={nameRef} value={name} onChange={(e) => setName(e.target.value)} placeholder="e.g. Orders Platform" autoFocus />
                {ws && (
                  <div className="flex items-center rounded-md border bg-muted/40 px-3 py-2 font-mono text-sm text-muted-foreground">
                    /{ws.slug}/<span className="text-foreground">{slugify(name || 'product')}</span>
                  </div>
                )}
              </div>
              <div className="flex items-center justify-between">
                <Button variant="ghost" size="sm" onClick={() => setStep(0)}><ArrowLeft className="mr-1.5 h-4 w-4" /> Back</Button>
                <Button size="sm" onClick={createAndProcess} disabled={!name.trim()}>Continue</Button>
              </div>
            </div>
          ) : (
            <div className="space-y-6">
              <div className="space-y-1.5 text-center">
                <h1 className="t-display-lg">Invite your team</h1>
                <p className="t-body text-muted-foreground">Optional — you can add people later in settings.</p>
              </div>
              <div className="space-y-2">
                {invites.map((v, i) => (
                  <Input key={i} value={v} placeholder="teammate@company.com"
                    onChange={(e) => setInvites((p) => p.map((x, j) => (j === i ? e.target.value : x)))} />
                ))}
                <Button variant="ghost" size="sm" className="text-muted-foreground" onClick={() => setInvites((p) => [...p, ''])}>
                  <Plus className="mr-1.5 h-4 w-4" /> Add another
                </Button>
              </div>
              <div className="flex items-center justify-between">
                <Button variant="ghost" size="sm" onClick={() => setStep(1)}><ArrowLeft className="mr-1.5 h-4 w-4" /> Back</Button>
                <div className="flex items-center gap-2">
                  <Button variant="ghost" size="sm" onClick={finish}>Skip</Button>
                  <Button size="sm" onClick={finish}>Finish</Button>
                </div>
              </div>
            </div>
          )}
        </div>
      </main>
    </div>
  );
}
