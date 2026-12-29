'use client';

/**
 * Builder — Decisions tab (right pane). The durable, resolved record for the active spec:
 * answered clarifying questions rendered as decision cards (question → the decision that was
 * made). Live/open questions stay in the middle conversation where you answer them; this tab is
 * the reviewable artifact of what's been decided. Extends to the ADR-style technical Decision Log
 * (atlas epic #294) once that lands.
 */

import { useCallback, useEffect, useState } from 'react';
import Link from '@/components/app-link';
import { apiFetch } from '@/lib/use-api';
import { CheckCircle2, ScrollText, ExternalLink } from 'lucide-react';

interface Question {
  id: string;
  question: string;
  answer: string | null;
  status: string;
  source: string;
  answered_at: string | null;
}

export function BuilderDecisions({
  owner,
  repo,
  docId,
}: {
  owner: string;
  repo: string;
  docId: string | null;
}) {
  const [questions, setQuestions] = useState<Question[]>([]);
  const [loading, setLoading] = useState(false);

  const load = useCallback(() => {
    if (!docId) { setQuestions([]); return; }
    setLoading(true);
    apiFetch<{ questions: Question[] }>(`/repos/${owner}/${repo}/documents/${docId}/questions`)
      .then((res) => setQuestions(Array.isArray(res?.questions) ? res.questions : []))
      .catch(() => setQuestions([]))
      .finally(() => setLoading(false));
  }, [owner, repo, docId]);

  useEffect(() => { load(); }, [load]);

  const decided = questions.filter((q) => q.status === 'answered' && q.answer);

  if (!docId) {
    return (
      <div className="rounded-lg border border-dashed p-6 text-sm">
        <div className="mb-1 flex items-center gap-1.5 font-semibold">
          <ScrollText className="h-4 w-4" /> Decisions
        </div>
        <p className="text-muted-foreground">
          Generate or resume a spec to see the decisions made for it. Answer clarifying questions
          in the chat and they land here as a durable record.
        </p>
      </div>
    );
  }

  return (
    <div className="space-y-3 text-sm">
      <div className="flex items-center gap-1.5 font-semibold">
        <ScrollText className="h-4 w-4" /> Decisions
        <span className="text-xs font-normal text-muted-foreground">({decided.length})</span>
      </div>

      {loading && decided.length === 0 ? (
        <p className="text-xs text-muted-foreground">Loading…</p>
      ) : decided.length === 0 ? (
        <div className="rounded-lg border border-dashed p-6 text-xs text-muted-foreground">
          No decisions recorded yet. Answer clarifying questions in the chat (then Refine) — each
          answered question becomes a decision here and governs the build via issue context.
        </div>
      ) : (
        <div className="space-y-2">
          {decided.map((q) => (
            <div key={q.id} className="rounded-md border px-3 py-2">
              <div className="mb-1 text-xs text-muted-foreground">{q.question}</div>
              <div className="flex items-start gap-1.5">
                <CheckCircle2 className="mt-0.5 h-3.5 w-3.5 shrink-0 text-emerald-500" />
                <span className="font-medium">{q.answer}</span>
              </div>
              <div className="mt-1 text-[10px] uppercase tracking-wide text-muted-foreground/70">
                {q.source.replace('spec_', '')}
              </div>
            </div>
          ))}
        </div>
      )}

      <Link
        href={`/${owner}/${repo}/docs/${docId}`}
        className="inline-flex items-center gap-1.5 text-xs text-primary hover:underline"
      >
        Open spec <ExternalLink className="h-3 w-3" />
      </Link>
    </div>
  );
}
