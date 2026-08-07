'use client';

/**
 * AC attribution suggestions (atlas #361) — make attribution a byproduct, not a chore.
 *
 * Two sources, both proposals a human applies (accountability):
 *  - evidence: an AC's evidence is a PR URL → LinkedPullRequest already knows the issue.
 *    Auto-loaded, deterministic; applied by the server recomputing (client can't retarget).
 *  - semantic: on-demand LLM match of AC text → the best-fitting candidate issue, for the
 *    no-evidence case. Applied per-row via the AC's link-issue endpoint.
 * Self-hides when there's no evidence proposal AND nothing to disambiguate (<2 issues).
 */

import { useCallback, useEffect, useState } from 'react';
import { apiFetch } from '@/lib/use-api';
import { Card, CardHeader, CardTitle, CardContent } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Sparkles, GitPullRequest, ArrowRight, Loader2, Wand2 } from 'lucide-react';
import { toast } from 'sonner';

interface Suggestion {
  ac_id: string;
  ac_ref: string | null;
  ac_description: string;
  section_id: string;
  section_title: string | null;
  current_issue_number: number | null;
  suggested_issue_id: string;
  suggested_issue_number: number;
  suggested_issue_title: string;
  pr_number: number | null;
  source: 'pr_url' | 'pr_number' | 'semantic';
}

export function AcAttributionPanel({
  owner, repo, docId, onApplied,
}: {
  owner: string; repo: string; docId: string; onApplied?: () => void;
}) {
  const base = `/repos/${owner}/${repo}/documents/${docId}`;
  const sugBase = `${base}/ac-attribution-suggestions`;
  const [evidence, setEvidence] = useState<Suggestion[]>([]);
  const [semantic, setSemantic] = useState<Suggestion[]>([]);
  const [candidateCount, setCandidateCount] = useState(0);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState<string | null>(null);  // 'all' | 'semantic' | ac_id

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const r = await apiFetch<{ suggestions: Suggestion[]; candidate_issue_count: number }>(sugBase);
      setEvidence(r.suggestions ?? []);
      setCandidateCount(r.candidate_issue_count ?? 0);
    } catch { setEvidence([]); } finally { setLoading(false); }
  }, [sugBase]);
  useEffect(() => { load(); }, [load]);

  // Evidence proposals: the server recomputes and writes, so we just name the ac_ids.
  const applyEvidence = async (acIds: string[] | null, key: string) => {
    setBusy(key);
    try {
      const r = await apiFetch<{ count: number }>(`${sugBase}/apply`, {
        method: 'POST', body: JSON.stringify({ ac_ids: acIds }),
      });
      toast.success(`Attributed ${r.count} from PR evidence.`);
      await load();
      onApplied?.();
    } catch { toast.error('Could not apply attribution.'); } finally { setBusy(null); }
  };

  // Semantic proposals are non-deterministic → applied one at a time via link-issue.
  const applySemantic = async (s: Suggestion) => {
    setBusy(s.ac_id);
    try {
      await apiFetch(`${base}/sections/${s.section_id}/acceptance-criteria/${s.ac_id}/link-issue`, {
        method: 'POST', body: JSON.stringify({ issue_id: s.suggested_issue_id }),
      });
      setSemantic((cur) => cur.filter((x) => x.ac_id !== s.ac_id));
      toast.success(`${s.ac_ref ?? 'Criterion'} → #${s.suggested_issue_number}`);
      onApplied?.();
    } catch { toast.error('Could not apply attribution.'); } finally { setBusy(null); }
  };

  const runSemantic = async () => {
    setBusy('semantic');
    try {
      const r = await apiFetch<{ suggestions: Suggestion[] }>(`${sugBase}/semantic`, { method: 'POST' });
      const evidenceIds = new Set(evidence.map((e) => e.ac_id));
      const fresh = (r.suggestions ?? []).filter((s) => !evidenceIds.has(s.ac_id));
      setSemantic(fresh);
      if (fresh.length === 0) toast.info('No similarity-based suggestions — attribution looks settled.');
    } catch { toast.error('Could not compute suggestions.'); } finally { setBusy(null); }
  };

  // Nothing to show: no evidence proposals and too few issues to disambiguate.
  if (loading || (evidence.length === 0 && candidateCount < 2)) return null;

  return (
    <Card>
      <CardHeader className="pb-3">
        <div className="flex items-center justify-between gap-2">
          <CardTitle className="flex items-center gap-1.5 text-sm font-semibold">
            <Sparkles className="h-4 w-4 text-indigo-500" /> Attribution
            {evidence.length > 0 && (
              <span className="text-xs font-normal text-muted-foreground">
                {evidence.length} from evidence
              </span>
            )}
          </CardTitle>
          <div className="flex items-center gap-1.5">
            {candidateCount >= 2 && (
              <Button variant="outline" size="sm" className="h-7 gap-1 text-xs"
                disabled={busy !== null} onClick={runSemantic}>
                {busy === 'semantic' ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Wand2 className="h-3.5 w-3.5" />}
                Suggest by similarity
              </Button>
            )}
            {evidence.length > 0 && (
              <Button size="sm" className="h-7 gap-1 text-xs"
                disabled={busy !== null} onClick={() => applyEvidence(null, 'all')}>
                {busy === 'all' ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Sparkles className="h-3.5 w-3.5" />}
                Apply all
              </Button>
            )}
          </div>
        </div>
      </CardHeader>
      <CardContent className="space-y-1.5 pt-0">
        {evidence.map((s) => (
          <Row key={s.ac_id} s={s} busy={busy}
            onApply={() => applyEvidence([s.ac_id], s.ac_id)} />
        ))}
        {semantic.map((s) => (
          <Row key={s.ac_id} s={s} busy={busy} onApply={() => applySemantic(s)} />
        ))}
        {evidence.length === 0 && semantic.length === 0 && (
          <p className="text-xs text-muted-foreground">
            Match acceptance criteria to their implementing issue by similarity.
          </p>
        )}
      </CardContent>
    </Card>
  );
}

function Row({ s, busy, onApply }: { s: Suggestion; busy: string | null; onApply: () => void }) {
  return (
    <div className="flex items-center gap-2 text-sm">
      <span className="min-w-0 flex-1 truncate">
        {s.ac_ref && <span className="font-mono text-xs text-muted-foreground">{s.ac_ref} </span>}
        {s.ac_description}
      </span>
      <span className="flex shrink-0 items-center gap-1 text-xs text-muted-foreground">
        {s.current_issue_number != null ? `#${s.current_issue_number}` : 'unattributed'}
        <ArrowRight className="h-3 w-3" />
        <span className="font-medium text-foreground">#{s.suggested_issue_number}</span>
        {s.source === 'semantic' ? (
          <Wand2 className="ml-1 h-3 w-3" />
        ) : (
          <>
            <GitPullRequest className="ml-1 h-3 w-3" />
            <span>PR #{s.pr_number}</span>
          </>
        )}
      </span>
      <Button variant="outline" size="sm" className="h-6 shrink-0 px-2 text-[11px]"
        disabled={busy !== null} onClick={onApply}>
        {busy === s.ac_id ? <Loader2 className="h-3 w-3 animate-spin" /> : 'Apply'}
      </Button>
    </div>
  );
}
