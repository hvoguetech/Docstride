'use client';

/**
 * Builder — Resume an existing spec (Builder P7, atlas #293). Given the active project, lets the
 * user pick one of its specs and drive the rest of its lifecycle: see the plan (linked epic +
 * stories), the approval state (readiness), and — once approved (agent_ready) — dispatch a
 * coding-agent build per selected story. Already-in-development / done stories are warned but
 * still dispatchable (with a confirm). Pure composition over existing endpoints:
 *   GET  /repos/{o}/{r}/documents            → specs list (id/title/readiness)
 *   GET  /repos/{o}/{r}/documents/{id}/issues→ linked epic + stories (state/status/type)
 *   POST /runs/agent                         → launch a coding run bound to an issue
 */

import { useCallback, useEffect, useState } from 'react';
import Link from '@/components/app-link';
import { apiFetch } from '@/lib/use-api';
import { cn } from '@/lib/utils';
import { Button } from '@/components/ui/button';
import { StatusPill } from '@/components/ui/status-pill';
import { PlanPanel } from '@/app/(app)/[owner]/[repo]/docs/[docId]/plan-panel';
import {
  Loader2, LayoutGrid, CheckCircle2, AlertTriangle, Hammer, Lock, Sparkles,
} from 'lucide-react';
import { issueHref } from '@/lib/issue-key';

interface SpecSummary {
  id: string;
  title: string;
  readiness: string; // draft | in_review | agent_ready
  is_locked?: boolean;
  ac_met?: number;
  ac_total?: number;
}
interface LinkedIssue {
  number: number;
  title: string;
  state: string;  // open | closed
  status: string | null; // open | in_progress | dev_done | closed | blocked
  type: string | null;   // epic | task | ...
  parent_number: number | null;
}

const READINESS_META: Record<string, { label: string; cls: string }> = {
  draft: { label: 'Draft', cls: 'bg-muted text-muted-foreground' },
  in_review: { label: 'In review', cls: 'bg-amber-100 text-amber-800 dark:bg-amber-950/50 dark:text-amber-200' },
  agent_ready: { label: 'Approved · agent-ready', cls: 'bg-emerald-100 text-emerald-800 dark:bg-emerald-950/50 dark:text-emerald-200' },
};

// Dev status of a story → how it renders + whether building it needs a warning.
function statusMeta(s: string | null, state: string) {
  if (state === 'closed' || s === 'closed') return { label: 'closed', cls: 'text-emerald-600', warn: true, done: true };
  switch (s) {
    case 'in_progress': return { label: 'in progress', cls: 'text-blue-600', warn: true, done: false };
    case 'dev_done': return { label: 'dev done', cls: 'text-violet-600', warn: true, done: true };
    case 'blocked': return { label: 'blocked', cls: 'text-red-600', warn: false, done: false };
    default: return { label: 'open', cls: 'text-muted-foreground', warn: false, done: false };
  }
}

export function BuilderResume({
  owner,
  repo,
  docId,
  autoPlanSignal,
  onSelectSpec,
}: {
  owner: string;
  repo: string;
  // Controlled by the Builder page's shared "active spec" so the picker, the middle
  // questions, and the Decisions tab all track the same document.
  docId: string;
  // Bumped by the Builder when the chat asks to plan (/plan) → auto-launch the planner (atlas #525).
  autoPlanSignal?: number;
  onSelectSpec: (docId: string) => void;
}) {
  const base = `/repos/${owner}/${repo}`;
  const [specs, setSpecs] = useState<SpecSummary[]>([]);
  const [specsLoading, setSpecsLoading] = useState(true);
  const [issues, setIssues] = useState<LinkedIssue[] | null>(null);
  const [issuesLoading, setIssuesLoading] = useState(false);
  const [selected, setSelected] = useState<Record<number, boolean>>({});
  const [building, setBuilding] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [planning, setPlanning] = useState(false);  // in-Builder planner (embeds PlanPanel inline)

  // /plan from the chat (a bumped signal) auto-launches the planner — but only with an active spec,
  // so it decomposes a real doc rather than opening an empty panel.
  useEffect(() => {
    if (autoPlanSignal && docId) setPlanning(true);
  }, [autoPlanSignal, docId]);

  // Specs for the active project. specs-overview is the bare-array summary (id/title/readiness/
  // ac_*); /documents itself returns a {documents,total} wrapper, which is NOT what we want here.
  const loadSpecs = useCallback(() => {
    setSpecsLoading(true);
    apiFetch<SpecSummary[]>(`${base}/documents/specs-overview`)
      .then((rows) => setSpecs(Array.isArray(rows) ? rows : []))
      .catch(() => setSpecs([]))
      .finally(() => setSpecsLoading(false));
  }, [base]);
  useEffect(() => { loadSpecs(); }, [loadSpecs]);

  const loadIssues = useCallback((id: string) => {
    if (!id) { setIssues(null); return; }
    setIssuesLoading(true);
    apiFetch<LinkedIssue[]>(`${base}/documents/${id}/issues`)
      .then((rows) => {
        const arr = Array.isArray(rows) ? rows : [];
        setIssues(arr);
        // Pre-select the still-open (buildable) stories.
        const pre: Record<number, boolean> = {};
        arr.filter((i) => i.type !== 'epic').forEach((i) => {
          pre[i.number] = i.state !== 'closed' && (i.status ?? 'open') === 'open';
        });
        setSelected(pre);
      })
      .catch(() => setIssues([]))
      .finally(() => setIssuesLoading(false));
  }, [base]);

  // Load the active spec's plan whenever it changes (picker or an external select).
  useEffect(() => {
    setMsg(null); setError(null);
    loadIssues(docId);
  }, [docId, loadIssues]);

  const spec = specs.find((s) => s.id === docId);
  const readiness = spec?.readiness ?? 'draft';
  const approved = readiness === 'agent_ready';
  const epic = (issues ?? []).find((i) => i.type === 'epic') ?? null;
  const stories = (issues ?? []).filter((i) => i.type !== 'epic');
  const hasPlan = (issues ?? []).length > 0;

  const roll = stories.reduce(
    (a, s) => {
      const m = statusMeta(s.status, s.state);
      if (m.done) a.done += 1; else if (s.status === 'in_progress') a.inProgress += 1; else a.open += 1;
      return a;
    },
    { open: 0, inProgress: 0, done: 0 },
  );

  const chosen = stories.filter((s) => selected[s.number]);
  const chosenWarned = chosen.filter((s) => statusMeta(s.status, s.state).warn);

  const build = async () => {
    if (!chosen.length || building) return;
    if (chosenWarned.length > 0) {
      const ok = window.confirm(
        `${chosenWarned.length} selected story(ies) are already in progress or done. ` +
        `Building them may create duplicate or conflicting work. Build anyway?`,
      );
      if (!ok) return;
    }
    setBuilding(true); setError(null); setMsg(null);
    let started = 0;
    try {
      for (const s of chosen) {
        await apiFetch<{ run_id: string }>('/runs/agent', {
          method: 'POST',
          body: JSON.stringify({
            owner, repo,
            issue_number: s.number,
            allow_write: true,
            allow_bash: true,
            prompt:
              `Implement issue #${s.number}: "${s.title}". Follow the linked spec and its ` +
              `acceptance criteria, make the changes, and open a pull request when done.`,
          }),
        });
        started += 1;
      }
      setMsg(`Started ${started} build${started === 1 ? '' : 's'}.`);
      loadIssues(docId); // refresh statuses
    } catch (e: any) {
      setError(
        (e?.message || 'Failed to launch a build') +
        (started ? ` (${started} started before the error)` : ''),
      );
    } finally {
      setBuilding(false);
    }
  };

  return (
    <div className="space-y-4 text-sm">
      {!docId && (
        <p className="rounded-lg border border-dashed p-6 text-xs text-muted-foreground">
          Select a spec from the switcher at the top (or generate one in the chat) to see its plan and
          approval state, then build it.
        </p>
      )}

      {docId && (
        <div className="space-y-4">
          {/* Status strip */}
          <div className="flex flex-wrap items-center gap-2">
            <Link href={`/${owner}/${repo}/docs/${docId}`} className="font-medium hover:underline">
              {spec?.title}
            </Link>
            <StatusPill
              status={readiness}
              tone={readiness === 'agent_ready' ? 'ok' : readiness === 'in_review' ? 'warn' : 'muted'}
              label={READINESS_META[readiness]?.label ?? readiness}
            />
            {spec?.is_locked && <Lock className="h-3.5 w-3.5 text-muted-foreground" aria-label="locked" />}
          </div>

          {planning ? (
            <div className="space-y-2">
              <div className="flex items-center gap-1.5 text-sm font-medium">
                <Sparkles className="h-4 w-4 text-primary" /> Planning “{spec?.title || 'spec'}”
              </div>
              <PlanPanel
                owner={owner}
                repo={repo}
                docId={docId}
                active
                onLocked={loadSpecs}
                onCancel={() => setPlanning(false)}
                onExit={() => setPlanning(false)}
                onCreated={() => { loadIssues(docId); loadSpecs(); }}
              />
            </div>
          ) : issuesLoading ? (
            <div className="flex items-center gap-2 text-muted-foreground"><Loader2 className="h-4 w-4 animate-spin" /> Loading plan…</div>
          ) : !hasPlan ? (
            <div className="rounded-lg border border-dashed p-6">
              <div className="mb-1 flex items-center gap-1.5 font-medium"><LayoutGrid className="h-4 w-4" /> No plan yet</div>
              <p className="mb-3 text-xs text-muted-foreground">
                {approved
                  ? 'This spec is approved but has no epic/stories. Run the planner to decompose it.'
                  : 'Decompose this spec into an epic + user stories with the planner.'}
              </p>
              <Button size="sm" variant="secondary" onClick={() => setPlanning(true)}>
                <LayoutGrid className="mr-1 h-3.5 w-3.5" /> Run Plan
              </Button>
            </div>
          ) : (
            <div className="space-y-3">
              {/* Plan header + dev rollup */}
              <div className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
                {epic && (
                  <Link href={issueHref(owner, repo, epic.number, epic.title)} className="font-medium text-foreground hover:underline">
                    Epic #{epic.number}: {epic.title}
                  </Link>
                )}
                <span>· {stories.length} stories</span>
                {roll.inProgress > 0 && <span className="text-blue-600">· {roll.inProgress} in progress</span>}
                {roll.done > 0 && <span className="text-emerald-600">· {roll.done} done</span>}
                <Button size="sm" variant="ghost" className="ml-auto h-7 gap-1 px-2 text-xs" onClick={() => setPlanning(true)}>
                  <LayoutGrid className="h-3.5 w-3.5" /> Re-plan
                </Button>
              </div>

              {roll.inProgress > 0 && (
                <div className="flex items-start gap-2 rounded-md border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-800 dark:border-amber-900/50 dark:bg-amber-950/40 dark:text-amber-200">
                  <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                  <span>An agent has already picked up {roll.inProgress} of these stories. Building them again may duplicate or conflict with in-flight work.</span>
                </div>
              )}
              {roll.done > 0 && roll.inProgress === 0 && roll.open === 0 && (
                <div className="flex items-start gap-2 rounded-md border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs text-emerald-800 dark:border-emerald-900/50 dark:bg-emerald-950/40 dark:text-emerald-200">
                  <CheckCircle2 className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                  <span>Development is complete for every story — review the results.</span>
                </div>
              )}

              {!approved && (
                <div className="rounded-md border bg-muted/40 px-3 py-2 text-xs text-muted-foreground">
                  This spec is <span className="font-medium">{READINESS_META[readiness]?.label ?? readiness}</span> — building is unlocked once it is approved (agent-ready). Approve it from the spec.
                </div>
              )}

              {/* Story build picker */}
              <div className="divide-y divide-border rounded-lg border">
                {stories.map((s) => {
                  const m = statusMeta(s.status, s.state);
                  return (
                    <label key={s.number} className="flex cursor-pointer items-center gap-2 px-3 py-2 transition-colors hover:bg-muted/60">
                      <input
                        type="checkbox"
                        className="h-4 w-4"
                        checked={!!selected[s.number]}
                        disabled={!approved}
                        onChange={(e) => setSelected((p) => ({ ...p, [s.number]: e.target.checked }))}
                      />
                      <span className="shrink-0 font-mono text-xs text-muted-foreground">#{s.number}</span>
                      <span className="min-w-0 flex-1 truncate">{s.title}</span>
                      {m.warn && <AlertTriangle className="h-3.5 w-3.5 shrink-0 text-amber-500" />}
                      <span className={cn('shrink-0 text-[11px]', m.cls)}>{m.label}</span>
                      {m.done && (
                        <Link
                          href={issueHref(owner, repo, s.number, s.title)}
                          className="shrink-0 text-[11px] text-primary hover:underline"
                          onClick={(e) => e.stopPropagation()}
                        >
                          review
                        </Link>
                      )}
                    </label>
                  );
                })}
              </div>

              {/* Build CTA */}
              <div className="flex items-center justify-between gap-2">
                <div className="text-xs text-muted-foreground">
                  {chosen.length} selected{chosenWarned.length > 0 && ` · ${chosenWarned.length} already in dev`}
                </div>
                <Button size="sm" onClick={build} disabled={!approved || !chosen.length || building} className="gap-1.5">
                  {building ? <Loader2 className="h-4 w-4 animate-spin" /> : <Hammer className="h-4 w-4" />}
                  {building ? 'Starting…' : `Build selected${chosen.length ? ` (${chosen.length})` : ''}`}
                </Button>
              </div>

              {msg && (
                <p className="text-xs text-emerald-700 dark:text-emerald-300">
                  {msg} <Link href="/fleet" className="underline">Watch in Fleet</Link>
                </p>
              )}
              {error && <p className="text-xs text-red-600">{error}</p>}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
