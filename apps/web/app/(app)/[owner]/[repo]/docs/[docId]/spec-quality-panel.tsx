'use client';

import { useState, useEffect, useCallback } from 'react';
import { apiFetch } from '@/lib/use-api';
import { Button } from '@/components/ui/button';
import { Badge } from '@/components/ui/badge';
import { Textarea } from '@/components/ui/textarea';
import { Loader2, RefreshCw, Sparkles, ChevronDown, ChevronRight, Save, RotateCcw } from 'lucide-react';
import { toast } from 'sonner';

const PROMPT_KEY = 'spec.scoring';

interface QualityScore {
  id: string;
  attribute: string;
  score: number;
  rationale?: string | null;
  evidence_span?: string | null;
  span_verified: boolean;
  prompt_version?: number | null;
  prompt_scope?: string | null;
}

interface QualityReport {
  document_id: string;
  revision_id?: string | null;
  aggregate?: number | null;
  scores: QualityScore[];
}

interface EffectivePrompt {
  key: string;
  system_text: string;
  user_preamble: string;
  version: number;
  scope: string; // repository | workspace | platform | code
  override?: { version: number } | null;
  history?: { version: number; created_at: string; note?: string | null }[];
}

const ATTR_LABELS: Record<string, string> = {
  clarity: 'Clarity',
  completeness: 'Completeness',
  testability: 'Testability',
  ac_coverage: 'AC coverage',
  scope_boundedness: 'Scope boundedness',
  dependency_explicitness: 'Dependency explicitness',
};

function scoreColor(score: number): string {
  if (score >= 75) return '#10B981'; // green
  if (score >= 50) return '#F59E0B'; // amber
  return '#EF4444'; // red
}

/**
 * Advisory spec-quality panel: per-attribute LLM scores (with rationale + provenance) plus
 * an inline editor for the scoring PROMPT this project uses. Scores never gate anything —
 * they inform the human reviewer. Prompt edits are project-owner + human only (server
 * enforced); a non-owner simply sees a 403 toast on save.
 */
export function SpecQualityPanel({
  owner,
  repo,
  docId,
}: {
  owner: string;
  repo: string;
  docId: string;
}) {
  const scoresBase = `/repos/${owner}/${repo}/documents/${docId}/quality-scores`;
  const scoreNow = `/repos/${owner}/${repo}/documents/${docId}/quality-score`;
  const promptBase = `/repos/${owner}/${repo}/prompts/${PROMPT_KEY}`;

  const [report, setReport] = useState<QualityReport | null>(null);
  const [loading, setLoading] = useState(true);
  const [scoring, setScoring] = useState(false);

  const [showPrompt, setShowPrompt] = useState(false);
  const [prompt, setPrompt] = useState<EffectivePrompt | null>(null);
  const [systemText, setSystemText] = useState('');
  const [preamble, setPreamble] = useState('');
  const [savingPrompt, setSavingPrompt] = useState(false);

  const loadScores = useCallback(async () => {
    setLoading(true);
    try {
      setReport(await apiFetch<QualityReport>(scoresBase));
    } catch (e) {
      console.error('Failed to load quality scores', e);
    } finally {
      setLoading(false);
    }
  }, [scoresBase]);

  const loadPrompt = useCallback(async () => {
    try {
      const p = await apiFetch<EffectivePrompt>(promptBase);
      setPrompt(p);
      setSystemText(p.system_text);
      setPreamble(p.user_preamble || '');
    } catch (e) {
      console.error('Failed to load scoring prompt', e);
    }
  }, [promptBase]);

  useEffect(() => {
    loadScores();
  }, [loadScores]);

  const rescore = async () => {
    setScoring(true);
    try {
      const r = await apiFetch<QualityReport>(scoreNow, { method: 'POST' });
      setReport(r);
      if (!r.scores?.length) {
        toast.info('Scoring is disabled (no LLM key configured) — no scores produced.');
      }
    } catch (e: any) {
      toast.error(e?.message || 'Failed to score the spec');
    } finally {
      setScoring(false);
    }
  };

  const togglePrompt = () => {
    const next = !showPrompt;
    setShowPrompt(next);
    if (next && !prompt) loadPrompt();
  };

  const savePrompt = async () => {
    if (!systemText.trim()) {
      toast.error('System prompt cannot be empty.');
      return;
    }
    setSavingPrompt(true);
    try {
      await apiFetch(promptBase, {
        method: 'PUT',
        body: JSON.stringify({ system_text: systemText, user_preamble: preamble || null }),
      });
      toast.success('Scoring prompt published for this project.');
      await loadPrompt();
    } catch (e: any) {
      toast.error(e?.message || 'Failed to save prompt (project owner only).');
    } finally {
      setSavingPrompt(false);
    }
  };

  const resetToWorkspace = async () => {
    if (!confirm('Remove this project override and fall back to the workspace/default prompt?')) return;
    setSavingPrompt(true);
    try {
      await apiFetch(promptBase, { method: 'DELETE' });
      toast.success('Project override removed.');
      await loadPrompt();
    } catch (e: any) {
      toast.error(e?.message || 'Failed to reset (project owner only).');
    } finally {
      setSavingPrompt(false);
    }
  };

  const scores = report?.scores ?? [];
  const dirty = prompt ? (systemText !== prompt.system_text || preamble !== (prompt.user_preamble || '')) : false;

  return (
    <div className="rounded-lg border border-border p-4 space-y-3">
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-2">
          <Sparkles className="h-4 w-4 text-muted-foreground" />
          <span className="text-sm font-medium">Spec Quality</span>
          <Badge variant="outline" className="text-[10px]">advisory</Badge>
          {report?.aggregate != null && (
            <Badge
              variant="outline"
              className="text-[11px]"
              style={{ borderColor: scoreColor(report.aggregate), color: scoreColor(report.aggregate) }}
            >
              {report.aggregate}/100
            </Badge>
          )}
        </div>
        <Button variant="outline" size="sm" className="h-7 text-[11px]" disabled={scoring} onClick={rescore}>
          {scoring ? <Loader2 className="mr-1 h-3 w-3 animate-spin" /> : <RefreshCw className="mr-1 h-3 w-3" />}
          {scores.length ? 'Re-score' : 'Score'}
        </Button>
      </div>

      {loading ? (
        <div className="flex items-center gap-1 text-xs text-muted-foreground">
          <Loader2 className="h-3 w-3 animate-spin" /> Loading…
        </div>
      ) : scores.length === 0 ? (
        <p className="text-xs italic text-muted-foreground/70">
          Not scored yet. Scores are generated in the background when the spec changes, or on demand.
        </p>
      ) : (
        <ul className="space-y-2">
          {scores.map((s) => (
            <li key={s.id} className="space-y-1">
              <div className="flex items-center justify-between gap-2">
                <span className="text-xs">{ATTR_LABELS[s.attribute] || s.attribute}</span>
                <span className="text-xs font-medium" style={{ color: scoreColor(s.score) }}>{s.score}</span>
              </div>
              <div className="h-1.5 w-full overflow-hidden rounded-full bg-muted">
                <div className="h-full rounded-full" style={{ width: `${s.score}%`, backgroundColor: scoreColor(s.score) }} />
              </div>
              {s.rationale && <p className="text-[10px] text-muted-foreground">{s.rationale}</p>}
            </li>
          ))}
        </ul>
      )}

      {scores.length > 0 && scores[0].prompt_scope && (
        <p className="text-[10px] text-muted-foreground/70">
          Scored with prompt <code>{PROMPT_KEY}</code> · {scores[0].prompt_scope} v{scores[0].prompt_version ?? 0}
        </p>
      )}

      {/* Scoring prompt editor (project-overridable) */}
      <div className="border-t border-border pt-2">
        <button
          type="button"
          onClick={togglePrompt}
          className="flex items-center gap-1 text-xs font-medium text-muted-foreground hover:text-foreground"
        >
          {showPrompt ? <ChevronDown className="h-3 w-3" /> : <ChevronRight className="h-3 w-3" />}
          Scoring prompt
          {prompt && (
            <Badge variant="outline" className="ml-1 text-[10px]">
              {prompt.scope} v{prompt.version}
            </Badge>
          )}
        </button>

        {showPrompt && (
          <div className="mt-2 space-y-2">
            {!prompt ? (
              <div className="flex items-center gap-1 text-xs text-muted-foreground">
                <Loader2 className="h-3 w-3 animate-spin" /> Loading prompt…
              </div>
            ) : (
              <>
                <p className="text-[10px] text-muted-foreground/70">
                  Defaults from the workspace; the project owner can override. Editing the rubric
                  below changes scoring judgement only — the output format stays fixed.
                </p>
                <label className="text-[10px] font-medium text-muted-foreground">System prompt</label>
                <Textarea
                  value={systemText}
                  onChange={(e) => setSystemText(e.target.value)}
                  className="min-h-[90px] text-[11px] font-mono"
                />
                <label className="text-[10px] font-medium text-muted-foreground">
                  Domain context (optional preamble)
                </label>
                <Textarea
                  value={preamble}
                  onChange={(e) => setPreamble(e.target.value)}
                  placeholder="e.g. This is a fintech product — weight security and compliance heavily."
                  className="min-h-[50px] text-[11px]"
                />
                <div className="flex items-center gap-1.5">
                  <Button
                    variant="outline"
                    size="sm"
                    className="h-7 text-[11px]"
                    disabled={savingPrompt || !dirty}
                    onClick={savePrompt}
                  >
                    {savingPrompt ? <Loader2 className="mr-1 h-3 w-3 animate-spin" /> : <Save className="mr-1 h-3 w-3" />}
                    Publish for project
                  </Button>
                  {prompt.override && (
                    <Button
                      variant="ghost"
                      size="sm"
                      className="h-7 text-[11px]"
                      disabled={savingPrompt}
                      onClick={resetToWorkspace}
                    >
                      <RotateCcw className="mr-1 h-3 w-3" /> Reset to default
                    </Button>
                  )}
                </div>
                {prompt.history && prompt.history.length > 0 && (
                  <p className="text-[10px] text-muted-foreground/70">
                    {prompt.history.length} project version{prompt.history.length > 1 ? 's' : ''} published.
                  </p>
                )}
              </>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
