'use client';

/**
 * Split into subtasks — a person splits an issue the way a lead agent does with create_subtasks:
 * one row per subtask with a title and who gets it (an agent is routed; a person is accountable).
 */

import { useState } from 'react';
import { apiFetch } from '@/lib/use-api';
import { toast } from 'sonner';
import { Loader2, Plus, Split, Trash2 } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import type { HandoffTargets } from './hand-to';
import { useIssueKey } from '@/lib/issue-key';

interface Row { title: string; assignee: string }

export function SplitDialog({ owner, repo, issueNumber, targets, onCreated, open: openProp, onOpenChange, hideTrigger, triggerClassName, onCloseAutoFocus }: {
  owner: string; repo: string; issueNumber: number; targets: HandoffTargets; onCreated: () => void;
  // Controlled use (e.g. opened from a menu elsewhere on the page); uncontrolled when omitted.
  open?: boolean; onOpenChange?: (open: boolean) => void;
  hideTrigger?: boolean; triggerClassName?: string;
  // Where focus goes when the dialog closes (defaults to the element focused before it opened).
  onCloseAutoFocus?: (e: Event) => void;
}) {
  const issueKeyOf = useIssueKey();
  const [openState, setOpenState] = useState(false);
  const open = openProp ?? openState;
  const setOpen = (v: boolean) => { if (openProp === undefined) setOpenState(v); onOpenChange?.(v); };
  const [rows, setRows] = useState<Row[]>([{ title: '', assignee: '' }, { title: '', assignee: '' }]);
  const [busy, setBusy] = useState(false);
  const valid = rows.filter((r) => r.title.trim());

  const submit = async () => {
    if (valid.length === 0) return;
    setBusy(true);
    try {
      const out = await apiFetch<{ created: any[]; existing: any[] }>(`/repos/${owner}/${repo}/issues/${issueNumber}/subtasks`, {
        method: 'POST',
        body: JSON.stringify({ items: valid.map((r) => ({ title: r.title.trim(), assignee: r.assignee || undefined })) }),
      });
      toast.success(`${out.created.length} subtask${out.created.length === 1 ? '' : 's'} created${out.existing.length ? ` · ${out.existing.length} already existed` : ''}`);
      setOpen(false);
      setRows([{ title: '', assignee: '' }, { title: '', assignee: '' }]);
      onCreated();
    } catch (e: any) { toast.error(e?.message || 'Could not create subtasks'); } finally { setBusy(false); }
  };
  const set = (i: number, patch: Partial<Row>) => setRows(rows.map((r, j) => (j === i ? { ...r, ...patch } : r)));

  return (
    <>
      {!hideTrigger && (
        <Button size="sm" variant="outline" className={triggerClassName ?? 'h-7 gap-1 px-2.5 text-xs'} onClick={() => setOpen(true)}>
          <Split aria-hidden className="h-3.5 w-3.5" /> Split into subtasks
        </Button>
      )}
      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent className="sm:max-w-xl" onCloseAutoFocus={onCloseAutoFocus}>
          <DialogHeader>
            <DialogTitle>Split {issueKeyOf(issueNumber)} into subtasks</DialogTitle>
            <DialogDescription>
              Each subtask inherits this issue&apos;s spec, release, milestone and labels. Hand it to an agent (it&apos;s reserved
              for that agent) or to a person (they become accountable), or leave it for anyone to pick up.
            </DialogDescription>
          </DialogHeader>
          <div className="space-y-2">
            {rows.map((r, i) => (
              <div key={i} className="flex items-center gap-2">
                <Input value={r.title} placeholder={`Subtask ${i + 1}`} aria-label={`Subtask ${i + 1} title`} autoFocus={i === 0}
                  onChange={(e) => set(i, { title: e.target.value })}
                  onKeyDown={(e) => { if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) { e.preventDefault(); void submit(); } }}
                  className="h-8 text-sm" />
                <select value={r.assignee} onChange={(e) => set(i, { assignee: e.target.value })} aria-label={`Who gets subtask ${i + 1}`} className="h-8 w-44 shrink-0 rounded-md border bg-background px-2 text-xs">
                  <option value="">Anyone</option>
                  {targets.agents.length > 0 && <optgroup label="Agents">{targets.agents.map((a) => <option key={a.username} value={a.username}>{a.display_name}</option>)}</optgroup>}
                  {targets.people.length > 0 && <optgroup label="People">{targets.people.map((p) => <option key={p.username} value={p.username}>{p.username}</option>)}</optgroup>}
                </select>
                <button type="button" onClick={() => setRows(rows.filter((_, j) => j !== i))} disabled={rows.length === 1} className="grid h-8 w-8 shrink-0 place-items-center rounded-md text-muted-foreground hover:bg-muted hover:text-destructive disabled:opacity-30" title="Remove row" aria-label={`Remove subtask ${i + 1}`}>
                  <Trash2 aria-hidden className="h-4 w-4" />
                </button>
              </div>
            ))}
            <Button size="sm" variant="ghost" className="h-7 gap-1 px-2 text-xs" onClick={() => setRows([...rows, { title: '', assignee: '' }])}>
              <Plus aria-hidden className="h-3.5 w-3.5" /> Add a subtask
            </Button>
          </div>
          <DialogFooter>
            <Button variant="ghost" onClick={() => setOpen(false)} disabled={busy}>Cancel</Button>
            <Button onClick={submit} disabled={busy || valid.length === 0} className="gap-1.5">
              {busy && <Loader2 className="h-4 w-4 animate-spin" />} Create {valid.length || ''} subtask{valid.length === 1 ? '' : 's'}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  );
}
