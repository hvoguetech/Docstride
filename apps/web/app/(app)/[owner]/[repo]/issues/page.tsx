'use client';
import { formatDate, formatDateTime } from '@/lib/format-date';

import { useState, useMemo, useEffect, Fragment } from 'react';
import { useParams, useSearchParams } from 'next/navigation';
import { apiFetch, useApi } from '@/lib/use-api';
import { toast } from 'sonner';
import { Card, CardContent } from '@/components/ui/card';
import { Badge } from '@/components/ui/badge';
import { IssueTypeBadge } from '@/components/issue-type-badge';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Skeleton } from '@/components/ui/skeleton';
import { Avatar, AvatarFallback } from '@/components/ui/avatar';
import { Breadcrumb } from '@/components/navigation/breadcrumb';
import { ProjectSwitcher } from '@/components/navigation/project-switcher';
import {
  DropdownMenu,
  DropdownMenuTrigger,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
} from '@/components/ui/dropdown-menu';
import {
  Search,
  Plus,
  MessageSquare,
  AlertCircle,
  CheckCircle,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  ArrowUpDown,
  Tag,
  User,
  Calendar,
  CircleDot,
  Flame,
  ArrowUp,
  ArrowDown,
  Minus,
  Zap,
  Lock,
  Loader2,
  Rocket,
  Inbox,
  Boxes,
  X,
} from 'lucide-react';
import Link from 'next/link';

type Priority = 'critical' | 'high' | 'normal' | 'low';

interface Issue {
  id: string;
  number: number;
  title: string;
  body: string;
  type: string;
  state: 'open' | 'closed';
  status: string | null;
  priority: Priority;
  author: { username: string; avatarUrl: string | null };
  assignees: { username: string; avatarUrl: string | null }[];
  labels: { name: string; color: string; description?: string }[];
  milestone: { title: string; dueOn: string | null } | null;
  comments: number;
  createdVia: string | null;
  createdAt: string;
  updatedAt: string;
  isLocked: boolean;
  lockedAt: string | null;
  // The epic/parent this issue rolls up to (issue_dependencies type='parent'), or null
  // for a top-level issue. Drives the collapsible epic→children tree.
  parentNumber: number | null;
  // The release this issue is committed to, or null = backlog (uncommitted).
  releaseId: string | null;
}

// Maps a raw API issue (snake_case) to the client Issue shape. Shared by the
// normal list fetch and the "ready to work" fetch.
function mapIssue(iss: any): Issue {
  return {
    id: iss.id,
    number: iss.number,
    title: iss.title,
    body: iss.body || '',
    type: iss.type || 'task',
    state: iss.state as 'open' | 'closed',
    status: iss.status ?? null,
    priority: iss.priority || 'normal',
    labels: (iss.labels || []).map((l: any) => ({ name: l.name, color: l.color, description: l.description || '' })),
    assignees: (iss.assignees || []).map((a: any) => ({ username: a.username, avatarUrl: a.avatar_url })),
    milestone: iss.milestone ? { title: iss.milestone.title, dueOn: iss.milestone.due_on ?? null } : null,
    comments: 0, // API doesn't return comment count yet
    createdVia: iss.created_via ?? null,
    author: iss.author
      ? { username: iss.author.username, avatarUrl: iss.author.avatar_url ?? null }
      : { username: 'unknown', avatarUrl: null },
    createdAt: iss.created_at,
    updatedAt: iss.updated_at,
    isLocked: !!iss.is_locked,
    lockedAt: iss.locked_at ?? null,
    parentNumber: iss.parent?.number ?? null,
    releaseId: iss.release_id ?? null,
  };
}

// ---------- Helpers ----------

function relativeTime(dateStr: string): string {
  const now = new Date();
  const date = new Date(dateStr);
  const diffMs = now.getTime() - date.getTime();
  const diffSec = Math.floor(diffMs / 1000);
  const diffMin = Math.floor(diffSec / 60);
  const diffHr = Math.floor(diffMin / 60);
  const diffDay = Math.floor(diffHr / 24);
  const diffWeek = Math.floor(diffDay / 7);
  const diffMonth = Math.floor(diffDay / 30);

  if (diffSec < 60) return 'just now';
  if (diffMin < 60) return `${diffMin} minute${diffMin !== 1 ? 's' : ''} ago`;
  if (diffHr < 24) return `${diffHr} hour${diffHr !== 1 ? 's' : ''} ago`;
  if (diffDay < 7) return `${diffDay} day${diffDay !== 1 ? 's' : ''} ago`;
  if (diffWeek < 5) return `${diffWeek} week${diffWeek !== 1 ? 's' : ''} ago`;
  if (diffMonth < 12) return `${diffMonth} month${diffMonth !== 1 ? 's' : ''} ago`;
  return formatDate(date);
}

function PriorityIcon({ priority }: { priority: Priority }) {
  switch (priority) {
    case 'critical':
      return <Flame className="h-4 w-4 text-red-600" />;
    case 'high':
      return <ArrowUp className="h-4 w-4 text-orange-500" />;
    case 'normal':
      return <Minus className="h-4 w-4 text-blue-500" />;
    case 'low':
      return <ArrowDown className="h-4 w-4 text-muted-foreground" />;
  }
}

type SortKey = 'newest' | 'oldest' | 'recently-updated' | 'most-commented';

const sortLabels: Record<SortKey, string> = {
  newest: 'Newest',
  oldest: 'Oldest',
  'recently-updated': 'Recently updated',
  'most-commented': 'Most commented',
};

// Rows per page is user-configurable (see pageSize state); options below.
const PAGE_SIZE_OPTIONS = [10, 20, 50, 100];
// The API returns issues in windows (skip/limit + total). We load up to MAX_LOADED
// issues so the client-side filters, tab counts, and pagination below operate over
// the whole repo instead of a silent first-100 window (#214). Repos larger than
// MAX_LOADED surface an explicit notice — no silent truncation.
const PAGE = 100;
const MAX_LOADED = 2000;

// ---------- Component ----------

export default function IssuesPage() {
  const params = useParams<{ owner: string; repo: string }>();
  const owner = params.owner;
  const repo = params.repo;

  const [stateFilter, setStateFilter] = useState<'open' | 'closed' | 'all'>('open');
  const [searchQuery, setSearchQuery] = useState('');
  const [labelFilter, setLabelFilter] = useState<string | null>(null);
  const [assigneeFilter, setAssigneeFilter] = useState<string | null>(null);
  const [milestoneFilter, setMilestoneFilter] = useState<string | null>(null);
  // Release filter: null = all, '__backlog__' = no release (uncommitted), else a release id.
  const [releaseFilter, setReleaseFilter] = useState<string | null>(null);
  const [movingNum, setMovingNum] = useState<number | null>(null);  // per-row release change in flight
  // Spec filter (deep-linked from a spec's coverage panel): scope the list to one document's
  // issues. `specNumbers` null = still loading / not set; a Set = the doc's issue numbers.
  const [specDocId, setSpecDocId] = useState<string | null>(null);
  const [specTitle, setSpecTitle] = useState<string | null>(null);
  const [specNumbers, setSpecNumbers] = useState<Set<number> | null>(null);
  const [sortBy, setSortBy] = useState<SortKey>('newest');
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(20);   // rows per page — user-configurable (10/20/50/100)
  const [apiIssues, setApiIssues] = useState<Issue[] | null>(null);
  const [totalAvailable, setTotalAvailable] = useState(0);

  // "Ready to work" mode: the dependency-aware, priority-ordered agent queue
  // (?ready=true), shown with a Claim action. Kept as a separate dataset so the
  // Open/Closed counts stay correct from the full list.
  const [readyMode, setReadyMode] = useState(false);
  const [readyIssues, setReadyIssues] = useState<Issue[] | null>(null);
  // "Dev Done" review queue: agent-finished work (status=dev_done, still open) awaiting
  // human review + close. Derived from the already-loaded list, so no extra fetch.
  const [devDoneMode, setDevDoneMode] = useState(false);
  const [claimingNum, setClaimingNum] = useState<number | null>(null);
  const [claimError, setClaimError] = useState<string | null>(null);
  // Epics/parents the user has expanded. Empty = everything COLLAPSED (default), so the list opens
  // compact with epics as single rows; expand the ones you want to drill into.
  const [expandedEpics, setExpandedEpics] = useState<Set<number>>(new Set());
  const toggleExpand = (n: number) =>
    setExpandedEpics((prev) => {
      const next = new Set(prev);
      next.has(n) ? next.delete(n) : next.add(n);
      return next;
    });

  // Fetch real issues from the API. A failed fetch leaves apiIssues null so the
  // loading skeleton stays until the request settles; empty data is a real
  // "no issues" state handled by the list below.
  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        // First window tells us the true total; page the rest so nothing past the
        // first 100 is silently hidden.
        const first = await apiFetch<{ issues: any[]; total: number }>(
          `/repos/${owner}/${repo}/issues?limit=${PAGE}&skip=0`
        );
        if (cancelled) return;
        const total = first?.total ?? (first?.issues?.length || 0);
        let all = first?.issues || [];
        const cap = Math.min(total, MAX_LOADED);
        const rest = [];
        for (let skip = PAGE; skip < cap; skip += PAGE) {
          rest.push(
            apiFetch<{ issues: any[] }>(`/repos/${owner}/${repo}/issues?limit=${PAGE}&skip=${skip}`)
          );
        }
        const pages = await Promise.all(rest);
        if (cancelled) return;
        for (const p of pages) all = all.concat(p?.issues || []);
        setApiIssues(all.map(mapIssue));
        setTotalAvailable(total);
      } catch {
        // Treat a failed fetch as "no issues" rather than fabricating data.
        if (!cancelled) {
          setApiIssues([]);
          setTotalAvailable(0);
        }
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [owner, repo]);

  // Deep-link filters from the URL (e.g. a spec's "unscheduled" list links here as
  // ?release=backlog&spec=<docId>&specTitle=<name>). Read once on mount.
  const searchParams = useSearchParams();
  useEffect(() => {
    if (searchParams.get('release') === 'backlog') setReleaseFilter('__backlog__');
    const spec = searchParams.get('spec');
    if (spec) {
      setSpecDocId(spec);
      setSpecTitle(searchParams.get('specTitle'));
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // When scoping to a spec, resolve its issue numbers (reverse of the issue→spec link).
  useEffect(() => {
    if (!specDocId) { setSpecNumbers(null); return; }
    let cancelled = false;
    apiFetch<any[]>(`/repos/${owner}/${repo}/documents/${specDocId}/issues`)
      .then((rows) => { if (!cancelled) setSpecNumbers(new Set((rows || []).map((r) => r.number))); })
      .catch(() => { if (!cancelled) setSpecNumbers(new Set()); });
    return () => { cancelled = true; };
  }, [owner, repo, specDocId]);

  // Ready-to-work queue (lazy: only fetched once Ready mode is on, and after a claim).
  const loadReady = useMemo(
    () => () => {
      setReadyIssues(null);
      apiFetch<{ issues: any[] }>(`/repos/${owner}/${repo}/issues?ready=true&limit=100`)
        .then((data) => setReadyIssues((data?.issues || []).map(mapIssue)))
        .catch(() => setReadyIssues([]));
    },
    [owner, repo]
  );

  useEffect(() => {
    if (readyMode) loadReady();
  }, [readyMode, loadReady]);

  async function handleClaim(e: React.MouseEvent, issueNumber: number) {
    e.preventDefault();
    e.stopPropagation();
    setClaimError(null);
    setClaimingNum(issueNumber);
    try {
      await apiFetch(`/repos/${owner}/${repo}/agent/claim-issue?issue_number=${issueNumber}`, {
        method: 'POST',
        body: JSON.stringify({ agent_name: 'web-user' }),
      });
      loadReady(); // claimed issue is now locked/in-progress and leaves the queue
    } catch (err: any) {
      // 423 = spec not agent-ready, or already claimed by someone else.
      setClaimError(
        err?.message?.includes('423') || /lock|ready/i.test(err?.message || '')
          ? `Couldn't claim #${issueNumber}: its spec isn't agent-ready or it's already claimed.`
          : `Couldn't claim #${issueNumber}: ${err?.message || 'request failed'}`
      );
    } finally {
      setClaimingNum(null);
    }
  }

  const selectState = (s: 'open' | 'closed' | 'all') => {
    setReadyMode(false);
    setDevDoneMode(false);
    handleFilterChange(setStateFilter, s);
  };
  const selectReady = () => {
    setReadyMode(true);
    setDevDoneMode(false);
    setPage(1);
  };
  const selectDevDone = () => {
    setDevDoneMode(true);
    setReadyMode(false);
    setPage(1);
  };

  // Real filter-option data (these endpoints return bare arrays).
  const { data: realLabels } = useApi<any[]>(`/repos/${owner}/${repo}/issues/labels`);
  const { data: realMilestones } = useApi<any[]>(`/repos/${owner}/${repo}/issues/milestones`);
  const { data: releasesResp } = useApi<{ releases: any[] }>(`/repos/${owner}/${repo}/releases`);
  const allLabels = (realLabels ?? []).map((l: any) => ({ name: l.name, color: l.color, description: l.description || '' }));
  const allMilestones = (realMilestones ?? []).map((m: any) => ({ title: m.title, dueOn: m.due_date || null }));
  const allReleases: { id: string; name: string }[] = (releasesResp?.releases ?? []).map((r: any) => ({ id: r.id, name: r.name }));
  const releaseNameById = useMemo(
    () => new Map(allReleases.map((r) => [r.id, r.name])),
    [releasesResp],
  );

  // Promote/demote a single issue: set its release (or null = send to backlog). Reuses the
  // same PATCH the issue page uses; updates the local list so the row + backlog filter react.
  const handleSetIssueRelease = async (issueNumber: number, releaseId: string | null) => {
    setMovingNum(issueNumber);
    try {
      await apiFetch(`/repos/${owner}/${repo}/issues/${issueNumber}`, {
        method: 'PATCH', body: JSON.stringify({ release_id: releaseId }),
      });
      setApiIssues((cur) =>
        (cur ?? []).map((i) => (i.number === issueNumber ? { ...i, releaseId } : i)),
      );
      toast.success(releaseId ? 'Added to release.' : 'Moved to backlog.');
    } catch (e: any) {
      // e.g. 409 when the current release's scope is locked — surface the server reason.
      toast.error(e?.message || 'Could not change the release for this issue.');
    } finally {
      setMovingNum(null);
    }
  };

  const isLoading = readyMode ? readyIssues === null : apiIssues === null;  // fetch still in flight
  const issues = apiIssues ?? [];  // full list — drives Open/Closed counts + assignee options
  // The list actually shown: the ready queue in Ready mode, else the full list.
  const baseList = readyMode ? (readyIssues ?? []) : issues;

  // Assignees are derived from the issues we already loaded (deduped by username).
  const allAssignees = Array.from(
    new Map(
      (issues ?? [])
        .flatMap((i: any) => i.assignees || [])
        .filter((a: any) => a && a.username)
        .map((a: any) => [a.username, { username: a.username, avatarUrl: a.avatarUrl ?? null }])
    ).values()
  );

  const openCount = issues.filter((i) => i.state === 'open').length;
  const closedCount = issues.filter((i) => i.state === 'closed').length;
  const devDoneCount = issues.filter((i) => i.status === 'dev_done').length;

  const filteredAndSorted = useMemo(() => {
    let result = [...baseList];

    // Dev Done review queue: agent-finished work awaiting human review + close.
    if (devDoneMode) {
      result = result.filter((i) => i.status === 'dev_done');
    }

    // State filter — skipped in Ready/Dev Done mode (those slice on their own axis).
    if (!readyMode && !devDoneMode && stateFilter !== 'all') {
      result = result.filter((i) => i.state === stateFilter);
    }

    // Search
    if (searchQuery.trim()) {
      const q = searchQuery.toLowerCase();
      result = result.filter(
        (i) =>
          i.title.toLowerCase().includes(q) ||
          i.body.toLowerCase().includes(q) ||
          `#${i.number}`.includes(q)
      );
    }

    // Label filter
    if (labelFilter) {
      result = result.filter((i) => i.labels.some((l) => l.name === labelFilter));
    }

    // Assignee filter
    if (assigneeFilter) {
      result = result.filter((i) =>
        i.assignees.some((a) => a.username === assigneeFilter)
      );
    }

    // Milestone filter
    if (milestoneFilter) {
      result = result.filter((i) => i.milestone?.title === milestoneFilter);
    }

    // Release / backlog filter. '__backlog__' = uncommitted (no release); else a release id.
    if (releaseFilter === '__backlog__') {
      result = result.filter((i) => i.releaseId == null);
    } else if (releaseFilter) {
      result = result.filter((i) => i.releaseId === releaseFilter);
    }

    // Spec scope — only this document's issues (deep-linked from its coverage panel).
    if (specDocId && specNumbers) {
      result = result.filter((i) => specNumbers.has(i.number));
    }

    // Sort — skipped in Ready mode to preserve the server's priority-then-age order.
    if (!readyMode) {
      result.sort((a, b) => {
        switch (sortBy) {
          case 'newest':
            return new Date(b.createdAt).getTime() - new Date(a.createdAt).getTime();
          case 'oldest':
            return new Date(a.createdAt).getTime() - new Date(b.createdAt).getTime();
          case 'recently-updated':
            return new Date(b.updatedAt).getTime() - new Date(a.updatedAt).getTime();
          case 'most-commented':
            return b.comments - a.comments;
          default:
            return 0;
        }
      });
    }

    return result;
  }, [baseList, readyMode, devDoneMode, stateFilter, searchQuery, labelFilter, assigneeFilter, milestoneFilter, releaseFilter, specDocId, specNumbers, sortBy]);

  // Epic→children tree. Only in the normal state views — Ready mode keeps the server's
  // priority order and Dev Done is a flat review queue, so both render flat.
  const treeMode = !readyMode && !devDoneMode;

  // Numbers present in the current filtered view: a child only nests when its parent is
  // also visible here (else it surfaces as its own top-level row so it's never lost).
  const presentNumbers = useMemo(
    () => new Set(filteredAndSorted.map((i) => i.number)),
    [filteredAndSorted]
  );

  // parent number → its children (in filtered order).
  const childrenByParent = useMemo(() => {
    const m = new Map<number, Issue[]>();
    if (!treeMode) return m;
    for (const i of filteredAndSorted) {
      if (i.parentNumber != null && presentNumbers.has(i.parentNumber)) {
        const arr = m.get(i.parentNumber);
        if (arr) arr.push(i);
        else m.set(i.parentNumber, [i]);
      }
    }
    return m;
  }, [filteredAndSorted, presentNumbers, treeMode]);

  // Top-level rows: everything, minus issues nested under a visible parent.
  const roots = useMemo(() => {
    if (!treeMode) return filteredAndSorted;
    return filteredAndSorted.filter(
      (i) => !(i.parentNumber != null && presentNumbers.has(i.parentNumber))
    );
  }, [filteredAndSorted, presentNumbers, treeMode]);

  // Pagination pages over top-level rows; children ride along under their parent.
  const totalPages = Math.max(1, Math.ceil(roots.length / pageSize));
  const currentPage = Math.min(page, totalPages);
  const paginatedRoots = roots.slice(
    (currentPage - 1) * pageSize,
    currentPage * pageSize
  );

  // Reset page when filters change
  const handleFilterChange = (setter: (val: any) => void, val: any) => {
    setter(val);
    setPage(1);
  };

  // A single issue row. `depth` indents nested children; a chevron toggles an epic/parent's
  // children (a spacer keeps leaf rows aligned). Children ride under their parent via renderNode.
  const renderIssueRow = (issue: Issue, depth: number, childCount: number, isCollapsed: boolean) => (
    <Link
      key={issue.id}
      href={`/${owner}/${repo}/issues/${issue.number}`}
      className="flex items-start gap-3 py-3 pr-4 transition-colors hover:bg-muted/60 cursor-pointer"
      style={{ paddingLeft: 16 + depth * 24 }}
    >
      {/* Expand/collapse toggle for parents; alignment spacer for leaves */}
      {childCount > 0 ? (
        <button
          type="button"
          aria-label={isCollapsed ? 'Expand child issues' : 'Collapse child issues'}
          onClick={(e) => { e.preventDefault(); e.stopPropagation(); toggleExpand(issue.number); }}
          className="mt-1 flex-shrink-0 rounded p-0.5 text-muted-foreground hover:bg-muted hover:text-foreground"
        >
          {isCollapsed ? <ChevronRight className="h-4 w-4" /> : <ChevronDown className="h-4 w-4" />}
        </button>
      ) : (
        <span className="mt-1 h-5 w-5 flex-shrink-0" aria-hidden />
      )}

      {/* State icon */}
      <div className="mt-1 flex-shrink-0">
        {issue.state === 'open' ? (
          <AlertCircle className="h-5 w-5 text-green-600" />
        ) : (
          <CheckCircle className="h-5 w-5 text-purple-600" />
        )}
      </div>

      {/* Content */}
      <div className="flex-1 min-w-0">
        <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
          <IssueTypeBadge type={issue.type} hideTask />
          <span className="text-base font-semibold text-foreground hover:text-primary hover:underline leading-tight">
            {issue.title}
          </span>
          {childCount > 0 && (
            <Badge variant="secondary" className="text-[10px] px-1.5 py-0" title="Child issues">
              {childCount} {childCount === 1 ? 'child' : 'children'}
            </Badge>
          )}
          {issue.createdVia === 'agent' && (
            <Badge
              variant="outline"
              className="gap-1 text-[10px] px-1.5 py-0 border-violet-300 text-violet-600 dark:border-violet-700 dark:text-violet-300"
              title="Created by an agent (via the API / MCP)"
            >
              🤖 agent
            </Badge>
          )}
          {issue.labels.map((label) => (
            <Badge
              key={label.name}
              variant="outline"
              className="cursor-pointer text-[11px] px-2 py-0"
              style={{
                backgroundColor: `${label.color}18`,
                borderColor: label.color,
                color: label.color,
              }}
              onClick={(e) => { e.preventDefault(); handleFilterChange(setLabelFilter, label.name); }}
            >
              {label.name}
            </Badge>
          ))}
        </div>

        <div className="flex items-center gap-2 mt-1 text-xs text-muted-foreground">
          <span>#{issue.number}</span>
          <span>opened {relativeTime(issue.createdAt)}</span>
          <span>by {issue.author.username}</span>
          {issue.milestone && (
            <>
              <span className="hidden sm:inline">-</span>
              <span className="hidden sm:inline">{issue.milestone.title}</span>
            </>
          )}
        </div>
      </div>

      {/* Right-side indicators */}
      <div className="flex items-center gap-4 flex-shrink-0 mt-0.5">
        {/* Lock state */}
        {issue.isLocked && (
          <Badge
            variant="outline"
            className="gap-1 text-[10px] px-1.5 py-0 border-amber-300 text-amber-600 dark:border-amber-700 dark:text-amber-300"
            title={issue.lockedAt ? `Claimed ${relativeTime(issue.lockedAt)}` : 'Claimed'}
          >
            <Lock className="h-3 w-3" />
            Claimed
          </Badge>
        )}

        {/* Claim action — only in Ready mode, only for unclaimed issues */}
        {readyMode && !issue.isLocked && (
          <Button
            variant="outline"
            size="sm"
            className="h-7"
            disabled={claimingNum === issue.number}
            onClick={(e) => handleClaim(e, issue.number)}
          >
            {claimingNum === issue.number ? (
              <Loader2 className="h-3 w-3 animate-spin" />
            ) : (
              'Claim'
            )}
          </Button>
        )}

        {/* Release / backlog — inline promote (backlog → release) or demote (→ backlog) */}
        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <button
              type="button"
              onClick={(e) => { e.preventDefault(); e.stopPropagation(); }}
              title={issue.releaseId ? 'Release — click to move' : 'In the backlog — click to schedule'}
              className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[11px] transition-colors hover:bg-accent ${
                issue.releaseId ? 'text-foreground' : 'text-muted-foreground border-dashed'
              }`}
            >
              {movingNum === issue.number ? (
                <Loader2 className="h-3 w-3 animate-spin" />
              ) : issue.releaseId ? (
                <Rocket className="h-3 w-3" />
              ) : (
                <Inbox className="h-3 w-3" />
              )}
              <span className="max-w-[110px] truncate">
                {issue.releaseId ? releaseNameById.get(issue.releaseId) ?? 'Release' : 'Backlog'}
              </span>
            </button>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="end" onClick={(e) => e.stopPropagation()}>
            <DropdownMenuItem
              className="cursor-pointer"
              disabled={issue.releaseId == null}
              onClick={(e) => { e.preventDefault(); e.stopPropagation(); handleSetIssueRelease(issue.number, null); }}
            >
              <Inbox className="mr-2 h-3.5 w-3.5" /> Backlog (no release)
            </DropdownMenuItem>
            {allReleases.length > 0 && <DropdownMenuSeparator />}
            {allReleases.map((r) => (
              <DropdownMenuItem
                key={r.id}
                className={`cursor-pointer ${issue.releaseId === r.id ? 'font-semibold' : ''}`}
                onClick={(e) => { e.preventDefault(); e.stopPropagation(); handleSetIssueRelease(issue.number, r.id); }}
              >
                <Rocket className="mr-2 h-3.5 w-3.5" /> {r.name}
              </DropdownMenuItem>
            ))}
          </DropdownMenuContent>
        </DropdownMenu>

        {/* Priority */}
        <div title={`Priority: ${issue.priority}`}>
          <PriorityIcon priority={issue.priority} />
        </div>

        {/* Assignees */}
        {issue.assignees.length > 0 && (
          <div className="flex -space-x-1.5">
            {issue.assignees.slice(0, 3).map((a, idx) => (
              <Avatar key={idx} className="h-6 w-6 border-2 border-background" title={a.username}>
                <AvatarFallback className="text-[10px]">
                  {a.username.charAt(0).toUpperCase()}
                </AvatarFallback>
              </Avatar>
            ))}
            {issue.assignees.length > 3 && (
              <span className="flex items-center justify-center h-6 w-6 rounded-full bg-muted border-2 border-background text-[10px] font-medium text-muted-foreground">
                +{issue.assignees.length - 3}
              </span>
            )}
          </div>
        )}

        {/* Comments */}
        {issue.comments > 0 && (
          <span className="flex items-center gap-1 text-xs text-muted-foreground">
            <MessageSquare className="h-4 w-4" />
            <span>{issue.comments}</span>
          </span>
        )}
      </div>
    </Link>
  );

  // Recursively render an issue and (unless collapsed) its children, indented one level deeper.
  const renderNode = (issue: Issue, depth: number) => {
    const kids = childrenByParent.get(issue.number) ?? [];
    const isCollapsed = !expandedEpics.has(issue.number);  // collapsed by default until expanded
    return (
      <Fragment key={issue.id}>
        {renderIssueRow(issue, depth, kids.length, isCollapsed)}
        {!isCollapsed && kids.map((kid) => renderNode(kid, depth + 1))}
      </Fragment>
    );
  };

  const breadcrumbs = [
    { title: 'Repositories', href: '/repositories' },
    { title: owner, href: `/${owner}` },
    { title: repo, href: `/${owner}/${repo}` },
    { title: 'Issues', isCurrentPage: true },
  ];

  const hasActiveFilters = labelFilter || assigneeFilter || milestoneFilter || releaseFilter || specDocId || searchQuery.trim();

  return (
    <div className="space-y-6">
      <div className="container mx-auto px-4 py-4">
        <Breadcrumb items={breadcrumbs} />
      </div>

      <div className="container mx-auto px-4 py-6 space-y-4">
        {/* Header row */}
        <div className="flex items-center justify-between gap-3">
          <div className="flex min-w-0 items-center gap-3">
            <h1 className="text-2xl font-bold">Issues</h1>
            <ProjectSwitcher owner={owner} repo={repo} />
          </div>
          <Button asChild>
            <Link href={`/${owner}/${repo}/issues/new`}>
              <Plus className="h-4 w-4 mr-2" />
              New issue
            </Link>
          </Button>
        </div>

        {/* Loading State */}
        {isLoading && (
          <>
            {/* Toolbar skeleton */}
            <div className="flex flex-wrap items-center gap-2">
              <Skeleton className="h-9 w-28" />
              <Skeleton className="h-9 w-28" />
              <Skeleton className="h-9 w-28" />
              <Skeleton className="h-9 w-28" />
            </div>
            {/* Issue-row skeletons */}
            <div className="rounded-xl border border-border divide-y divide-border overflow-hidden">
              {Array.from({ length: 8 }).map((_, i) => (
                <Skeleton key={i} className="h-14 w-full rounded-none" />
              ))}
            </div>
          </>
        )}

        {!isLoading && (<>
        {/* Filter bar */}
        <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
          {/* State tabs */}
          <div className="flex items-center gap-1 border rounded-lg p-1 bg-muted/40 self-start">
            <button
              onClick={() => selectState('open')}
              className={`flex items-center gap-1.5 px-3 py-1.5 rounded-md text-sm font-medium transition-colors ${
                !readyMode && stateFilter === 'open'
                  ? 'bg-background text-foreground shadow-sm'
                  : 'text-muted-foreground hover:text-foreground'
              }`}
            >
              <AlertCircle className="h-4 w-4" />
              {openCount} Open
            </button>
            <button
              onClick={() => selectState('closed')}
              className={`flex items-center gap-1.5 px-3 py-1.5 rounded-md text-sm font-medium transition-colors ${
                !readyMode && stateFilter === 'closed'
                  ? 'bg-background text-foreground shadow-sm'
                  : 'text-muted-foreground hover:text-foreground'
              }`}
            >
              <CheckCircle className="h-4 w-4" />
              {closedCount} Closed
            </button>
            <button
              onClick={() => selectState('all')}
              className={`flex items-center gap-1.5 px-3 py-1.5 rounded-md text-sm font-medium transition-colors ${
                !readyMode && stateFilter === 'all'
                  ? 'bg-background text-foreground shadow-sm'
                  : 'text-muted-foreground hover:text-foreground'
              }`}
            >
              <CircleDot className="h-4 w-4" />
              All
            </button>
            <div className="w-px self-stretch bg-border mx-0.5" />
            <button
              onClick={selectReady}
              title="Ready to work: open issues with no open blockers, priority-ordered — claimable by an agent."
              className={`flex items-center gap-1.5 px-3 py-1.5 rounded-md text-sm font-medium transition-colors ${
                readyMode
                  ? 'bg-background text-foreground shadow-sm'
                  : 'text-muted-foreground hover:text-foreground'
              }`}
            >
              <Zap className="h-4 w-4 text-amber-500" />
              Ready to work
            </button>
            <button
              onClick={selectDevDone}
              title="Dev Done: agent-finished work awaiting human review and close."
              className={`flex items-center gap-1.5 px-3 py-1.5 rounded-md text-sm font-medium transition-colors ${
                devDoneMode
                  ? 'bg-background text-foreground shadow-sm'
                  : 'text-muted-foreground hover:text-foreground'
              }`}
            >
              <CheckCircle className="h-4 w-4 text-violet-500" />
              {devDoneCount} Dev Done
            </button>
          </div>

          {/* Search */}
          <div className="relative flex-1 max-w-md">
            <Search className="absolute left-3 top-1/2 -translate-y-1/2 text-muted-foreground h-4 w-4" />
            <Input
              placeholder="Search issues..."
              className="pl-9"
              value={searchQuery}
              onChange={(e) => handleFilterChange(setSearchQuery, e.target.value)}
            />
          </div>
        </div>

        {/* Secondary filters */}
        <div className="flex flex-wrap items-center gap-2">
          {/* Label filter */}
          <DropdownMenu>
            <DropdownMenuTrigger className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-md border text-sm font-medium hover:bg-accent transition-colors">
              <Tag className="h-3.5 w-3.5" />
              {labelFilter || 'Label'}
              <ChevronDown className="h-3.5 w-3.5 opacity-50" />
            </DropdownMenuTrigger>
            <DropdownMenuContent align="start">
              <DropdownMenuItem
                className="cursor-pointer"
                onClick={() => handleFilterChange(setLabelFilter, null)}
              >
                All labels
              </DropdownMenuItem>
              <DropdownMenuSeparator />
              {allLabels.map((label) => (
                <DropdownMenuItem
                  key={label.name}
                  className="cursor-pointer"
                  onClick={() => handleFilterChange(setLabelFilter, label.name)}
                >
                  <div className="flex items-center gap-2">
                    <span
                      className="h-3 w-3 rounded-full inline-block"
                      style={{ backgroundColor: label.color }}
                    />
                    <span>{label.name}</span>
                  </div>
                </DropdownMenuItem>
              ))}
            </DropdownMenuContent>
          </DropdownMenu>

          {/* Assignee filter */}
          <DropdownMenu>
            <DropdownMenuTrigger className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-md border text-sm font-medium hover:bg-accent transition-colors">
              <User className="h-3.5 w-3.5" />
              {assigneeFilter || 'Assignee'}
              <ChevronDown className="h-3.5 w-3.5 opacity-50" />
            </DropdownMenuTrigger>
            <DropdownMenuContent align="start">
              <DropdownMenuItem
                className="cursor-pointer"
                onClick={() => handleFilterChange(setAssigneeFilter, null)}
              >
                All assignees
              </DropdownMenuItem>
              <DropdownMenuSeparator />
              {allAssignees.map((a) => (
                <DropdownMenuItem
                  key={a.username}
                  className="cursor-pointer"
                  onClick={() => handleFilterChange(setAssigneeFilter, a.username)}
                >
                  <div className="flex items-center gap-2">
                    <Avatar className="h-5 w-5">
                      <AvatarFallback className="text-[10px]">
                        {a.username.charAt(0).toUpperCase()}
                      </AvatarFallback>
                    </Avatar>
                    <span>{a.username}</span>
                  </div>
                </DropdownMenuItem>
              ))}
            </DropdownMenuContent>
          </DropdownMenu>

          {/* Milestone filter */}
          <DropdownMenu>
            <DropdownMenuTrigger className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-md border text-sm font-medium hover:bg-accent transition-colors">
              <Calendar className="h-3.5 w-3.5" />
              {milestoneFilter || 'Milestone'}
              <ChevronDown className="h-3.5 w-3.5 opacity-50" />
            </DropdownMenuTrigger>
            <DropdownMenuContent align="start">
              <DropdownMenuItem
                className="cursor-pointer"
                onClick={() => handleFilterChange(setMilestoneFilter, null)}
              >
                All milestones
              </DropdownMenuItem>
              <DropdownMenuSeparator />
              {allMilestones.map((m) => (
                <DropdownMenuItem
                  key={m.title}
                  className="cursor-pointer"
                  onClick={() => handleFilterChange(setMilestoneFilter, m.title)}
                >
                  {m.title}
                </DropdownMenuItem>
              ))}
            </DropdownMenuContent>
          </DropdownMenu>

          {/* Release / Backlog filter */}
          <DropdownMenu>
            <DropdownMenuTrigger className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-md border text-sm font-medium hover:bg-accent transition-colors">
              <Rocket className="h-3.5 w-3.5" />
              {releaseFilter === '__backlog__'
                ? 'Backlog'
                : releaseFilter
                  ? releaseNameById.get(releaseFilter) ?? 'Release'
                  : 'Release'}
              <ChevronDown className="h-3.5 w-3.5 opacity-50" />
            </DropdownMenuTrigger>
            <DropdownMenuContent align="start">
              <DropdownMenuItem className="cursor-pointer" onClick={() => handleFilterChange(setReleaseFilter, null)}>
                All releases
              </DropdownMenuItem>
              <DropdownMenuItem className="cursor-pointer" onClick={() => handleFilterChange(setReleaseFilter, '__backlog__')}>
                <Inbox className="mr-2 h-3.5 w-3.5" /> Backlog (no release)
              </DropdownMenuItem>
              {allReleases.length > 0 && <DropdownMenuSeparator />}
              {allReleases.map((r) => (
                <DropdownMenuItem key={r.id} className="cursor-pointer" onClick={() => handleFilterChange(setReleaseFilter, r.id)}>
                  {r.name}
                </DropdownMenuItem>
              ))}
            </DropdownMenuContent>
          </DropdownMenu>

          {/* Sort */}
          <DropdownMenu>
            <DropdownMenuTrigger className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-md border text-sm font-medium hover:bg-accent transition-colors ml-auto">
              <ArrowUpDown className="h-3.5 w-3.5" />
              Sort: {sortLabels[sortBy]}
              <ChevronDown className="h-3.5 w-3.5 opacity-50" />
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end">
              {(Object.keys(sortLabels) as SortKey[]).map((key) => (
                <DropdownMenuItem
                  key={key}
                  className={`cursor-pointer ${sortBy === key ? 'font-semibold' : ''}`}
                  onClick={() => setSortBy(key)}
                >
                  {sortLabels[key]}
                </DropdownMenuItem>
              ))}
            </DropdownMenuContent>
          </DropdownMenu>

          {/* Spec scope chip (deep-linked). Clearing it drops back to the full list. */}
          {specDocId && (
            <button
              type="button"
              onClick={() => { setSpecDocId(null); setSpecTitle(null); setSpecNumbers(null); setPage(1); }}
              title="Clear spec scope"
              className="inline-flex items-center gap-1.5 rounded-md border border-indigo-300 bg-indigo-50 px-3 py-1.5 text-sm font-medium text-indigo-700 hover:bg-indigo-100 dark:border-indigo-800 dark:bg-indigo-950/40 dark:text-indigo-300"
            >
              <Boxes className="h-3.5 w-3.5" />
              Spec: {specTitle || 'selected'}
              <X className="h-3.5 w-3.5 opacity-70" />
            </button>
          )}

          {/* Clear filters */}
          {hasActiveFilters && (
            <Button
              variant="ghost"
              size="sm"
              className="text-muted-foreground"
              onClick={() => {
                setSearchQuery('');
                setLabelFilter(null);
                setAssigneeFilter(null);
                setMilestoneFilter(null);
                setReleaseFilter(null);
                setSpecDocId(null);
                setSpecTitle(null);
                setSpecNumbers(null);
                setPage(1);
              }}
            >
              Clear filters
            </Button>
          )}
        </div>

        {/* Issues list */}
        <div className="rounded-xl border border-border overflow-hidden">
          {/* List header */}
          <div className="flex items-center gap-2 px-4 py-3 bg-muted border-b border-border text-sm text-muted-foreground font-medium">
            <span>
              {filteredAndSorted.length} issue{filteredAndSorted.length !== 1 ? 's' : ''}
            </span>
            {readyMode && (
              <span className="flex items-center gap-1 text-xs font-normal text-amber-600 dark:text-amber-300">
                <Zap className="h-3.5 w-3.5" />
                Ready to work — open & unblocked, priority-ordered. Blocked issues are hidden until their dependencies close.
              </span>
            )}
            {!readyMode && totalAvailable > issues.length && (
              <span className="text-xs font-normal text-amber-600 dark:text-amber-300">
                Showing the first {issues.length.toLocaleString()} of {totalAvailable.toLocaleString()} issues — narrow with filters to see the rest.
              </span>
            )}
          </div>

          {/* Claim error */}
          {claimError && (
            <div className="px-4 py-2 bg-red-50 dark:bg-red-950/30 border-b border-red-200 dark:border-red-900 text-sm text-red-700 dark:text-red-300">
              {claimError}
            </div>
          )}

          {/* Issue rows */}
          {paginatedRoots.length > 0 ? (
            <div className="divide-y divide-border">
              {paginatedRoots.map((root) => renderNode(root, 0))}
            </div>
          ) : (
            <div className="py-16 text-center">
              <CircleDot className="h-12 w-12 text-muted-foreground mx-auto mb-4" />
              <h3 className="text-lg font-semibold mb-1">No issues found</h3>
              <p className="text-muted-foreground text-sm mb-4">
                {hasActiveFilters
                  ? 'Try adjusting your filters or search query.'
                  : readyMode
                  ? 'Nothing is ready to work right now — issues are either closed, already claimed, or blocked by open dependencies.'
                  : stateFilter === 'open'
                  ? 'There are no open issues. Great job!'
                  : stateFilter === 'closed'
                  ? 'No closed issues yet.'
                  : 'No issues have been created yet.'}
              </p>
              {!hasActiveFilters && (
                <Button asChild>
                  <Link href={`/${owner}/${repo}/issues/new`}>
                    <Plus className="h-4 w-4 mr-2" />
                    Create an issue
                  </Link>
                </Button>
              )}
            </div>
          )}
        </div>

        {/* Pagination + per-page selector (shown whenever there are results) */}
        {roots.length > 0 && (
          <div className="flex flex-col gap-3 pt-2 sm:flex-row sm:items-center sm:justify-between">
            <div className="flex flex-wrap items-center gap-3">
              <p className="text-sm text-muted-foreground">
                Showing {(currentPage - 1) * pageSize + 1}-
                {Math.min(currentPage * pageSize, roots.length)} of{' '}
                {roots.length}
                {treeMode && roots.length !== filteredAndSorted.length &&
                  ` top-level (${filteredAndSorted.length} total)`}
              </p>
              {/* Rows per page */}
              <DropdownMenu>
                <DropdownMenuTrigger className="inline-flex items-center gap-1.5 rounded-md border px-2.5 py-1.5 text-sm font-medium hover:bg-accent transition-colors">
                  {pageSize} / page
                  <ChevronDown className="h-3.5 w-3.5 opacity-50" />
                </DropdownMenuTrigger>
                <DropdownMenuContent align="start">
                  {PAGE_SIZE_OPTIONS.map((n) => (
                    <DropdownMenuItem
                      key={n}
                      className={`cursor-pointer ${n === pageSize ? 'font-semibold' : ''}`}
                      onClick={() => { setPageSize(n); setPage(1); }}
                    >
                      {n} per page
                    </DropdownMenuItem>
                  ))}
                </DropdownMenuContent>
              </DropdownMenu>
            </div>
            {totalPages > 1 && (
              <div className="flex items-center gap-2">
                <Button
                  variant="outline"
                  size="sm"
                  disabled={currentPage <= 1}
                  onClick={() => setPage((p) => Math.max(1, p - 1))}
                >
                  <ChevronLeft className="h-4 w-4" />
                  Previous
                </Button>
                <span className="px-1 text-sm text-muted-foreground">
                  Page {currentPage} of {totalPages}
                </span>
                <Button
                  variant="outline"
                  size="sm"
                  disabled={currentPage >= totalPages}
                  onClick={() => setPage((p) => Math.min(totalPages, p + 1))}
                >
                  Next
                  <ChevronRight className="h-4 w-4" />
                </Button>
              </div>
            )}
          </div>
        )}
        </>)}
      </div>
    </div>
  );
}
