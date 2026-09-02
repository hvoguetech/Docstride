'use client';

/**
 * GlossaryPolicyCard (atlas #638, last piece of #629) — the owner surface for the knowledge-graph
 * quality & governance POLICY: the detection knobs that used to be hardcoded in graph-svc are now
 * workspace-configurable and resolved server-side (repo → workspace → system default).
 *
 * Guardrail: confidence gates VISIBILITY/ordering of findings only — it never gates auto-apply. Merges
 * and conflict resolutions stay human-applied via governance proposals (accountability-sits-with-humans).
 * Every change requires a reason and is written to the policy audit log.
 *
 *   GET /workspaces/{slug}/graph/config       effective + workspace overrides + defaults + last change
 *   PUT /workspaces/{slug}/graph/config       owner-only; body = knobs + required `reason`
 */

import { useCallback, useEffect, useState } from 'react';
import { apiFetch } from '@/lib/use-api';
import { toast } from 'sonner';
import { Card, CardHeader, CardTitle, CardDescription, CardContent } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Checkbox } from '@/components/ui/checkbox';
import { Loader2, SlidersHorizontal, RotateCcw } from 'lucide-react';

interface Policy {
  dedup_confidence_floor: number;
  dedup_jaccard: number;
  dedup_acronym_blocking: boolean;
  dedup_containment_blocking: boolean;
  min_docs: number;
  band_high: number;
  conflict_confidence_floor: number;
  // Glossary-grounded generation (atlas #687).
  glossary_grounding: string;          // off | relevant | all
  glossary_scope: string;              // verified_only | verified_else_all | all
  glossary_binding: string;            // soft | hard
  glossary_include_aliases: boolean;
  glossary_autocheck: boolean;         // flag glossary conflicts after generation (#688)
  glossary_autopropose: boolean;       // propose defs for novel terms after generation (#689)
}
interface ConfigResp {
  effective: Policy;
  workspace_overrides: Partial<Policy>;
  defaults: Policy;
  updated_by_username?: string | null;
  updated_at?: string | null;
}

const NUMS: { key: keyof Policy; label: string; hint: string; min: number; max: number; step: number }[] = [
  { key: 'dedup_confidence_floor', label: 'Duplicate confidence floor', min: 0, max: 1, step: 0.05,
    hint: 'Below this AI confidence, a near-duplicate suggestion is hidden. Higher = fewer, surer suggestions.' },
  { key: 'conflict_confidence_floor', label: 'Conflict sensitivity (floor)', min: 0, max: 1, step: 0.05,
    hint: 'How sure the AI must be that two definitions truly diverge before it raises a conflict.' },
  { key: 'band_high', label: 'High-confidence band cut-off', min: 0, max: 1, step: 0.05,
    hint: 'At or above this confidence a finding is banded “high” (light-review). Must sit above the floors.' },
  { key: 'dedup_jaccard', label: 'Duplicate recall (Jaccard)', min: 0, max: 1, step: 0.05,
    hint: 'Word-overlap needed to consider two terms a candidate. Lower = more candidates (more AI cost).' },
  { key: 'min_docs', label: 'Evidence floor (min docs)', min: 1, max: 20, step: 1,
    hint: 'A term must appear in at least this many documents to be scanned for duplicates/conflicts.' },
];

function ago(iso?: string | null): string {
  if (!iso) return '';
  const t = new Date(iso).getTime();
  if (Number.isNaN(t)) return '';
  const s = Math.max(0, Math.round((Date.now() - t) / 1000));
  if (s < 60) return 'just now';
  if (s < 3600) return `${Math.floor(s / 60)}m ago`;
  if (s < 86400) return `${Math.floor(s / 3600)}h ago`;
  return `${Math.floor(s / 86400)}d ago`;
}

export function GlossaryPolicyCard({ wsSlug }: { wsSlug: string }) {
  const base = `/workspaces/${wsSlug}/graph`;
  const [cfg, setCfg] = useState<ConfigResp | null>(null);
  const [form, setForm] = useState<Policy | null>(null);
  const [reason, setReason] = useState('');
  const [saving, setSaving] = useState(false);

  const load = useCallback(async () => {
    try {
      const r = await apiFetch<ConfigResp>(`${base}/config`);
      setCfg(r);
      setForm(r.effective);
    } catch {
      setCfg(null);
    }
  }, [base]);
  useEffect(() => { load(); }, [load]);

  const overridden = (k: keyof Policy) => cfg != null && k in (cfg.workspace_overrides || {});
  const setNum = (k: keyof Policy, v: string) =>
    setForm((f) => (f ? { ...f, [k]: Number(v) } : f));
  const setBool = (k: keyof Policy, v: boolean) =>
    setForm((f) => (f ? { ...f, [k]: v } : f));
  const setStr = (k: keyof Policy, v: string) =>
    setForm((f) => (f ? { ...f, [k]: v } : f));

  const save = async (reset = false) => {
    if (!reason.trim()) { toast.error('Add a short reason — policy changes are audited.'); return; }
    setSaving(true);
    try {
      const body: any = reset ? { reset_to_default: true, reason } : { ...form, reason };
      const r = await apiFetch<ConfigResp>(`${base}/config`, { method: 'PUT', body: JSON.stringify(body) });
      setCfg(r); setForm(r.effective); setReason('');
      toast.success(reset ? 'Reverted to the default policy.' : 'Detection policy saved.');
    } catch (e: any) {
      toast.error(e?.message || 'Could not save the policy');
    } finally { setSaving(false); }
  };

  if (!form || !cfg) return null;

  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2"><SlidersHorizontal className="h-5 w-5" /> Detection policy</CardTitle>
        <CardDescription>
          Tune how aggressively the glossary scans surface near-duplicate terms and conflicting definitions.
          Confidence only controls what&apos;s shown and how it&apos;s ranked — a human still confirms every
          merge or resolution in Governance; nothing applies automatically.
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-4">
        <div className="grid gap-4 sm:grid-cols-2">
          {NUMS.map((n) => (
            <div key={n.key} className="space-y-1">
              <div className="flex items-center gap-2">
                <Label htmlFor={n.key} className="text-sm">{n.label}</Label>
                {overridden(n.key) && (
                  <span className="rounded bg-amber-100 px-1 py-0.5 text-[10px] font-medium uppercase text-amber-800 dark:bg-amber-950/50 dark:text-amber-200">
                    override
                  </span>
                )}
              </div>
              <Input id={n.key} type="number" min={n.min} max={n.max} step={n.step}
                value={String(form[n.key])} onChange={(e) => setNum(n.key, e.target.value)}
                className="h-8 w-28" />
              <p className="text-[11px] text-muted-foreground">
                {n.hint} <span className="opacity-70">Default {String(cfg.defaults[n.key])}.</span>
              </p>
            </div>
          ))}
        </div>

        <div className="space-y-2 border-t pt-3">
          <p className="text-xs font-medium text-muted-foreground">Candidate recall</p>
          {([
            ['dedup_acronym_blocking', 'Match acronyms to their expansion', 'e.g. OMS ↔ Order Management System.'],
            ['dedup_containment_blocking', 'Match a term contained in a longer one', 'e.g. Order ↔ Order Management.'],
          ] as [keyof Policy, string, string][]).map(([k, label, hint]) => (
            <label key={k} className="flex items-start gap-2 text-sm">
              <Checkbox checked={form[k] as boolean} onCheckedChange={(v) => setBool(k, !!v)} className="mt-0.5" />
              <span>
                {label}
                {overridden(k) && <span className="ml-1 text-[10px] uppercase text-amber-700 dark:text-amber-300">(override)</span>}
                <span className="block text-[11px] text-muted-foreground">{hint}</span>
              </span>
            </label>
          ))}
        </div>

        {/* Glossary-grounded generation (atlas #687) — how the authored glossary shapes doc generation. */}
        <div className="space-y-2.5 border-t pt-3">
          <p className="text-xs font-medium text-muted-foreground">Glossary grounding (used when generating &amp; refining docs)</p>
          <div className="grid gap-3 sm:grid-cols-2">
            {([
              ['glossary_grounding', 'Grounding', [['relevant', 'Relevant terms only'], ['all', 'All terms'], ['off', 'Off']],
                'Inject the authored glossary into generation. “Relevant” = only terms the doc mentions.'],
              ['glossary_scope', 'Which definitions', [['verified_else_all', 'Verified, else all'], ['verified_only', 'Verified only'], ['all', 'All (suggested + verified)']],
                'Which authored definitions ground generation.'],
              ['glossary_binding', 'Binding', [['hard', 'Must use these terms'], ['soft', 'Prefer these terms']],
                'Hard = the writer must use the canonical terms and flag conflicts.'],
            ] as [keyof Policy, string, [string, string][], string][]).map(([k, label, opts, hint]) => (
              <div key={k} className="space-y-1">
                <div className="flex items-center gap-2">
                  <Label className="text-sm">{label}</Label>
                  {overridden(k) && <span className="text-[10px] uppercase text-amber-700 dark:text-amber-300">(override)</span>}
                </div>
                <select value={String(form[k])} onChange={(e) => setStr(k, e.target.value)}
                  className="h-8 w-full rounded-md border border-input bg-background px-2 text-sm">
                  {opts.map(([v, lbl]) => <option key={v} value={v}>{lbl}</option>)}
                </select>
                <p className="text-[11px] text-muted-foreground">{hint}</p>
              </div>
            ))}
          </div>
          <label className="flex items-start gap-2 text-sm">
            <Checkbox checked={form.glossary_include_aliases} onCheckedChange={(v) => setBool('glossary_include_aliases', !!v)} className="mt-0.5" />
            <span>
              Include canonical forms
              {overridden('glossary_include_aliases') && <span className="ml-1 text-[10px] uppercase text-amber-700 dark:text-amber-300">(override)</span>}
              <span className="block text-[11px] text-muted-foreground">Tell the writer to use the canonical term for a confirmed synonym (e.g. “Order Management System”, not “OMS”).</span>
            </span>
          </label>
          <label className="flex items-start gap-2 text-sm">
            <Checkbox checked={form.glossary_autocheck} onCheckedChange={(v) => setBool('glossary_autocheck', !!v)} className="mt-0.5" />
            <span>
              Flag conflicts after generation
              {overridden('glossary_autocheck') && <span className="ml-1 text-[10px] uppercase text-amber-700 dark:text-amber-300">(override)</span>}
              <span className="block text-[11px] text-muted-foreground">After a doc is generated/refined, raise an open question where it contradicts a definition or coins a known synonym.</span>
            </span>
          </label>
          <label className="flex items-start gap-2 text-sm">
            <Checkbox checked={form.glossary_autopropose} onCheckedChange={(v) => setBool('glossary_autopropose', !!v)} className="mt-0.5" />
            <span>
              Propose new terms after generation
              {overridden('glossary_autopropose') && <span className="ml-1 text-[10px] uppercase text-amber-700 dark:text-amber-300">(override)</span>}
              <span className="block text-[11px] text-muted-foreground">Detect domain terms a doc introduces that aren’t in the glossary and draft suggested definitions for review.</span>
            </span>
          </label>
        </div>

        <div className="space-y-1.5 border-t pt-3">
          <Label htmlFor="policy-reason" className="text-sm">Reason for this change</Label>
          <Input id="policy-reason" value={reason} onChange={(e) => setReason(e.target.value)}
            placeholder="e.g. glossary was noisy — raised the confidence floor" className="h-8" />
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <Button size="sm" onClick={() => save(false)} disabled={saving}>
            {saving && <Loader2 className="mr-1 h-4 w-4 animate-spin" />} Save policy
          </Button>
          <Button size="sm" variant="outline" onClick={() => save(true)} disabled={saving}>
            <RotateCcw className="mr-1 h-3.5 w-3.5" /> Reset to defaults
          </Button>
          {cfg.updated_by_username && (
            <span className="text-[11px] text-muted-foreground">
              Last changed by {cfg.updated_by_username} {ago(cfg.updated_at)}
            </span>
          )}
        </div>
      </CardContent>
    </Card>
  );
}
