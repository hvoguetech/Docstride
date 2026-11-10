'use client';

/*
 * Feedback (docs/agent-loop-plan.md, step 5 — option A, its own card under Definition of done): each
 * review remark as an item with what it's about (a build, an acceptance criterion, a file and line, or the
 * issue in general), how much it matters, and where it stands — "addressed in round 2 by coder-agent ·
 * a1b2c3d". People add feedback here and can mark an item addressed / won't fix, reopen it, or change its
 * type; agents get the open items from get_feedback and address them. A note's type is one of the workspace's
 * feedback types (Blocker / Should / Nit by default; Settings › Feedback types adds more) and decides what it
 * does: whether it sends the work back, keeps the issue from done, or only a person can drop it.
 *
 * A note can carry up to 5 files (a .md brief, a screenshot, a log…), attached while writing it. They show as
 * chips under the note; the person who wrote an open note can take one off. Agents read .md / .txt files inline
 * and get the other files as links (get_feedback).
 */

import { useCallback, useEffect, useId, useRef, useState } from 'react';
import { toast } from 'sonner';
import { Ban, CheckCircle2, CircleDot, FileCode, FileDown, FileText, ListChecks, Loader2, MessageSquare, MoreHorizontal, Plus, RotateCcw, Smartphone, X } from 'lucide-react';
import { apiFetch } from '@/lib/use-api';
import { cn } from '@/lib/utils';
import {
  DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuLabel, DropdownMenuSeparator, DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu';
import { AttachmentUploader, type UploadedAttachment } from '@/components/attachments/attachment-uploader';
import { behaviourSummary, typeTone, type FeedbackType } from '@/lib/feedback-types';
import { ago } from './types';

type Status = 'open' | 'addressed' | 'wont_fix' | 'needs_more';

/** A file attached to a note (the most a note takes — keep in step with MAX_ATTACHMENTS in the API). */
const MAX_FILES = 5;
export interface FeedbackFile {
  id: string;
  filename: string;
  content_type?: string | null;
  size?: number | null;
  is_image: boolean;
  url: string;
}

export interface FeedbackItemView {
  id: string;
  body: string;
  /** The key of the note's type. */
  severity: string;
  /** What the type is called and does now (a rename or a change in behaviour reads straight away). */
  type?: { key: string; label: string; color: string; sends_back: boolean; blocks_closing: boolean; person_only_drop: boolean };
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
  /** Files attached to the note. */
  attachments?: FeedbackFile[];
  /** Is the person looking at this the note's author, and is it still open — can they take a file off? */
  can_remove_files?: boolean;
}
interface Summary { total: number; addressed: number; open: number; blockers_open: number; text: string }
interface FeedbackList {
  items: FeedbackItemView[];
  summary: Summary;
  about_options: { builds: { id: string; text: string }[]; criteria: { id: string; ref: string | null; text: string }[] };
  /** The workspace's visible types, in order — what the Add feedback form and the change menu offer. */
  types?: FeedbackType[];
  /** Would a note of a sending-back type send the work back right now (the round is waiting for review)? */
  can_send_back?: boolean;
}

/** The built-ins, for an older API that doesn't send the list. */
const FALLBACK_TYPES: FeedbackType[] = [
  { key: 'blocker', label: 'Blocker', color: 'red', sends_back: true, blocks_closing: true, person_only_drop: true },
  { key: 'should', label: 'Should', color: 'amber', sends_back: false, blocks_closing: false, person_only_drop: false },
  { key: 'nit', label: 'Nit', color: 'grey', sends_back: false, blocks_closing: false, person_only_drop: false },
];
const STATUS_TONE: Record<Status, string> = {
  open: 'text-foreground/80',
  needs_more: 'text-amber-800 dark:text-amber-300',
  addressed: 'text-emerald-800 dark:text-emerald-300',
  wont_fix: 'text-muted-foreground',
};
const STATUS_ICON = { open: CircleDot, needs_more: RotateCcw, addressed: CheckCircle2, wont_fix: Ban } as const;
const ABOUT_ICON = { artifact: Smartphone, ac: ListChecks, file: FileCode, general: MessageSquare } as const;

function prettySize(bytes?: number | null): string {
  if (!bytes) return '';
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${Math.max(1, Math.round(bytes / 1024))} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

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

  const act = async (id: string, path: string, method: 'POST' | 'PATCH' | 'DELETE', body: object | null, done: string) => {
    setBusy(id);
    try {
      await apiFetch(`${base}${path}`, body === null ? { method } : { method, body: JSON.stringify(body) });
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
  const types = data.types?.length ? data.types : FALLBACK_TYPES;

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
                <span title={it.type ? behaviourSummary(it.type) : undefined}
                  className={cn('mt-px inline-flex h-5 min-w-[58px] max-w-[132px] shrink-0 items-center justify-center truncate rounded px-1.5 text-[10.5px] font-bold tracking-wide ring-1 ring-inset', typeTone(it.type?.color))}>
                  {(it.type?.label ?? it.severity).toUpperCase()}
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
                  {!!it.attachments?.length && (
                    <ul aria-label="Attached files" className="mt-1.5 flex flex-wrap gap-1.5">
                      {it.attachments.map((f) => (
                        <li key={f.id} className="inline-flex max-w-full items-center rounded border bg-muted text-[12px]">
                          <a href={f.url} target="_blank" rel="noreferrer" title={f.filename}
                            className="inline-flex min-w-0 items-center gap-1.5 rounded px-2 py-0.5 outline-none hover:bg-accent focus-visible:ring-2 focus-visible:ring-ring">
                            {/\.(md|markdown|txt)$/i.test(f.filename)
                              ? <FileText aria-hidden className="h-3.5 w-3.5 shrink-0" />
                              : <FileDown aria-hidden className="h-3.5 w-3.5 shrink-0" />}
                            <span className="max-w-[16rem] truncate">{f.filename}</span>
                            {!!f.size && <span className="shrink-0 text-muted-foreground">{prettySize(f.size)}</span>}
                          </a>
                          {it.can_remove_files && !closed && (
                            <button type="button" aria-label={`Remove ${f.filename}`} disabled={busy === it.id}
                              onClick={() => act(it.id, `/${it.id}/attachments/${f.id}`, 'DELETE', null, 'File removed from the note')}
                              className="mr-0.5 grid h-5 w-5 shrink-0 place-items-center rounded text-muted-foreground outline-none hover:bg-background hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-60">
                              <X aria-hidden className="h-3 w-3" />
                            </button>
                          )}
                        </li>
                      ))}
                    </ul>
                  )}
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
                      <DropdownMenuLabel className="text-[11px] font-medium text-muted-foreground">Type</DropdownMenuLabel>
                      {types.filter((t) => t.key !== it.severity).map((t) => (
                        <DropdownMenuItem key={t.key} onSelect={() => act(it.id, `/${it.id}`, 'PATCH', { severity: t.key }, `Now ${t.label}`)}>
                          Change to {t.label}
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
        <AddFeedback base={base} owner={owner} repo={repo} options={data.about_options} types={types} canSendBack={!!data.can_send_back}
          onDone={async (added) => {
            setAdding(false);
            if (added) { await load(); onChanged?.(); }
            requestAnimationFrame(() => addBtn.current?.focus());
          }} />
      )}
    </section>
  );
}

function AddFeedback({ base, owner, repo, options, types, canSendBack, onDone }: {
  base: string; owner: string; repo: string; options: FeedbackList['about_options']; types: FeedbackType[]; canSendBack: boolean;
  onDone: (added: boolean) => void;
}) {
  const [severity, setSeverity] = useState<string>(() => (types.some((t) => t.key === 'should') ? 'should' : types[0]?.key ?? 'should'));
  const chosen = types.find((t) => t.key === severity);
  // A person's note of a sending-back type, given while the round waits for review, sends the work back.
  const willSendBack = !!chosen?.sends_back && canSendBack;
  const [about, setAbout] = useState('general');
  const [body, setBody] = useState('');
  const [saving, setSaving] = useState(false);
  const [files, setFiles] = useState<UploadedAttachment[]>([]);
  const [uploading, setUploading] = useState(false);
  const ids = useId();
  const text = useRef<HTMLTextAreaElement>(null);
  useEffect(() => { text.current?.focus(); }, []);

  const submit = async () => {
    if (!body.trim() || saving || uploading) return;
    setSaving(true);
    const [kind, id] = about.split(':');
    try {
      const res = await apiFetch<{ sent_back?: number | null }>(base, {
        method: 'POST',
        body: JSON.stringify({
          body: body.trim(), severity,
          ...(kind === 'build' ? { artifact_id: id } : kind === 'ac' ? { ac: id } : {}),
          ...(files.length ? { attachment_ids: files.map((f) => f.id) } : {}),
        }),
      });
      toast.success(res?.sent_back ? `Feedback added — sent back for round ${res.sent_back}` : 'Feedback added');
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
        <label htmlFor={`${ids}-sev`} className="sr-only">Type of feedback</label>
        <select id={`${ids}-sev`} value={severity} onChange={(e) => setSeverity(e.target.value)} className={cn(field, 'max-w-[320px]')}>
          {types.map((t) => <option key={t.key} value={t.key}>{t.label} — {behaviourSummary(t, false)}</option>)}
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
      <AttachmentUploader owner={owner} repo={repo} filesOnly maxFiles={MAX_FILES} value={files} onChange={setFiles}
        onUploadingChange={setUploading} />
      <div className="flex items-center gap-2">
        <span id={`${ids}-hint`} className="text-[11.5px] text-muted-foreground">
          {willSendBack
            ? 'This sends the work back to the agent and opens the next round.'
            : chosen?.sends_back
              ? 'The work isn’t waiting for review, so this joins the round that’s running.'
              : 'Whoever works the issue gets it as an item to address.'} ⌘/Ctrl+Enter adds it.
        </span>
        <button type="button" onClick={() => onDone(false)}
          className="ml-auto h-7 rounded-md px-2.5 text-[12.5px] font-medium text-foreground/80 outline-none hover:bg-muted focus-visible:ring-2 focus-visible:ring-ring">Cancel</button>
        <button type="submit" disabled={!body.trim() || saving || uploading}
          className="inline-flex h-7 items-center gap-1.5 rounded-md bg-primary px-3 text-[12.5px] font-medium text-primary-foreground outline-none hover:bg-primary/90 focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-1 disabled:opacity-60">
          {saving && <Loader2 aria-hidden className="h-3.5 w-3.5 animate-spin" />}{willSendBack ? 'Add & send back' : 'Add'}
        </button>
      </div>
    </form>
  );
}
