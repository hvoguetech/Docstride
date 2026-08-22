'use client';

// Product onboarding (atlas #654/#656) — entry chooser (Quick create | Guided setup); the guided flow is
// Business context → Name → Add sources (upload / connect repo / paste) → Review (draft → confirm).
// Reuses the async doc-upload/parse pipeline + the workspace business-profile endpoints; nothing bespoke.

import { useEffect, useMemo, useRef, useState } from 'react';
import { useParams, useRouter } from 'next/navigation';
import Link from 'next/link';
import { apiFetch, getToken, API_URL } from '@/lib/use-api';
import { toast } from 'sonner';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Input } from '@/components/ui/input';
import { Textarea } from '@/components/ui/textarea';
import { Label } from '@/components/ui/label';
import { Badge } from '@/components/ui/badge';
import { Checkbox } from '@/components/ui/checkbox';
import { ModelView, type PModel } from '../product-model-view';
import {
  Boxes, ArrowLeft, ArrowRight, Loader2, Sparkles, CheckCircle2, Upload, FileText, GitBranch, AlertTriangle,
  Building2, Zap, Wand2,
} from 'lucide-react';

interface Repo { id: string; name: string; workspace_id?: string | null; owner?: { username?: string } | null }
interface UpDoc { id: string; name: string; status: string }

const STEPS = ['Business', 'Name', 'Sources', 'Review'];
const MAX_BYTES = 5 * 1024 * 1024;

export default function NewProductWizard() {
  const { slug } = useParams<{ slug: string }>();
  const router = useRouter();
  const [mode, setMode] = useState<'choose' | 'quick' | 'guided'>('choose');
  const [step, setStep] = useState(0);
  const [busy, setBusy] = useState(false);

  const [name, setName] = useState('');
  const [description, setDescription] = useState('');
  const [productId, setProductId] = useState<string | null>(null);

  // Business context (workspace-level; set/confirmed as step 1 of the guided flow — #656).
  const [bizWebsite, setBizWebsite] = useState('');
  const [bizSummary, setBizSummary] = useState('');
  const [bizSaved, setBizSaved] = useState('');    // what's currently persisted (to detect changes)
  const [researching, setResearching] = useState(false);

  const [docs, setDocs] = useState<UpDoc[]>([]);
  const [pasted, setPasted] = useState('');
  const [repos, setRepos] = useState<Repo[]>([]);
  const [selRepos, setSelRepos] = useState<Set<string>>(new Set());
  const [wsId, setWsId] = useState<string | null>(null);
  const [uploading, setUploading] = useState(false);
  const fileRef = useRef<HTMLInputElement | null>(null);

  const [draft, setDraft] = useState<PModel | null>(null);

  useEffect(() => {
    if (!slug) return;
    apiFetch<{ id: string; business_profile?: { website?: string; summary?: string } | null }>(`/workspaces/${slug}`)
      .then((w) => {
        setWsId(w?.id ?? null);
        setBizWebsite(w?.business_profile?.website || '');
        setBizSummary(w?.business_profile?.summary || '');
        setBizSaved(w?.business_profile?.summary || '');
      }).catch(() => {});
    apiFetch<{ repositories: Repo[] }>(`/repos?limit=200`).then((r) => setRepos(r?.repositories ?? [])).catch(() => {});
  }, [slug]);

  const wsRepos = useMemo(() => repos.filter((r) => wsId && r.workspace_id === wsId), [repos, wsId]);
  const readyDocs = docs.filter((d) => d.status === 'ready');

  // ── Quick create ──────────────────────────────────────────────────────────
  async function quickCreate() {
    if (!name.trim()) { toast.error('Give the product a name.'); return; }
    setBusy(true);
    try {
      const p = await apiFetch<{ id: string }>(`/workspaces/${slug}/products`,
        { method: 'POST', body: JSON.stringify({ name: name.trim(), description: description.trim() || undefined }) });
      router.push(`/workspaces/${slug}/products/${p.id}`);
    } catch (e: any) { toast.error(e?.message || 'Could not create the product'); setBusy(false); }
  }

  // ── Guided: business (step 0) ─────────────────────────────────────────────
  async function researchBiz() {
    if (!bizWebsite.trim()) { toast.error('Enter the company website first.'); return; }
    setResearching(true);
    try {
      const r = await apiFetch<{ summary: string }>(`/workspaces/${slug}/business-profile/research`,
        { method: 'POST', body: JSON.stringify({ website: bizWebsite.trim() }) });
      setBizSummary(r.summary || '');
      toast.success('Drafted a business summary — review & edit, then continue.');
    } catch (e: any) { toast.error(e?.message || 'Could not research that website'); }
    finally { setResearching(false); }
  }
  async function businessContinue() {
    // Persist the workspace business profile if it changed (grounds this + future products).
    if (bizSummary.trim() && bizSummary.trim() !== bizSaved.trim()) {
      setBusy(true);
      try {
        await apiFetch(`/workspaces/${slug}/business-profile`,
          { method: 'PUT', body: JSON.stringify({ website: bizWebsite.trim() || null, summary: bizSummary.trim() }) });
        setBizSaved(bizSummary.trim());
      } catch (e: any) { toast.error(e?.message || 'Could not save the business profile'); setBusy(false); return; }
      setBusy(false);
    }
    setStep(1);
  }

  // ── Guided: name (step 1) → create the product ────────────────────────────
  async function createProduct() {
    if (!name.trim()) { toast.error('Give the product a name.'); return; }
    setBusy(true);
    try {
      const p = await apiFetch<{ id: string }>(`/workspaces/${slug}/products`,
        { method: 'POST', body: JSON.stringify({ name: name.trim(), description: description.trim() || undefined }) });
      setProductId(p.id); setStep(2);
    } catch (e: any) { toast.error(e?.message || 'Could not create the product'); }
    finally { setBusy(false); }
  }

  // ── Guided: sources (step 2) ──────────────────────────────────────────────
  async function waitParsed(id: string): Promise<string> {
    for (let i = 0; i < 40; i++) {
      try {
        const s = await apiFetch<{ status: string }>(`/workspaces/${slug}/documents/${id}/parse-status`);
        if (s.status === 'ready' || s.status === 'failed') return s.status;
      } catch { /* keep polling */ }
      await new Promise((r) => setTimeout(r, 1500));
    }
    return 'ready';
  }
  async function uploadFiles(files: FileList | null) {
    if (!files?.length || !productId) return;
    setUploading(true);
    const token = getToken();
    const auth: Record<string, string> = token ? { Authorization: `Bearer ${token}` } : {};
    for (const file of Array.from(files)) {
      if (file.size > MAX_BYTES) { toast.error(`“${file.name}” is over 5 MB.`); continue; }
      const fd = new FormData(); fd.append('file', file); fd.append('product_id', productId);
      try {
        const r = await fetch(`${API_URL}/api/v1/workspaces/${slug}/documents/from-upload`,
          { method: 'POST', headers: auth, body: fd });
        if (!r.ok) { toast.error(`Couldn't read “${file.name}”${r.status === 413 ? ' — over 5 MB' : ''}.`); continue; }
        const j = await r.json();
        setDocs((p) => [...p, { id: j.id, name: j.title || file.name, status: j.status || 'parsing' }]);
        const st = await waitParsed(j.id);
        setDocs((p) => p.map((d) => (d.id === j.id ? { ...d, status: st } : d)));
      } catch { toast.error(`Upload failed for “${file.name}”.`); }
    }
    setUploading(false);
    if (fileRef.current) fileRef.current.value = '';
  }
  async function understand() {
    if (!readyDocs.length && !pasted.trim()) {
      toast.error('Add at least one readable source — upload a doc or paste text.'); return;
    }
    setBusy(true);
    try {
      for (const rid of selRepos) {
        try {
          await apiFetch(`/workspaces/${slug}/products/${productId}/projects`,
            { method: 'POST', body: JSON.stringify({ repository_id: rid }) });
        } catch { /* a bind failure shouldn't block onboarding */ }
      }
      const p = await apiFetch<{ model_draft?: PModel }>(`/workspaces/${slug}/products/${productId}/onboard`,
        { method: 'POST', body: JSON.stringify({ text: pasted.trim() || undefined, document_ids: readyDocs.map((d) => d.id) }) });
      setDraft(p.model_draft ?? null); setStep(3);
    } catch (e: any) { toast.error(e?.message || 'Could not draft the Product Model'); }
    finally { setBusy(false); }
  }

  // ── Guided: review (step 3) ───────────────────────────────────────────────
  async function confirm() {
    setBusy(true);
    try {
      await apiFetch(`/workspaces/${slug}/products/${productId}/model/confirm`, { method: 'POST' });
      toast.success('Product Model confirmed.');
      router.push(`/workspaces/${slug}/products/${productId}`);
    } catch (e: any) { toast.error(e?.message || 'Could not confirm'); }
    finally { setBusy(false); }
  }

  const toggleRepo = (id: string) =>
    setSelRepos((p) => { const n = new Set(p); n.has(id) ? n.delete(id) : n.add(id); return n; });

  const Header = (
    <div>
      <Button variant="ghost" size="sm" asChild className="mb-1 -ml-2">
        <Link href={`/workspaces/${slug}/products`}><ArrowLeft className="mr-1 h-4 w-4" /> All products</Link>
      </Button>
      <h1 className="flex items-center gap-2 text-2xl font-bold"><Boxes className="h-6 w-6" /> New product</h1>
    </div>
  );

  // ── Entry chooser ─────────────────────────────────────────────────────────
  if (mode === 'choose') {
    return (
      <div className="mx-auto max-w-2xl space-y-6 p-4">
        {Header}
        <p className="text-sm text-muted-foreground">How do you want to create it?</p>
        <div className="grid gap-3 sm:grid-cols-2">
          <button type="button" onClick={() => { setMode('quick'); }}
            className="rounded-lg border p-4 text-left transition-colors hover:border-primary hover:bg-muted/40">
            <Zap className="mb-2 h-5 w-5 text-primary" />
            <div className="font-medium">Quick create</div>
            <p className="mt-1 text-xs text-muted-foreground">Just a name — start now, add context later.</p>
          </button>
          <button type="button" onClick={() => { setMode('guided'); setStep(0); }}
            className="rounded-lg border p-4 text-left transition-colors hover:border-primary hover:bg-muted/40">
            <Wand2 className="mb-2 h-5 w-5 text-primary" />
            <div className="font-medium">Guided setup</div>
            <p className="mt-1 text-xs text-muted-foreground">Business context → sources → drafted Product Model you confirm.</p>
          </button>
        </div>
      </div>
    );
  }

  // ── Quick create ──────────────────────────────────────────────────────────
  if (mode === 'quick') {
    return (
      <div className="mx-auto max-w-2xl space-y-6 p-4">
        {Header}
        <Card>
          <CardHeader><CardTitle>Quick create</CardTitle>
            <CardDescription>Name the product — you can onboard docs and business context later.</CardDescription></CardHeader>
          <CardContent className="space-y-3">
            <div className="space-y-1">
              <Label htmlFor="q-name">Name</Label>
              <Input id="q-name" value={name} onChange={(e) => setName(e.target.value)}
                onKeyDown={(e) => { if (e.key === 'Enter' && name.trim()) quickCreate(); }} placeholder="e.g. Orders Platform" autoFocus />
            </div>
            <div className="space-y-1">
              <Label htmlFor="q-desc">Description <span className="text-muted-foreground">(optional)</span></Label>
              <Textarea id="q-desc" value={description} onChange={(e) => setDescription(e.target.value)} rows={2} />
            </div>
            <div className="flex justify-between">
              <Button variant="ghost" onClick={() => setMode('choose')}><ArrowLeft className="mr-1 h-4 w-4" /> Back</Button>
              <Button onClick={quickCreate} disabled={busy || !name.trim()} className="gap-1.5">
                {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : <CheckCircle2 className="h-4 w-4" />} Create
              </Button>
            </div>
          </CardContent>
        </Card>
      </div>
    );
  }

  // ── Guided ────────────────────────────────────────────────────────────────
  return (
    <div className="mx-auto max-w-2xl space-y-6 p-4">
      {Header}
      <ol className="flex flex-wrap items-center gap-2 text-xs">
        {STEPS.map((s, i) => (
          <li key={s} className={`flex items-center gap-1.5 ${i === step ? 'font-semibold text-foreground' : 'text-muted-foreground'}`}>
            <span className={`flex h-5 w-5 items-center justify-center rounded-full border text-[10px] ${i < step ? 'border-primary bg-primary text-primary-foreground' : i === step ? 'border-primary' : ''}`}>
              {i < step ? '✓' : i + 1}
            </span>
            {s}{i < STEPS.length - 1 && <span className="ml-1 text-muted-foreground/40">→</span>}
          </li>
        ))}
      </ol>

      {/* Step 0 — Business context */}
      {step === 0 && (
        <Card>
          <CardHeader><CardTitle className="flex items-center gap-2"><Building2 className="h-5 w-5" /> Business context</CardTitle>
            <CardDescription>Who is the company and what does it do? This grounds the Product Model &amp; thesis, and is
              reused across products. Paste the website and let AI draft a summary — or skip.</CardDescription></CardHeader>
          <CardContent className="space-y-2">
            <div className="flex flex-col gap-2 sm:flex-row">
              <Input placeholder="Company website (e.g. acme.com)" value={bizWebsite}
                onChange={(e) => setBizWebsite(e.target.value)} className="sm:flex-1" />
              <Button variant="outline" onClick={researchBiz} disabled={researching || !bizWebsite.trim()} className="gap-1.5">
                {researching ? <Loader2 className="h-4 w-4 animate-spin" /> : <Sparkles className="h-4 w-4" />} Research
              </Button>
            </div>
            <Textarea placeholder="A short summary of the business — what it does, its customers, market, model."
              value={bizSummary} onChange={(e) => setBizSummary(e.target.value)} rows={5} />
            <div className="flex justify-between">
              <Button variant="ghost" onClick={() => setMode('choose')}><ArrowLeft className="mr-1 h-4 w-4" /> Back</Button>
              <Button onClick={businessContinue} disabled={busy} className="gap-1.5">
                {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : <ArrowRight className="h-4 w-4" />}
                {bizSummary.trim() ? 'Save & continue' : 'Skip'}
              </Button>
            </div>
          </CardContent>
        </Card>
      )}

      {/* Step 1 — Name */}
      {step === 1 && (
        <Card>
          <CardHeader><CardTitle>Name &amp; describe</CardTitle>
            <CardDescription>What is this product?</CardDescription></CardHeader>
          <CardContent className="space-y-3">
            <div className="space-y-1">
              <Label htmlFor="p-name">Name</Label>
              <Input id="p-name" value={name} onChange={(e) => setName(e.target.value)} placeholder="e.g. Orders Platform" autoFocus />
            </div>
            <div className="space-y-1">
              <Label htmlFor="p-desc">Description <span className="text-muted-foreground">(optional)</span></Label>
              <Textarea id="p-desc" value={description} onChange={(e) => setDescription(e.target.value)} rows={3} />
            </div>
            <div className="flex justify-between">
              <Button variant="ghost" onClick={() => setStep(0)}><ArrowLeft className="mr-1 h-4 w-4" /> Back</Button>
              <Button onClick={createProduct} disabled={busy || !name.trim()} className="gap-1.5">
                {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : <ArrowRight className="h-4 w-4" />} Continue
              </Button>
            </div>
          </CardContent>
        </Card>
      )}

      {/* Step 2 — Add sources */}
      {step === 2 && (
        <Card>
          <CardHeader><CardTitle>Add sources</CardTitle>
            <CardDescription>Upload existing docs (PDF/Word/Markdown), connect a repo, or paste text — we&apos;ll
              read them to draft the Product Model.</CardDescription></CardHeader>
          <CardContent className="space-y-5">
            <div className="space-y-2">
              <div className="flex items-center gap-2">
                <input ref={fileRef} type="file" multiple className="hidden" onChange={(e) => uploadFiles(e.target.files)} />
                <Button variant="outline" size="sm" disabled={uploading} onClick={() => fileRef.current?.click()}>
                  {uploading ? <Loader2 className="mr-1.5 h-4 w-4 animate-spin" /> : <Upload className="mr-1.5 h-4 w-4" />} Upload files
                </Button>
                <span className="text-xs text-muted-foreground">PDF, Word, Markdown · up to 5 MB each</span>
              </div>
              {docs.length > 0 && (
                <ul className="space-y-1">
                  {docs.map((d) => (
                    <li key={d.id} className="flex items-center gap-1.5 text-sm">
                      <FileText className="h-4 w-4 shrink-0 text-muted-foreground" />
                      <span className="truncate">{d.name}</span>
                      {d.status === 'parsing' && <Badge variant="secondary" className="gap-1 text-[10px]"><Loader2 className="h-3 w-3 animate-spin" /> parsing</Badge>}
                      {d.status === 'ready' && <Badge variant="secondary" className="gap-1 text-[10px]"><CheckCircle2 className="h-3 w-3 text-emerald-500" /> ready</Badge>}
                      {d.status === 'failed' && <Badge variant="destructive" className="gap-1 text-[10px]"><AlertTriangle className="h-3 w-3" /> failed</Badge>}
                    </li>
                  ))}
                </ul>
              )}
            </div>

            {wsRepos.length > 0 && (
              <div className="space-y-1.5 border-t pt-4">
                <p className="flex items-center gap-1.5 text-sm font-medium"><GitBranch className="h-4 w-4" /> Connect a repo <span className="font-normal text-muted-foreground">(optional)</span></p>
                <div className="max-h-40 space-y-1 overflow-y-auto">
                  {wsRepos.map((r) => (
                    <label key={r.id} className="flex items-center gap-2 text-sm">
                      <Checkbox checked={selRepos.has(r.id)} onCheckedChange={() => toggleRepo(r.id)} />
                      <span className="truncate">{r.owner?.username ? `${r.owner.username}/` : ''}{r.name}</span>
                    </label>
                  ))}
                </div>
              </div>
            )}

            <div className="space-y-1 border-t pt-4">
              <Label htmlFor="p-paste">Or paste text <span className="text-muted-foreground">(optional)</span></Label>
              <Textarea id="p-paste" value={pasted} onChange={(e) => setPasted(e.target.value)} rows={4}
                placeholder="Paste a PRD / README / wiki export…" />
            </div>

            <div className="flex justify-between">
              <Button variant="ghost" onClick={() => setStep(1)}><ArrowLeft className="mr-1 h-4 w-4" /> Back</Button>
              <Button onClick={understand} disabled={busy || uploading || (!readyDocs.length && !pasted.trim())} className="gap-1.5">
                {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : <Sparkles className="h-4 w-4" />} Understand this
              </Button>
            </div>
          </CardContent>
        </Card>
      )}

      {/* Step 3 — Review (draft → confirm) */}
      {step === 3 && (
        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2">Here&apos;s what I understand
              <Badge variant="outline" className="text-[10px]">draft — not yet confirmed</Badge></CardTitle>
            <CardDescription>Review the drafted Product Model. Confirm it as the source of truth, or go back and add more.</CardDescription>
          </CardHeader>
          <CardContent className="space-y-4">
            {draft ? <ModelView m={draft} /> : <p className="text-sm text-muted-foreground">No draft was produced — go back and add a clearer source.</p>}
            <div className="flex justify-between">
              <Button variant="ghost" onClick={() => setStep(2)}><ArrowLeft className="mr-1 h-4 w-4" /> Back</Button>
              <Button onClick={confirm} disabled={busy || !draft} className="gap-1.5">
                {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : <CheckCircle2 className="h-4 w-4" />} Confirm as source of truth
              </Button>
            </div>
          </CardContent>
        </Card>
      )}
    </div>
  );
}
