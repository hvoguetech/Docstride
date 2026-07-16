'use client';

import { useEffect, useState } from 'react';
import { useRouter } from 'next/navigation';
import { apiFetch } from '@/lib/use-api';
import {
  Dialog, DialogContent, DialogHeader, DialogTitle, DialogDescription, DialogFooter,
} from '@/components/ui/dialog';
import { Button } from '@/components/ui/button';
import { Loader2, Sparkles, HelpCircle } from 'lucide-react';

// Spec Planner v1 (SDLC refiner) — decompose a spec into an epic + INVEST user stories with
// BDD acceptance criteria. Single-pass propose→review→create: POST /plan proposes (creates
// nothing), the human reviews/toggles, then POST /plan/create makes the epic + issues.

type AC = { given?: string; when?: string; then?: string; text?: string };
type Story = {
  title: string; as_a: string; i_want: string; so_that: string;
  priority: string; invest_notes: string; acceptance_criteria: AC[];
};
type Plan = {
  enabled: boolean; reason?: string;
  epic: { title: string; summary: string };
  stories: Story[]; clarifying_questions: string[];
};

const acText = (ac: AC) => ac.text || `Given ${ac.given} · When ${ac.when} · Then ${ac.then}`;

export function PlanDialog({
  owner, repo, docId, open, onOpenChange,
}: {
  owner: string; repo: string; docId: string; open: boolean; onOpenChange: (o: boolean) => void;
}) {
  const router = useRouter();
  const base = `/repos/${owner}/${repo}/documents/${docId}`;
  const [plan, setPlan] = useState<Plan | null>(null);
  const [loading, setLoading] = useState(false);
  const [creating, setCreating] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [include, setInclude] = useState<Record<number, boolean>>({});
  const [makeEpic, setMakeEpic] = useState(true);

  const generate = async () => {
    setLoading(true); setError(null); setPlan(null);
    try {
      const p = await apiFetch<Plan>(`${base}/plan`, { method: 'POST', body: JSON.stringify({ answers: [] }) });
      setPlan(p);
      setInclude(Object.fromEntries((p.stories || []).map((_, i) => [i, true])));
      setMakeEpic(!!p.epic?.title);
    } catch (e: any) { setError(e?.message || 'Failed to generate a plan'); }
    finally { setLoading(false); }
  };
  // Generate a fresh proposal each time the dialog opens.
  useEffect(() => { if (open) generate(); else { setPlan(null); setError(null); } /* eslint-disable-next-line */ }, [open]);

  const create = async () => {
    if (!plan) return;
    const stories = plan.stories.filter((_, i) => include[i]);
    if (!stories.length && !(makeEpic && plan.epic.title)) { setError('Select at least one story (or the epic).'); return; }
    setCreating(true); setError(null);
    try {
      const res = await apiFetch<{ epic: { number: number } | null; issues: { number: number }[]; created: number }>(
        `${base}/plan/create`,
        { method: 'POST', body: JSON.stringify({ epic: plan.epic, create_epic: makeEpic, stories }) },
      );
      onOpenChange(false);
      const dest = res.epic?.number ?? res.issues[0]?.number;
      if (dest) router.push(`/${owner}/${repo}/issues/${dest}`);
    } catch (e: any) { setError(e?.message || 'Failed to create issues'); }
    finally { setCreating(false); }
  };

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-2xl max-h-[85vh] overflow-y-auto">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2">
            <Sparkles className="h-4 w-4 text-primary" /> Plan issues from this spec
          </DialogTitle>
          <DialogDescription>
            Review the proposed epic + user stories (INVEST, BDD acceptance criteria), then create
            them. Nothing is created until you click Create.
          </DialogDescription>
        </DialogHeader>

        {loading && (
          <div className="py-10 text-center text-sm text-muted-foreground">
            <Loader2 className="mx-auto mb-2 h-5 w-5 animate-spin" /> Planning…
          </div>
        )}
        {error && <p className="text-sm text-destructive">{error}</p>}
        {plan && !plan.enabled && <p className="text-sm text-muted-foreground">{plan.reason}</p>}

        {plan && plan.enabled && (
          <div className="space-y-4">
            {plan.clarifying_questions.length > 0 && (
              <div className="rounded-md border bg-muted/30 p-3 text-sm">
                <div className="mb-1 flex items-center gap-1.5 font-medium">
                  <HelpCircle className="h-4 w-4" /> Clarifying questions (answering these improves the plan)
                </div>
                <ul className="list-disc space-y-0.5 pl-5 text-muted-foreground">
                  {plan.clarifying_questions.map((q, i) => <li key={i}>{q}</li>)}
                </ul>
              </div>
            )}

            {plan.epic.title && (
              <label className="flex items-start gap-2 rounded-md border p-3">
                <input type="checkbox" checked={makeEpic} onChange={(e) => setMakeEpic(e.target.checked)} className="mt-1" />
                <div className="min-w-0">
                  <div className="text-[10px] uppercase tracking-wide text-muted-foreground">Epic</div>
                  <div className="font-medium">{plan.epic.title}</div>
                  {plan.epic.summary && <div className="text-sm text-muted-foreground">{plan.epic.summary}</div>}
                </div>
              </label>
            )}

            {plan.stories.length > 0 && (
              <div className="space-y-2">
                <div className="text-[10px] uppercase tracking-wide text-muted-foreground">User stories ({plan.stories.length})</div>
                {plan.stories.map((s, i) => (
                  <label key={i} className="flex items-start gap-2 rounded-md border p-3">
                    <input type="checkbox" checked={!!include[i]} onChange={(e) => setInclude((v) => ({ ...v, [i]: e.target.checked }))} className="mt-1" />
                    <div className="min-w-0">
                      <div className="font-medium">
                        {s.title}{' '}
                        <span className="rounded bg-muted px-1 text-[10px] capitalize text-muted-foreground">{s.priority}</span>
                      </div>
                      {(s.as_a || s.i_want || s.so_that) && (
                        <div className="text-sm text-muted-foreground">As a {s.as_a}, I want {s.i_want}, so that {s.so_that}.</div>
                      )}
                      {s.acceptance_criteria.length > 0 && (
                        <ul className="mt-1 list-disc pl-5 text-xs text-muted-foreground">
                          {s.acceptance_criteria.map((ac, j) => <li key={j}>{acText(ac)}</li>)}
                        </ul>
                      )}
                    </div>
                  </label>
                ))}
              </div>
            )}
            {plan.stories.length === 0 && plan.clarifying_questions.length > 0 && (
              <p className="text-sm text-muted-foreground">
                The spec is under-specified — answer the questions above (in the spec) and re-generate.
              </p>
            )}
          </div>
        )}

        <DialogFooter>
          <Button variant="ghost" onClick={generate} disabled={loading || creating}>Re-generate</Button>
          <Button onClick={create} disabled={!plan?.enabled || creating || loading}>
            {creating && <Loader2 className="mr-1.5 h-4 w-4 animate-spin" />} Create issues
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
