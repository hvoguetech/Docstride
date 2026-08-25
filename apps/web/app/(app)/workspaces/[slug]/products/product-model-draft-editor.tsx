'use client';

// Editable Product Model draft (atlas Flow 1 refine loop): the agent drafts, but a human can EDIT
// every field AND answer the open questions to re-draft a better model — before confirming it as the
// source of truth. Replaces the old read-only "review + confirm" step.

import { useState } from 'react';
import { apiFetch } from '@/lib/use-api';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Textarea } from '@/components/ui/textarea';
import { Loader2, Sparkles, CheckCircle2, Plus, X, HelpCircle } from 'lucide-react';
import type { PModel, KV } from './product-model-view';

type ProductResp = { model_draft?: PModel | null };

const clone = (m: PModel): PModel => JSON.parse(JSON.stringify(m || {}));

function FieldLabel({ children }: { children: React.ReactNode }) {
  return <h4 className="mb-1 text-xs font-semibold uppercase tracking-wide text-muted-foreground">{children}</h4>;
}

export function ModelDraftEditor({ slug, productId, draft, onChanged }: {
  slug: string; productId: string; draft: PModel; onChanged: () => Promise<void> | void;
}) {
  const [m, setM] = useState<PModel>(() => clone(draft));
  const [answers, setAnswers] = useState<Record<number, string>>({});
  const [refining, setRefining] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  const base = `/workspaces/${slug}/products/${productId}`;

  // ---- editing helpers -------------------------------------------------------------------------
  const setKV = (key: 'personas' | 'features' | 'glossary' | 'decisions', i: number, field: keyof KV, v: string) =>
    setM((cur) => { const list = [...(cur[key] || [])]; list[i] = { ...list[i], [field]: v }; return { ...cur, [key]: list }; });
  const addKV = (key: 'personas' | 'features' | 'glossary' | 'decisions', blank: KV) =>
    setM((cur) => ({ ...cur, [key]: [...(cur[key] || []), blank] }));
  const delKV = (key: 'personas' | 'features' | 'glossary' | 'decisions', i: number) =>
    setM((cur) => ({ ...cur, [key]: (cur[key] || []).filter((_, j) => j !== i) }));

  const setStr = (key: 'assumptions' | 'open_questions', i: number, v: string) =>
    setM((cur) => { const list = [...(cur[key] || [])]; list[i] = v; return { ...cur, [key]: list }; });
  const addStr = (key: 'assumptions' | 'open_questions') =>
    setM((cur) => ({ ...cur, [key]: [...(cur[key] || []), ''] }));
  const delStr = (key: 'assumptions' | 'open_questions', i: number) =>
    setM((cur) => ({ ...cur, [key]: (cur[key] || []).filter((_, j) => j !== i) }));

  // ---- KV section renderer ---------------------------------------------------------------------
  const kvSection = (
    key: 'personas' | 'features' | 'glossary' | 'decisions',
    title: string, aKey: keyof KV, bKey: keyof KV, aPlaceholder: string, bPlaceholder: string,
  ) => (
    <div>
      <FieldLabel>{title}</FieldLabel>
      <div className="space-y-1.5">
        {(m[key] || []).map((it, i) => (
          <div key={i} className="flex items-start gap-1.5">
            <Input className="h-8 w-1/3 text-sm" placeholder={aPlaceholder} value={(it[aKey] as string) || ''}
              onChange={(e) => setKV(key, i, aKey, e.target.value)} />
            <Input className="h-8 flex-1 text-sm" placeholder={bPlaceholder} value={(it[bKey] as string) || ''}
              onChange={(e) => setKV(key, i, bKey, e.target.value)} />
            <button type="button" onClick={() => delKV(key, i)} className="mt-1.5 shrink-0 text-muted-foreground hover:text-destructive" aria-label="Remove">
              <X className="h-3.5 w-3.5" />
            </button>
          </div>
        ))}
        <Button type="button" size="sm" variant="ghost" className="h-7 gap-1 text-xs" onClick={() => addKV(key, {})}>
          <Plus className="h-3 w-3" /> Add
        </Button>
      </div>
    </div>
  );

  const strSection = (key: 'assumptions', title: string) => (
    <div>
      <FieldLabel>{title}</FieldLabel>
      <div className="space-y-1.5">
        {(m[key] || []).map((s, i) => (
          <div key={i} className="flex items-center gap-1.5">
            <Input className="h-8 flex-1 text-sm" value={s} onChange={(e) => setStr(key, i, e.target.value)} />
            <button type="button" onClick={() => delStr(key, i)} className="shrink-0 text-muted-foreground hover:text-destructive" aria-label="Remove">
              <X className="h-3.5 w-3.5" />
            </button>
          </div>
        ))}
        <Button type="button" size="sm" variant="ghost" className="h-7 gap-1 text-xs" onClick={() => addStr(key)}>
          <Plus className="h-3 w-3" /> Add
        </Button>
      </div>
    </div>
  );

  // ---- actions ---------------------------------------------------------------------------------
  const answered = (m.open_questions || [])
    .map((q, i) => ({ question: q, answer: (answers[i] || '').trim() }))
    .filter((x) => x.answer);

  async function refine() {
    setRefining(true); setErr(null);
    try {
      const r = await apiFetch<ProductResp>(`${base}/model/refine`, {
        method: 'POST', body: JSON.stringify({ product_model: m, answers: answered }),
      });
      if (r.model_draft) setM(clone(r.model_draft));   // adopt the re-drafted model
      setAnswers({});
      await onChanged();
    } catch (e: any) { setErr(e?.message || 'Could not refine the model'); }
    finally { setRefining(false); }
  }

  async function confirm() {
    setConfirming(true); setErr(null);
    try {
      await apiFetch(`${base}/model/draft`, { method: 'PATCH', body: JSON.stringify({ product_model: m }) });
      await apiFetch(`${base}/model/confirm`, { method: 'POST' });
      await onChanged();
    } catch (e: any) { setErr(e?.message || 'Could not confirm the model'); }
    finally { setConfirming(false); }
  }

  const busy = refining || confirming;

  return (
    <div className="space-y-4">
      <div>
        <FieldLabel>Identity &amp; purpose</FieldLabel>
        <Textarea className="min-h-[60px] text-sm" value={m.identity || ''} onChange={(e) => setM((c) => ({ ...c, identity: e.target.value }))} />
      </div>
      <div>
        <FieldLabel>Thesis</FieldLabel>
        <Textarea className="min-h-[60px] text-sm" value={m.thesis || ''} onChange={(e) => setM((c) => ({ ...c, thesis: e.target.value }))} />
      </div>
      {kvSection('personas', 'Personas', 'name', 'description', 'Name', 'Description')}
      {kvSection('features', 'Features', 'name', 'description', 'Name', 'Description')}
      {kvSection('glossary', 'Glossary', 'term', 'definition', 'Term', 'Definition')}
      {kvSection('decisions', 'Decisions', 'decision', 'rationale', 'Decision', 'Rationale')}
      {strSection('assumptions', 'Assumptions')}

      {/* Open questions — answer them to re-draft a better model (the resolve loop). */}
      <div>
        <FieldLabel>Open questions — answer to refine</FieldLabel>
        <div className="space-y-2">
          {(m.open_questions || []).map((q, i) => (
            <div key={i} className="rounded-md border p-2">
              <div className="flex items-start gap-1.5">
                <HelpCircle className="mt-1.5 h-3.5 w-3.5 shrink-0 text-amber-500" />
                <Input className="h-8 flex-1 text-sm" value={q} onChange={(e) => setStr('open_questions', i, e.target.value)} />
                <button type="button" onClick={() => delStr('open_questions', i)} className="mt-1.5 shrink-0 text-muted-foreground hover:text-destructive" aria-label="Remove">
                  <X className="h-3.5 w-3.5" />
                </button>
              </div>
              <Textarea className="mt-1.5 min-h-[44px] text-sm" placeholder="Your answer (feeds the re-draft)…"
                value={answers[i] || ''} onChange={(e) => setAnswers((a) => ({ ...a, [i]: e.target.value }))} />
            </div>
          ))}
          <Button type="button" size="sm" variant="ghost" className="h-7 gap-1 text-xs" onClick={() => addStr('open_questions')}>
            <Plus className="h-3 w-3" /> Add question
          </Button>
        </div>
      </div>

      {err && <p className="text-sm text-destructive">{err}</p>}
      <div className="flex flex-wrap gap-2 border-t pt-3">
        <Button onClick={refine} disabled={busy || answered.length === 0} variant="secondary" className="gap-1.5"
          title={answered.length === 0 ? 'Answer at least one open question first' : 'Re-draft the model with your answers'}>
          {refining ? <Loader2 className="h-4 w-4 animate-spin" /> : <Sparkles className="h-4 w-4" />}
          Refine with answers{answered.length ? ` (${answered.length})` : ''}
        </Button>
        <Button onClick={confirm} disabled={busy} className="gap-1.5">
          {confirming ? <Loader2 className="h-4 w-4 animate-spin" /> : <CheckCircle2 className="h-4 w-4" />}
          Confirm as source of truth
        </Button>
      </div>
    </div>
  );
}
