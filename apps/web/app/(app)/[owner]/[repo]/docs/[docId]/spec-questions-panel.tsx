'use client';

/**
 * Clarifying-questions panel (atlas #263) — the answer + refine end of the spec loop.
 *
 * Lists the OPEN questions the drafting/planning agents raised (persisted SpecQuestion rows) and
 * lets a human answer each; answered ones collapse (they're decisions, also in the Decisions tab).
 * "Refine spec" appears only when there are answers not yet folded into the spec, and now PREVIEWS
 * the rewrite — proposing a new spec body without persisting, so the human reviews a diff and
 * Accepts (→ new revision via POST .../revisions) or Rejects it (atlas #446 propose→apply flow).
 */

import { useCallback, useEffect, useState } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { apiFetch } from '@/lib/use-api';
import { cn } from '@/lib/utils';
import { queryKeys } from '@/lib/query-keys';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Textarea } from '@/components/ui/textarea';
import { Dialog, DialogContent, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { HelpCircle, Loader2, Sparkles, Check, ChevronRight, ChevronDown } from 'lucide-react';
import { toast } from 'sonner';
import { lineDiff } from '@/lib/line-diff';

interface Question {
  id: string;
  question: string;
  answer: string | null;
  status: string;
  source: string;
  options: string[];
  multi: boolean;
  answered_at: string | null;
}

export function SpecQuestionsPanel({ owner, repo, docId }: { owner: string; repo: string; docId: string }) {
  const base = `/repos/${owner}/${repo}/documents/${docId}`;
  const qc = useQueryClient();
  const [questions, setQuestions] = useState<Question[]>([]);
  const [loading, setLoading] = useState(true);
  const [savingId, setSavingId] = useState<string | null>(null);
  const [refining, setRefining] = useState(false);       // generating the proposed revision (preview)
  const [applying, setApplying] = useState(false);       // committing the accepted revision
  // The previewed refine awaiting accept/reject (atlas #446 flow): proposed vs current spec body.
  const [pendingRefine, setPendingRefine] = useState<{ proposed: string; current: string } | null>(null);
  // Answered questions are decisions (also in the Decisions tab) — collapse them by default so the
  // panel stays focused on what still needs answering.
  const [showAnswered, setShowAnswered] = useState(false);
  // When the spec was last (re)written — used to tell whether the current answers are already folded
  // into the spec (so we don't re-offer "Refine spec" for decisions that were already used).
  const [lastSpecChange, setLastSpecChange] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const [res, doc] = await Promise.all([
        apiFetch<{ questions: Question[] }>(`${base}/questions`),
        apiFetch<{ updated_at?: string; current_revision?: { created_at?: string } }>(base).catch(() => null),
      ]);
      setQuestions(res.questions || []);
      setLastSpecChange(doc?.current_revision?.created_at || doc?.updated_at || null);
    } catch (e) {
      console.error('Failed to load clarifying questions', e);
    } finally {
      setLoading(false);
    }
  }, [base]);

  useEffect(() => { load(); }, [load]);

  const saveAnswer = async (q: Question, answer: string) => {
    setSavingId(q.id);
    try {
      const updated = await apiFetch<Question>(`${base}/questions/${q.id}/answer`, {
        method: 'POST', body: JSON.stringify({ answer }),
      });
      setQuestions((prev) => prev.map((x) => (x.id === q.id ? updated : x)));
    } catch (e: any) {
      toast.error(e?.message || 'Failed to save answer');
    } finally {
      setSavingId(null);
    }
  };

  // Toggle a question as not-applicable (dismissed) <-> open, so N/A ones don't block Refine.
  const dismiss = async (q: Question) => {
    setSavingId(q.id);
    try {
      const updated = await apiFetch<Question>(`${base}/questions/${q.id}/dismiss`, { method: 'POST' });
      setQuestions((prev) => prev.map((x) => (x.id === q.id ? updated : x)));
    } catch (e: any) {
      toast.error(e?.message || 'Failed to update question');
    } finally {
      setSavingId(null);
    }
  };

  const openQs = questions.filter((q) => q.status === 'open');
  const resolvedQs = questions.filter((q) => q.status !== 'open');   // answered or dismissed
  const answeredCount = questions.filter((q) => q.status === 'answered').length;
  const openCount = openQs.length;
  const at = (s?: string | null) => (s ? new Date(s).getTime() : 0);
  // A refine is worthwhile only when some answer is NEWER than the last spec write — i.e. there are
  // decisions not yet folded in. Once the spec has been refined from them, they're "used" → no button.
  const pendingAnswers = answeredCount >= 1 &&
    questions.some((q) => q.status === 'answered' && at(q.answered_at) > at(lastSpecChange));
  // Refine unlocks only when EVERY question is resolved AND there are unapplied answers (server also
  // enforces the all-resolved gate). Shown only when it would actually do something.
  const showRefine = openCount === 0 && pendingAnswers;

  // Propose the refined spec WITHOUT persisting (preview) → the user reviews a diff and accepts or
  // rejects (atlas #446 flow). Nothing is written until they Apply.
  const refine = async () => {
    if (refining || applying) return;
    setRefining(true);
    try {
      const pr = await apiFetch<{ proposed_body: string; current_body: string }>(
        `${base}/refine`, { method: 'POST', body: JSON.stringify({ preview: true }) });
      setPendingRefine({ proposed: pr.proposed_body, current: pr.current_body });
    } catch (e: any) {
      toast.error(e?.message || 'Refine failed');
    } finally {
      setRefining(false);
    }
  };

  // Accept: commit the proposed spec as a new revision (recomputes structure/ACs/conformance).
  const applyRefine = async () => {
    if (!pendingRefine || applying) return;
    setApplying(true);
    try {
      await apiFetch(`${base}/revisions`, {
        method: 'POST', body: JSON.stringify({
          content_json: { type: 'doc', format: 'markdown', source: pendingRefine.proposed },
          content_html: '', content_text: pendingRefine.proposed,
          summary: 'Refined from clarifying answers',
        }),
      });
      setPendingRefine(null);
      toast.success('Spec updated from your answers.');
      await load();
      // Reload the document so the editor shows the new, refined revision.
      qc.invalidateQueries({ queryKey: queryKeys.docs.detail(owner, repo, docId) });
    } catch (e: any) {
      toast.error(e?.message || 'Failed to apply the change');
    } finally {
      setApplying(false);
    }
  };

  // Nothing to show until the agents have raised questions.
  if (!loading && questions.length === 0) return null;

  return (
    <>
    <Card>
      <CardHeader className="pb-3">
        <div className="flex items-center justify-between">
          <CardTitle className="flex items-center gap-1.5 text-sm font-semibold">
            <HelpCircle className="h-4 w-4 text-amber-500" /> Clarifying questions
            {questions.length > 0 && (
              <span className="text-xs font-normal text-muted-foreground">
                {answeredCount}/{questions.length} answered
                {openCount > 0 && ` · ${openCount} to resolve`}
              </span>
            )}
          </CardTitle>
          {showRefine && (
            <Button
              variant="outline" size="sm" className="h-7 gap-1 text-xs"
              onClick={refine} disabled={refining || applying}
              title="Propose a spec rewrite from your new answers — you'll review a diff before it's applied"
            >
              {refining ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Sparkles className="h-3.5 w-3.5" />}
              {refining ? 'Proposing…' : 'Refine spec'}
            </Button>
          )}
        </div>
      </CardHeader>
      <CardContent className="space-y-3">
        {loading && (
          <div className="flex justify-center py-4"><Loader2 className="h-5 w-5 animate-spin text-muted-foreground" /></div>
        )}

        {/* Open questions — the only thing that needs the user's attention. */}
        {openQs.map((q) => (
          <QuestionItem
            key={q.id}
            q={q}
            saving={savingId === q.id}
            onSave={(answer) => saveAnswer(q, answer)}
            onDismiss={() => dismiss(q)}
          />
        ))}

        {/* Answered/dismissed questions are decisions (also in the Decisions tab) — collapsed by
            default so the panel isn't a wall of resolved questions. */}
        {resolvedQs.length > 0 && (
          <div className="space-y-3">
            <button
              type="button"
              onClick={() => setShowAnswered((v) => !v)}
              className="flex items-center gap-1 text-xs text-muted-foreground hover:text-foreground"
            >
              {showAnswered ? <ChevronDown className="h-3.5 w-3.5" /> : <ChevronRight className="h-3.5 w-3.5" />}
              {showAnswered ? 'Hide' : 'Show'} {resolvedQs.length} answered
            </button>
            {showAnswered && resolvedQs.map((q) => (
              <QuestionItem
                key={q.id}
                q={q}
                saving={savingId === q.id}
                onSave={(answer) => saveAnswer(q, answer)}
                onDismiss={() => dismiss(q)}
              />
            ))}
          </div>
        )}
      </CardContent>
    </Card>

    {/* Accept/reject the proposed refine — nothing is written until Apply (atlas #446). */}
    <Dialog open={pendingRefine !== null} onOpenChange={(o) => { if (!o && !applying) setPendingRefine(null); }}>
      <DialogContent className="max-w-3xl w-[92vw]">
        <DialogHeader><DialogTitle>Review proposed changes</DialogTitle></DialogHeader>
        <p className="text-xs text-muted-foreground">
          Folded in your clarifying answers. Review the diff, then Apply to save it as a new revision — or Reject to discard.
        </p>
        <div className="max-h-[60vh] overflow-auto rounded-md border p-2 font-mono text-[11px] leading-relaxed">
          {pendingRefine && lineDiff(pendingRefine.current, pendingRefine.proposed).map((d, idx) => (
            <div
              key={idx}
              className={d.t === 'add'
                ? 'bg-emerald-500/10 text-emerald-700 dark:text-emerald-300'
                : d.t === 'del' ? 'bg-red-500/10 text-red-700 dark:text-red-300'
                : 'text-muted-foreground'}
            >
              <span className="select-none pr-2 opacity-60">{d.t === 'add' ? '+' : d.t === 'del' ? '−' : ' '}</span>
              {d.s || ' '}
            </div>
          ))}
        </div>
        <div className="flex justify-end gap-2">
          <Button variant="ghost" onClick={() => setPendingRefine(null)} disabled={applying}>Reject</Button>
          <Button onClick={applyRefine} disabled={applying} className="gap-1.5">
            {applying ? <Loader2 className="h-4 w-4 animate-spin" /> : <Check className="h-4 w-4" />} Apply
          </Button>
        </div>
      </DialogContent>
    </Dialog>
    </>
  );
}

const MULTI_SEP = ' | ';

// One question as MCQ (Claude-Code style): clickable options + an "Other…" free-text escape.
// Single-select saves on click; multi-select and free text save explicitly. Falls back to a plain
// textarea when the drafting agent supplied no options.
function QuestionItem({
  q, saving, onSave, onDismiss,
}: {
  q: Question;
  saving: boolean;
  onSave: (answer: string) => void;
  onDismiss: () => void;
}) {
  const options = q.options || [];
  const hasOptions = options.length > 0;
  const answered = q.status === 'answered';
  const dismissed = q.status === 'dismissed';
  const answerIsCustom = !!q.answer && hasOptions && !q.multi && !options.includes(q.answer);

  const [sel, setSel] = useState<string[]>(() => {
    if (!q.answer) return [];
    return q.multi ? q.answer.split('|').map((s) => s.trim()).filter(Boolean) : [q.answer];
  });
  const [other, setOther] = useState(!hasOptions || answerIsCustom);
  const [otherText, setOtherText] = useState(!hasOptions || answerIsCustom ? (q.answer ?? '') : '');

  const chosen = (opt: string) => sel.includes(opt);
  const pickSingle = (opt: string) => { setSel([opt]); onSave(opt); };
  const toggleMulti = (opt: string) =>
    setSel((prev) => (prev.includes(opt) ? prev.filter((x) => x !== opt) : [...prev, opt]));

  if (dismissed) {
    return (
      <div className="flex items-center justify-between rounded-md border border-dashed px-2 py-2 text-xs text-muted-foreground">
        <span className="min-w-0 flex-1 truncate line-through" title={q.question}>{q.question}</span>
        <Button size="sm" variant="ghost" className="h-7 shrink-0 text-xs" onClick={onDismiss} disabled={saving}>
          Un-dismiss
        </Button>
      </div>
    );
  }

  return (
    <div className="space-y-1.5 rounded-md border px-2 py-2">
      <div className="flex items-start gap-1.5">
        {answered
          ? <Check className="mt-0.5 h-3.5 w-3.5 shrink-0 text-emerald-500" />
          : <HelpCircle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-amber-500" />}
        <span className="text-xs font-medium">
          {q.question}
          {q.multi && <span className="ml-1 text-[10px] font-normal text-muted-foreground">(select all)</span>}
        </span>
      </div>

      {hasOptions && !other && (
        <div className="flex flex-wrap gap-1.5">
          {options.map((opt) => (
            <button
              key={opt}
              type="button"
              disabled={saving}
              onClick={() => (q.multi ? toggleMulti(opt) : pickSingle(opt))}
              className={cn(
                'rounded-full border px-2.5 py-1 text-xs transition-colors disabled:opacity-50',
                chosen(opt) ? 'border-primary bg-primary/10 text-primary' : 'hover:bg-muted',
              )}
            >
              {q.multi && chosen(opt) && '✓ '}{opt}
            </button>
          ))}
          <button
            type="button"
            onClick={() => setOther(true)}
            className="rounded-full border px-2.5 py-1 text-xs text-muted-foreground hover:bg-muted"
          >
            Other…
          </button>
        </div>
      )}

      {other && (
        <Textarea
          value={otherText}
          onChange={(e) => setOtherText(e.target.value)}
          placeholder="Type an answer…"
          rows={2}
          className="text-xs"
        />
      )}

      <div className="flex items-center justify-between">
        <span className="text-[10px] uppercase tracking-wide text-muted-foreground/70">
          {q.source.replace('spec_', '')}
        </span>
        <div className="flex items-center gap-1">
          <Button
            size="sm" variant="ghost"
            className="h-7 text-xs text-muted-foreground"
            onClick={onDismiss} disabled={saving}
            title="Not applicable — resolve without an answer"
          >
            N/A
          </Button>
          {hasOptions && other && (
            <Button size="sm" variant="ghost" className="h-7 text-xs" onClick={() => setOther(false)}>
              Back to options
            </Button>
          )}
          {(q.multi || other) && (
            <Button
              size="sm" variant="ghost" className="h-7 text-xs"
              onClick={() => onSave(other ? otherText.trim() : sel.join(MULTI_SEP))}
              disabled={saving}
            >
              {saving ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : 'Save'}
            </Button>
          )}
        </div>
      </div>
    </div>
  );
}
