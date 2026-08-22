'use client';

import { useState } from 'react';
import { useParams } from 'next/navigation';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { apiFetch } from '@/lib/use-api';
import { Card, CardContent } from '@/components/ui/card';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import {
  Dialog, DialogContent, DialogHeader, DialogTitle, DialogFooter,
} from '@/components/ui/dialog';
import { Sparkles, Loader2, Ban, KeyRound, AlertTriangle } from 'lucide-react';
import { toast } from 'sonner';
import { LlmBudgetCard } from './llm-budget-card';

interface StageBrief {
  stage: string; label: string; kind: string; model: string | null;
  provider?: string | null; on_other_provider?: boolean;
  overridden: boolean; disabled: boolean;
}
interface EffProvider {
  provider: string; label: string; kinds: string[]; stage_count: number; stages: StageBrief[];
  available: boolean; source: string;            // owner | admin | disabled | none
  has_owner_override: boolean; admin_disabled: boolean; reason: string | null;
}

const SOURCE_BADGE: Record<string, { label: string; cls: string }> = {
  owner:    { label: 'your key',         cls: 'border-emerald-500 text-emerald-600' },
  admin:    { label: 'platform-managed', cls: 'border-blue-400 text-blue-600' },
  disabled: { label: 'disabled',         cls: 'border-red-400 text-red-600' },
  none:     { label: 'needs a key',      cls: 'border-amber-400 text-amber-600' },
};

interface Draft { api_key: string }
const EMPTY: Draft = { api_key: '' };

// Providers that can back an LLM stage (the per-stage picker choices) + suggested model ids per
// provider (free-text still allowed — the datalist is only hints). Google/OpenRouter ids are
// normalized server-side (gemini-1.5-pro → gemini/gemini-1.5-pro), so bare ids are fine to type.
const LLM_PROVIDERS = ['anthropic', 'openai', 'google', 'openrouter'] as const;
const PROVIDER_LABEL: Record<string, string> = {
  anthropic: 'Anthropic', openai: 'OpenAI', google: 'Google', openrouter: 'OpenRouter',
};
const MODELS_BY_PROVIDER: Record<string, string[]> = {
  anthropic: ['claude-opus-5', 'claude-sonnet-5', 'claude-haiku-4-5', 'claude-opus-4-8', 'claude-fable-5'],
  openai: ['gpt-4o', 'gpt-4o-mini', 'o3-mini', 'o3'],
  google: ['gemini-1.5-pro', 'gemini-1.5-flash', 'gemini-2.0-flash'],
  openrouter: ['openrouter/anthropic/claude-3.5-sonnet', 'openrouter/google/gemini-flash-1.5',
               'openrouter/openai/gpt-4o', 'openrouter/meta-llama/llama-3.1-70b-instruct'],
};

// One stage row with an inline per-stage PROVIDER + MODEL editor (atlas). Owners can point a single
// LLM stage at a different provider (e.g. chat_intent on a cheap Gemini while spec_writer stays on
// Claude) and/or pin its model. The key always comes from the target provider's slot, so this never
// needs a key here. Non-LLM stages (embeddings/KB) stay read-only.
function StageModelRow({ slug, s, providerAvailable = true }:
  { slug: string; s: StageBrief; providerAvailable?: boolean }) {
  const qc = useQueryClient();
  const homeProvider = s.provider || 'anthropic';
  const [editing, setEditing] = useState(false);
  const [prov, setProv] = useState(homeProvider);
  const [val, setVal] = useState(s.model || '');
  const invalidate = () => qc.invalidateQueries({ queryKey: ['ws-ai-providers', slug] });
  const save = useMutation({
    mutationFn: (body: { provider: string; model: string }) =>
      apiFetch(`/workspaces/${slug}/ai-stages/stage/${s.stage}`, { method: 'PUT', body: JSON.stringify(body) }),
    onSuccess: () => { toast.success('Stage updated'); setEditing(false); invalidate(); },
    onError: (e: any) => toast.error(e.message || 'Failed to update stage'),
  });
  const reset = useMutation({
    mutationFn: () => apiFetch(`/workspaces/${slug}/ai-stages/stage/${s.stage}`, { method: 'DELETE' }),
    onSuccess: () => { toast.success('Reset to default'); setEditing(false); invalidate(); },
    onError: (e: any) => toast.error(e.message || 'Failed to reset'),
  });
  const busy = save.isPending || reset.isPending;
  const editable = s.kind === 'llm' && !s.disabled;
  // A non-Anthropic provider requires a model id (the server enforces this too).
  const canSave = prov === 'anthropic' || !!val.trim();
  const startEdit = () => { setProv(homeProvider); setVal(s.model || ''); setEditing(true); };
  const submit = () => { if (canSave) save.mutate({ provider: prov, model: val.trim() }); };

  return (
    <li className="flex flex-wrap items-center gap-1.5">
      <span className="text-foreground/80">{s.label}</span>
      <Badge variant="secondary" className="text-[9px]">{s.kind}</Badge>
      {s.disabled ? (
        <>
          <span className="text-[10px]">{s.model || 'default model'}</span>
          <Badge variant="outline" className="gap-0.5 border-red-400 text-[9px] text-red-600"><Ban className="h-2.5 w-2.5" />off</Badge>
        </>
      ) : editing ? (
        <>
          <select value={prov} onChange={(e) => setProv(e.target.value)}
            className="h-6 rounded border bg-background px-1 text-[11px]">
            {LLM_PROVIDERS.map((p) => <option key={p} value={p}>{PROVIDER_LABEL[p]}</option>)}
          </select>
          <input list={`models-${s.stage}-${prov}`} value={val} autoFocus
            placeholder={prov === 'anthropic' ? 'model id (blank = default)' : 'model id (required)'}
            onChange={(e) => setVal(e.target.value)}
            onKeyDown={(e) => { if (e.key === 'Enter') submit(); if (e.key === 'Escape') setEditing(false); }}
            className="h-6 w-56 rounded border bg-background px-1.5 text-[11px]" />
          <datalist id={`models-${s.stage}-${prov}`}>
            {(MODELS_BY_PROVIDER[prov] || []).map((m) => <option key={m} value={m} />)}
          </datalist>
          <button className="text-[10px] text-primary hover:underline disabled:opacity-40"
            disabled={busy || !canSave} onClick={submit}>Save</button>
          <button className="text-[10px] text-muted-foreground hover:underline" onClick={() => setEditing(false)}>Cancel</button>
        </>
      ) : (
        <>
          <button className={`text-[10px] ${editable ? 'hover:underline' : 'cursor-default'}`}
            disabled={!editable} onClick={startEdit}
            title={editable ? "Change this stage's provider / model" : undefined}>
            {s.model || 'default model'}
          </button>
          {s.on_other_provider && (
            <Badge variant="outline" className="border-purple-400 text-[9px] text-purple-600">
              via {PROVIDER_LABEL[homeProvider] || homeProvider}
            </Badge>
          )}
          {s.overridden && <Badge variant="outline" className="border-blue-400 text-[9px] text-blue-600">custom</Badge>}
          {(s.overridden || s.on_other_provider) && editable && (
            <button className="text-[10px] text-muted-foreground hover:underline" disabled={busy}
              onClick={() => reset.mutate()} title="Reset to provider default">reset</button>
          )}
          {editable && !providerAvailable && (
            <span className="text-[10px] text-amber-600">· set a key for {PROVIDER_LABEL[homeProvider] || homeProvider}</span>
          )}
        </>
      )}
      {busy && <Loader2 className="h-3 w-3 animate-spin" />}
    </li>
  );
}

export default function WorkspaceAISettingsPage() {
  const { slug } = useParams<{ slug: string }>();
  const qc = useQueryClient();
  const [editing, setEditing] = useState<EffProvider | null>(null);
  const [draft, setDraft] = useState<Draft>(EMPTY);

  const key = ['ws-ai-providers', slug] as const;
  const { data, isLoading, isError, error } = useQuery<EffProvider[]>({
    queryKey: key,
    queryFn: () => apiFetch<EffProvider[]>(`/workspaces/${slug}/ai-stages`),
  });
  const invalidate = () => qc.invalidateQueries({ queryKey: key });

  const save = useMutation({
    mutationFn: (vars: { provider: string; body: Partial<Draft> }) =>
      apiFetch(`/workspaces/${slug}/ai-stages/${vars.provider}`, { method: 'PUT', body: JSON.stringify(vars.body) }),
    onSuccess: () => { toast.success('Saved'); setEditing(null); invalidate(); },
    onError: (e: any) => toast.error(e.message || 'Save failed'),
  });
  const clear = useMutation({
    mutationFn: (provider: string) => apiFetch(`/workspaces/${slug}/ai-stages/${provider}`, { method: 'DELETE' }),
    onSuccess: () => { toast.success('Override cleared'); setEditing(null); invalidate(); },
    onError: (e: any) => toast.error(e.message || 'Clear failed'),
  });

  function openEdit(p: EffProvider) {
    setEditing(p);
    setDraft(EMPTY);
  }
  function saveBody(): Partial<Draft> {
    const b: any = {};
    if (draft.api_key.trim()) b.api_key = draft.api_key.trim();
    return b;
  }

  // Keys live per PROVIDER; stages only reference one. Section 1 lists provider key slots; section 2
  // lists every stage (flattened — each appears once, under its default provider) with a provider/model
  // picker, and warns when the chosen provider has no key yet.
  const providers = data ?? [];
  const providerByKey: Record<string, EffProvider> = Object.fromEntries(providers.map((p) => [p.provider, p]));
  const allStages = providers.flatMap((p) => p.stages ?? []);

  if (isError) {
    const msg = (error as Error)?.message || '';
    const forbidden = /403|owner only/i.test(msg);
    return (
      <div className="mx-auto max-w-md py-16 text-center">
        <AlertTriangle className="mx-auto mb-3 h-10 w-10 text-muted-foreground/50" />
        <h1 className="text-lg font-semibold">{forbidden ? 'Workspace owner only' : 'Could not load AI settings'}</h1>
        <p className="mt-1 text-sm text-muted-foreground">{forbidden ? 'Only the workspace owner can manage AI settings.' : msg}</p>
      </div>
    );
  }

  return (
    <div className="mx-auto max-w-3xl space-y-6 p-6">
      <div>
        <h1 className="flex items-center gap-2 text-2xl font-bold"><Sparkles className="h-6 w-6" /> AI Models</h1>
        <p className="mt-1 text-sm text-muted-foreground">
          For <strong>this workspace only</strong>. Set <strong>one API key per model provider</strong>
          (Anthropic, OpenAI, Google, OpenRouter) below, then route each stage to a provider &amp; model. Keys belong
          to the provider — never to a stage — so every stage you point at a provider reuses its single key.
          Precedence: admin&nbsp;disable → your key → admin key. You can&apos;t enable a provider the admin disabled.
          Platform-wide defaults live in the admin &ldquo;Platform&nbsp;AI&rdquo; console.
        </p>
      </div>

      <LlmBudgetCard slug={slug} />

      {isLoading && (
        <div className="flex justify-center py-12 text-muted-foreground"><Loader2 className="mr-2 h-5 w-5 animate-spin" /> Loading…</div>
      )}

      {/* Section 1 — one API key per model provider (the ONLY place keys are set). */}
      <div className="space-y-2">
        <div>
          <h2 className="text-sm font-semibold">Provider API keys</h2>
          <p className="text-xs text-muted-foreground">One key per model provider. Every stage routed to a provider reuses its key.</p>
        </div>
        {providers.map((p) => {
          const b = SOURCE_BADGE[p.source] ?? SOURCE_BADGE.none;
          return (
            <Card key={p.provider} className={p.admin_disabled ? 'border-red-200 dark:border-red-900' : undefined}>
              <CardContent className="flex flex-wrap items-center gap-3 py-3">
                <div className="min-w-0 flex-1">
                  <div className="flex items-center gap-2">
                    <span className="font-medium">{p.label}</span>
                    <Badge variant="outline" className={`gap-1 text-[10px] ${b.cls}`}>
                      {p.source === 'disabled' && <Ban className="h-3 w-3" />}
                      {p.source === 'owner' && <KeyRound className="h-3 w-3" />}
                      {b.label}
                    </Badge>
                  </div>
                  <p className="mt-0.5 text-xs text-muted-foreground">
                    {p.admin_disabled ? 'Disabled by the platform admin.'
                      : p.available ? 'Key configured — used by every stage routed here.'
                      : 'No key set yet.'}
                  </p>
                </div>
                <Button size="sm" variant="outline" disabled={p.admin_disabled} onClick={() => openEdit(p)}
                        title={p.admin_disabled ? 'Disabled by the platform admin' : undefined}>
                  {p.has_owner_override ? 'Edit key' : 'Use my key'}
                </Button>
              </CardContent>
            </Card>
          );
        })}
      </div>

      {/* Section 2 — route each stage to a provider + model. No keys here. */}
      {allStages.length > 0 && (
        <div className="space-y-2">
          <div>
            <h2 className="text-sm font-semibold">Stage model routing</h2>
            <p className="text-xs text-muted-foreground">
              Pick the provider &amp; model each stage runs on. The key comes from the provider above — not from the stage.
            </p>
          </div>
          <Card>
            <CardContent className="py-3">
              <ul className="space-y-1.5 text-xs">
                {allStages.map((s) => (
                  <StageModelRow key={s.stage} slug={slug} s={s}
                    providerAvailable={!!providerByKey[s.provider || 'anthropic']?.available} />
                ))}
              </ul>
            </CardContent>
          </Card>
        </div>
      )}

      <Dialog open={!!editing} onOpenChange={(o) => !o && setEditing(null)}>
        <DialogContent>
          <DialogHeader><DialogTitle>{editing?.label} — your key</DialogTitle></DialogHeader>
          <div className="space-y-3 py-1">
            <div className="space-y-1">
              <Label className="text-xs">API key</Label>
              <Input type="password" value={draft.api_key} onChange={(e) => setDraft({ ...draft, api_key: e.target.value })}
                     placeholder={editing?.has_owner_override ? 'blank = keep existing' : `your ${editing?.label} API key`} />
            </div>
          </div>
          <DialogFooter className="justify-between sm:justify-between">
            {editing?.has_owner_override
              ? <Button variant="ghost" className="text-red-600" disabled={clear.isPending}
                        onClick={() => editing && clear.mutate(editing.provider)}>Remove my key</Button>
              : <span />}
            <div className="flex gap-2">
              <Button variant="ghost" onClick={() => setEditing(null)}>Cancel</Button>
              <Button disabled={save.isPending} onClick={() => editing && save.mutate({ provider: editing.provider, body: saveBody() })}>
                {save.isPending && <Loader2 className="mr-1 h-4 w-4 animate-spin" />} Save
              </Button>
            </div>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}
