'use client';

import { useEffect, useState } from 'react';
import Link from '@/components/app-link';
import { apiFetch } from '@/lib/use-api';
import { Plus, X, Loader2, Link2 } from 'lucide-react';
import { SideAction, SideSection } from './side-section';
import { Input } from '@/components/ui/input';
import { Button } from '@/components/ui/button';
import { useIssueKey, issueHref } from '@/lib/issue-key';

// Linked-issues panel (atlas #256). Renders the five relationship buckets from GET /links and
// lets a human add/remove links, reusing the existing /links + /parent endpoints. Directions:
//   blocks       — this blocks #N            (POST this/links {type:blocks, target:N})
//   blocked_by   — #N blocks this            (POST N/links   {type:blocks, target:this})
//   related      — see-also                  (POST this/links {type:related, target:N})
//   parent       — #N is this issue's parent (POST this/links {type:parent,  target:N})
//   child        — #N is a sub-task of this   (POST N/links    {type:parent,  target:this})

type LinkItem = { number: number; title: string; status?: string };
type Links = {
  blocked_by: LinkItem[]; blocks: LinkItem[];
  parent: LinkItem | null; children: LinkItem[]; related: LinkItem[];
};

const ADD_TYPES = [
  { key: 'child', label: 'Sub-task (child)' },
  { key: 'blocks', label: 'Blocks' },
  { key: 'blocked_by', label: 'Blocked by' },
  { key: 'related', label: 'Related to' },
  { key: 'parent', label: 'Parent is' },
] as const;

export function IssueLinksSection({
  owner,
  repo,
  issueNumber,
  subtasks,
}: {
  owner: string;
  repo: string;
  issueNumber: number;
  /** Subtask rollup from the issue (done = closed or dev done). */
  subtasks?: { total: number; done: number; open: number } | null;
}) {
  const issueKeyOf = useIssueKey();
  const [links, setLinks] = useState<Links | null>(null);
  const [adding, setAdding] = useState(false);
  const [type, setType] = useState<(typeof ADD_TYPES)[number]['key']>('blocks');
  const [num, setNum] = useState('');
  const [newTitle, setNewTitle] = useState('');
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  const issuesBase = `/repos/${owner}/${repo}/issues`;
  const refresh = async () => {
    try { setLinks(await apiFetch<Links>(`${issuesBase}/${issueNumber}/links`)); } catch { /* ignore */ }
  };
  useEffect(() => { refresh(); /* eslint-disable-next-line react-hooks/exhaustive-deps */ }, [owner, repo, issueNumber]);

  const add = async () => {
    const n = parseInt(num, 10);
    if (!n || n === issueNumber || busy) return;
    setBusy(true);
    setErr(null);
    try {
      if (type === 'blocked_by') {
        // #N blocks this → create the link from #N's side.
        await apiFetch(`${issuesBase}/${n}/links`, {
          method: 'POST', body: JSON.stringify({ target_issue_number: issueNumber, type: 'blocks' }),
        });
      } else if (type === 'child') {
        // #N is a sub-task of this → set #N's parent to this (from #N's side).
        await apiFetch(`${issuesBase}/${n}/links`, {
          method: 'POST', body: JSON.stringify({ target_issue_number: issueNumber, type: 'parent' }),
        });
      } else {
        await apiFetch(`${issuesBase}/${issueNumber}/links`, {
          method: 'POST', body: JSON.stringify({ target_issue_number: n, type }),
        });
      }
      setNum('');
      setAdding(false);
      await refresh();
    } catch (e: any) {
      setErr(e?.message || 'Failed to link');
    } finally {
      setBusy(false);
    }
  };

  // Create a brand-new issue and immediately parent it under this one (an inline "add sub-task").
  const createSubtask = async () => {
    const t = newTitle.trim();
    if (!t || busy) return;
    setBusy(true);
    setErr(null);
    try {
      const created = await apiFetch<{ number: number }>(issuesBase, {
        method: 'POST', body: JSON.stringify({ title: t }),
      });
      await apiFetch(`${issuesBase}/${created.number}/parent`, {
        method: 'POST', body: JSON.stringify({ parent_issue_number: issueNumber }),
      });
      setNewTitle('');
      setAdding(false);
      await refresh();
    } catch (e: any) {
      setErr(e?.message || 'Failed to create sub-task');
    } finally {
      setBusy(false);
    }
  };

  const remove = async (bucket: string, n: number) => {
    setBusy(true);
    try {
      // Delete from whichever side owns the link, matching how it was created.
      if (bucket === 'blocked_by') {
        await apiFetch(`${issuesBase}/${n}/links/${issueNumber}?type=blocks`, { method: 'DELETE' });
      } else if (bucket === 'children') {
        await apiFetch(`${issuesBase}/${n}/links/${issueNumber}?type=parent`, { method: 'DELETE' });
      } else if (bucket === 'blocks') {
        await apiFetch(`${issuesBase}/${issueNumber}/links/${n}?type=blocks`, { method: 'DELETE' });
      } else if (bucket === 'parent') {
        await apiFetch(`${issuesBase}/${issueNumber}/links/${n}?type=parent`, { method: 'DELETE' });
      } else {
        await apiFetch(`${issuesBase}/${issueNumber}/links/${n}?type=related`, { method: 'DELETE' });
      }
      await refresh();
    } finally {
      setBusy(false);
    }
  };

  const buckets = links
    ? [
        { key: 'blocked_by', label: 'Blocked by', items: links.blocked_by || [] },
        { key: 'blocks', label: 'Blocks', items: links.blocks || [] },
        { key: 'parent', label: 'Parent', items: links.parent ? [links.parent] : [] },
        { key: 'children', label: 'Children', items: links.children || [] },
        { key: 'related', label: 'Related', items: links.related || [] },
      ]
    : [];
  const anyLinks = buckets.some((b) => b.items.length > 0);
  const linkCount = buckets.reduce((n, b) => n + b.items.length, 0);

  return (
    <SideSection
      icon={Link2}
      title="Linked issues"
      count={linkCount}
      action={
        <SideAction label="Link an issue" expanded={adding} onClick={() => setAdding((a) => !a)}>
          <Plus aria-hidden className="h-4 w-4" />
        </SideAction>
      }
    >
      {(adding || anyLinks) && (<>

      {adding && (
        <div className="mb-2 space-y-1.5 rounded border p-2">
          <select
            value={type}
            onChange={(e) => setType(e.target.value as typeof type)}
            className="w-full rounded border bg-background px-2 py-1 text-sm"
          >
            {ADD_TYPES.map((t) => <option key={t.key} value={t.key}>{t.label}</option>)}
          </select>
          <div className="flex items-center gap-1">
            <span className="text-sm text-muted-foreground">#</span>
            <Input
              value={num}
              onChange={(e) => setNum(e.target.value.replace(/[^0-9]/g, ''))}
              placeholder="issue number"
              className="h-8 text-sm"
              onKeyDown={(e) => { if (e.key === 'Enter') add(); }}
            />
            <Button size="sm" onClick={add} disabled={busy || !num}>
              {busy ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : 'Add'}
            </Button>
          </div>
          <div className="flex items-center gap-1 border-t pt-1.5">
            <Input
              value={newTitle}
              onChange={(e) => setNewTitle(e.target.value)}
              placeholder="…or a new sub-task title"
              className="h-8 text-sm"
              onKeyDown={(e) => { if (e.key === 'Enter') createSubtask(); }}
            />
            <Button size="sm" variant="outline" onClick={createSubtask} disabled={busy || !newTitle.trim()}>
              {busy ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : 'New'}
            </Button>
          </div>
          {err && <p className="text-xs text-red-600">{err}</p>}
        </div>
      )}

      {anyLinks ? (
        <div className="space-y-2">
          {buckets.filter((b) => b.items.length > 0).map((b) => (
            <div key={b.key}>
              <div className="mb-0.5 flex items-center gap-2 text-[10px] uppercase tracking-wide text-muted-foreground">
                <span>{b.key === 'children' ? 'Subtasks' : b.label}</span>
                {b.key === 'children' && subtasks && subtasks.total > 0 && (
                  <>
                    <span className="normal-case tracking-normal">{subtasks.done}/{subtasks.total}</span>
                    <span className="h-1 flex-1 overflow-hidden rounded-full bg-muted">
                      <span className="block h-full rounded-full bg-emerald-500" style={{ width: `${Math.round((subtasks.done / subtasks.total) * 100)}%` }} />
                    </span>
                  </>
                )}
              </div>
              <div className="space-y-0.5">
                {b.items.map((it) => (
                  <div key={it.number} className="flex items-center gap-2 group">
                    <Link
                      href={issueHref(owner, repo, it.number, it.title)}
                      className="flex min-w-0 flex-1 items-center gap-1.5 text-sm hover:text-primary"
                    >
                      <span className="shrink-0 text-muted-foreground">{issueKeyOf(it.number)}</span>
                      <span className="truncate">{it.title}</span>
                      {it.status === 'closed' && <span className="shrink-0 text-[10px] text-muted-foreground">(closed)</span>}
                    </Link>
                    <button
                      type="button"
                      title="Remove link"
                      disabled={busy}
                      className="shrink-0 rounded p-0.5 text-muted-foreground hover:bg-muted hover:text-red-600 disabled:opacity-50"
                      onClick={() => remove(b.key, it.number)}
                    >
                      <X className="h-3 w-3" />
                    </button>
                  </div>
                ))}
              </div>
            </div>
          ))}
        </div>
      ) : null}
      </>)}
    </SideSection>
  );
}
