'use client';

// Product onboarding wizard (atlas #654) — Name → Add sources (upload / connect repo / paste) →
// Understand (draft the Product Model) → Confirm. Reuses the async doc-upload/parse pipeline
// (/documents/from-upload, Docling/AI parse, 5MB, keep-original) — no bespoke upload/parse.

import { useEffect, useRef, useState } from 'react';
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
  Boxes, ArrowLeft, ArrowRight, Loader2, Sparkles, CheckCircle2, Upload, FileText, GitBranch, AlertTriangle, Building2,
} from 'lucide-react';

interface Repo { id: string; name: string; workspace_id?: string | null; owner?: { username?: string } | null }
interface UpDoc { id: string; name: string; status: string }

const STEPS = ['Name', 'Add sources', 'Understand', 'Confirm'];
const MAX_BYTES = 5 * 1024 * 1024;

export default function NewProductWizard() {
  const { slug } = useParams<{ slug: string }>();
  const router = useRouter();
  const [step, setStep] = useState(0);
  const [busy, setBusy] = useState(false);

  const [name, setName] = useState('');
  const [description, setDescription] = useState('');
  const [productId, setProductId] = useState<string | null>(null);

  const [docs, setDocs] = useState<UpDoc[]>([]);
  const [pasted, setPasted] = useState('');
  const [repos, setRepos] = useState<Repo[]>([]);
  const [selRepos, setSelRepos] = useState<Set<string>>(new Set());
  const [wsId, setWsId] = useState<string | null>(null);
  const [uploading, setUploading] = useState(false);
  const fileRef = useRef<HTMLInputElement | null>(null);

  const [draft, setDraft] = useState<PModel | null>(null);

  // Business context (atlas #656): inherited workspace summary + an optional per-product override.
  const [bizWs, setBizWs] = useState('');
  const [overrideBiz, setOverrideBiz] = useState(false);
  const [bizOverride, setBizOverride] = useState('');

  useEffect(() => {
    if (!slug) return;
    apiFetch<{ id: string; business_profile?: { summary?: string } | null }>(`/workspaces/${slug}`)
      .then((w) => { setWsId(w?.id ?? null); setBizWs(w?.business_profile?.summary || ''); }).catch(() => {});
    apiFetch<{ repositories: Repo[] }>(`/repos?limit=200`).then((r) => setRepos(r?.repositories ?? [])).catch(() => {});
  }, [slug]);

  const wsRepos = repos.filter((r) => wsId && r.workspace_id === wsId);
  const readyDocs = docs.filter((d) => d.status === 'ready');

  async function createProduct() {
    if (!name.trim()) { toast.error('Give the product a name.'); return; }
    setBusy(true);
    try {
      const p = await apiFetch<{ id: string }>(`/workspaces/${slug}/products`,
        { method: 'POST', body: JSON.stringify({ name: name.trim(), description: description.trim() || undefined }) });
      setProductId(p.id); setStep(1);
    } catch (e: any) { toast.error(e?.message || 'Could not create the product'); }
    finally { setBusy(false); }
  }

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
      // Per-product business override (#656): save it before drafting so onboard grounds on it.
      if (overrideBiz && bizOverride.trim() && bizOverride.trim() !== bizWs.trim()) {
        try {
          await apiFetch(`/workspaces/${slug}/products/${productId}`,
            { method: 'PATCH', body: JSON.stringify({ business_profile: { summary: bizOverride.trim() } }) });
        } catch { /* non-fatal — onboarding falls back to the workspace default */ }
      }
      for (const rid of selRepos) {
        try {
          await apiFetch(`/workspaces/${slug}/products/${productId}/projects`,
            { method: 'POST', body: JSON.stringify({ repository_id: rid }) });
        } catch { /* a bind failure shouldn't block onboarding */ }
      }
      const p = await apiFetch<{ model_draft?: PModel }>(`/workspaces/${slug}/products/${productId}/onboard`,
        { method: 'POST', body: JSON.stringify({ text: pasted.trim() || undefined, document_ids: readyDocs.map((d) => d.id) }) });
      setDraft(p.model_draft ?? null); setStep(2);
    } catch (e: any) { toast.error(e?.message || 'Could not draft the Product Model'); }
    finally { setBusy(false); }
  }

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

  return (
    <div className="mx-auto max-w-2xl space-y-6 p-4">
      <div>
        <Button variant="ghost" size="sm" asChild className="mb-1 -ml-2">
          <Link href={`/workspaces/${slug}/products`}><ArrowLeft className="mr-1 h-4 w-4" /> All products</Link>
        </Button>
        <h1 className="flex items-center gap-2 text-2xl font-bold"><Boxes className="h-6 w-6" /> New product</h1>
      </div>

      {/* Stepper */}
      <ol className="flex items-center gap-2 text-xs">
        {STEPS.map((s, i) => (
          <li key={s} className={`flex items-center gap-1.5 ${i === step ? 'font-semibold text-foreground' : 'text-muted-foreground'}`}>
            <span className={`flex h-5 w-5 items-center justify-center rounded-full border text-[10px] ${i < step ? 'border-primary bg-primary text-primary-foreground' : i === step ? 'border-primary' : ''}`}>
              {i < step ? '✓' : i + 1}
            </span>
            {s}{i < STEPS.length - 1 && <span className="ml-1 text-muted-foreground/40">→</span>}
          </li>
        ))}
      </ol>

      {/* Step 1 — Name */}
      {step === 0 && (
        <Card>
          <CardHeader><CardTitle>Name & describe</CardTitle>
            <CardDescription>What is this product? You&apos;ll add sources next.</CardDescription></CardHeader>
          <CardContent className="space-y-3">
            <div className="space-y-1">
              <Label htmlFor="p-name">Name</Label>
              <Input id="p-name" value={name} onChange={(e) => setName(e.target.value)} placeholder="e.g. Orders Platform" autoFocus />
            </div>
            <div className="space-y-1">
              <Label htmlFor="p-desc">Description <span className="text-muted-foreground">(optional)</span></Label>
              <Textarea id="p-desc" value={description} onChange={(e) => setDescription(e.target.value)} rows={3}
                placeholder="One line on what it does and who it's for." />
            </div>
            <div className="flex justify-end">
              <Button onClick={createProduct} disabled={busy || !name.trim()} className="gap-1.5">
                {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : <ArrowRight className="h-4 w-4" />} Continue
              </Button>
            </div>
          </CardContent>
        </Card>
      )}

      {/* Step 2 — Add sources */}
      {step === 1 && (
        <Card>
          <CardHeader><CardTitle>Add sources</CardTitle>
            <CardDescription>Upload existing docs (PDF/Word/Markdown), connect a repo, or paste text. We&apos;ll
              read them to draft the Product Model.</CardDescription></CardHeader>
          <CardContent className="space-y-5">
            <div className="space-y-1.5">
              <p className="flex items-center gap-1.5 text-sm font-medium"><Building2 className="h-4 w-4" /> Business context</p>
              {bizWs
                ? <p className="whitespace-pre-wrap rounded-md border bg-muted/40 p-2 text-xs text-muted-foreground">{bizWs}</p>
                : <p className="text-xs text-muted-foreground">No workspace business profile set — add one on the Products page to ground every product.</p>}
              <label className="flex items-center gap-2 text-xs">
                <Checkbox checked={overrideBiz}
                  onCheckedChange={(v) => { setOverrideBiz(!!v); if (v && !bizOverride) setBizOverride(bizWs); }} />
                Override the business context for this product
              </label>
              {overrideBiz && (
                <Textarea value={bizOverride} onChange={(e) => setBizOverride(e.target.value)} rows={4}
                  placeholder="Business context specific to this product…" />
              )}
            </div>

            <div className="space-y-2 border-t pt-4">
              <div className="flex items-center gap-2">
                <input ref={fileRef} type="file" multiple className="hidden"
                  onChange={(e) => uploadFiles(e.target.files)} />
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
              <Button variant="ghost" onClick={() => setStep(0)}><ArrowLeft className="mr-1 h-4 w-4" /> Back</Button>
              <Button onClick={understand} disabled={busy || uploading || (!readyDocs.length && !pasted.trim())} className="gap-1.5">
                {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : <Sparkles className="h-4 w-4" />} Understand this
              </Button>
            </div>
          </CardContent>
        </Card>
      )}

      {/* Step 3 — Understand (draft) */}
      {step === 2 && (
        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2">Here&apos;s what I understand
              <Badge variant="outline" className="text-[10px]">draft — not yet confirmed</Badge></CardTitle>
            <CardDescription>Review the drafted Product Model. Confirm it as the source of truth, or go back and add more.</CardDescription>
          </CardHeader>
          <CardContent className="space-y-4">
            {draft ? <ModelView m={draft} /> : <p className="text-sm text-muted-foreground">No draft was produced — go back and add a clearer source.</p>}
            <div className="flex justify-between">
              <Button variant="ghost" onClick={() => setStep(1)}><ArrowLeft className="mr-1 h-4 w-4" /> Back</Button>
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
