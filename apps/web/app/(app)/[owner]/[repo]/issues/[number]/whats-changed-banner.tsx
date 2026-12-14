'use client';

/**
 * "What changed" — a banner at the top of an issue that tells whoever opens it, at a glance, what
 * changed since they last looked: field edits (state, title, description, labels, assignees,
 * priority…), linked documents and their versions, PRs/commits/runs, and new comments — plus any
 * linked document that has moved past the version this issue refers to.
 *
 * "Last looked" is stored server-side per user + issue (POST …/issues/{n}/view returns the previous
 * visit and records this one), so it follows the user across browsers and devices; if that call fails
 * it falls back to this browser's localStorage. On a first visit there's no baseline, so it shows the
 * latest few changes instead. The viewer's own changes are left out of the
 * since-last-visit list (they already know).
 */

import { useEffect, useMemo, useState } from 'react';
import { History, X, FileWarning, MessageSquare } from 'lucide-react';
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover';
import { cn } from '@/lib/utils';
import { useCurrentUser } from '@/lib/use-current-user';
import { apiFetch } from '@/lib/use-api';

export interface ChangeEvent {
  id: string;
  type: string;
  user: { username: string };
  summary?: string;
  createdAt: string;
}

export interface StaleDocLink {
  id: string;
  title: string;
  linkedRevisionNumber: number | null;
  currentRevisionNumber: number | null;
}

const FIRST_VISIT_COUNT = 3;

// One view-record per issue per page visit: React dev mode runs effects twice, and a second POST would
// return the FIRST call's timestamp as "previous" (hiding every change). Share the in-flight call
// briefly, then drop it so a later visit records a fresh view.
const inflight = new Map<string, Promise<string | null>>();
function recordView(viewPath: string): Promise<string | null> {
  let p = inflight.get(viewPath);
  if (!p) {
    p = apiFetch<{ previous_viewed_at: string | null }>(viewPath, { method: 'POST' }).then((r) => r?.previous_viewed_at ?? null);
    inflight.set(viewPath, p);
    setTimeout(() => inflight.delete(viewPath), 5_000);
  }
  return p;
}
const COLLAPSED_COUNT = 5;

function ago(iso: string): string {
  const s = Math.max(0, (Date.now() - new Date(iso).getTime()) / 1000);
  if (s < 60) return 'just now';
  if (s < 3600) return `${Math.floor(s / 60)}m ago`;
  if (s < 86400) return `${Math.floor(s / 3600)}h ago`;
  return `${Math.floor(s / 86400)}d ago`;
}

/** One-line description of a change (the description edit stores full before/after bodies — too long). */
function describe(e: ChangeEvent): string {
  if (e.type === 'body_changed') return 'edited the description';
  const text = e.summary || e.type.replace(/_/g, ' ');
  return text.length > 140 ? `${text.slice(0, 137)}…` : text;
}

export function WhatsChangedBanner({
  viewPath, storageKey, events, staleDocs, onUpdateDoc, variant = 'banner',
}: {
  /** 'banner' = the full card; 'pill' = a compact, colourful button (for the tools row) that opens the list. */
  variant?: 'banner' | 'pill';
  /** The issue's view endpoint, e.g. /repos/{owner}/{repo}/issues/{n}/view. */
  viewPath: string;
  /** Identifies the issue (owner/repo#number) for the localStorage fallback; the username is appended. */
  storageKey: string;
  events: ChangeEvent[];
  staleDocs: StaleDocLink[];
  onUpdateDoc: (docId: string, revisionNumber: number) => void;
}) {
  const { user } = useCurrentUser();
  const me = user?.username ?? null;
  // The baseline is read ONCE per visit (frozen), then "now" is stored for the next visit.
  const [since, setSince] = useState<string | null | undefined>(undefined);   // undefined = not read yet
  const [dismissed, setDismissed] = useState(false);
  const [expanded, setExpanded] = useState(false);
  const [open, setOpen] = useState(false);

  useEffect(() => {
    if (!me) return;
    let cancelled = false;
    recordView(viewPath)
      .then((prev) => { if (!cancelled) setSince(prev); })
      .catch(() => {
        // Server unavailable → this browser's own record.
        const key = `issue-seen:${storageKey}:${me}`;
        let prev: string | null = null;
        try { prev = window.localStorage.getItem(key); } catch { /* ignore */ }
        try { window.localStorage.setItem(key, new Date().toISOString()); } catch { /* ignore */ }
        if (!cancelled) setSince(prev);
      });
    return () => { cancelled = true; };
  }, [viewPath, storageKey, me]);

  const { mode, changes, newComments } = useMemo(() => {
    // Compare as instants — server timestamps and the stored baseline use different ISO formats.
    const t = (iso: string) => new Date(iso).getTime();
    const newestFirst = (a: ChangeEvent, b: ChangeEvent) => t(b.createdAt) - t(a.createdAt);
    // The Work card already shows the plan, questions and progress — don't repeat them here.
    const JOURNAL = new Set(['plan_updated', 'plan_step_updated', 'question_asked', 'question_answered',
      'question_resolved', 'question_follow_up', 'run_started', 'run_completed', 'progress']);
    const real = events.filter((e) => e.type !== 'created' && !JOURNAL.has(e.type));
    if (since) {
      const after = real.filter((e) => t(e.createdAt) > t(since) && e.user.username !== me && e.user.username !== 'you');
      return {
        mode: 'since' as const,
        changes: after.filter((e) => e.type !== 'comment').sort(newestFirst),
        newComments: after.filter((e) => e.type === 'comment'),
      };
    }
    const latest = real.filter((e) => e.type !== 'comment').sort(newestFirst);
    return { mode: 'latest' as const, changes: latest.slice(0, FIRST_VISIT_COUNT), newComments: [] as ChangeEvent[] };
  }, [events, since, me]);

  if (since === undefined || dismissed) return null;
  if (changes.length === 0 && newComments.length === 0 && staleDocs.length === 0) return null;

  const shown = expanded ? changes : changes.slice(0, COLLAPSED_COUNT);
  const commenters = [...new Set(newComments.map((c) => c.user.username))];

  const heading = mode === 'since' ? `What changed since you last viewed (${ago(since!)})` : 'Latest changes';
  const total = changes.length + newComments.length + staleDocs.length;

  const body = (
    <>
      <div className="mb-2 flex items-center gap-2">
        <History className="h-4 w-4 shrink-0 text-primary" />
        <span className="text-sm font-semibold">{heading}</span>
        <button type="button" onClick={() => { setDismissed(true); setOpen(false); }} title="Dismiss" aria-label="Dismiss"
          className="ml-auto rounded p-1 text-muted-foreground hover:bg-muted hover:text-foreground">
          <X className="h-3.5 w-3.5" />
        </button>
      </div>
      <ul className="space-y-1 text-sm">
        {shown.map((e) => (
          <li key={e.id} className="flex items-baseline gap-2">
            <span className="mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full bg-primary/60" />
            <span className="min-w-0 flex-1">
              <strong className="font-medium">{e.user.username}</strong>{' '}
              <span className="text-foreground/90">{describe(e)}</span>
            </span>
            <span className="shrink-0 text-xs text-muted-foreground">{ago(e.createdAt)}</span>
          </li>
        ))}
        {newComments.length > 0 && (
          <li className="flex items-baseline gap-2">
            <MessageSquare className="h-3.5 w-3.5 shrink-0 translate-y-0.5 text-primary/70" />
            <span className="min-w-0 flex-1">
              {newComments.length} new comment{newComments.length === 1 ? '' : 's'} from {commenters.join(', ')}
            </span>
          </li>
        )}
        {staleDocs.map((d) => (
          <li key={d.id} className="flex items-baseline gap-2">
            <FileWarning className="h-3.5 w-3.5 shrink-0 translate-y-0.5 text-amber-600" />
            <span className="min-w-0 flex-1">
              <strong className="font-medium">{d.title}</strong> has a newer version
              {d.currentRevisionNumber != null && <> (v{d.currentRevisionNumber})</>}
              {d.linkedRevisionNumber != null && <> — this issue refers to v{d.linkedRevisionNumber}</>}
            </span>
            {d.currentRevisionNumber != null && (
              <button type="button" onClick={() => onUpdateDoc(d.id, d.currentRevisionNumber!)}
                className="shrink-0 rounded px-1.5 text-xs font-medium text-amber-700 hover:bg-amber-500/10">
                Update
              </button>
            )}
          </li>
        ))}
      </ul>
      {changes.length > COLLAPSED_COUNT && (
        <button type="button" onClick={() => setExpanded((v) => !v)}
          className="mt-1.5 text-xs font-medium text-primary hover:underline">
          {expanded ? 'Show less' : `Show all ${changes.length} changes`}
        </button>
      )}
    </>
  );

  if (variant === 'pill') {
    const sinceAgo = mode === 'since' ? ago(since!) : null;
    const label = mode === 'since'
      ? `${total} new update${total === 1 ? '' : 's'}${sinceAgo && sinceAgo !== 'just now' ? ` · ${sinceAgo}` : ''}`
      : 'Latest changes';
    return (
      <Popover open={open} onOpenChange={setOpen}>
        <PopoverTrigger asChild>
          <button type="button" aria-label={heading} title={heading}
            className={cn(
              'group inline-flex h-8 items-center gap-1.5 rounded-full px-3 text-[12.5px] font-semibold text-white shadow-sm outline-none transition',
              'bg-gradient-to-r from-violet-500 via-fuchsia-500 to-pink-500 hover:brightness-110 focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2',
            )}>
            <span className="relative flex h-2 w-2">
              <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-white/70" />
              <span className="relative inline-flex h-2 w-2 rounded-full bg-white" />
            </span>
            <History aria-hidden className="h-3.5 w-3.5" />
            {label}
          </button>
        </PopoverTrigger>
        <PopoverContent align="end" className="w-[26rem] max-w-[90vw] border-primary/25 px-4 py-3" role="status" aria-label="What changed">
          {body}
        </PopoverContent>
      </Popover>
    );
  }

  return (
    <div className="rounded-lg border border-primary/25 bg-primary/[0.04] px-4 py-3" role="status" aria-label="What changed">
      {body}
    </div>
  );
}
