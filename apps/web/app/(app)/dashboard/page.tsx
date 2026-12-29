'use client';

/**
 * Dashboard — the workspace home (and the post-login landing). It resolves the active workspace
 * itself (remembered → owned → first), like /documents does, so its href can stay workspace-agnostic.
 *
 * Laid out like the other sections (52px title bar, tabs row, edge to edge):
 *   • Overview — PRDs first: what's waiting on you (reviews requested, agent revisions to publish,
 *     PRDs sent back), then every PRD on a pipeline from drafting to shipped, with the issues and
 *     acceptance criteria built from it (prd-overview.tsx). Delivery comes after: issue and agent-run
 *     figures for the chosen window (7 / 30 days), a health card per project, then other recent
 *     documents and Agent spend by role.
 *   • Activity — the decisions + agent-actions feed, labelled with each item's project.
 *   • Agents — the live agent runs (the same view as Inbox › Agent runs).
 * The "How it works" explainer only shows while the workspace is still being set up (no projects
 * or no documents yet).
 */

import { useEffect, useMemo, useState, type ReactNode } from 'react';
import Link from '@/components/app-link';
import { usePathname, useRouter, useSearchParams } from 'next/navigation';
import { openNewProject } from '@/lib/new-project-events';
import { useQuery } from '@tanstack/react-query';
import { apiFetch } from '@/lib/use-api';
import { useCurrentUser } from '@/lib/use-current-user';
import { relativeTime } from '@/lib/relative-time';
import { cn } from '@/lib/utils';
import { Button } from '@/components/ui/button';
import { Skeleton } from '@/components/ui/skeleton';
import {
  Activity, ArrowRight, Bot, CheckCircle2, CircleDot, FileText, FolderGit2, Home, LayoutGrid, Sparkles,
  AlertTriangle, Hammer, User as UserIcon, UserCheck,
} from 'lucide-react';
import { RepoEmpty, RepoStats, RepoTab } from '@/components/shell/repo-page';
import { fmtValue } from '@/components/charts/analytics-charts';
import { FleetView } from '../fleet/fleet-view';
import { HowItWorksFlow } from './how-it-works-flow';
import { issueHref, useIssueLinkUpdates } from '@/lib/issue-key';
import { PrdNeedsYou, PrdPipeline, isPrd, needsMe, stageOf, type PrdRow } from './prd-overview';

const ACTIVE_WS_KEY = 'settings.workspaceSlug';

interface Ws { slug: string; name?: string; owner_id?: string }
interface Repo { id: string; name: string; owner?: { username?: string } | null; description?: string | null; updated_at?: string }
interface ListingResponse { documents: PrdRow[]; total: number }
interface Overview {
  window_days: number;
  repos: {
    id: string;
    open: number;
    closed: number;
    closed_recent: number;
    updated_recent: number;
    closed_by_day: number[];
    next_release: { name: string; target_date: string } | null;
    overdue: { kind: 'milestone' | 'release'; name: string; days: number } | null;
    people: string[];
    last_activity: string | null;
  }[];
  totals: { open: number; closed: number; closed_recent: number; closed_previous: number };
}
interface RunSummary { summary: { runs: number; total_cost: number; error_runs: number } }
interface Pivot { rows: { key: string; label?: string; value: number }[] }
interface FeedItem {
  source: 'governance' | 'agent';
  kind: string;
  title: string;
  detail?: string | null;
  actor_name?: string | null;
  actor_type?: 'human' | 'agent' | null;
  issue_number?: number | null;
  run_id?: string | null;
  at?: string | null;
  repository?: { owner: string; name: string } | null;
}

type Tab = 'overview' | 'activity' | 'agents';
const WINDOWS = [7, 30] as const;

const STATUS_PILL: Record<string, { label: string; badge: string }> = {
  draft:     { label: 'Draft',     badge: 'pill-muted' },
  in_review: { label: 'In review', badge: 'pill-warn' },
  approved:  { label: 'Approved',  badge: 'pill-ok' },
  indexed:   { label: 'Indexed',   badge: 'pill-info' },
};
const statusPill = (s: string) => STATUS_PILL[s] ?? STATUS_PILL.draft;

function initials(name?: string | null) {
  if (!name) return '?';
  const parts = name.trim().split(/[\s._-]+/).filter(Boolean);
  return ((parts[0]?.[0] ?? '') + (parts[1]?.[0] ?? '')).toUpperCase() || name[0].toUpperCase();
}

export default function DashboardPage() {
  const { user } = useCurrentUser();
  const [slug, setSlug] = useState<string | null>(null);

  // Tab and window live in the URL (?tab=activity&days=30) so a reload or a shared link keeps them.
  const sp = useSearchParams();
  const router = useRouter();
  const pathname = usePathname();
  const tab: Tab = sp.get('tab') === 'activity' ? 'activity' : sp.get('tab') === 'agents' ? 'agents' : 'overview';
  const days = Number(sp.get('days')) === 30 ? 30 : 7;
  const setParam = (k: string, v: string | null) => {
    const p = new URLSearchParams(sp.toString());
    if (v == null) p.delete(k); else p.set(k, v);
    const q = p.toString();
    router.replace(q ? `${pathname}?${q}` : pathname, { scroll: false });
  };

  // Resolve the active workspace the same way the shell/documents do: remembered → owned → first.
  const { data: wsData } = useQuery<{ workspaces: Ws[] }>({
    queryKey: ['dash-workspaces'],
    queryFn: () => apiFetch('/workspaces'),
    retry: false,
  });
  const workspaces = useMemo(() => wsData?.workspaces ?? [], [wsData]);

  useEffect(() => {
    if (!workspaces.length || slug) return;
    let saved = '';
    try { saved = localStorage.getItem(ACTIVE_WS_KEY) || ''; } catch { /* ignore */ }
    const owned = user?.id ? workspaces.find((w) => w.owner_id === user.id) : undefined;
    const pick = workspaces.find((w) => w.slug === saved) || owned || workspaces[0];
    if (pick) setSlug(pick.slug);
  }, [workspaces, user?.id, slug]);

  const { data: reposResp, isLoading: rLoading } = useQuery<{ repositories: Repo[] }>({
    queryKey: ['dash-repos'],
    queryFn: () => apiFetch('/repos?limit=100'),
    retry: false,
  });
  const { data: listing, isLoading: dLoading } = useQuery<ListingResponse>({
    queryKey: ['dash-docs', slug],
    queryFn: () => apiFetch(`/workspaces/${slug}/documents/listing`),
    enabled: !!slug,
    retry: false,
  });

  // Issue counts per project (one call), agent runs (workspace totals + per project), the feed.
  const { data: overview } = useQuery<Overview>({
    queryKey: ['dash-overview', days],
    queryFn: () => apiFetch(`/repos/overview?days=${days}`),
    retry: false,
  });
  const { data: runs } = useQuery<RunSummary>({
    queryKey: ['dash-runs', days],
    queryFn: () => apiFetch(`/runs/analytics?days=${days}`),
    retry: false,
  });
  const { data: runsByRepo } = useQuery<Pivot>({
    queryKey: ['dash-runs-by-repo', days],
    queryFn: () => apiFetch(`/runs/pivot?metric=runs&dimension=repository&days=${days}&limit=100`),
    retry: false,
  });
  const { data: spendByAgent } = useQuery<Pivot>({
    queryKey: ['dash-spend-by-agent', days],
    queryFn: () => apiFetch(`/runs/pivot?metric=cost&dimension=agent&days=${days}&limit=20`),
    retry: false,
  });
  const { data: feed, isLoading: fLoading } = useQuery<{ items: FeedItem[] }>({
    queryKey: ['dash-feed', days],
    queryFn: () => apiFetch(`/activity/feed?days=${days}&source=all&limit=100`),
    retry: false,
  });

  const wsName = workspaces.find((w) => w.slug === slug)?.name || slug || 'Workspace';
  const repoList = (reposResp?.repositories ?? []).filter((r) => r.owner?.username);
  const allDocs = useMemo(() => (listing?.documents ?? []).filter((d) => !d.parse_status), [listing]);
  const prds = useMemo(() => allDocs.filter(isPrd), [allDocs]);
  // Everything that isn't a PRD (standards, research, notes) still gets a short recent list.
  const docs = useMemo(() => allDocs.filter((d) => !isPrd(d)).slice(0, 6), [allDocs]);
  const me = user?.username ?? null;
  const prdStat = useMemo(() => {
    const n = { mine: 0, review: 0, revisions: 0, ready: 0, building: 0, issues: 0, closed: 0 };
    for (const d of prds) {
      if (needsMe(d, me)) n.mine++;
      if (d.draft_by) n.revisions++;
      const st = stageOf(d);
      if (st === 'review') n.review++;
      if (st === 'ready') n.ready++;
      if (st === 'building') { n.building++; n.issues += d.issues_total ?? 0; n.closed += d.issues_closed ?? 0; }
    }
    return n;
  }, [prds, me]);
  const counts = useMemo(() => new Map((overview?.repos ?? []).map((r) => [r.id, r])), [overview]);
  // The three projects with the latest activity (their own update or a new / edited issue);
  // "View all" opens the rest.
  const activityOf = (r: Repo) => counts.get(r.id)?.last_activity ?? r.updated_at ?? '';
  const recentRepos = [...repoList]
    .sort((a, b) => new Date(activityOf(b)).getTime() - new Date(activityOf(a)).getTime())
    .slice(0, 3);
  const runCounts = useMemo(() => new Map((runsByRepo?.rows ?? []).map((r) => [r.key, r.value])), [runsByRepo]);
  const feedItems = feed?.items ?? [];
  const loading = !slug || rLoading || dLoading;

  // Signed in but no workspace at all — the shell routes here to /onboarding, but guard anyway.
  if (wsData && workspaces.length === 0) {
    return (
      <div className="container mx-auto px-4 py-16 text-center">
        <span className="mx-auto mb-4 flex h-12 w-12 items-center justify-center rounded-2xl bg-primary/10 text-primary"><Sparkles className="h-6 w-6" /></span>
        <h3 className="text-lg font-semibold">Set up your workspace</h3>
        <p className="mx-auto mt-1 max-w-sm text-muted-foreground">Create a workspace to start writing specs, standards and research.</p>
        <Button className="mt-4" asChild><Link href="/onboarding">Get started <ArrowRight className="h-4 w-4" /></Link></Button>
      </div>
    );
  }

  // The explainer only helps while the workspace is still empty-ish (per the design: show when
  // there are no documents, or no repositories at all). Once both exist, the overview stands alone.
  const showHowItWorks = !loading && (repoList.length === 0 || allDocs.length === 0);

  const t = overview?.totals;
  const diff = t ? t.closed_recent - t.closed_previous : 0;
  const rs = runs?.summary;
  const docsHref = slug ? `/workspaces/${slug}/docs` : '/documents';

  return (
    // Edge to edge, like the Issues list: the title bar, the tabs, then the content.
    <div className="flex min-h-full flex-col bg-card">
      {/* Taller than the section title bars: the workspace's name as the title, its description under it. */}
      <header className="flex h-[72px] shrink-0 items-center gap-3 border-b border-border px-4">
        <span className="grid h-9 w-9 shrink-0 place-items-center rounded-[10px] bg-primary/10 text-primary">
          <Home aria-hidden className="h-[18px] w-[18px]" />
        </span>
        <div className="min-w-0">
          {loading ? (
            <Skeleton className="my-0.5 h-5 w-40" />
          ) : (
            <h1 className="truncate text-[18px] font-bold leading-6 tracking-tight">{wsName}</h1>
          )}
          <p className="truncate text-[12.5px] leading-5 text-muted-foreground">Your PRDs and the work built from them</p>
        </div>
      </header>

      <div role="group" aria-label="Dashboard view" className="flex h-[50px] shrink-0 items-stretch gap-0.5 overflow-x-auto border-b border-border px-3">
        <RepoTab active={tab === 'overview'} onClick={() => setParam('tab', null)} icon={LayoutGrid} label="Overview" />
        <RepoTab active={tab === 'activity'} onClick={() => setParam('tab', 'activity')} icon={Activity} label="Activity" count={fLoading ? null : feedItems.length} />
        <RepoTab active={tab === 'agents'} onClick={() => setParam('tab', 'agents')} icon={Bot} label="Agents" />
        {/* The time window for the figures, project cards and activity (not shown on Agents, which is live). */}
        {tab !== 'agents' && (
          <div role="group" aria-label="Time window" className="inset-well ml-auto inline-flex self-center h-8 items-center gap-0.5 rounded-[10px] p-0.5">
            {WINDOWS.map((w) => (
              <button
                key={w}
                type="button"
                aria-pressed={days === w}
                onClick={() => setParam('days', w === 7 ? null : String(w))}
                className={cn(
                  'inline-flex h-[26px] items-center rounded-[7px] px-2.5 text-[12.5px] font-medium outline-none transition-colors focus-visible:ring-2 focus-visible:ring-ring',
                  days === w ? 'bg-card text-foreground shadow-[var(--thumb-shadow),0_0_0_1px_var(--well-edge)]' : 'text-foreground/70 hover:text-foreground',
                )}
              >
                {w} days
              </button>
            ))}
          </div>
        )}
      </div>

      <div className="flex-1 px-4 pb-6 pt-3">
        {tab === 'agents' && <FleetView />}

        {tab === 'activity' && (
          <ActivityList items={feedItems} loading={fLoading} days={days} />
        )}

        {tab === 'overview' && (
          <>
            {/* ── PRDs: what needs you, then the pipeline ──────────────── */}
            <RepoStats
              items={[
                {
                  label: 'Waiting on you', icon: UserCheck, value: listing ? fmtValue(prdStat.mine) : '—',
                  hint: 'reviews, revisions, send-backs',
                  tone: prdStat.mine > 0 ? 'text-amber-600 dark:text-amber-400' : undefined,
                },
                { label: 'PRDs in review', icon: FileText, value: listing ? fmtValue(prdStat.review) : '—' },
                { label: 'Agent revisions', icon: Bot, value: listing ? fmtValue(prdStat.revisions) : '—', hint: 'waiting to be published' },
                { label: 'Ready for agents', icon: CheckCircle2, value: listing ? fmtValue(prdStat.ready) : '—', hint: 'approved and locked' },
                {
                  label: 'Being built', icon: Hammer, value: listing ? fmtValue(prdStat.building) : '—',
                  hint: prdStat.issues > 0 ? `${prdStat.closed}/${prdStat.issues} issues closed` : undefined,
                },
              ]}
            />
            {slug && <PrdNeedsYou prds={prds} me={me} slug={slug} />}
            <SectionTitle icon={FileText} title="PRDs" href={prds.length > 0 ? docsHref : undefined} />
            <PrdPipeline prds={prds} loading={loading} slug={slug} me={me} docsHref={docsHref} />

            {/* ── Delivery: issues and agent runs across projects ─────── */}
            <SectionTitle icon={CircleDot} title={`Delivery · last ${days} days`} />
            <RepoStats
              items={[
                { label: 'Open issues', icon: CircleDot, value: t ? fmtValue(t.open) : '—', hint: `across ${repoList.length} project${repoList.length === 1 ? '' : 's'}` },
                {
                  label: `Closed · ${days} days`, icon: CheckCircle2, value: t ? fmtValue(t.closed_recent) : '—',
                  hint: t ? (diff === 0 ? 'same as before' : `${diff > 0 ? '+' : '−'}${Math.abs(diff)} vs previous ${days} days`) : undefined,
                },
                { label: 'Agent runs', icon: Bot, value: rs ? fmtValue(rs.runs) : '—', hint: rs ? `${fmtValue(rs.total_cost, 'usd')} spent` : undefined },
                {
                  label: 'Error runs', icon: AlertTriangle, value: rs ? fmtValue(rs.error_runs) : '—', hint: `last ${days} days`,
                  tone: rs && rs.error_runs > 0 ? 'text-red-600 dark:text-red-400' : undefined,
                },
              ]}
            />

            {/* ── Projects ─────────────────────────────────────────────── */}
            <SectionTitle icon={FolderGit2} title="Projects" href={!loading && repoList.length > 0 ? '/repositories' : undefined} />
            {loading ? (
              <div className="mb-4 grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
                {Array.from({ length: 3 }).map((_, i) => <Skeleton key={i} className="h-[150px] rounded-xl" />)}
              </div>
            ) : repoList.length === 0 ? (
              <div className="mb-4">
                <RepoEmpty
                  icon={FolderGit2}
                  title="No projects yet"
                  action={<Button size="sm" onClick={openNewProject}>New project</Button>}
                >
                  Create one, or connect GitHub, to track issues, boards, releases and specs.
                </RepoEmpty>
              </div>
            ) : (
              <div className="mb-4 grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
                {recentRepos.map((r) => (
                  <ProjectCard key={r.id} repo={r} c={counts.get(r.id)} runs={runCounts.get(r.id) ?? 0} days={days} />
                ))}
              </div>
            )}

            {/* ── Recent documents + Agent spend by role (activity has its own tab) ── */}
            <div className="grid gap-3 lg:grid-cols-[minmax(0,1.45fr)_minmax(0,1fr)]">
            <Panel title="Other documents" href={docs.length > 0 ? docsHref : undefined}>
              {loading ? (
                <div className="space-y-2 p-3">{Array.from({ length: 4 }).map((_, i) => <Skeleton key={i} className="h-8" />)}</div>
              ) : docs.length === 0 ? (
                <div className="flex flex-col items-start gap-1 px-4 py-5">
                  <p className="text-[13px] font-medium">No other documents yet</p>
                  <p className="text-[12.5px] text-muted-foreground">Standards, research and notes live in Documents next to your PRDs.</p>
                  <Button size="sm" variant="outline" className="mt-2 gap-1.5" asChild>
                    <Link href={docsHref}>Open Documents <ArrowRight className="h-4 w-4" /></Link>
                  </Button>
                </div>
              ) : (
                docs.map((d) => {
                  const sp2 = statusPill(d.status);
                  return (
                    <Link key={d.id} href={`/workspaces/${slug}/docs/${d.id}`} className="flex items-center gap-3 border-t border-border/70 px-4 py-2.5 transition-colors first:border-t-0 hover:bg-muted/40">
                      <FileText aria-hidden className="h-4 w-4 shrink-0 text-muted-foreground" />
                      <span className="min-w-0 flex-1 truncate text-[13px] font-medium">{d.title || 'Untitled'}</span>
                      <span className={`pill ${sp2.badge} shrink-0`}>{sp2.label}</span>
                      <span className="min-w-[84px] shrink-0 whitespace-nowrap text-right text-[11.5px] tabular-nums text-muted-foreground" title={relativeTime(d.updated_at).abs}>{relativeTime(d.updated_at).rel}</span>
                    </Link>
                  );
                })
              )}
            </Panel>

            <Panel title="Agent spend by role" href="/fleet/analytics">
              <SpendByRole rows={spendByAgent?.rows} total={rs?.total_cost} runs={rs?.runs} days={days} />
            </Panel>
            </div>

            {/* While the workspace is still being set up (no projects or no documents yet). */}
            {showHowItWorks && (
              <div className="mt-4 rounded-xl border border-border p-4">
                <HowItWorksFlow />
              </div>
            )}
          </>
        )}
      </div>
    </div>
  );
}

function SectionTitle({ icon: Icon, title, href }: { icon: typeof FolderGit2; title: string; href?: string }) {
  return (
    <div className="mb-2 flex items-center gap-1.5 px-1 text-[10.5px] font-semibold uppercase tracking-wide text-muted-foreground">
      <Icon aria-hidden className="h-3.5 w-3.5" />
      {title}
      {href && (
        <Link href={href} className="ml-auto text-[12px] font-semibold normal-case tracking-normal text-primary hover:underline">
          View all →
        </Link>
      )}
    </div>
  );
}

function Panel({ title, href, children }: { title: string; href?: string; children: ReactNode }) {
  const more = 'ml-auto text-[12px] font-semibold text-primary hover:underline';
  return (
    <section className="overflow-hidden rounded-xl border border-border bg-card">
      <div className="flex h-10 items-center gap-2 border-b border-border/70 px-4">
        <h2 className="text-[13px] font-semibold">{title}</h2>
        {href && <Link href={href} className={more}>View all →</Link>}
      </div>
      {children}
    </section>
  );
}

function FeedRow({ it }: { it: FeedItem }) {
  useIssueLinkUpdates();   // links switch to /issue/DP-9 once the project's ID has loaded
  const when = it.at ? relativeTime(it.at) : null;
  const repo = it.repository;
  const href = repo && it.issue_number != null ? issueHref(repo.owner, repo.name, it.issue_number) : undefined;
  const who = it.actor_name || (it.actor_type === 'agent' ? 'agent' : 'someone');
  const inner = (
    <>
      {it.actor_type === 'agent' ? (
        <Bot aria-hidden className="mt-0.5 h-4 w-4 shrink-0 text-blue-500" />
      ) : (
        <UserIcon aria-hidden className="mt-0.5 h-4 w-4 shrink-0 text-muted-foreground" />
      )}
      <span className="min-w-0 flex-1">
        <span className="block truncate text-[13px]">
          {it.source === 'agent' ? (
            <span className="font-medium">{it.title}</span>
          ) : (
            <>
              <span className="font-semibold">{who}</span>{' '}
              <span className="text-foreground/80">{it.title.toLowerCase()}</span>
              {it.issue_number != null && <span className="font-medium"> #{it.issue_number}</span>}
            </>
          )}
        </span>
        {it.detail && <span className="mt-0.5 line-clamp-2 block text-[12.5px] text-muted-foreground">{it.detail}</span>}
      </span>
      <span className="shrink-0 text-[11.5px] text-muted-foreground" title={when?.abs}>
        {repo ? `${repo.name} · ` : ''}{when?.rel}
      </span>
    </>
  );
  const cls = 'flex items-start gap-2.5 border-t border-border/70 px-4 py-2.5 first:border-t-0';
  return href ? (
    <Link href={href} className={cn(cls, 'transition-colors hover:bg-muted/40')}>{inner}</Link>
  ) : (
    <div className={cls}>{inner}</div>
  );
}

function ActivityList({ items, loading, days }: { items: FeedItem[]; loading: boolean; days: number }) {
  const [source, setSource] = useState<'all' | 'governance' | 'agent'>('all');
  const shown = source === 'all' ? items : items.filter((i) => i.source === source);
  return (
    <>
      <div className="mb-3 flex flex-wrap items-center gap-2">
        <p className="text-[12.5px] text-muted-foreground">Decisions and agent actions across your projects in the last {days} days, newest first.</p>
        <div role="group" aria-label="Show" className="inset-well ml-auto inline-flex h-8 items-center gap-0.5 rounded-[10px] p-0.5">
          {([['all', 'All'], ['governance', 'Decisions'], ['agent', 'Agent actions']] as const).map(([k, label]) => (
            <button
              key={k}
              type="button"
              aria-pressed={source === k}
              onClick={() => setSource(k)}
              className={cn(
                'inline-flex h-[26px] items-center rounded-[7px] px-2.5 text-[12.5px] font-medium outline-none transition-colors focus-visible:ring-2 focus-visible:ring-ring',
                source === k ? 'bg-card text-foreground shadow-[var(--thumb-shadow),0_0_0_1px_var(--well-edge)]' : 'text-foreground/70 hover:text-foreground',
              )}
            >
              {label}
            </button>
          ))}
        </div>
      </div>
      {loading ? (
        <div className="space-y-2">{Array.from({ length: 6 }).map((_, i) => <Skeleton key={i} className="h-10" />)}</div>
      ) : shown.length === 0 ? (
        <RepoEmpty icon={Activity} title="No activity yet">Decisions and agent actions will appear here as work happens.</RepoEmpty>
      ) : (
        <div className="overflow-hidden rounded-xl border border-border">
          {shown.map((it, i) => <FeedRow key={i} it={it} />)}
        </div>
      )}
    </>
  );
}

// ── Project health ──────────────────────────────────────────────────────────
type Health = 'on' | 'risk' | 'idle';
type Counts = Overview['repos'][number];

/** At risk: a milestone or release is past its date. No activity: nothing updated or closed in the
 *  window. Otherwise on track. */
function health(c: Counts | undefined): Health {
  if (!c) return 'idle';
  if (c.overdue) return 'risk';
  if (c.updated_recent === 0 && c.closed_recent === 0) return 'idle';
  return 'on';
}

const HEALTH: Record<Health, { label: string; why: string; pill: string; dot: string; tile: string; bar: string; stroke: string }> = {
  on: {
    label: 'On track', why: 'Recent activity and nothing overdue',
    pill: 'bg-primary/10 text-primary', dot: 'bg-primary', tile: 'bg-primary/10 text-primary', bar: 'bg-primary', stroke: 'text-primary',
  },
  risk: {
    label: 'At risk', why: 'A milestone or release is past its date',
    pill: 'bg-orange-500/10 text-orange-700 dark:text-orange-400', dot: 'bg-orange-500',
    tile: 'bg-orange-500/10 text-orange-700 dark:text-orange-400', bar: 'bg-orange-600', stroke: 'text-orange-600',
  },
  idle: {
    label: 'No activity', why: 'Nothing updated or closed in this window',
    pill: 'bg-muted text-muted-foreground', dot: 'bg-muted-foreground', tile: 'bg-muted text-muted-foreground', bar: 'bg-muted-foreground/50', stroke: 'text-muted-foreground',
  },
};

function contextLine(c: Counts, days: number): string {
  if (c.overdue) return `${c.overdue.kind === 'milestone' ? 'Milestone' : 'Release'} “${c.overdue.name}” overdue ${c.overdue.days}d`;
  if (c.next_release) {
    const d = Math.ceil((new Date(c.next_release.target_date).getTime() - Date.now()) / 86_400_000);
    return `${c.next_release.name} ships ${d <= 0 ? 'today' : d === 1 ? 'tomorrow' : `in ${d} days`}`;
  }
  if (c.open + c.closed === 0) return 'No issues yet';
  return c.closed_recent ? `${c.closed_recent} closed in the last ${days} days` : `Nothing closed in the last ${days} days`;
}

/** Issues closed per day across the window, as a small filled line (colour from `className`). */
function Sparkline({ values, className, label }: { values: number[]; className?: string; label: string }) {
  const w = 104, h = 30;
  const n = Math.max(values.length, 2);
  const max = Math.max(1, ...values);
  const pts = (values.length ? values : [0, 0]).map((v, i) => [(i * w) / (n - 1), h - 3 - (v / max) * (h - 8)] as const);
  const line = pts.map(([x, y], i) => `${i ? 'L' : 'M'}${x.toFixed(1)},${y.toFixed(1)}`).join(' ');
  const last = pts[pts.length - 1];
  return (
    <svg role="img" aria-label={label} width={w} height={h} viewBox={`0 0 ${w} ${h}`} className={cn('shrink-0', className)}>
      <title>{label}</title>
      <path d={`${line} L${w},${h} L0,${h} Z`} fill="currentColor" opacity={0.12} />
      <path d={line} fill="none" stroke="currentColor" strokeWidth={2} strokeLinejoin="round" strokeLinecap="round" />
      <circle cx={last[0]} cy={last[1]} r={2.75} fill="currentColor" />
    </svg>
  );
}

const AVATAR_TONES = ['bg-emerald-600', 'bg-blue-600', 'bg-violet-600', 'bg-amber-500', 'bg-rose-600', 'bg-teal-600'];
function tone(name: string) {
  let h = 0;
  for (const ch of name) h = (h * 31 + ch.charCodeAt(0)) >>> 0;
  return AVATAR_TONES[h % AVATAR_TONES.length];
}

function Avatars({ names }: { names: string[] }) {
  return (
    <span className="flex" title={`Working on it: ${names.join(', ')}`}>
      {names.map((n, i) => (
        <span
          key={n}
          className={cn('grid h-[22px] w-[22px] place-items-center rounded-full border-2 border-card text-[9px] font-bold uppercase text-white', tone(n), i > 0 && '-ml-1.5')}
        >
          {n[0]}
        </span>
      ))}
    </span>
  );
}

// ── Agent spend by role ─────────────────────────────────────────────────────
const SPEND_COLORS = ['hsl(var(--primary))', '#2563eb', '#7c3aed', '#f59e0b', '#94a3b8'];
const roleName = (key: string) =>
  key && key !== 'None' ? key.replace(/[-_]+/g, ' ').replace(/^\w/, (ch) => ch.toUpperCase()) : 'Unnamed agent';

function SpendByRole({ rows, total, runs, days }: { rows?: { key: string; label?: string; value: number }[]; total?: number; runs?: number; days: number }) {
  if (!rows) return <div className="p-3"><Skeleton className="h-[120px]" /></div>;
  const sorted = [...rows].filter((r) => r.value > 0).sort((a, b) => b.value - a.value);
  if (!sorted.length) return <p className="px-4 py-5 text-[12.5px] text-muted-foreground">No agent spend in the last {days} days.</p>;
  // Top four roles, the rest grouped as "Other".
  const top = sorted.slice(0, 4).map((r) => ({ name: roleName(r.label || r.key), value: r.value }));
  const rest = sorted.slice(4).reduce((n, r) => n + r.value, 0);
  if (rest > 0) top.push({ name: 'Other', value: rest });
  const sum = top.reduce((n, r) => n + r.value, 0) || 1;

  const R = 44, C = 2 * Math.PI * R;
  let offset = 0;
  return (
    <div className="flex items-center gap-5 px-4 py-4">
      <svg width={120} height={120} viewBox="0 0 120 120" role="img" aria-label={`Agent spend ${fmtValue(total ?? sum, 'usd')} by role`} className="shrink-0">
        <circle cx={60} cy={60} r={R} fill="none" stroke="hsl(var(--muted))" strokeWidth={15} />
        {top.map((r, i) => {
          const len = (r.value / sum) * C;
          const el = (
            <circle
              key={r.name}
              cx={60} cy={60} r={R} fill="none" stroke={SPEND_COLORS[i]} strokeWidth={15}
              strokeDasharray={`${len} ${C - len}`} strokeDashoffset={-offset} transform="rotate(-90 60 60)"
            >
              <title>{`${r.name}: ${fmtValue(r.value, 'usd')}`}</title>
            </circle>
          );
          offset += len;
          return el;
        })}
        <text x={60} y={58} textAnchor="middle" className="fill-foreground" fontSize={16} fontWeight={700}>{fmtValue(total ?? sum, 'usd')}</text>
        <text x={60} y={75} textAnchor="middle" className="fill-muted-foreground" fontSize={10.5}>{runs ?? 0} run{runs === 1 ? '' : 's'}</text>
      </svg>
      <ul className="min-w-0 flex-1 space-y-1.5">
        {top.map((r, i) => (
          <li key={r.name} className="flex items-center gap-2 text-[12.5px]" title={fmtValue(r.value, 'usd')}>
            <span aria-hidden className="h-2.5 w-2.5 shrink-0 rounded-[3px]" style={{ background: SPEND_COLORS[i] }} />
            <span className="min-w-0 flex-1 truncate">{r.name}</span>
            <span className="tabular-nums text-muted-foreground">{Math.round((r.value / sum) * 100)}%</span>
          </li>
        ))}
      </ul>
    </div>
  );
}

// ── Project card ────────────────────────────────────────────────────────────
/** One project's health card. On hover (or keyboard focus) it lifts slightly, with a soft shadow
 *  and a green border — no extra content, so the grid never reflows. */
function ProjectCard({ repo: r, c, runs: runsHere, days }: { repo: Repo; c?: Counts; runs: number; days: number }) {
  const total = c ? c.open + c.closed : 0;
  const pct = total ? Math.round(((c?.closed ?? 0) / total) * 100) : 0;
  const base = `/${r.owner!.username}/${r.name}`;
  const h = health(c);

  return (
    <div className="group relative transition-transform duration-200 ease-out hover:-translate-y-1 focus-within:-translate-y-1 motion-reduce:transform-none motion-reduce:transition-none">
      <div className="flex h-full flex-col rounded-xl border border-border bg-card p-4 transition-[border-color,box-shadow] duration-200 ease-out group-hover:border-primary/40 group-hover:shadow-[0_12px_28px_-8px_rgba(16,18,29,0.18)] group-focus-within:border-primary/40 group-focus-within:shadow-[0_12px_28px_-8px_rgba(16,18,29,0.18)]">
        <Link href={`${base}/issues`} className="flex items-start gap-2.5 outline-none focus-visible:ring-2 focus-visible:ring-ring">
          <span className={cn('flex h-8 w-8 shrink-0 items-center justify-center rounded-lg text-[11px] font-bold', HEALTH[h].tile)}>
            {initials(r.name)}
          </span>
          <span className="min-w-0 flex-1">
            <span className="block truncate text-[14px] font-semibold group-hover:text-primary">{r.name}</span>
            <span className="block truncate text-[12px] text-muted-foreground">{r.description || 'No description'}</span>
          </span>
          {c && (
            <span className={cn('inline-flex shrink-0 items-center gap-1.5 rounded-full px-2 py-0.5 text-[11px] font-semibold', HEALTH[h].pill)} title={HEALTH[h].why}>
              <span aria-hidden className={cn('h-1.5 w-1.5 rounded-full', HEALTH[h].dot)} />
              {HEALTH[h].label}
            </span>
          )}
        </Link>
        <div className="mt-3 flex items-end gap-3">
          <div className="min-w-0 flex-1 text-[12.5px]">
            <div className="truncate">
              <b className="tabular-nums">{c ? c.open : '—'}</b> <span className="text-muted-foreground">open</span>
              <span className="text-muted-foreground"> · </span>
              <b className="tabular-nums">{c ? c.closed : '—'}</b> <span className="text-muted-foreground">closed</span>
              {runsHere > 0 && (
                <>
                  <span className="text-muted-foreground"> · </span>
                  <b className="tabular-nums">{runsHere}</b> <span className="text-muted-foreground">agent run{runsHere === 1 ? '' : 's'}</span>
                </>
              )}
            </div>
            <div className={cn('mt-0.5 truncate text-[12px]', c?.overdue ? 'text-orange-700 dark:text-orange-400' : 'text-muted-foreground')}>
              {c ? contextLine(c, days) : '\u00a0'}
            </div>
          </div>
          {c && (
            <Sparkline
              values={c.closed_by_day}
              className={HEALTH[h].stroke}
              label={`${c.closed_recent} issue${c.closed_recent === 1 ? '' : 's'} closed in the last ${days} days`}
            />
          )}
        </div>
        <div className="mt-2.5 flex items-center gap-2" title={`${c?.closed ?? 0} of ${total} issues closed`}>
          <div className="h-1.5 flex-1 overflow-hidden rounded-full bg-muted">
            <div className={cn('h-full rounded-full', HEALTH[h].bar)} style={{ width: `${pct}%` }} />
          </div>
          <span className="w-9 text-right text-[11.5px] tabular-nums text-muted-foreground">{pct}%</span>
        </div>
        <div className="mt-3 flex items-center gap-1.5">
          {[['issues', 'Issues'], ['board', 'Board'], ['releases', 'Releases']].map(([seg, label]) => (
            <Link key={seg} href={`${base}/${seg}`} className="rounded-full bg-muted px-2.5 py-0.5 text-[11.5px] font-medium text-foreground/75 transition-colors hover:bg-primary/10 hover:text-primary">
              {label}
            </Link>
          ))}
          <span className="ml-auto flex items-center gap-2">
            {c && c.people.length > 0 && <Avatars names={c.people} />}
            {(c?.last_activity ?? r.updated_at) && (
              <span className="text-[11.5px] text-muted-foreground" title={`Last activity ${relativeTime(c?.last_activity ?? r.updated_at).abs}`}>
                {relativeTime(c?.last_activity ?? r.updated_at).rel}
              </span>
            )}
          </span>
        </div>
      </div>
    </div>
  );
}
