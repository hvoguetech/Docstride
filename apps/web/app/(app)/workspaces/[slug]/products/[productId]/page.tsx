'use client';

// Product detail — the Product Model + Flow 1 onboarding (atlas Product-centric workflow).
// Drop a product doc → we draft a structured Model → reflect it back → you confirm it as the
// source of truth. Agent drafts; a human confirms.

import { useState } from 'react';
import { useParams } from 'next/navigation';
import Link from 'next/link';
import { apiFetch, useApi } from '@/lib/use-api';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Badge } from '@/components/ui/badge';
import { Textarea } from '@/components/ui/textarea';
import { Boxes, ArrowLeft, Loader2, Sparkles, CheckCircle2, HelpCircle } from 'lucide-react';

interface KV { name?: string; description?: string; term?: string; definition?: string; decision?: string; rationale?: string }
interface PModel {
  identity?: string;
  personas?: KV[]; features?: KV[]; glossary?: KV[]; decisions?: KV[];
  assumptions?: string[]; open_questions?: string[];
}
interface Product {
  id: string; name: string; slug: string; description?: string | null;
  model?: PModel | null; model_draft?: PModel | null; model_confirmed_at?: string | null;
}

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div>
      <h4 className="mb-1 text-xs font-semibold uppercase tracking-wide text-muted-foreground">{title}</h4>
      {children}
    </div>
  );
}

function ModelView({ m }: { m: PModel }) {
  const pair = (items?: KV[], a: keyof KV = 'name', b: keyof KV = 'description') => (
    <ul className="space-y-1 text-sm">
      {(items || []).map((it, i) => (
        <li key={i}><span className="font-medium">{it[a]}</span>{it[b] ? <span className="text-muted-foreground"> — {it[b]}</span> : null}</li>
      ))}
    </ul>
  );
  return (
    <div className="space-y-4">
      {m.identity && <Section title="Identity & purpose"><p className="text-sm">{m.identity}</p></Section>}
      {!!m.personas?.length && <Section title="Personas">{pair(m.personas)}</Section>}
      {!!m.features?.length && <Section title="Features">{pair(m.features)}</Section>}
      {!!m.glossary?.length && <Section title="Glossary">{pair(m.glossary, 'term', 'definition')}</Section>}
      {!!m.decisions?.length && <Section title="Decisions">{pair(m.decisions, 'decision', 'rationale')}</Section>}
      {!!m.assumptions?.length && (
        <Section title="Assumptions"><ul className="list-disc space-y-0.5 pl-5 text-sm">{m.assumptions.map((a, i) => <li key={i}>{a}</li>)}</ul></Section>
      )}
      {!!m.open_questions?.length && (
        <Section title="Open questions">
          <ul className="space-y-1 text-sm">
            {m.open_questions.map((q, i) => (
              <li key={i} className="flex gap-1.5"><HelpCircle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-amber-500" /> {q}</li>
            ))}
          </ul>
        </Section>
      )}
    </div>
  );
}

export default function ProductDetailPage() {
  const params = useParams();
  const slug = params.slug as string;
  const productId = params.productId as string;
  const { data: product, loading, error, refetch } = useApi<Product>(`/workspaces/${slug}/products/${productId}`);

  const [text, setText] = useState('');
  const [onboarding, setOnboarding] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);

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

  async function confirm() {
    setConfirming(true); setActionError(null);
    try {
      await apiFetch(`/workspaces/${slug}/products/${productId}/model/confirm`, { method: 'POST' });
      await refetch();
    } catch (e: any) { setActionError(e?.message || 'Could not confirm the model'); }
    finally { setConfirming(false); }
  }

  if (loading) return <div className="flex justify-center py-20"><Loader2 className="h-6 w-6 animate-spin text-muted-foreground" /></div>;
  if (error || !product) return <div className="mx-auto max-w-4xl px-4 py-8 text-sm text-destructive">Couldn&apos;t load this product.</div>;

  const draft = product.model_draft;
  const confirmed = product.model;

  return (
    <div className="container mx-auto max-w-4xl space-y-6 px-4 py-8">
      <div>
        <Button variant="ghost" size="sm" className="-ml-2 mb-2" asChild>
          <Link href={`/workspaces/${slug}/products`}><ArrowLeft className="mr-1 h-4 w-4" /> All products</Link>
        </Button>
        <div className="flex items-center gap-3">
          <Boxes className="h-7 w-7 text-primary" />
          <div>
            <h1 className="text-2xl font-bold">{product.name}</h1>
            {product.description && <p className="text-sm text-muted-foreground">{product.description}</p>}
          </div>
        </div>
      </div>

      {actionError && <div className="rounded-md border border-destructive/40 bg-destructive/10 px-3 py-2 text-sm text-destructive">{actionError}</div>}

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
            <CardDescription>Review it (the open questions are the gaps I found). Confirm to make it the source of truth.</CardDescription>
          </CardHeader>
          <CardContent className="space-y-4">
            <ModelView m={draft} />
            <div className="flex justify-end gap-2 border-t pt-3">
              <Button onClick={confirm} disabled={confirming} className="gap-1.5">
                {confirming ? <Loader2 className="h-4 w-4 animate-spin" /> : <CheckCircle2 className="h-4 w-4" />} Confirm as source of truth
              </Button>
            </div>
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
  );
}
