'use client';

/**
 * Clarifying-questions panel (atlas #263) — the answer + refine end of the spec loop.
 *
 * Lists the questions the drafting/planning agents raised (persisted SpecQuestion rows), lets a
 * human answer each, and offers "Refine spec" — a streamed spec_writer run that rewrites the doc
 * incorporating the answers (new revision). Reuses the run-stream transport + Reasoning panel so
 * the refine's thinking shows live; on completion it reloads the questions and the document.
 */

import { useCallback, useEffect, useRef, useState } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { apiFetch } from '@/lib/use-api';
import { queryKeys } from '@/lib/query-keys';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Textarea } from '@/components/ui/textarea';
import { HelpCircle, Loader2, Sparkles, Check } from 'lucide-react';
import { toast } from 'sonner';
import { subscribeRunStream } from '@/lib/run-stream';
import { Reasoning } from '@/components/ai/reasoning';

interface Question {
  id: string;
  question: string;
  answer: string | null;
  status: string;
  source: string;
  answered_at: string | null;
}

export function SpecQuestionsPanel({ owner, repo, docId }: { owner: string; repo: string; docId: string }) {
  const base = `/repos/${owner}/${repo}/documents/${docId}`;
  const qc = useQueryClient();
  const [questions, setQuestions] = useState<Question[]>([]);
  const [loading, setLoading] = useState(true);
  const [drafts, setDrafts] = useState<Record<string, string>>({});
  const [savingId, setSavingId] = useState<string | null>(null);
  const [refining, setRefining] = useState(false);
  const [thinking, setThinking] = useState('');
  const abortRef = useRef<AbortController | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const res = await apiFetch<{ questions: Question[] }>(`${base}/questions`);
      const qs = res.questions || [];
      setQuestions(qs);
      setDrafts(Object.fromEntries(qs.map((q) => [q.id, q.answer || ''])));
    } catch (e) {
      console.error('Failed to load clarifying questions', e);
    } finally {
      setLoading(false);
    }
  }, [base]);

  useEffect(() => { load(); }, [load]);
  useEffect(() => () => abortRef.current?.abort(), []);

  const save = async (q: Question) => {
    setSavingId(q.id);
    try {
      const updated = await apiFetch<Question>(`${base}/questions/${q.id}/answer`, {
        method: 'POST', body: JSON.stringify({ answer: drafts[q.id] ?? '' }),
      });
      setQuestions((prev) => prev.map((x) => (x.id === q.id ? updated : x)));
    } catch (e: any) {
      toast.error(e?.message || 'Failed to save answer');
    } finally {
      setSavingId(null);
    }
  };

  const answeredCount = questions.filter((q) => q.status === 'answered').length;

  const refine = async () => {
    if (refining) return;
    setRefining(true); setThinking('');
    abortRef.current?.abort();
    const ac = new AbortController();
    abortRef.current = ac;
    let buf = '';
    try {
      const { run_id } = await apiFetch<{ run_id: string }>(`${base}/refine`, { method: 'POST' });
      const live = subscribeRunStream(run_id, {
        signal: ac.signal,
        onFrame: (f) => {
          if (f.type === 'thinking_delta') { buf += f.text ?? ''; setThinking(buf); return; }
          if (f.type === 'run_completed' || f.type === 'reconciled') { ac.abort(); }
        },
      }).catch(() => { /* poll drives completion */ });
      // Finalize from run status whether or not live frames arrived (same robustness as Studio).
      const poll = (async () => {
        for (let i = 0; i < 90; i++) {
          await new Promise((r) => setTimeout(r, 2000));
          if (ac.signal.aborted) return;
          try {
            const run = await apiFetch<{ status: string }>(`/runs/${run_id}`);
            const s = (run.status || '').toLowerCase();
            if (s === 'completed' || s === 'failed' || s === 'aborted') { ac.abort(); return; }
          } catch { /* keep polling */ }
        }
        ac.abort();
      })();
      await Promise.race([live, poll]);
      toast.success('Spec refined from your answers — reloading.');
      await load();
      // Reload the document so the editor shows the new, refined revision.
      qc.invalidateQueries({ queryKey: queryKeys.docs.detail(owner, repo, docId) });
    } catch (e: any) {
      toast.error(e?.message || 'Refine failed');
    } finally {
      ac.abort();
      setRefining(false);
    }
  };

  // Nothing to show until the agents have raised questions.
  if (!loading && questions.length === 0) return null;

  return (
    <Card>
      <CardHeader className="pb-3">
        <div className="flex items-center justify-between">
          <CardTitle className="flex items-center gap-1.5 text-sm font-semibold">
            <HelpCircle className="h-4 w-4 text-amber-500" /> Clarifying questions
            {questions.length > 0 && (
              <span className="text-xs font-normal text-muted-foreground">
                {answeredCount}/{questions.length} answered
              </span>
            )}
          </CardTitle>
          <Button
            variant="outline" size="sm" className="h-7 gap-1 text-xs"
            onClick={refine} disabled={refining || answeredCount === 0}
            title="Rewrite the spec incorporating your answers"
          >
            {refining ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Sparkles className="h-3.5 w-3.5" />} Refine spec
          </Button>
        </div>
      </CardHeader>
      <CardContent className="space-y-3">
        {loading && (
          <div className="flex justify-center py-4"><Loader2 className="h-5 w-5 animate-spin text-muted-foreground" /></div>
        )}
        {refining && <Reasoning text={thinking} active={refining} />}
        {questions.map((q) => (
          <div key={q.id} className="space-y-1.5 rounded-md border px-2 py-2">
            <div className="flex items-start gap-1.5">
              {q.status === 'answered'
                ? <Check className="mt-0.5 h-3.5 w-3.5 shrink-0 text-emerald-500" />
                : <HelpCircle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-amber-500" />}
              <span className="text-xs font-medium">{q.question}</span>
            </div>
            <Textarea
              value={drafts[q.id] ?? ''}
              onChange={(e) => setDrafts((d) => ({ ...d, [q.id]: e.target.value }))}
              placeholder="Answer…"
              rows={2}
              className="text-xs"
            />
            <div className="flex items-center justify-between">
              <span className="text-[10px] uppercase tracking-wide text-muted-foreground/70">
                {q.source.replace('spec_', '')}
              </span>
              <Button
                size="sm" variant="ghost" className="h-7 text-xs"
                onClick={() => save(q)}
                disabled={savingId === q.id || (drafts[q.id] ?? '') === (q.answer ?? '')}
              >
                {savingId === q.id ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : 'Save'}
              </Button>
            </div>
          </div>
        ))}
      </CardContent>
    </Card>
  );
}
