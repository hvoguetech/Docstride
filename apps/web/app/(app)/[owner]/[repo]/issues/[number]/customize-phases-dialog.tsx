'use client';

/*
 * Customize phases (docs/agent-loop-plan.md, step 1) — change the phases of ONE issue. The track keeps its
 * phases and other issues on it don't change. "Use the track's phases" removes the override. People only:
 * the API refuses agents.
 */

import { useEffect, useMemo, useRef, useState } from 'react';
import { toast } from 'sonner';
import { Loader2, RotateCcw } from 'lucide-react';
import { apiFetch } from '@/lib/use-api';
import { Button } from '@/components/ui/button';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { PhaseEditor, phasesForSave, phasesProblem, type EditablePhase } from '@/components/tracks/phase-editor';
import type { PhasesView } from './types';
import { useIssueKey } from '@/lib/issue-key';

export function CustomizePhasesDialog({ owner, repo, issueNumber, phases, open, onOpenChange, people, agents, onSaved, onCloseAutoFocus }: {
  owner: string; repo: string; issueNumber: number;
  phases: PhasesView;
  open: boolean; onOpenChange: (open: boolean) => void;
  people: string[]; agents: string[];
  onSaved: () => void;
  /** Where focus goes when the dialog closes (the page passes the button that opened it). */
  onCloseAutoFocus?: (e: Event) => void;
}) {
  const issueKeyOf = useIssueKey();
  const [draft, setDraft] = useState<EditablePhase[]>([]);
  const [busy, setBusy] = useState(false);
  const original = useMemo(() => phases.steps.map(({ state: _state, ...p }) => p), [phases]);
  // Copy the phases when the dialog opens. The page refreshes /next every 15 s; that must not wipe the edits.
  const originalRef = useRef(original);
  originalRef.current = original;
  useEffect(() => { if (open) setDraft(originalRef.current.map((p) => ({ ...p }))); }, [open]);
  const problem = phasesProblem(draft);
  const dirty = JSON.stringify(phasesForSave(draft)) !== JSON.stringify(original);
  const base = `/repos/${owner}/${repo}/issues/${issueNumber}/phases`;

  const save = async (body: unknown, ok: string) => {
    setBusy(true);
    try {
      await apiFetch(base, { method: 'PUT', body: JSON.stringify(body) });
      toast.success(ok);
      onOpenChange(false);
      onSaved();
    } catch (e) { toast.error(e instanceof Error ? e.message : 'Could not save the phases'); } finally { setBusy(false); }
  };

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-3xl" onCloseAutoFocus={onCloseAutoFocus}>
        <DialogHeader>
          <DialogTitle>Customize phases for {issueKeyOf(issueNumber)}</DialogTitle>
          <DialogDescription>
            Only this issue changes.{phases.track ? ` The ${phases.track.label} track keeps its phases, and other issues on it don’t change.` : ''}
          </DialogDescription>
        </DialogHeader>
        <div className="max-h-[60vh] overflow-y-auto rounded-lg border bg-card">
          <PhaseEditor value={draft} onChange={setDraft} people={people} agents={agents} />
        </div>
        {problem && <p role="alert" className="text-[12.5px] text-red-700 dark:text-red-400">{problem}</p>}
        <DialogFooter className="items-center gap-2 sm:justify-between">
          {phases.customized ? (
            <Button variant="ghost" className="gap-1.5" disabled={busy}
              onClick={() => save({ phases: null }, 'Back to the track’s phases')}>
              <RotateCcw aria-hidden className="h-4 w-4" /> Use the track’s phases
            </Button>
          ) : <span />}
          <span className="flex gap-2">
            <Button variant="outline" onClick={() => onOpenChange(false)} disabled={busy}>Cancel</Button>
            <Button disabled={busy || !!problem || !dirty} className="gap-1.5"
              onClick={() => save({ phases: phasesForSave(draft) }, 'Phases saved for this issue')}>
              {busy && <Loader2 aria-hidden className="h-4 w-4 animate-spin" />} Save for this issue
            </Button>
          </span>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
