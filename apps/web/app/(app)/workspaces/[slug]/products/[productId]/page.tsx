'use client';

// Product detail — the Product Model + Flow 1 onboarding (atlas Product-centric workflow).
// Drop a product doc → we draft a structured Model → reflect it back → you confirm it as the
// source of truth. Agent drafts; a human confirms.

import { useState } from 'react';
import { useParams, useRouter } from 'next/navigation';
import Link from 'next/link';
import { toast } from 'sonner';
import { apiFetch, useApi } from '@/lib/use-api';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Badge } from '@/components/ui/badge';
import { Textarea } from '@/components/ui/textarea';
import { Boxes, ArrowLeft, Loader2, Sparkles, CheckCircle2, FolderOpen, FileText, MessageSquare, Plus, Network, ChevronRight } from 'lucide-react';
import { ModelView, type PModel } from '../product-model-view';
import { ModelDraftEditor } from '../product-model-draft-editor';
import { RichKgDialog } from '@/components/governance/rich-kg-view';
import { cn } from '@/lib/utils';

function twoLetters(name: string) {
  const p = name.trim().split(/[\s._-]+/).filter(Boolean);
  return ((p[0]?.[0] ?? '') + (p[1]?.[0] ?? '')).toUpperCase() || name.slice(0, 2).toUpperCase();
}

interface Product {
  id: string; name: string; slug: string; description?: string | null;
  folder_id?: string | null;
  default_spec_category?: string | null;   // type new feature specs default to (add-a-feature journey)
  model?: PModel | null; model_draft?: PModel | null; model_confirmed_at?: string | null;
}

export default function ProductDetailPage() {
  const params = useParams();
  const router = useRouter();
  const slug = params.slug as string;
  const productId = params.productId as string;
  const { data: product, loading, error, refetch } = useApi<Product>(`/workspaces/${slug}/products/${productId}`);

  const [text, setText] = useState('');
  const [onboarding, setOnboarding] = useState(false);
  const [starting, setStarting] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);
  const [savingType, setSavingType] = useState(false);
  // Workspace document types (spec templates) — power the "default feature-spec type" setting.
  const { data: docTypes } = useApi<{ slug: string; name: string }[]>(`/workspaces/${slug}/document-categories`);

  // Product setting: the document type/template new feature specs default to. A /spec in a
  // product-scoped chat inherits this, so every feature spec opens well-structured (atlas).
  async function setFeatureType(cat: string) {
    setSavingType(true);
    try {
      await apiFetch(`/workspaces/${slug}/products/${productId}`, {
        method: 'PATCH', body: JSON.stringify({ default_spec_category: cat }),
      });
      await refetch();
    } catch (e: any) { toast.error(e?.message || 'Could not save the default feature-spec type'); }
    finally { setSavingType(false); }
  }

  // The add/modify-a-feature journey: EVERY feature spec is generated in the same Builder — we just
  // open a product-scoped chat there. A product-scoped chat grounds on the Product Model; a /spec in
  // it auto-homes the new spec ON this product; binding an existing spec (document_id) routes a change
  // request through the governed enhance loop. Create the session, then open it via the ?chat= deep-link.
  async function startProductChat(title: string, extra?: { document_id?: string }) {
    if (starting || !product) return;
    setStarting(true); setActionError(null);
    try {
      const s = await apiFetch<{ id: string }>(`/workspaces/${slug}/chat-sessions`, {
        method: 'POST',
        body: JSON.stringify({ product_id: productId, title, ...(extra || {}) }),
      });
      router.push(`/builder?ws=${slug}&chat=${s.id}`);
    } catch (e: any) {
      toast.error(e?.message || 'Could not start a chat');
      setStarting(false);
    }
  }
  const discussInBuilder = () => startProductChat(`Chat · ${product!.name}`);
  const addFeature = () => startProductChat(`New feature · ${product!.name}`);
  const modifyFeature = (docId: string, docTitle: string) =>
    startProductChat(`Modify · ${docTitle || 'feature'}`, { document_id: docId });

  async function onboard() {
    if (!text.trim() || onboarding) return;
    setOnboarding(true); setActionError(null);
    try {
      await apiFetch(`/workspaces/${slug}/products/${productId}/onboard`, {
        method: 'POST', body: JSON.stringify({ text: text.trim() }),
      });
      setText('');
      await refetch();
    } catch (e: any) { setActionError(e?.message || 'Could not draft a model from that doc'); }
    finally { setOnboarding(false); }
  }


  if (loading) return <div className="flex justify-center py-20"><Loader2 className="h-6 w-6 animate-spin text-muted-foreground" /></div>;
  if (error || !product) return <div className="mx-auto max-w-4xl px-4 py-8 text-sm text-destructive">Couldn&apos;t load this product.</div>;

  const draft = product.model_draft;
  const confirmed = product.model;

  return (
    <div className="flex h-full flex-col bg-background">
      {/* Breadcrumb header */}
      <div className="flex h-14 shrink-0 items-center gap-2 border-b border-border bg-card px-6">
        <Link href={`/workspaces/${slug}/products`} className="text-[13px] text-muted-foreground hover:text-foreground">Products</Link>
        <ChevronRight className="h-3.5 w-3.5 text-border" />
        <span className="text-[13.5px] font-semibold">{product.name}</span>
        <div className="ml-auto flex items-center gap-2">
          <Button onClick={discussInBuilder} disabled={starting} size="sm" variant="outline" className="gap-1.5">
            <Sparkles className="h-3.5 w-3.5 text-primary" /> Ask about this product
          </Button>
          <Button onClick={addFeature} disabled={starting} size="sm" className="gap-1.5">
            {starting ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Plus className="h-3.5 w-3.5" />} New
          </Button>
        </div>
      </div>

      <div className="min-h-0 flex-1 overflow-y-auto">
        {/* Hero */}
        <div className="border-b border-border bg-card px-8 pt-6">
          <div className="mx-auto max-w-[1180px]">
            <div className="flex items-start gap-3.5">
              <span className="flex h-[46px] w-[46px] shrink-0 items-center justify-center rounded-[13px] bg-primary text-[16px] font-bold text-primary-foreground">{twoLetters(product.name)}</span>
              <div className="min-w-0 flex-1">
                <div className="flex items-center gap-2.5">
                  <span className="text-[22px] font-semibold tracking-tight">{product.name}</span>
                  <span className={cn('health', confirmed ? 'health-ok' : 'health-new')}><span className="dot" />{confirmed ? 'Confirmed' : 'Draft model'}</span>
                </div>
                {product.description && <div className="mt-1 max-w-[640px] text-[13.5px] text-muted-foreground">{product.description}</div>}
              </div>
            </div>
            <div className="mt-5 flex gap-6">
              <button className="border-b-2 border-primary pb-2.5 text-[13.5px] font-semibold text-primary">Overview</button>
              <Link href={`/workspaces/${slug}/docs`} className="border-b-2 border-transparent pb-2.5 text-[13.5px] font-medium text-muted-foreground hover:text-foreground">Documents</Link>
              <Link href={`/workspaces/${slug}/settings`} className="border-b-2 border-transparent pb-2.5 text-[13.5px] font-medium text-muted-foreground hover:text-foreground">Settings</Link>
            </div>
          </div>
        </div>

        {/* Overview body */}
        <div className="px-8 py-6">
          <div className="mx-auto max-w-[1180px] space-y-5">

      {actionError && <div className="rounded-md border border-destructive/40 bg-destructive/10 px-3 py-2 text-sm text-destructive">{actionError}</div>}

      {/* Product setting: the spec type/template new features ("Add a feature") default to. */}
      {docTypes && docTypes.length > 0 && (
        <div className="flex flex-wrap items-center gap-2 rounded-md border bg-muted/30 px-3 py-2 text-sm">
          <span className="text-muted-foreground">New features use spec type</span>
          <select
            value={product.default_spec_category || ''}
            disabled={savingType}
            onChange={(e) => setFeatureType(e.target.value)}
            className="h-8 rounded-md border bg-background px-2 text-sm"
          >
            <option value="">Default (unstructured)</option>
            {docTypes.map((t) => <option key={t.slug} value={t.slug}>{t.name}</option>)}
          </select>
          {savingType && <Loader2 className="h-4 w-4 animate-spin text-muted-foreground" />}
        </div>
      )}

      {/* Documents — the product's folder + scaffolded knowledge base (atlas #662/#663) */}
      {product.folder_id && <ProductDocsCard slug={slug} folderId={product.folder_id} productId={productId} onModify={modifyFeature} />}

      {/* Onboard — teach the product from a doc */}
      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2 text-base"><Sparkles className="h-4 w-4" /> Onboard from a doc</CardTitle>
          <CardDescription>Paste a PRD / README / wiki export. We&apos;ll draft the Product Model and reflect it back for you to confirm.</CardDescription>
        </CardHeader>
        <CardContent className="space-y-2">
          <Textarea value={text} onChange={(e) => setText(e.target.value)} rows={5}
            placeholder="Paste the product document here…" />
          <div className="flex justify-end">
            <Button onClick={onboard} disabled={onboarding || !text.trim()} className="gap-1.5">
              {onboarding ? <Loader2 className="h-4 w-4 animate-spin" /> : <Sparkles className="h-4 w-4" />} Understand this
            </Button>
          </div>
        </CardContent>
      </Card>

      {/* Draft awaiting reflect-and-confirm */}
      {draft && (
        <Card className="border-primary/40">
          <CardHeader>
            <div className="flex items-center justify-between">
              <CardTitle className="flex items-center gap-2 text-base"><Sparkles className="h-4 w-4 text-primary" /> Here&apos;s what I understand</CardTitle>
              <Badge variant="outline" className="text-[10px]">draft — not yet confirmed</Badge>
            </div>
            <CardDescription>Edit anything that&apos;s off, answer the open questions to re-draft a better model, then confirm it as the source of truth.</CardDescription>
          </CardHeader>
          <CardContent>
            <ModelDraftEditor slug={slug} productId={productId} draft={draft} onChanged={refetch} />
          </CardContent>
        </Card>
      )}

      {/* Confirmed Product Model */}
      <Card>
        <CardHeader>
          <div className="flex items-center justify-between">
            <CardTitle className="flex items-center gap-2 text-base"><Boxes className="h-4 w-4" /> Product Model</CardTitle>
            {confirmed && product.model_confirmed_at && (
              <Badge variant="secondary" className="gap-1"><CheckCircle2 className="h-3 w-3" /> confirmed</Badge>
            )}
          </div>
          <CardDescription>The validated understanding of this product — the spine everything grounds against.</CardDescription>
        </CardHeader>
        <CardContent>
          {confirmed ? <ModelView m={confirmed} /> : (
            <p className="py-4 text-sm text-muted-foreground">No confirmed model yet. Onboard a doc above, review the draft, and confirm it.</p>
          )}
        </CardContent>
      </Card>
          </div>
        </div>
      </div>
    </div>
  );
}

// The product's Documents folder (atlas #662) + its scaffolded knowledge base (#663). Lists the
// folder's immediate contents; a document opens deep-linked in the Documents explorer.
function ProductDocsCard({ slug, folderId, productId, onModify }: { slug: string; folderId: string; productId: string; onModify?: (docId: string, title: string) => void }) {
  const { data, loading, refetch } = useApi<{
    folders: { id: string; name: string }[];
    documents: { id: string; title: string }[];
  }>(`/workspaces/${slug}/folders/${folderId}/contents`);
  const folders = data?.folders ?? [];
  const docs = data?.documents ?? [];

  // Attach an EXISTING workspace spec to this product (sets documents.product_id + re-homes it into
  // the product folder). candidates=null → picker closed; [] → loaded, none available.
  const [candidates, setCandidates] = useState<{ id: string; title: string; product_id?: string | null }[] | null>(null);
  const [sel, setSel] = useState('');
  const [attaching, setAttaching] = useState(false);
  const [graphOpen, setGraphOpen] = useState(false);   // Rich KG dialog for this product's folder (#670)

  async function openPicker() {
    setSel(''); setCandidates(null);
    try {
      const r = await apiFetch<{ documents: { id: string; title: string; product_id?: string | null }[] }>(
        `/workspaces/${slug}/documents`);
      // Offer docs not already on THIS product (already-attached ones show in the list above).
      setCandidates((r.documents ?? []).filter((d) => (d.product_id ?? null) !== productId));
    } catch { setCandidates([]); }
  }
  async function attach() {
    if (!sel || attaching) return;
    setAttaching(true);
    try {
      await apiFetch(`/workspaces/${slug}/products/${productId}/documents`, {
        method: 'POST', body: JSON.stringify({ document_id: sel }),
      });
      toast.success('Spec attached to this product');
      setCandidates(null); setSel(''); refetch();
    } catch (e: any) { toast.error(e?.message || 'Could not attach the spec'); }
    finally { setAttaching(false); }
  }

  return (
    <Card>
      <CardHeader>
        <div className="flex items-center justify-between">
          <CardTitle className="flex items-center gap-2 text-base"><FolderOpen className="h-4 w-4" /> Documents</CardTitle>
          <div className="flex items-center gap-2">
            <Button variant="outline" size="sm" onClick={openPicker} className="gap-1">
              <Plus className="h-3.5 w-3.5" /> Attach spec
            </Button>
            <Button variant="outline" size="sm" onClick={() => setGraphOpen(true)} className="gap-1">
              <Network className="h-3.5 w-3.5" /> Knowledge graph
            </Button>
            <Button variant="outline" size="sm" asChild>
              <Link href={`/workspaces/${slug}/docs`}>Open in Documents</Link>
            </Button>
          </div>
        </div>
        <CardDescription>This product&apos;s folder — where onboarding uploads land and its knowledge base lives.</CardDescription>
        {candidates !== null && (
          <div className="mt-2 flex flex-wrap items-center gap-2 rounded-md border bg-muted/40 p-2">
            <select value={sel} onChange={(e) => setSel(e.target.value)}
              className="h-8 min-w-0 flex-1 rounded-md border bg-background px-2 text-sm">
              <option value="">{candidates.length ? 'Select a spec to attach…' : 'No other specs in this workspace'}</option>
              {candidates.map((d) => (
                <option key={d.id} value={d.id}>{d.title || 'Untitled'}{d.product_id ? ' (on another product)' : ''}</option>
              ))}
            </select>
            <Button size="sm" onClick={attach} disabled={!sel || attaching} className="gap-1">
              {attaching ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Plus className="h-3.5 w-3.5" />} Attach
            </Button>
            <Button size="sm" variant="ghost" onClick={() => setCandidates(null)} disabled={attaching}>Cancel</Button>
          </div>
        )}
      </CardHeader>
      <CardContent>
        {loading ? (
          <div className="flex justify-center py-6"><Loader2 className="h-5 w-5 animate-spin text-muted-foreground" /></div>
        ) : (folders.length || docs.length) ? (
          <div className="divide-y divide-border">
            {folders.map((f) => (
              <Link key={f.id} href={`/workspaces/${slug}/docs`}
                className="flex items-center gap-2 py-2 text-sm transition-colors hover:text-primary">
                <FolderOpen className="h-4 w-4 shrink-0 text-muted-foreground" /> {f.name}
              </Link>
            ))}
            {docs.map((d) => (
              <div key={d.id} className="group flex items-center gap-2 py-2 text-sm">
                <Link href={`/workspaces/${slug}/docs/${d.id}`}
                  className="flex min-w-0 flex-1 items-center gap-2 transition-colors hover:text-primary">
                  <FileText className="h-4 w-4 shrink-0 text-muted-foreground" /> <span className="truncate">{d.title}</span>
                </Link>
                {onModify && (
                  <button type="button" onClick={() => onModify(d.id, d.title)}
                    title="Modify this feature in the Builder (enhance)"
                    className="inline-flex shrink-0 items-center gap-1 rounded px-1.5 py-0.5 text-[11px] text-primary opacity-0 transition hover:bg-primary/10 focus:opacity-100 group-hover:opacity-100">
                    <MessageSquare className="h-3 w-3" /> Modify
                  </button>
                )}
              </div>
            ))}
          </div>
        ) : (
          <p className="py-4 text-sm text-muted-foreground">This product&apos;s folder is empty.</p>
        )}
      </CardContent>
      <RichKgDialog wsSlug={slug} folderId={folderId} folderName="this product" open={graphOpen} onOpenChange={setGraphOpen} />
    </Card>
  );
}
