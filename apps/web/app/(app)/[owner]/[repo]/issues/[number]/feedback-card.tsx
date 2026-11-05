'use client';

/*
 * Feedback (docs/agent-loop-plan.md, step 5 — option A, its own card under Definition of done): each
 * review remark as an item with what it's about (a build, an acceptance criterion, a file and line, or the
 * issue in general), how much it matters, and where it stands — "addressed in round 2 by coder-agent ·
 * a1b2c3d". People add feedback here and can mark an item addressed / won't fix, reopen it, or change its
 * severity; agents get the open items from get_feedback and address them. An open blocker keeps the issue
 * from done (it shows in Definition of done).
 */

import { useCallback, useEffect, useId, useRef, useState } from 'react';
import { toast } from 'sonner';
import { Ban, CheckCircle2, CircleDot, FileCode, ListChecks, Loader2, MessageSquare, MoreHorizontal, Plus, RotateCcw, Smartphone } from 'lucide-react';
import { apiFetch } from '@/lib/use-api';
import { cn } from '@/lib/utils';
import {
  DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuLabel, DropdownMenuSeparator, DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu';
import { ago } from './types';

type Severity = 'blocker' | 'should' | 'nit';
type Status = 'open' | 'addressed' | 'wont_fix' | 'needs_more';

export interface FeedbackItemView {
  id: string;
  body: string;
  severity: Severity;
  status: Status;
  status_label: string;
  resolved: boolean;
  about: { kind: 'artifact' | 'ac' | 'file' | 'general'; text: string; artifact_id?: string; ac_ref?: string; file?: string; line?: number };
  author: { username: string; type: 'human' | 'agent' } | null;
  round: number | null;
  addressed_in_round: number | null;
  addressed_by: { username: string; type: 'human' | 'agent' } | null;
  addressed_at: string | null;
  resolved_by: { commit?: string; pr?: number; artifact_id?: string; note?: string; reopen_note?: string } | null;
  created_at: string | null;
}
interface Summary { total: number; addressed: number; open: number; blockers_open: number; text: string }
interface FeedbackList {
  items: FeedbackItemView[];
  summary: Summary;
  about_options: { builds: { id: string; text: string }[]; criteria: { id: string; ref: string | null; text: string }[] };
}

const SEV_TONE: Record<Severity, string> = {
  blocker: 'bg-red-50 text-red-800 ring-red-200 dark:bg-red-950/50 dark:text-red-300 dark:ring-red-900',
  should: 'bg-amber-50 text-amber-900 ring-amber-200 dark:bg-amber-950/40 dark:text-amber-300 dark:ring-amber-900',
  nit: 'bg-muted text-foreground/75 ring-border',
};
const STATUS_TONE: Record<Status, string> = {
  open: 'text-foreground/80',
  needs_more: 'text-amber-800 dark:text-amber-300',
  addressed: 'text-emerald-800 dark:text-emerald-300',
  wont_fix: 'text-muted-foreground',
};
const STATUS_ICON = { open: CircleDot, needs_more: RotateCcw, addressed: CheckCircle2, wont_fix: Ban } as const;
const ABOUT_ICON = { artifact: Smartphone, ac: ListChecks, file: FileCode, general: MessageSquare } as const;

/** "charlie · round 1 · addressed in round 2 by coder-agent · a1b2c3d" */
function metaLine(it: FeedbackItemView) {
  const parts: React.ReactNode[] = [it.author?.username ?? 'someone'];
  if (it.round) parts.push(`round ${it.round}`);
  const rb = it.resolved_by ?? {};
  if (it.status === 'addressed') {
    let s = 'addressed';
    if (it.addressed_in_round && it.addressed_in_round !== it.round) s += ` in round ${it.addressed_in_round}`;
    if (it.addressed_by) s += ` by ${it.addressed_by.username}`;
    parts.push(s);
    if (rb.commit) parts.push(<span key="c" className="font-mono text-[11.5px]">{rb.commit.slice(0, 7)}</span>);
    if (rb.pr) parts.push(`PR #${rb.pr}`);
    if (rb.note) parts.push(<q key="n">{rb.note}</q>);
  } else if (it.status === 'wont_fix') {
    parts.push(rb.note ? <span key="w">{it.addressed_by?.username ?? 'won’t fix'}: <q>{rb.note}</q></span> : `won’t fix${it.addressed_by ? `, said ${it.addressed_by.username}` : ''}`);
  } else {
    parts.push(ago(it.created_at));
    if (it.status === 'needs_more' && rb.reopen_note) parts.push(<span key="r">reopened: <q>{rb.reopen_note}</q></span>);
  }
  return parts.flatMap((p, i) => (i ? [' · ', p] : [p]));
}

export function FeedbackCard({ owner, repo, issueNumber, onChanged, closed }: {
  owner: string; repo: string; issueNumber: number;
  /** Feedback moves the Definition of done (open blockers) — reload it after a change. */
  onChanged?: () => void;
  closed?: boolean;
}) {
  const base = `/repos/${owner}/${repo}/issues/${issueNumber}/feedback-items`;
  const [data, setData] = useState<FeedbackList | null>(null);
  const [adding, setAdding] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);
  const addBtn = useRef<HTMLButtonElement>(null);
  const headingId = useId();

  const load = useCallback(() => apiFetch<FeedbackList>(base).then(setData).catch(() => {}), [base]);
  useEffect(() => {
    setData(null);
    void load();
    const t = setInterval(() => {
      if (typeof document === 'undefined' || document.visibilityState === 'visible') void load();
    }, 15000);
    return () => clearInterval(t);
  }, [load]);

  const act = async (id: string, path: string, method: 'POST' | 'PATCH', body: object, done: string) => {
    setBusy(id);
    try {
      await apiFetch(`${base}${path}`, { method, body: JSON.stringify(body) });
      await load();
      onChanged?.();
      toast.success(done);
    } catch (e: any) {
      toast.error(e?.message || 'Could not update the feedback');
    } finally { setBusy(null); }
  };

  if (!data) return null;
  if (closed && data.items.length === 0) return null;
  const { items, summary } = data;

  return (
    <section aria-labelledby={headingId} className="overflow-hidden rounded-xl border bg-card">
      <div className="flex flex-wrap items-center gap-x-2 gap-y-1 px-4 py-2.5">
        <h2 id={headingId} className="text-[13px] font-semibold">Feedback</h2>
        <span className="text-[12.5px] text-muted-foreground">
          {summary.total === 0 ? 'Nothing to change yet' : `${summary.addressed} of ${summary.total} addressed`}
          {summary.blockers_open > 0 && (
            <> · <span className="font-semibold text-red-700 dark:text-red-400">{summary.blockers_open} blocker{summary.blockers_open === 1 ? '' : 's'} open</span></>
          )}
        </span>
        {!closed && !adding && (
          <button ref={addBtn} type="button" onClick={() => setAdding(true)}
            className="ml-auto inline-flex h-7 items-center gap-1.5 rounded-md border bg-background px-2.5 text-[12.5px] font-medium outline-none hover:bg-muted focus-visible:ring-2 focus-visible:ring-ring">
            <Plus aria-hidden className="h-3.5 w-3.5" /> Add feedback
          </button>
        )}
      </div>

      {items.length > 0 && (
        <ul aria-label="Feedback items" className="divide-y border-t">
          {items.map((it) => {
            const AboutIcon = ABOUT_ICON[it.about.kind] ?? MessageSquare;
            const StatusIcon = STATUS_ICON[it.status];
            return (
              <li key={it.id} className="flex items-start gap-3 px-4 py-2.5">
                <span className={cn('mt-px inline-flex h-5 w-[58px] shrink-0 items-center justify-center rounded text-[10.5px] font-bold tracking-wide ring-1 ring-inset', SEV_TONE[it.severity])}>
                  {it.severity.toUpperCase()}
                </span>
                <div className="min-w-0 flex-1">
                  <div className="flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1">
                    <span className={cn('text-[13px]', it.resolved ? 'text-foreground/80' : 'font-medium')}>{it.body}</span>
                    <span className="inline-flex h-5 shrink-0 items-center gap-1 rounded-md bg-muted px-1.5 text-[11px] text-foreground/80">
                      <AboutIcon aria-hidden className="h-3 w-3" />
                      <span className="sr-only">About: </span>{it.about.kind === 'file' ? <span className="font-mono">{it.about.text}</span> : it.about.text}
                    </span>
                  </div>
                  <p className="mt-0.5 text-[12px] leading-[17px] text-muted-foreground">{metaLine(it)}</p>
                </div>
                <span className={cn('mt-0.5 inline-flex shrink-0 items-center gap-1 text-[12px] font-medium', STATUS_TONE[it.status])}>
                  <StatusIcon aria-hidden className="h-3.5 w-3.5" />{it.status_label}
                </span>
                {!closed && (
                  <DropdownMenu>
                    <DropdownMenuTrigger asChild>
                      <button type="button" aria-label={`Change feedback: ${it.body.slice(0, 60)}`} disabled={busy === it.id}
                        className="-mr-1 grid h-7 w-7 shrink-0 place-items-center rounded-md text-muted-foreground outline-none hover:bg-muted hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-60">
                        {busy === it.id ? <Loader2 aria-hidden className="h-3.5 w-3.5 animate-spin" /> : <MoreHorizontal aria-hidden className="h-4 w-4" />}
                      </button>
                    </DropdownMenuTrigger>
                    <DropdownMenuContent align="end" className="w-48">
                      {it.resolved ? (
                        <DropdownMenuItem onSelect={() => act(it.id, `/${it.id}`, 'PATCH', { status: 'open' }, 'Reopened — it needs more')}>
                          <RotateCcw aria-hidden className="mr-2 h-3.5 w-3.5" />Reopen
                        </DropdownMenuItem>
                      ) : (
                        <>
                          <DropdownMenuItem onSelect={() => act(it.id, `/${it.id}/address`, 'POST', { status: 'addressed' }, 'Marked addressed')}>
                            <CheckCircle2 aria-hidden className="mr-2 h-3.5 w-3.5" />Mark addressed
                          </DropdownMenuItem>
                          <DropdownMenuItem onSelect={() => act(it.id, `/${it.id}/address`, 'POST', { status: 'wont_fix' }, 'Marked won’t fix')}>
                            <Ban aria-hidden className="mr-2 h-3.5 w-3.5" />Won’t fix
                          </DropdownMenuItem>
                        </>
                      )}
                      <DropdownMenuSeparator />
                      <DropdownMenuLabel className="text-[11px] font-medium text-muted-foreground">Severity</DropdownMenuLabel>
                      {(['blocker', 'should', 'nit'] as Severity[]).filter((s) => s !== it.severity).map((s) => (
                        <DropdownMenuItem key={s} onSelect={() => act(it.id, `/${it.id}`, 'PATCH', { severity: s }, `Now a ${s}`)}>
                          Make it {s === 'should' ? 'a should' : `a ${s}`}
                        </DropdownMenuItem>
                      ))}
                    </DropdownMenuContent>
                  </DropdownMenu>
                )}
              </li>
            );
          })}
        </ul>
      )}

      {adding && (
        <AddFeedback base={base} options={data.about_options}
          onDone={async (added) => {
            setAdding(false);
            if (added) { await load(); onChanged?.(); }
            requestAnimationFrame(() => addBtn.current?.focus());
          }} />
      )}
    </section>
  );
}

function AddFeedback({ base, options, onDone }: {
  base: string; options: FeedbackList['about_options']; onDone: (added: boolean) => void;
}) {
  const [severity, setSeverity] = useState<Severity>('should');
  const [about, setAbout] = useState('general');
  const [body, setBody] = useState('');
  const [saving, setSaving] = useState(false);
  const ids = useId();
  const text = useRef<HTMLTextAreaElement>(null);
  useEffect(() => { text.current?.focus(); }, []);

  const submit = async () => {
    if (!body.trim() || saving) return;
    setSaving(true);
    const [kind, id] = about.split(':');
    try {
      await apiFetch(base, {
        method: 'POST',
        body: JSON.stringify({ body: body.trim(), severity, ...(kind === 'build' ? { artifact_id: id } : kind === 'ac' ? { ac: id } : {}) }),
      });
      toast.success('Feedback added');
      onDone(true);
    } catch (e: any) {
      toast.error(e?.message || 'Could not add the feedback');
      setSaving(false);
    }
  };

  const field = 'h-8 rounded-md border bg-background px-2 text-[12.5px] outline-none focus-visible:ring-2 focus-visible:ring-ring';
  return (
    <form onSubmit={(e) => { e.preventDefault(); void submit(); }} className="space-y-2 border-t bg-muted/30 px-4 py-3"
      onKeyDown={(e) => { if (e.key === 'Escape') { e.preventDefault(); onDone(false); } }}>
      <div className="flex flex-wrap items-center gap-2">
        <label htmlFor={`${ids}-sev`} className="sr-only">Severity</label>
        <select id={`${ids}-sev`} value={severity} onChange={(e) => setSeverity(e.target.value as Severity)} className={field}>
          <option value="blocker">Blocker — must change before done</option>
          <option value="should">Should — expected to change</option>
          <option value="nit">Nit — small, optional</option>
        </select>
        <label htmlFor={`${ids}-about`} className="sr-only">About</label>
        <select id={`${ids}-about`} value={about} onChange={(e) => setAbout(e.target.value)} className={cn(field, 'max-w-[260px]')}>
          <option value="general">About: the issue in general</option>
          {options.builds.length > 0 && (
            <optgroup label="A build">
              {options.builds.map((b) => <option key={b.id} value={`build:${b.id}`}>About: {b.text}</option>)}
            </optgroup>
          )}
          {options.criteria.length > 0 && (
            <optgroup label="An acceptance criterion">
              {options.criteria.map((c) => <option key={c.id} value={`ac:${c.id}`}>About: {c.ref ? `${c.ref} · ` : ''}{c.text}</option>)}
            </optgroup>
          )}
        </select>
      </div>
      <label htmlFor={`${ids}-body`} className="sr-only">What should change?</label>
      <textarea id={`${ids}-body`} ref={text} value={body} onChange={(e) => setBody(e.target.value)} rows={2} maxLength={8000}
        placeholder="What should change?" aria-describedby={`${ids}-hint`}
        onKeyDown={(e) => { if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) { e.preventDefault(); void submit(); } }}
        className="block w-full resize-y rounded-md border bg-background px-2.5 py-1.5 text-[13px] outline-none placeholder:text-muted-foreground focus-visible:ring-2 focus-visible:ring-ring" />
      <div className="flex items-center gap-2">
        <span id={`${ids}-hint`} className="text-[11.5px] text-muted-foreground">Whoever works the issue gets it as an item to address. ⌘/Ctrl+Enter adds it.</span>
        <button type="button" onClick={() => onDone(false)}
          className="ml-auto h-7 rounded-md px-2.5 text-[12.5px] font-medium text-foreground/80 outline-none hover:bg-muted focus-visible:ring-2 focus-visible:ring-ring">Cancel</button>
        <button type="submit" disabled={!body.trim() || saving}
          className="inline-flex h-7 items-center gap-1.5 rounded-md bg-primary px-3 text-[12.5px] font-medium text-primary-foreground outline-none hover:bg-primary/90 focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-1 disabled:opacity-60">
          {saving && <Loader2 aria-hidden className="h-3.5 w-3.5 animate-spin" />}Add
        </button>
      </div>
    </form>
  );
}
