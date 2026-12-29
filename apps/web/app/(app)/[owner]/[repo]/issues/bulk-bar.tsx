'use client';

/**
 * BulkBar — change several issues at once (as in Linear). Tick issues in the table; this dark bar floats at the
 * bottom of the list: "3 selected ✕ · Status · Assignee · Labels · Milestone · Priority · ⋯".
 *
 * Every change is the same PATCH the issue page sends, one per issue (a few at a time), so permissions, close
 * checks, activity and notifications work exactly as for a single issue. After a change a toast offers Undo,
 * which puts each issue's previous value back. Delete asks first and can't be undone.
 *
 * Keys while issues are selected: S status · A assignee · L labels · Esc clears the selection.
 */
import { useEffect, useMemo, useState } from 'react';
import { toast } from 'sonner';
import { Check, Copy, MoreHorizontal, Tag, Target, Trash2, UserCircle2, User as UserRound, X, Bell, Minus, Signal } from 'lucide-react';
import { apiFetch } from '@/lib/use-api';
import { cn } from '@/lib/utils';
import { useDialogs } from '@/components/ui/prompt-dialog';
import { PriorityBars } from '@/components/issues/status-glyph';
import type { RepoStatus } from '@/lib/repo-statuses';
import {
  DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuLabel, DropdownMenuSeparator, DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu';

export interface BulkIssue {
  number: number;
  statusKey: string;
  priority: string;
  assignees: { id?: string; username: string; userType?: string | null }[];
  labels: { id?: string; name: string }[];
  milestoneId: string | null;
}

type Body = Record<string, unknown>;
type Menu = 'status' | 'assignee' | 'labels' | 'milestone' | 'priority' | 'more' | null;

const PRIORITIES: { key: string; label: string }[] = [
  { key: 'critical', label: 'Urgent' },
  { key: 'high', label: 'High' },
  { key: 'normal', label: 'Normal' },
  { key: 'low', label: 'Low' },
];

const trigger =
  'flex items-center gap-1.5 whitespace-nowrap rounded-[7px] px-2.5 py-1.5 text-[12.5px] text-zinc-100 outline-none ' +
  'transition-colors hover:bg-white/10 focus-visible:ring-2 focus-visible:ring-white/40 data-[state=open]:bg-white/15';
const kbd = 'ml-0.5 rounded border border-white/20 px-1 text-[10.5px] leading-[15px] text-zinc-400';

export function BulkBar({
  owner, repo, me, issues, statuses, statusIcon, labels, milestones, issueKeyOf, onClear, onChanged, onDeleted,
}: {
  owner: string;
  repo: string;
  me: string | null;
  issues: BulkIssue[];
  statuses: RepoStatus[];
  statusIcon: (key: string, className?: string) => React.ReactNode;
  labels: { id: string; name: string; color: string }[];
  milestones: { id: string; title: string }[];
  issueKeyOf: (n: number) => string;
  onClear: () => void;
  onChanged: () => void;
  onDeleted: (numbers: number[]) => void;
}) {
  const [menu, setMenu] = useState<Menu>(null);
  const [busy, setBusy] = useState(false);
  const [members, setMembers] = useState<{ id: string; username: string }[]>([]);
  const dialogs = useDialogs();
  const n = issues.length;

  // People who can be assigned (agents are routed, not picked here).
  useEffect(() => {
    let cancelled = false;
    apiFetch<{ id: string; username: string; user_type?: string | null }[]>(`/repos/${owner}/${repo}/members`)
      .then((m) => { if (!cancelled && Array.isArray(m)) setMembers(m.filter((u) => u.user_type !== 'agent')); })
      .catch(() => {});
    return () => { cancelled = true; };
  }, [owner, repo]);

  // S / A / L open a menu; Esc clears the selection (when no menu or dialog is open).
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.metaKey || e.ctrlKey || e.altKey) return;
      const t = e.target as HTMLElement | null;
      if (t && (t.closest('input, textarea, select, [contenteditable="true"], [role="dialog"], [role="menu"]'))) return;
      if (e.key === 'Escape' && !menu) { onClear(); return; }
      const k = e.key.toLowerCase();
      if (busy || menu) return;
      if (k === 's') { e.preventDefault(); setMenu('status'); }
      else if (k === 'a') { e.preventDefault(); setMenu('assignee'); }
      else if (k === 'l') { e.preventDefault(); setMenu('labels'); }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [menu, busy, onClear]);

  // Send one PATCH per issue (a few at a time). Returns the numbers that failed, with the server's reason.
  const patchAll = async (bodies: Map<number, Body>) => {
    const entries = [...bodies.entries()];
    const failed: { n: number; msg: string }[] = [];
    let i = 0;
    const worker = async () => {
      while (i < entries.length) {
        const [num, body] = entries[i++];
        try {
          await apiFetch(`/repos/${owner}/${repo}/issues/${num}`, { method: 'PATCH', body: JSON.stringify(body) });
        } catch (e: any) {
          failed.push({ n: num, msg: typeof e?.message === 'string' ? e.message : '' });
        }
      }
    };
    await Promise.all(Array.from({ length: Math.min(6, entries.length) }, worker));
    return failed;
  };

  // Apply a change, report it, and offer Undo (which sends each issue's previous value back).
  const apply = async (bodies: Map<number, Body>, prev: Map<number, Body>, what: string) => {
    setMenu(null);
    if (bodies.size === 0) { toast.message(`Nothing to change — ${n === 1 ? 'it already has' : 'they already have'} that`); return; }
    setBusy(true);
    const failed = await patchAll(bodies);
    setBusy(false);
    onChanged();
    const done = bodies.size - failed.length;
    const failedSet = new Set(failed.map((f) => f.n));
    if (done > 0) {
      const undo = new Map([...prev].filter(([num]) => !failedSet.has(num)));
      toast.success(`${done} issue${done === 1 ? '' : 's'} ${what}`, {
        duration: 7000,
        action: {
          label: 'Undo',
          onClick: async () => {
            const again = await patchAll(undo);
            onChanged();
            if (again.length) toast.error(`Could not undo ${again.map((f) => issueKeyOf(f.n)).join(', ')}`);
            else toast.success('Undone');
          },
        },
      });
    }
    if (failed.length) {
      const reason = failed[0].msg && failed[0].msg !== '[object Object]' ? ` — ${failed[0].msg}` : '';
      toast.error(`${failed.map((f) => issueKeyOf(f.n)).join(', ')} not changed${reason}`);
    }
  };

  const setStatus = (key: string) => {
    const label = statuses.find((s) => s.key === key)?.label ?? key;
    const bodies = new Map<number, Body>(), prev = new Map<number, Body>();
    for (const it of issues) if (it.statusKey !== key) { bodies.set(it.number, { status: key }); prev.set(it.number, { status: it.statusKey }); }
    void apply(bodies, prev, `moved to ${label}`);
  };

  // One person per issue: the person replaces whoever is assigned; agents routed to the issue stay.
  const setAssignee = (person: { id: string; username: string } | null) => {
    const bodies = new Map<number, Body>(), prev = new Map<number, Body>();
    for (const it of issues) {
      const ids = it.assignees.map((a) => a.id).filter((x): x is string => !!x);
      const agents = it.assignees.filter((a) => a.userType === 'agent').map((a) => a.id).filter((x): x is string => !!x);
      const next = person ? [...agents, person.id] : agents;
      const people = it.assignees.filter((a) => a.userType !== 'agent');
      const same = person ? people.length === 1 && people[0].username === person.username : people.length === 0;
      if (!same) { bodies.set(it.number, { assignee_ids: next }); prev.set(it.number, { assignee_ids: ids }); }
    }
    void apply(bodies, prev, person ? `assigned to ${person.username}` : 'unassigned');
  };

  // A label on all of them comes off all of them; otherwise it goes on the ones without it.
  const labelState = (id: string) => {
    const c = issues.filter((it) => it.labels.some((l) => l.id === id)).length;
    return c === 0 ? 'none' : c === n ? 'all' : 'some';
  };
  const toggleLabel = (l: { id: string; name: string }) => {
    const removing = labelState(l.id) === 'all';
    const bodies = new Map<number, Body>(), prev = new Map<number, Body>();
    for (const it of issues) {
      const ids = it.labels.map((x) => x.id).filter((x): x is string => !!x);
      const has = ids.includes(l.id);
      if (removing && has) bodies.set(it.number, { label_ids: ids.filter((x) => x !== l.id) });
      else if (!removing && !has) bodies.set(it.number, { label_ids: [...ids, l.id] });
      else continue;
      prev.set(it.number, { label_ids: ids });
    }
    void apply(bodies, prev, removing ? `no longer labelled ${l.name}` : `labelled ${l.name}`);
  };

  const setMilestone = (m: { id: string; title: string } | null) => {
    const bodies = new Map<number, Body>(), prev = new Map<number, Body>();
    for (const it of issues) if ((it.milestoneId ?? null) !== (m?.id ?? null)) {
      bodies.set(it.number, { milestone_id: m?.id ?? null }); prev.set(it.number, { milestone_id: it.milestoneId ?? null });
    }
    void apply(bodies, prev, m ? `added to ${m.title.split(' - ')[0]}` : 'removed from their milestone');
  };

  const setPriority = (p: { key: string; label: string }) => {
    const bodies = new Map<number, Body>(), prev = new Map<number, Body>();
    for (const it of issues) if (it.priority !== p.key) { bodies.set(it.number, { priority: p.key }); prev.set(it.number, { priority: it.priority }); }
    void apply(bodies, prev, `set to ${p.label} priority`);
  };

  const copyIds = async () => {
    setMenu(null);
    const text = issues.map((it) => issueKeyOf(it.number)).join(', ');
    try { await navigator.clipboard.writeText(text); toast.success(`Copied ${text}`); }
    catch { toast.error('Could not copy'); }
  };

  const subscribeAll = async () => {
    setMenu(null);
    setBusy(true);
    let ok = 0;
    await Promise.all(issues.map(async (it) => {
      try { await apiFetch(`/repos/${owner}/${repo}/issues/${it.number}/subscribers`, { method: 'POST', body: JSON.stringify({}) }); ok++; } catch { /* reported below */ }
    }));
    setBusy(false);
    if (ok) toast.success(`Subscribed to ${ok} issue${ok === 1 ? '' : 's'}`);
    if (ok < n) toast.error(`Could not subscribe to ${n - ok} issue${n - ok === 1 ? '' : 's'}`);
  };

  const removeAll = async () => {
    setMenu(null);
    const keys = issues.map((it) => issueKeyOf(it.number));
    const ok = await dialogs.confirm({
      title: `Delete ${n} issue${n === 1 ? '' : 's'}?`,
      description: `${keys.join(', ')} — with their comments and activity. Sub-issues stay and lose their parent. This can't be undone.`,
      confirmText: `Delete ${n} issue${n === 1 ? '' : 's'}`,
      destructive: true,
    });
    if (!ok) return;
    setBusy(true);
    const gone: number[] = [], failed: number[] = [];
    await Promise.all(issues.map(async (it) => {
      try { await apiFetch(`/repos/${owner}/${repo}/issues/${it.number}`, { method: 'DELETE' }); gone.push(it.number); }
      catch { failed.push(it.number); }
    }));
    setBusy(false);
    if (gone.length) { onDeleted(gone); toast.success(`Deleted ${gone.length} issue${gone.length === 1 ? '' : 's'}`); }
    if (failed.length) toast.error(`Could not delete ${failed.map(issueKeyOf).join(', ')}`);
  };

  const statusCounts = useMemo(() => {
    const m = new Map<string, number>();
    for (const it of issues) m.set(it.statusKey, (m.get(it.statusKey) ?? 0) + 1);
    return m;
  }, [issues]);
  const meMember = members.find((m) => m.username === me) ?? null;
  const open = (m: Menu) => (o: boolean) => setMenu(o ? m : null);
  const content = 'w-[230px]';

  return (
    <>
      <div
        role="toolbar"
        aria-label={`${n} selected issue${n === 1 ? '' : 's'}`}
        className={cn(
          'absolute bottom-5 left-1/2 z-30 flex -translate-x-1/2 items-center gap-0.5 rounded-[11px] bg-[#1f2128] p-[5px] text-zinc-100',
          'shadow-[0_10px_30px_rgba(0,0,0,.25)] ring-1 ring-white/10 dark:bg-[#2a2c33]',
          busy && 'pointer-events-none opacity-80',
        )}
      >
        <span className="flex items-center gap-2 whitespace-nowrap pl-2.5 pr-1 text-[12.5px] font-medium tabular-nums" aria-live="polite">
          {n} selected
          <button type="button" onClick={onClear} aria-label="Clear selection (Esc)" title="Clear selection (Esc)"
            className="grid h-5 w-5 place-items-center rounded-[5px] text-zinc-400 outline-none hover:bg-white/10 hover:text-zinc-100 focus-visible:ring-2 focus-visible:ring-white/40">
            <X className="h-3.5 w-3.5" />
          </button>
        </span>
        <span aria-hidden className="mx-1 h-[18px] w-px bg-white/15" />

        <DropdownMenu open={menu === 'status'} onOpenChange={open('status')}>
          <DropdownMenuTrigger className={trigger}>
            {statusIcon(issues[0]?.statusKey ?? statuses[0]?.key ?? 'todo', 'h-3.5 w-3.5')}Status<span className={kbd}>S</span>
          </DropdownMenuTrigger>
          <DropdownMenuContent side="top" align="start" sideOffset={10} className={content}>
            <DropdownMenuLabel className="text-[12px] font-normal text-muted-foreground">Change status of {n} issue{n === 1 ? '' : 's'}…</DropdownMenuLabel>
            <DropdownMenuSeparator />
            {statuses.filter((s) => !s.hidden).map((s) => (
              <DropdownMenuItem key={s.key} className="cursor-pointer gap-2" onSelect={() => setStatus(s.key)}>
                {statusIcon(s.key, 'h-4 w-4')}
                <span className="flex-1">{s.label}</span>
                {statusCounts.get(s.key) ? <span className="text-[11.5px] tabular-nums text-muted-foreground">{statusCounts.get(s.key)}</span> : null}
              </DropdownMenuItem>
            ))}
          </DropdownMenuContent>
        </DropdownMenu>

        <DropdownMenu open={menu === 'assignee'} onOpenChange={open('assignee')}>
          <DropdownMenuTrigger className={trigger}>
            <UserRound className="h-3.5 w-3.5 text-zinc-400" />Assignee<span className={kbd}>A</span>
          </DropdownMenuTrigger>
          <DropdownMenuContent side="top" align="start" sideOffset={10} className={cn(content, 'max-h-80 overflow-y-auto')}>
            <DropdownMenuLabel className="text-[12px] font-normal text-muted-foreground">Assign {n} issue{n === 1 ? '' : 's'} to…</DropdownMenuLabel>
            <DropdownMenuSeparator />
            <DropdownMenuItem className="cursor-pointer gap-2" onSelect={() => setAssignee(null)}>
              <UserCircle2 className="h-4 w-4 text-muted-foreground" />No assignee
            </DropdownMenuItem>
            {members.map((m) => {
              const all = issues.every((it) => it.assignees.some((a) => a.username === m.username));
              return (
                <DropdownMenuItem key={m.id} className="cursor-pointer gap-2" onSelect={() => setAssignee(m)}>
                  <span className="grid h-5 w-5 place-items-center rounded-full bg-primary/15 text-[9px] font-semibold uppercase text-primary">{m.username.slice(0, 2)}</span>
                  <span className="flex-1 truncate">{m.username}{m.username === me ? ' (you)' : ''}</span>
                  {all && <Check className="h-4 w-4 text-primary" />}
                </DropdownMenuItem>
              );
            })}
          </DropdownMenuContent>
        </DropdownMenu>

        <DropdownMenu open={menu === 'labels'} onOpenChange={open('labels')}>
          <DropdownMenuTrigger className={trigger}>
            <Tag className="h-3.5 w-3.5 text-zinc-400" />Labels<span className={kbd}>L</span>
          </DropdownMenuTrigger>
          <DropdownMenuContent side="top" align="start" sideOffset={10} className={cn(content, 'max-h-80 overflow-y-auto')}>
            <DropdownMenuLabel className="text-[12px] font-normal text-muted-foreground">Add or remove a label…</DropdownMenuLabel>
            <DropdownMenuSeparator />
            {labels.length === 0 && <DropdownMenuItem disabled>No labels in this project</DropdownMenuItem>}
            {labels.map((l) => {
              const st = labelState(l.id);
              return (
                <DropdownMenuItem key={l.id} className="cursor-pointer gap-2" onSelect={() => toggleLabel(l)}>
                  <span className="h-2.5 w-2.5 shrink-0 rounded-full" style={{ background: l.color }} />
                  <span className="flex-1 truncate">{l.name}</span>
                  {st === 'all' && <Check className="h-4 w-4 text-primary" />}
                  {st === 'some' && <Minus className="h-4 w-4 text-muted-foreground" aria-label="On some" />}
                </DropdownMenuItem>
              );
            })}
          </DropdownMenuContent>
        </DropdownMenu>

        <DropdownMenu open={menu === 'milestone'} onOpenChange={open('milestone')}>
          <DropdownMenuTrigger className={trigger}>
            <Target className="h-3.5 w-3.5 text-zinc-400" />Milestone
          </DropdownMenuTrigger>
          <DropdownMenuContent side="top" align="start" sideOffset={10} className={cn(content, 'max-h-80 overflow-y-auto')}>
            <DropdownMenuLabel className="text-[12px] font-normal text-muted-foreground">Set milestone…</DropdownMenuLabel>
            <DropdownMenuSeparator />
            <DropdownMenuItem className="cursor-pointer gap-2" onSelect={() => setMilestone(null)}>
              <Target className="h-4 w-4 text-muted-foreground" />No milestone
            </DropdownMenuItem>
            {milestones.map((m) => (
              <DropdownMenuItem key={m.id} className="cursor-pointer gap-2" onSelect={() => setMilestone(m)}>
                <Target className="h-4 w-4 text-muted-foreground" />
                <span className="flex-1 truncate">{m.title}</span>
                {issues.every((it) => it.milestoneId === m.id) && <Check className="h-4 w-4 text-primary" />}
              </DropdownMenuItem>
            ))}
          </DropdownMenuContent>
        </DropdownMenu>

        <DropdownMenu open={menu === 'priority'} onOpenChange={open('priority')}>
          <DropdownMenuTrigger className={trigger}>
            <Signal aria-hidden className="h-3.5 w-3.5 text-zinc-400" />Priority
          </DropdownMenuTrigger>
          <DropdownMenuContent side="top" align="start" sideOffset={10} className={content}>
            <DropdownMenuLabel className="text-[12px] font-normal text-muted-foreground">Set priority…</DropdownMenuLabel>
            <DropdownMenuSeparator />
            {PRIORITIES.map((p) => (
              <DropdownMenuItem key={p.key} className="cursor-pointer gap-2" onSelect={() => setPriority(p)}>
                <PriorityBars priority={p.key} className="h-4 w-4" />
                <span className="flex-1">{p.label}</span>
                {issues.every((it) => it.priority === p.key) && <Check className="h-4 w-4 text-primary" />}
              </DropdownMenuItem>
            ))}
          </DropdownMenuContent>
        </DropdownMenu>

        <span aria-hidden className="mx-1 h-[18px] w-px bg-white/15" />
        <DropdownMenu open={menu === 'more'} onOpenChange={open('more')}>
          <DropdownMenuTrigger className={cn(trigger, 'px-2')} aria-label="More actions">
            <MoreHorizontal className="h-4 w-4" />
          </DropdownMenuTrigger>
          <DropdownMenuContent side="top" align="end" sideOffset={10} className="w-[210px]">
            <DropdownMenuItem className="cursor-pointer gap-2" onSelect={() => void copyIds()}>
              <Copy className="h-4 w-4 text-muted-foreground" />Copy IDs
            </DropdownMenuItem>
            {meMember && (
              <DropdownMenuItem className="cursor-pointer gap-2" onSelect={() => setAssignee(meMember)}>
                <UserRound className="h-4 w-4 text-muted-foreground" />Assign to me
              </DropdownMenuItem>
            )}
            <DropdownMenuItem className="cursor-pointer gap-2" onSelect={() => void subscribeAll()}>
              <Bell className="h-4 w-4 text-muted-foreground" />Subscribe
            </DropdownMenuItem>
            <DropdownMenuSeparator />
            <DropdownMenuItem className="cursor-pointer gap-2 text-destructive focus:text-destructive" onSelect={() => void removeAll()}>
              <Trash2 className="h-4 w-4" />Delete {n} issue{n === 1 ? '' : 's'}
            </DropdownMenuItem>
          </DropdownMenuContent>
        </DropdownMenu>
      </div>
      {dialogs.node}
    </>
  );
}
