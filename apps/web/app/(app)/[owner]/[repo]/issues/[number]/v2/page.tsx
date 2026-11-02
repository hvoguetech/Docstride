'use client';

/**
 * Issue Details, redesigned (docs/issue-details-redesign.md). Built beside the classic page so the
 * two can be compared; the classic page links here ("Try the new issue page") and back.
 *
 * The page answers one question without interpretation: who is on the hook right now, for what, and
 * what unblocks the next person. Everything that answers it is derived server-side
 * (GET /issues/{n}/next) and shown first: the stage rail and the owner-tagged Next-up ledger. Then
 * the definition of done, the work (plan / questions / progress), the team (parents), the
 * description + spec + files, and the conversation. The sidebar keeps people and agents apart.
 */

import { useCallback, useEffect, useMemo, useState } from 'react';
import Link from 'next/link';
import { useParams } from 'next/navigation';
import { apiFetch } from '@/lib/use-api';
import { renderMarkdown } from '@/lib/markdown';
import { toast } from 'sonner';
import { Bot, Check, FileText, Loader2, Lock, Pencil, X } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Textarea } from '@/components/ui/textarea';
import { IssueTypeBadge } from '@/components/issue-type-badge';
import { Breadcrumb } from '@/components/navigation/breadcrumb';
import { WorkCard, type JournalComment } from '../agent-journal';
import { TeamCard } from '../team-card';
import { IssueFilesSection } from '../issue-files-section';
import { IssueLinksSection } from '../issue-links-section';
import { IssueFoldersSection } from '../issue-folders-section';
import { StageRail } from './stage-rail';
import { NextUp } from './next-up';
import { DonePanel } from './done-panel';
import { WhoPanel } from './who-panel';
import { PropertiesPanel } from './properties-panel';
import { Conversation } from './conversation';
import { SplitDialog } from './split-dialog';
import { ago, type Issue, type NextView } from './types';

const PRIORITY_TONE: Record<string, string> = {
  critical: 'bg-red-50 text-red-700 dark:bg-red-950/40 dark:text-red-300',
  high: 'bg-amber-50 text-amber-800 dark:bg-amber-950/40 dark:text-amber-300',
  normal: 'bg-muted text-muted-foreground',
  low: 'bg-muted text-muted-foreground',
};

export default function IssueDetailsV2() {
  const params = useParams();
  const owner = params.owner as string;
  const repo = params.repo as string;
  const issueNumber = parseInt(params.number as string, 10);
  const base = `/repos/${owner}/${repo}/issues/${issueNumber}`;

  const [issue, setIssue] = useState<Issue | null>(null);
  const [next, setNext] = useState<NextView | null>(null);
  const [comments, setComments] = useState<any[]>([]);
  const [changes, setChanges] = useState<any[]>([]);
  const [labels, setLabels] = useState<any[]>([]);
  const [milestones, setMilestones] = useState<any[]>([]);
  const [releases, setReleases] = useState<any[]>([]);
  const [members, setMembers] = useState<any[]>([]);
  const [docs, setDocs] = useState<any[]>([]);
  const [notFound, setNotFound] = useState(false);
  const [tick, setTick] = useState(0);
  const [editing, setEditing] = useState(false);
  const [title, setTitle] = useState('');
  const [body, setBody] = useState('');
  const [saving, setSaving] = useState(false);

  const load = useCallback(async () => {
    try {
      const [i, n] = await Promise.all([apiFetch<Issue>(base), apiFetch<NextView>(`${base}/next`)]);
      setIssue(i); setNext(n);
      const [c, a, d] = await Promise.all([
        apiFetch<any[]>(`${base}/comments`).catch(() => []),
        apiFetch<{ entries: any[] }>(`/repos/${owner}/${repo}/tasks/activity?bead_id=${i.id}`).catch(() => ({ entries: [] })),
        apiFetch<any[]>(`${base}/documents`).catch(() => []),
      ]);
      setComments(c || []); setChanges(a?.entries || []); setDocs(d || []);
    } catch (e: any) {
      if (e?.status === 404) setNotFound(true);
    }
  }, [base, owner, repo]);
  useEffect(() => { load(); }, [load, tick]);
  useEffect(() => {
    apiFetch<any[]>(`/repos/${owner}/${repo}/issues/labels`).then(setLabels).catch(() => {});
    apiFetch<any[]>(`/repos/${owner}/${repo}/issues/milestones`).then(setMilestones).catch(() => {});
    apiFetch<{ releases: any[] }>(`/repos/${owner}/${repo}/releases`).then((r) => setReleases(r?.releases ?? [])).catch(() => {});
    apiFetch<any[]>(`/repos/${owner}/${repo}/members`).then((m) => setMembers(Array.isArray(m) ? m : [])).catch(() => {});
  }, [owner, repo]);
  // Keep the ledger live while agents work.
  useEffect(() => {
    const t = setInterval(() => apiFetch<NextView>(`${base}/next`).then(setNext).catch(() => {}), 15000);
    return () => clearInterval(t);
  }, [base]);

  const refresh = () => setTick((t) => t + 1);

  const { progressItems, stepComments } = useMemo(() => {
    const progress: JournalComment[] = [];
    const steps: Record<string, JournalComment[]> = {};
    for (const c of comments) {
      const j: JournalComment = { id: c.id, kind: c.kind, body: c.body, meta: c.meta, addressed_at: c.addressed_at,
        addressed_by_id: c.addressed_by_id, user: { username: c.author?.username ?? 'someone' }, createdAt: c.created_at };
      if (c.kind === 'progress') progress.push(j);
      else if (c.meta?.step_id) (steps[c.meta.step_id] ??= []).push(j);
    }
    return { progressItems: progress, stepComments: steps };
  }, [comments]);

  const saveEdit = async () => {
    if (!issue) return;
    setSaving(true);
    try {
      await apiFetch(base, { method: 'PATCH', body: JSON.stringify({ title: title.trim() || issue.title, body, expected_version: issue.version }) });
      setEditing(false); refresh();
    } catch (e: any) { toast.error(e?.message || 'Could not save'); } finally { setSaving(false); }
  };

  if (notFound) return <div className="p-8 text-sm text-muted-foreground">Issue #{issueNumber} not found.</div>;
  if (!issue || !next) {
    return <div className="flex items-center gap-2 p-8 text-sm text-muted-foreground"><Loader2 className="h-4 w-4 animate-spin" /> Loading…</div>;
  }
  const isParent = !!issue.subtasks && issue.subtasks.total > 0;
  const closed = next.state === 'closed';

  return (
    <div className="mx-auto max-w-6xl space-y-5 pb-16">
      <div className="flex items-center justify-between">
        <Breadcrumb items={[{ title: 'Projects', href: '/repositories' }, { title: owner, href: `/${owner}` }, { title: repo, href: `/${owner}/${repo}` },
          { title: 'Issues', href: `/${owner}/${repo}/issues` }, { title: `#${issueNumber}`, isCurrentPage: true }]} />
        <Link href={`/${owner}/${repo}/issues/${issueNumber}`} className="text-[12px] text-muted-foreground underline hover:text-foreground">Classic view</Link>
      </div>

      {/* Header */}
      <header className="space-y-3">
        {editing ? (
          <div className="space-y-2">
            <Input value={title} onChange={(e) => setTitle(e.target.value)} className="text-lg font-semibold" />
            <Textarea value={body} onChange={(e) => setBody(e.target.value)} rows={8} placeholder="Description (markdown)" />
            <div className="flex gap-2">
              <Button size="sm" onClick={saveEdit} disabled={saving} className="gap-1">{saving ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Check className="h-3.5 w-3.5" />} Save</Button>
              <Button size="sm" variant="ghost" onClick={() => setEditing(false)} className="gap-1"><X className="h-3.5 w-3.5" /> Cancel</Button>
            </div>
          </div>
        ) : (
          <div className="flex items-start gap-3">
            <h1 className="min-w-0 flex-1 text-[22px] font-semibold leading-tight">
              {issue.title} <span className="font-normal text-muted-foreground">#{issue.number}</span>
            </h1>
            <Button size="sm" variant="outline" className="gap-1" onClick={() => { setTitle(issue.title); setBody(issue.body ?? ''); setEditing(true); }}>
              <Pencil className="h-3.5 w-3.5" /> Edit
            </Button>
          </div>
        )}
        <div className="flex flex-wrap items-center gap-2 text-[12px] text-muted-foreground">
          <IssueTypeBadge type={issue.type} />
          <span className={`rounded-full px-2 py-0.5 font-medium ${PRIORITY_TONE[issue.priority] ?? 'bg-muted'}`}>{issue.priority}</span>
          <span className={`rounded-full px-2 py-0.5 font-medium ${closed ? 'bg-purple-50 text-purple-700 dark:bg-purple-950/40 dark:text-purple-300' : 'bg-emerald-50 text-emerald-700 dark:bg-emerald-950/40 dark:text-emerald-300'}`}>
            {closed ? 'Closed' : 'Open'}
          </span>
          {issue.labels.map((l) => (
            <span key={l.id} className="rounded-full px-2 py-0.5 text-white" style={{ backgroundColor: `#${l.color.replace('#', '')}` }}>{l.name}</span>
          ))}
          <span>
            opened by <span className="font-medium text-foreground">{issue.author?.username ?? 'unknown'}</span>
            {issue.author?.user_type === 'agent' && <Bot className="ml-0.5 inline h-3 w-3 text-indigo-600" />} {ago(issue.created_at)}
          </span>
          {issue.parent && <Link href={`/${owner}/${repo}/issues/${issue.parent.number}/v2`} className="hover:underline">· subtask of #{issue.parent.number}</Link>}
          {next.people.holder && <span className="inline-flex items-center gap-1"><Lock className="h-3 w-3" /> claimed by {next.people.holder.username}</span>}
        </div>
        <div className="rounded-xl border bg-card px-5 py-4">
          <StageRail stage={next.stage} />
        </div>
      </header>

      <NextUp owner={owner} repo={repo} next={next} onChanged={refresh}
        extra={!closed && (
          <SplitDialog owner={owner} repo={repo} issueNumber={issueNumber} onCreated={refresh}
            targets={{ people: next.people.people, agents: next.people.routable_agents }} />
        )} />

      <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_300px]">
        {/* Main */}
        <div className="min-w-0 space-y-5">
          {!closed && <DonePanel done={next.done} stage={next.stage.key} />}

          {isParent && (
            <TeamCard owner={owner} repo={repo} issueNumber={issueNumber} onChanged={refresh}
              targets={{ people: next.people.people, agents: next.people.routable_agents }} />
          )}

          <WorkCard key={`work-${tick}`} owner={owner} repo={repo} issueNumber={issueNumber}
            activity={issue.agent_activity} lanes={issue.agent_lanes ?? []} progress={progressItems} stepComments={stepComments}
            onChanged={refresh} compactWhenEmpty={isParent} headerless />

          {/* Description + spec */}
          <section className="space-y-3 rounded-xl border bg-card p-4">
            <h2 className="text-[13px] font-semibold">Description</h2>
            {issue.body ? (
              <div className="prose prose-sm max-w-none dark:prose-invert" dangerouslySetInnerHTML={{ __html: renderMarkdown(issue.body) }} />
            ) : (
              <p className="text-[13px] text-muted-foreground">No description. <button type="button" className="underline" onClick={() => { setTitle(issue.title); setBody(''); setEditing(true); }}>Add one</button>.</p>
            )}
            {next.spec.linked.length > 0 && (
              <div className="border-t pt-3">
                <h3 className="mb-1.5 text-[11px] font-bold uppercase tracking-wider text-muted-foreground">Spec</h3>
                <ul className="space-y-1">
                  {next.spec.linked.map((d) => {
                    const link = docs.find((x) => x.id === d.id || x.document_id === d.id);
                    const stale = !!link?.link_is_stale;
                    const pinned = link?.linked_revision_number ?? link?.pinned_revision_number;
                    return (
                      <li key={d.id} className="flex flex-wrap items-center gap-2 text-[13px]">
                        <FileText className="h-4 w-4 text-muted-foreground" />
                        <Link href={`/${owner}/${repo}/docs/${d.id}`} className="font-medium hover:underline">{d.title}</Link>
                        <span className={`rounded-full px-2 py-0.5 text-[11px] ${d.readiness === 'agent_ready' && d.locked ? 'bg-emerald-50 text-emerald-700 dark:bg-emerald-950/40 dark:text-emerald-300' : 'bg-amber-50 text-amber-800 dark:bg-amber-950/40 dark:text-amber-300'}`}>
                          {d.readiness === 'agent_ready' ? (d.locked ? 'approved & locked' : 'approved, not locked') : d.readiness.replace('_', ' ')}
                        </span>
                        {pinned != null && <span className="text-[11px] text-muted-foreground">pinned v{pinned}</span>}
                        {stale && <span className="text-[11px] text-amber-700 dark:text-amber-400">a newer version exists — work from the pinned one</span>}
                      </li>
                    );
                  })}
                </ul>
              </div>
            )}
          </section>

          <IssueFilesSection owner={owner} repo={repo} issueNumber={issueNumber} />

          <Conversation owner={owner} repo={repo} issueNumber={issueNumber} comments={comments} changes={changes} onPosted={refresh} />
        </div>

        {/* Side */}
        <aside className="space-y-4">
          <WhoPanel owner={owner} repo={repo} issue={issue} next={next} members={members} onChanged={refresh} />
          <PropertiesPanel owner={owner} repo={repo} issue={issue} labels={labels} milestones={milestones} releases={releases} onChanged={refresh} />
          <div className="rounded-xl border bg-card px-4">
            <IssueLinksSection owner={owner} repo={repo} issueNumber={issueNumber} subtasks={issue.subtasks} />
            <IssueFoldersSection owner={owner} repo={repo} issueNumber={issueNumber} />
          </div>
        </aside>
      </div>
    </div>
  );
}
