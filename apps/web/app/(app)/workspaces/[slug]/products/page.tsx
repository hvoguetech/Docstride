'use client';

// Products — the first-class spine of the PM operating model (atlas: Product-centric workflow).
// Phase 0: list + create the Product entity. The validated Product Model (features, personas,
// glossary, decisions, …) and the two intake flows (onboard / enhance) build on top of this.

import { useEffect, useState } from 'react';
import { useParams } from 'next/navigation';
import Link from 'next/link';
import { toast } from 'sonner';
import { apiFetch, useApi } from '@/lib/use-api';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Badge } from '@/components/ui/badge';
import { Input } from '@/components/ui/input';
import { Textarea } from '@/components/ui/textarea';
import { Boxes, ArrowLeft, Loader2, Plus, FolderOpen, FileText, Building2, Sparkles } from 'lucide-react';

interface Product {
  id: string; name: string; slug: string; description?: string | null;
  project_count: number; spec_count: number;
}

export default function ProductsPage() {
  const params = useParams();
  const slug = params.slug as string;
  const { data: products, loading, error, refetch } = useApi<Product[]>(`/workspaces/${slug}/products`);

  const [name, setName] = useState('');
  const [description, setDescription] = useState('');
  const [creating, setCreating] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);

  // Workspace business profile (atlas #656) — owner/admin only; grounds product onboarding.
  const [isManager, setIsManager] = useState(false);
  const [bpWebsite, setBpWebsite] = useState('');
  const [bpSummary, setBpSummary] = useState('');
  const [researching, setResearching] = useState(false);
  const [savingBp, setSavingBp] = useState(false);
  useEffect(() => {
    if (!slug) return;
    apiFetch(`/workspaces/${slug}/doc-grants`).then(() => setIsManager(true)).catch(() => setIsManager(false));
    apiFetch<{ business_profile?: { website?: string; summary?: string } | null }>(`/workspaces/${slug}`)
      .then((w) => { const bp = w?.business_profile; if (bp) { setBpWebsite(bp.website || ''); setBpSummary(bp.summary || ''); } })
      .catch(() => {});
  }, [slug]);

  async function researchBusiness() {
    if (!bpWebsite.trim()) { toast.error('Enter the company website first.'); return; }
    setResearching(true);
    try {
      const r = await apiFetch<{ summary: string }>(`/workspaces/${slug}/business-profile/research`,
        { method: 'POST', body: JSON.stringify({ website: bpWebsite.trim() }) });
      setBpSummary(r.summary || '');
      toast.success('Drafted a business summary — review & edit, then Save.');
    } catch (e: any) { toast.error(e?.message || 'Could not research that website'); }
    finally { setResearching(false); }
  }
  async function saveBusiness() {
    setSavingBp(true);
    try {
      await apiFetch(`/workspaces/${slug}/business-profile`,
        { method: 'PUT', body: JSON.stringify({ website: bpWebsite.trim() || null, summary: bpSummary.trim() }) });
      toast.success('Business profile saved — it now grounds product onboarding.');
    } catch (e: any) { toast.error(e?.message || 'Could not save the business profile'); }
    finally { setSavingBp(false); }
  }
  const [seeding, setSeeding] = useState(false);
  async function seedGlossary() {
    setSeeding(true);
    try {
      const r = await apiFetch<{ created: number; updated: number }>(`/workspaces/${slug}/business-profile/seed-glossary`,
        { method: 'POST', body: JSON.stringify({ summary: bpSummary.trim() }) });
      const n = (r.created || 0) + (r.updated || 0);
      toast.success(n ? `Added ${n} term${n === 1 ? '' : 's'} to the glossary (suggested — verify in Governance › Glossary).`
                      : 'No new terms found in the summary.');
    } catch (e: any) { toast.error(e?.message || 'Could not seed the glossary'); }
    finally { setSeeding(false); }
  }

  async function create() {
    const n = name.trim();
    if (!n || creating) return;
    setCreating(true); setActionError(null);
    try {
      await apiFetch(`/workspaces/${slug}/products`, {
        method: 'POST', body: JSON.stringify({ name: n, description: description.trim() || null }),
      });
      setName(''); setDescription('');
      await refetch();
    } catch (e: any) { setActionError(e?.message || 'Failed to create product'); }
    finally { setCreating(false); }
  }

  const list = products ?? [];

  return (
    <div className="container mx-auto max-w-5xl space-y-6 px-4 py-8">
      <div>
        <Button variant="ghost" size="sm" className="-ml-2 mb-2" asChild>
          <Link href={`/workspaces/${slug}`}><ArrowLeft className="mr-1 h-4 w-4" /> Back to workspace</Link>
        </Button>
        <div className="flex items-center gap-3">
          <Boxes className="h-7 w-7 text-primary" />
          <div>
            <h1 className="text-2xl font-bold">Products</h1>
            <p className="text-sm text-muted-foreground">
              Each internal application, with its own understanding. Specs and projects hang off a product.
            </p>
          </div>
          <Button asChild className="ml-auto gap-1.5">
            <Link href={`/workspaces/${slug}/products/new`}><Plus className="h-4 w-4" /> New product</Link>
          </Button>
        </div>
      </div>

      {isManager && (
        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2 text-base"><Building2 className="h-4 w-4" /> Business profile</CardTitle>
            <CardDescription>Who is the company and what does it do? This grounds every product&apos;s onboarding
              (a product can override it). Paste the website and let AI draft a summary, then edit &amp; save.</CardDescription>
          </CardHeader>
          <CardContent className="space-y-2">
            <div className="flex flex-col gap-2 sm:flex-row">
              <Input placeholder="Company website (e.g. acme.com)" value={bpWebsite}
                onChange={(e) => setBpWebsite(e.target.value)} className="sm:flex-1" />
              <Button variant="outline" onClick={researchBusiness} disabled={researching || !bpWebsite.trim()} className="gap-1.5">
                {researching ? <Loader2 className="h-4 w-4 animate-spin" /> : <Sparkles className="h-4 w-4" />} Research
              </Button>
            </div>
            <Textarea placeholder="A short summary of the business — what it does, its customers, market, model."
              value={bpSummary} onChange={(e) => setBpSummary(e.target.value)} rows={5} />
            <div className="flex justify-end gap-2">
              <Button variant="outline" onClick={seedGlossary} disabled={seeding || !bpSummary.trim()} className="gap-1.5"
                title="Extract key terms from this summary into the workspace glossary (as suggestions to verify)">
                {seeding ? <Loader2 className="h-4 w-4 animate-spin" /> : <Sparkles className="h-4 w-4" />} Add key terms to glossary
              </Button>
              <Button onClick={saveBusiness} disabled={savingBp || !bpSummary.trim()}>
                {savingBp ? <Loader2 className="h-4 w-4 animate-spin" /> : 'Save'}
              </Button>
            </div>
          </CardContent>
        </Card>
      )}

      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2 text-base"><Plus className="h-4 w-4" /> Quick create</CardTitle>
          <CardDescription>Just a name to get started — or use <strong>New product</strong> above for the guided flow (upload docs, connect a repo, draft the Product Model).</CardDescription>
        </CardHeader>
        <CardContent className="space-y-2">
          <div className="flex flex-col gap-2 sm:flex-row">
            <Input placeholder="Product name (e.g. LeadPilot)" value={name}
              onChange={(e) => setName(e.target.value)} onKeyDown={(e) => e.key === 'Enter' && create()}
              className="sm:flex-1" />
            <Button onClick={create} disabled={creating || !name.trim()}>
              {creating ? <Loader2 className="h-4 w-4 animate-spin" /> : 'Create'}
            </Button>
          </div>
          <Textarea placeholder="What is it / what problem does it solve? (optional)" value={description}
            onChange={(e) => setDescription(e.target.value)} rows={2} />
          {actionError && <p className="text-sm text-red-600">{actionError}</p>}
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <div className="flex items-center justify-between">
            <CardTitle className="flex items-center gap-2 text-base"><Boxes className="h-4 w-4" /> All products</CardTitle>
            <Badge variant="secondary">{list.length}</Badge>
          </div>
        </CardHeader>
        <CardContent>
          {loading ? (
            <div className="flex justify-center py-10"><Loader2 className="h-6 w-6 animate-spin text-muted-foreground" /></div>
          ) : error ? (
            <p className="py-4 text-sm text-red-600">Couldn&apos;t load products.</p>
          ) : list.length === 0 ? (
            <p className="py-6 text-center text-sm text-muted-foreground">No products yet. Create one above.</p>
          ) : (
            <div className="divide-y">
              {list.map((p) => (
                <Link key={p.id} href={`/workspaces/${slug}/products/${p.id}`}
                  className="flex items-center gap-3 py-3 transition-colors hover:bg-muted/50">
                  <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-md bg-muted"><Boxes className="h-4 w-4" /></div>
                  <div className="min-w-0 flex-1">
                    <div className="truncate text-sm font-medium">{p.name}</div>
                    {p.description && <p className="truncate text-xs text-muted-foreground">{p.description}</p>}
                  </div>
                  <div className="flex shrink-0 items-center gap-3 text-xs text-muted-foreground">
                    <span className="inline-flex items-center gap-1"><FolderOpen className="h-3.5 w-3.5" /> {p.project_count}</span>
                    <span className="inline-flex items-center gap-1"><FileText className="h-3.5 w-3.5" /> {p.spec_count}</span>
                  </div>
                </Link>
              ))}
            </div>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
