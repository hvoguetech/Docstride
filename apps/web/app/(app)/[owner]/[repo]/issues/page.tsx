'use client';
import { formatDate, formatDateTime } from '@/lib/format-date';

import { useState, useMemo, useEffect, Fragment } from 'react';
import { useParams, useRouter, useSearchParams } from 'next/navigation';
import { apiFetch, useApi } from '@/lib/use-api';
import { toast } from 'sonner';
import { Card, CardContent } from '@/components/ui/card';
import { Badge } from '@/components/ui/badge';
import { IssueTypeBadge } from '@/components/issue-type-badge';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Skeleton } from '@/components/ui/skeleton';
import { Avatar, AvatarFallback } from '@/components/ui/avatar';
import { ProjectSwitcher } from '@/components/navigation/project-switcher';
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from '@/components/ui/tooltip';
import { AssistantSlot } from '@/components/workspace/assistant-shell';
import { useCurrentUser } from '@/lib/use-current-user';
import { NewIssueSheet } from './new-issue-sheet';
import { EditStatusesSheet } from './edit-statuses-sheet';
import { StatusTimeCard } from './status-time-card';
import { PriorityBars, StatusGlyph } from '@/components/issues/status-glyph';
import { StatusSourceIcon } from '@/components/issues/status-source';
import { columnOf, groupBoard, useRepoStatuses } from '@/lib/repo-statuses';
import { cn } from '@/lib/utils';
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
  Table,
  LayoutGrid,
  SquareKanban,
  RotateCcw,
  Circle,
  XOctagon,
  CheckCircle2,
  MessageCircle,
  Eye,
  EyeOff,
  Settings2,
  Target,
} from 'lucide-react';
import Link from 'next/link';
import {
  DndContext, DragOverlay, KeyboardSensor, PointerSensor, useDraggable, useDroppable, useSensor, useSensors,
  type DragEndEvent, type DragStartEvent,
} from '@dnd-kit/core';

type Priority = 'critical' | 'high' | 'normal' | 'low';

interface Issue {
  id: string;
  number: number;
  title: string;
  body: string;
  type: string;
  state: 'open' | 'closed';
  status: string | null;
  // Who last set the status (person / agent / auto), by whom, when and why — the card's person / robot icon.
  statusSource: string | null;
  statusSetBy: string | null;
  statusSetAt: string | null;
  statusNote: string | null;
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
    statusSource: iss.status_source ?? null,
    statusSetBy: iss.status_set_by ?? null,
    statusSetAt: iss.status_set_at ?? null,
    statusNote: iss.status_note ?? null,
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
  // Short units: 1 min / 7 mins, 1 hr / 3 hrs, 1 day / 4 days, 1 wk / 2 wks, 1 mo / 5 mos.
  if (diffMin < 60) return `${diffMin} min${diffMin !== 1 ? 's' : ''} ago`;
  if (diffHr < 24) return `${diffHr} hr${diffHr !== 1 ? 's' : ''} ago`;
  if (diffDay < 7) return `${diffDay} day${diffDay !== 1 ? 's' : ''} ago`;
  if (diffWeek < 5) return `${diffWeek} wk${diffWeek !== 1 ? 's' : ''} ago`;
  if (diffMonth < 12) return `${diffMonth} mo${diffMonth !== 1 ? 's' : ''} ago`;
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

const PRIORITY_LABEL: Record<string, string> = { critical: 'Critical', high: 'High', normal: 'Normal', low: 'Low' };

/** Priority as its arrow plus the word, so it reads without a legend. */
function PriorityLabel({ priority }: { priority: Priority }) {
  return (
    <span className="inline-flex items-center gap-1.5 text-[12.5px] text-foreground/75">
      <PriorityIcon priority={priority} />
      {PRIORITY_LABEL[priority] ?? priority}
    </span>
  );
}

/** "Nov 25" (with the year when it isn't this year). */
const shortDate = (iso: string) => {
  const d = new Date(iso);
  if (isNaN(d.getTime())) return '';
  const sameYear = d.getFullYear() === new Date().getFullYear();
  return d.toLocaleDateString('en-US', sameYear ? { month: 'short', day: 'numeric' } : { month: 'short', day: 'numeric', year: '2-digit' });
};

/** The rounded pills on the right of a table row (sub-issues, labels, milestone). */
const rowPill = 'inline-flex h-6 shrink-0 items-center gap-1.5 rounded-full border border-border bg-card px-2 text-[12px] text-foreground/90';
const labelColor = (c?: string | null) => (c ? (c.startsWith('#') ? c : `#${c}`) : 'hsl(var(--muted-foreground))');

/** A small ring that fills as sub-issues get done. */
function ProgressRing({ done, total }: { done: number; total: number }) {
  const r = 5.5, c = 2 * Math.PI * r, f = total ? done / total : 0;
  return (
    <svg aria-hidden width="14" height="14" viewBox="0 0 14 14" className="shrink-0 -rotate-90">
      <circle cx="7" cy="7" r={r} fill="none" stroke="currentColor" strokeWidth="1.6" className="text-primary/30" />
      <circle cx="7" cy="7" r={r} fill="none" stroke="currentColor" strokeWidth="1.6" strokeDasharray={c} strokeDashoffset={c * (1 - f)}
        strokeLinecap="round" className="text-primary" />
    </svg>
  );
}

/** A label as a pill in its own colour (.issue-label darkens the text so it stays readable). */
function LabelPill({ label, onClick }: {
  label: { name: string; color: string; description?: string };
  onClick?: (e: React.MouseEvent) => void;
}) {
  return (
    <span
      onClick={onClick}
      title={label.description || (onClick ? `Filter by ${label.name}` : undefined)}
      style={{ '--lc': label.color } as React.CSSProperties}
      className={cn('issue-label inline-flex h-[19px] shrink-0 items-center rounded-full border px-2 text-[11px] font-semibold leading-none', onClick && 'cursor-pointer')}
    >
      {label.name}
    </span>
  );
}

const initials = (name: string) => name.replace(/[^a-zA-Z0-9]/g, '').slice(0, 2).toUpperCase() || '?';

/** Assignee avatars in the theme colours — you in the accent colour, everyone else in its tint
 *  (the same as the Documents list). In dark mode you get the tint with an accent ring. */
function AssigneeStack({ people, me, size = 24 }: { people: { username: string }[]; me: string | null; size?: number }) {
  if (people.length === 0) return null;
  return (
    <span role="img" aria-label={`Assigned to ${people.map((p) => p.username).join(', ')}`} className="flex items-center">
      {people.slice(0, 3).map((a, i) => (
        <span
          key={a.username}
          title={a.username}
          // The first avatar sits on top, so each one's initials stay readable in the overlap.
          style={{ width: size, height: size, marginLeft: i ? -4 : 0, zIndex: people.length - i }}
          className={cn(
            'relative inline-flex shrink-0 items-center justify-center rounded-full text-[9.5px] font-semibold shadow-[0_0_0_2px_hsl(var(--card))]',
            a.username === me
              ? 'bg-primary text-primary-foreground dark:bg-accent dark:text-accent-foreground dark:ring-1 dark:ring-inset dark:ring-primary'
              : 'bg-accent text-accent-foreground',
          )}
        >
          {initials(a.username)}
        </span>
      ))}
      {people.length > 3 && (
        <span
          style={{ width: size, height: size, marginLeft: -4 }}
          className="inline-flex shrink-0 items-center justify-center rounded-full bg-muted text-[9.5px] font-semibold text-muted-foreground shadow-[0_0_0_2px_hsl(var(--card))]"
        >
          +{people.length - 3}
        </span>
      )}
    </span>
  );
}

// Table / Cards / Board — switched from the headline's view group and remembered, like Documents.
type IssuesView = 'table' | 'cards' | 'board';
const VIEW_KEY = 'settings.issuesView';
const VIEWS = [['table', Table, 'Table'], ['cards', LayoutGrid, 'Cards'], ['board', SquareKanban, 'Board by status']] as const;

// Board columns = the repository's statuses (state open/closed is the canonical axis; status adds the
// steps in between). Drag a card to another column to change its status; Closed goes through the close checks.
/** A board column that accepts dropped cards (hidden columns don't). */
function BoardColumn({ id, disabled, className, label, children }: {
  id: string; disabled?: boolean; className?: string; label: string; children: React.ReactNode;
}) {
  const { setNodeRef, isOver } = useDroppable({ id: `col:${id}`, disabled });
  return (
    <section
      ref={setNodeRef}
      aria-label={label}
      className={cn(className, 'transition-colors', isOver && 'bg-primary/[0.07] ring-2 ring-inset ring-primary/40')}
    >
      {children}
    </section>
  );
}

/** A card that can be dragged to another column. A short move (under 6px) is still a click. */
function BoardCardDrag({ number, label, children }: { number: number; label: string; children: React.ReactNode }) {
  const { setNodeRef, attributes, listeners, isDragging } = useDraggable({ id: `issue:${number}` });
  return (
    <div
      ref={setNodeRef}
      {...attributes}
      {...listeners}
      aria-roledescription="draggable issue"
      aria-label={label}
      // The title is a link: stop the browser's own link drag so the card drag takes over.
      onDragStartCapture={(e) => e.preventDefault()}
      className={cn('shrink-0 touch-none rounded-[10px] outline-none focus-visible:ring-2 focus-visible:ring-ring', isDragging && 'opacity-40')}
    >
      {children}
    </div>
  );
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

  const router = useRouter();
  const { user: currentUser } = useCurrentUser();
  // New issue opens as a side sheet over the list; reloadKey refetches the list after a create.
  const [newIssueOpen, setNewIssueOpen] = useState(false);
  const [reloadKey, setReloadKey] = useState(0);
  // The side sheet is the only way to create an issue (the old /issues/new page is gone).
  const openNewIssue = () => setNewIssueOpen(true);
  // The repository's statuses: the board's columns, in order (hidden ones get no column).
  const repoStatuses = useRepoStatuses(owner, repo);
  const [showHiddenStatuses, setShowHiddenStatuses] = useState(false);
  const [editStatusesOpen, setEditStatusesOpen] = useState(false);
  const me = currentUser?.username ?? null;
  const [view, setView] = useState<IssuesView>('table');
  useEffect(() => {
    try {
      const v = localStorage.getItem(VIEW_KEY);
      if (v === 'table' || v === 'cards' || v === 'board') setView(v);
    } catch { /* ignore */ }
  }, []);
  const changeView = (v: IssuesView) => {
    setView(v);
    setPage(1);
    try { localStorage.setItem(VIEW_KEY, v); } catch { /* ignore */ }
  };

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
  }, [owner, repo, reloadKey]);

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

  // Board drag and drop: drop a card on another column to change its status. The card moves at once and goes
  // back if the change is refused (Closed's close checks, a claim by someone else, a hidden status).
  const boardSensors = useSensors(
    useSensor(PointerSensor, { activationConstraint: { distance: 6 } }),
    useSensor(KeyboardSensor),
  );
  const [dragging, setDragging] = useState<{ issue: Issue; width: number } | null>(null);
  const patchLocalIssue = (n: number, patch: Partial<Issue>) => {
    const upd = (cur: Issue[] | null) => (cur ? cur.map((i) => (i.number === n ? { ...i, ...patch } : i)) : cur);
    setApiIssues(upd);
    setReadyIssues(upd);
  };
  const moveIssueToStatus = async (issue: Issue, key: string) => {
    const keys = repoStatuses.statuses.map((s) => s.key);
    const from = columnOf(issue, keys);
    const target = repoStatuses.statuses.find((s) => s.key === key);
    if (!target || from === key) return;
    if (target.hidden) { toast.error(`${target.label} is hidden in this repository`); return; }
    const before = {
      state: issue.state, status: issue.status, statusSource: issue.statusSource, statusSetBy: issue.statusSetBy,
      statusSetAt: issue.statusSetAt, statusNote: issue.statusNote,
    };
    patchLocalIssue(issue.number, {
      status: key, state: key === 'closed' ? 'closed' : 'open',
      statusSource: 'person', statusSetBy: me, statusSetAt: new Date().toISOString(), statusNote: null,
    });
    try {
      const res = await apiFetch<any>(`/repos/${owner}/${repo}/issues/${issue.number}`, {
        method: 'PATCH', body: JSON.stringify({ status: key }),
      });
      if (res) {
        patchLocalIssue(issue.number, {
          status: res.status ?? key, state: res.state, isLocked: !!res.is_locked,
          statusSource: res.status_source ?? null, statusSetBy: res.status_set_by ?? null,
          statusSetAt: res.status_set_at ?? null, statusNote: res.status_note ?? null,
        });
      }
      void repoStatuses.reload();
      toast.success(`#${issue.number} moved to ${target.label}`);
    } catch (e: any) {
      patchLocalIssue(issue.number, before);
      const msg = typeof e?.message === 'string' && e.message !== '[object Object]' ? e.message : '';
      toast.error(
        key === 'closed' && e?.status === 409 && !/stale/i.test(msg)
          ? `#${issue.number} can't be closed yet: its close checks aren't met. Open the issue to see what's missing.`
          : msg || `Could not move #${issue.number}`,
      );
    }
  };
  const onBoardDragStart = ({ active }: DragStartEvent) => {
    const n = Number(String(active.id).replace('issue:', ''));
    const issue = filteredAndSorted.find((i) => i.number === n);
    if (issue) setDragging({ issue, width: active.rect.current.initial?.width ?? 220 });
  };
  const onBoardDragEnd = ({ active, over }: DragEndEvent) => {
    setDragging(null);
    if (!over) return;
    const n = Number(String(active.id).replace('issue:', ''));
    const issue = filteredAndSorted.find((i) => i.number === n);
    if (issue) void moveIssueToStatus(issue, String(over.id).replace('col:', ''));
  };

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

  // Pagination: the table pages over top-level rows (children ride along under their parent); the
  // cards page over every issue; the board shows them all, grouped by status.
  const pageSource = view === 'cards' ? filteredAndSorted : roots;
  const totalPages = Math.max(1, Math.ceil(pageSource.length / pageSize));
  const currentPage = Math.min(page, totalPages);
  const paginatedRoots = roots.slice((currentPage - 1) * pageSize, currentPage * pageSize);
  const pageItems = pageSource.slice((currentPage - 1) * pageSize, currentPage * pageSize);
  // The table reserves its expand / collapse column only when an epic on this page has children.
  const hasTree = treeMode && view === 'table' && paginatedRoots.some((r) => childrenByParent.has(r.number));

  // Board columns, each with its issues. Closed shows under the Closed / All tabs.
  const { columns: boardColumns, hiddenCount: hiddenStatusCount } = useMemo(() => {
    const showClosed = !readyMode && !devDoneMode && stateFilter !== 'open';
    const showOpen = readyMode || devDoneMode || stateFilter !== 'closed';
    return groupBoard(filteredAndSorted, repoStatuses.statuses, { showOpen, showClosed, showHidden: showHiddenStatuses });
  }, [filteredAndSorted, readyMode, devDoneMode, stateFilter, repoStatuses.statuses, showHiddenStatuses]);

  // Reset page when filters change
  const handleFilterChange = (setter: (val: any) => void, val: any) => {
    setter(val);
    setPage(1);
  };

  // Rows and cards open their issue on click; the title inside is the real link (keyboard, new tab).
  // Clicks on the controls inside them — release menu, labels, expand — handle themselves.
  const issueHref = (n: number) => `/${owner}/${repo}/issues/${n}`;
  const openIssue = (e: React.MouseEvent, href: string) => {
    if (e.defaultPrevented || (e.target as HTMLElement).closest('a, button, [role="menuitem"]')) return;
    if (e.metaKey || e.ctrlKey) { window.open(href, '_blank', 'noopener'); return; }
    router.push(href);
  };

  // A status's icon: the predefined ones have their own; custom ones a dot in their colour.
  const statusIcon = (key: string, className = 'h-4 w-4') => {
    const st = repoStatuses.statuses.find((x) => x.key === key);
    return <StatusGlyph statusKey={key} color={st?.color} predefined={!st || st.predefined} className={className} />;
  };

  const stateIcon = (issue: Issue, size = 'h-4 w-4') =>
    issue.state === 'open' ? (
      <AlertCircle role="img" aria-label="Open" className={cn(size, 'shrink-0 text-green-600')} />
    ) : (
      <CheckCircle role="img" aria-label="Closed" className={cn(size, 'shrink-0 text-purple-600')} />
    );

  const labelPill = (label: Issue['labels'][number]) => (
    <LabelPill
      key={label.name}
      label={label}
      onClick={(e) => { e.preventDefault(); handleFilterChange(setLabelFilter, label.name); }}
    />
  );

  // Child count (epics), created-by-agent and claimed markers, shown next to the title.
  const issueBadges = (issue: Issue, childCount = 0) => (
    <>
      {childCount > 0 && (
        <Badge variant="secondary" className="px-1.5 py-0 text-[10px]" title="Child issues">
          {childCount} {childCount === 1 ? 'child' : 'children'}
        </Badge>
      )}
      {issue.createdVia === 'agent' && (
        <Badge
          variant="outline"
          className="gap-1 border-violet-300 px-1.5 py-0 text-[10px] text-violet-700 dark:border-violet-700 dark:text-violet-300"
          title="Created by an agent (via the API / MCP)"
        >
          🤖 agent
        </Badge>
      )}
      {issue.isLocked && (
        <Badge
          variant="outline"
          className="gap-1 border-amber-300 px-1.5 py-0 text-[10px] text-amber-700 dark:border-amber-700 dark:text-amber-300"
          title={issue.lockedAt ? `Claimed ${relativeTime(issue.lockedAt)}` : 'Claimed'}
        >
          <Lock aria-hidden className="h-3 w-3" />
          Claimed
        </Badge>
      )}
    </>
  );

  // Claim action — only in Ready mode, only for unclaimed issues.
  const claimButton = (issue: Issue) =>
    readyMode && !issue.isLocked ? (
      <Button
        variant="outline"
        size="sm"
        className="h-7"
        disabled={claimingNum === issue.number}
        onClick={(e) => handleClaim(e, issue.number)}
      >
        {claimingNum === issue.number ? <Loader2 className="h-3 w-3 animate-spin" /> : 'Claim'}
      </Button>
    ) : null;

  // Release / backlog — inline promote (backlog → release) or demote (→ backlog).
  const renderRelease = (issue: Issue) => (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <button
          type="button"
          onClick={(e) => { e.preventDefault(); e.stopPropagation(); }}
          title={issue.releaseId ? 'Release — click to move' : 'In the backlog — click to schedule'}
          className={cn(
            'inline-flex h-[22px] max-w-full items-center gap-1 rounded-full border px-2 text-[11.5px] font-medium outline-none transition-colors hover:bg-accent focus-visible:ring-2 focus-visible:ring-ring',
            issue.releaseId ? 'text-foreground/80' : 'border-dashed text-muted-foreground',
          )}
        >
          {movingNum === issue.number ? (
            <Loader2 aria-hidden className="h-3 w-3 shrink-0 animate-spin" />
          ) : issue.releaseId ? (
            <Rocket aria-hidden className="h-3 w-3 shrink-0" />
          ) : (
            <Inbox aria-hidden className="h-3 w-3 shrink-0" />
          )}
          <span className="truncate">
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
  );

  // A table row. `depth` indents nested children; a chevron toggles an epic/parent's children (that
  // column only shows when this page has epics). Children ride under their parent via renderNode.
  const renderIssueRow = (issue: Issue, depth: number, childCount: number, isCollapsed: boolean) => {
    const href = issueHref(issue.number);
    return (
      <div
        key={issue.id}
        onClick={(e) => openIssue(e, href)}
        className="flex cursor-pointer items-center gap-3.5 border-t border-border/70 py-2.5 pr-3 transition-colors first:border-t-0 hover:bg-primary/[0.04]"
        style={{ paddingLeft: 12 + depth * 24 }}
      >
        {hasTree && (childCount > 0 ? (
          <button
            type="button"
            aria-label={isCollapsed ? `Expand child issues of #${issue.number}` : `Collapse child issues of #${issue.number}`}
            aria-expanded={!isCollapsed}
            onClick={(e) => { e.preventDefault(); e.stopPropagation(); toggleExpand(issue.number); }}
            className="grid h-5 w-5 shrink-0 place-items-center rounded text-muted-foreground outline-none hover:bg-muted hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring"
          >
            {isCollapsed ? <ChevronRight className="h-4 w-4" /> : <ChevronDown className="h-4 w-4" />}
          </button>
        ) : (
          <span className="h-5 w-5 shrink-0" aria-hidden />
        ))}
        {/* The issue number, in front (as in Linear). */}
        <span className="w-[38px] shrink-0 text-[12.5px] tabular-nums text-muted-foreground">#{issue.number}</span>
        <PriorityBars priority={issue.priority} />
        {/* The status icon: hover for time in each status; click (or S on the card) to change it. */}
        <span onClick={(e) => e.stopPropagation()} className="contents">
          <StatusTimeCard
            owner={owner} repo={repo} number={issue.number}
            statusKey={columnOf(issue, repoStatuses.statuses.map((st) => st.key))}
            statuses={repoStatuses.statuses}
            renderIcon={statusIcon}
            onChange={(key) => void moveIssueToStatus(issue, key)}
          />
        </span>

        <div className="flex min-w-0 flex-1 items-center gap-2">
          <Link
            href={href}
            title={issue.title}
            className="min-w-0 truncate rounded-sm text-[14px] font-semibold leading-snug text-foreground outline-none hover:text-primary hover:underline focus-visible:ring-2 focus-visible:ring-ring"
          >
            {issue.title}
          </Link>
          {issueBadges(issue)}
        </div>

        {/* Sub-issue progress, labels and milestone as pills on the right (as in Linear). */}
        <span className="hidden shrink-0 items-center gap-1.5 md:flex">
          {childCount > 0 && (() => {
            const kids = childrenByParent.get(issue.number) ?? [];
            const done = kids.filter((k) => k.state === 'closed').length;
            return (
              <span className={rowPill} title={`${done} of ${kids.length} sub-issues done`}>
                <ProgressRing done={done} total={kids.length} />
                <span className="tabular-nums">{done}/{kids.length}</span>
              </span>
            );
          })()}
          {issue.labels.slice(0, 2).map((l) => (
            <button key={l.name} type="button" title={l.description || `Filter by ${l.name}`}
              onClick={(e) => { e.preventDefault(); e.stopPropagation(); handleFilterChange(setLabelFilter, l.name); }}
              className={cn(rowPill, 'max-w-[130px] hover:bg-muted')}>
              <span aria-hidden className="h-2 w-2 shrink-0 rounded-full" style={{ background: labelColor(l.color) }} />
              <span className="truncate">{l.name}</span>
            </button>
          ))}
          {issue.labels.length > 2 && (
            <span className={rowPill} title={issue.labels.slice(2).map((l) => l.name).join(', ')}>+{issue.labels.length - 2}</span>
          )}
          {issue.milestone && (
            <span className={cn(rowPill, 'max-w-[120px]')} title={issue.milestone.title}>
              <Target aria-hidden className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />
              <span className="truncate">{issue.milestone.title.split(' - ')[0]}</span>
            </span>
          )}
        </span>

        {readyMode && <span className="flex w-[68px] shrink-0 justify-end">{claimButton(issue)}</span>}
        {/* Issue type (Bug, Epic, …; plain tasks show nothing), just before the assignee. */}
        <span className="hidden shrink-0 md:flex"><IssueTypeBadge type={issue.type} hideTask /></span>
        <span className="flex min-w-[24px] shrink-0 justify-end"><AssigneeStack people={issue.assignees} me={me} /></span>
        <span
          className="w-[52px] shrink-0 text-right text-[12.5px] tabular-nums text-muted-foreground"
          title={`Opened ${formatDateTime(issue.createdAt)}`}
        >
          {shortDate(issue.createdAt)}
        </span>
      </div>
    );
  };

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

  const hasActiveFilters = labelFilter || assigneeFilter || milestoneFilter || releaseFilter || specDocId || searchQuery.trim();
  const clearFilters = () => {
    setSearchQuery('');
    setLabelFilter(null);
    setAssigneeFilter(null);
    setMilestoneFilter(null);
    setReleaseFilter(null);
    setSpecDocId(null);
    setSpecTitle(null);
    setSpecNumbers(null);
    setPage(1);
  };

  // The named filters sit in one pressed-in group; the one in use rises (white) and turns indigo.
  const filterBtn = (active: boolean) => cn(
    'inline-flex h-[26px] max-w-[180px] items-center gap-1.5 rounded-[7px] px-2.5 text-[12.5px] font-medium outline-none transition-colors focus-visible:ring-2 focus-visible:ring-ring',
    active
      ? 'inset-well-thumb text-primary'
      : 'inset-well-item text-foreground/75 data-[state=open]:bg-card data-[state=open]:text-foreground',
  );
  const wellDivider = <span aria-hidden className="h-4 w-px shrink-0 bg-foreground/15" />;
  const releaseFilterName = releaseFilter === '__backlog__'
    ? 'Backlog'
    : releaseFilter ? releaseNameById.get(releaseFilter) ?? 'Release' : null;

  // Open / Closed / All · Ready to work / Dev Done — tabs under the search; the selected one is
  // underlined in indigo. Counts come from the full list (Ready's once its queue has loaded).
  const activeTab = readyMode ? 'ready' : devDoneMode ? 'devdone' : stateFilter;
  const loaded = apiIssues !== null;
  const stateTab = (key: string, icon: React.ReactNode, label: string, count: number | null, onClick: () => void, title?: string) => {
    const on = activeTab === key;
    return (
      <button
        key={key}
        type="button"
        aria-pressed={on}
        onClick={onClick}
        title={title}
        className={cn(
          'relative flex shrink-0 items-center gap-1.5 whitespace-nowrap px-2.5 text-[13px] outline-none transition-colors focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring',
          on
            ? 'font-semibold text-foreground after:absolute after:inset-x-2 after:-bottom-px after:h-0.5 after:rounded-full after:bg-primary'
            : 'font-medium text-foreground/70 hover:text-foreground',
        )}
      >
        {icon}
        {label}
        {count != null && (
          <span
            className={cn(
              'inline-flex h-5 min-w-[20px] items-center justify-center rounded-full px-1.5 text-[11px] font-semibold tabular-nums',
              on ? 'bg-primary/10 text-primary' : 'bg-foreground/[0.07] text-foreground/70',
            )}
          >
            {count}
          </span>
        )}
      </button>
    );
  };
  const tabIcon = (Icon: typeof AlertCircle, key: string) => (
    <Icon aria-hidden className={cn('h-4 w-4', activeTab === key && 'text-primary')} />
  );

  // Cards view: one card per issue.
  const renderCard = (issue: Issue) => {
    const href = issueHref(issue.number);
    const hasTags = issue.labels.length > 0 || issue.isLocked || issue.createdVia === 'agent' || (issue.type && issue.type !== 'task');
    return (
      <div
        key={issue.id}
        onClick={(e) => openIssue(e, href)}
        className="flex cursor-pointer flex-col gap-2.5 rounded-[13px] border border-border bg-card p-4 transition-shadow hover:shadow-md"
      >
        <div className="flex min-w-0 items-center gap-1.5 text-[12px] text-muted-foreground">
          {stateIcon(issue)}
          <span>#{issue.number}</span>
          {issue.milestone && (
            <>
              <span aria-hidden>·</span>
              <span className="truncate">{issue.milestone.title}</span>
            </>
          )}
          <span className="ml-auto shrink-0" title={formatDateTime(issue.createdAt)}>{relativeTime(issue.createdAt)}</span>
        </div>
        <Link
          href={href}
          className="line-clamp-2 min-h-[38px] rounded-sm text-[14px] font-semibold leading-[19px] text-foreground outline-none hover:text-primary hover:underline focus-visible:ring-2 focus-visible:ring-ring"
        >
          {issue.title}
        </Link>
        {hasTags && (
          <div className="flex flex-wrap items-center gap-1.5">
            <IssueTypeBadge type={issue.type} hideTask />
            {issueBadges(issue)}
            {issue.labels.map(labelPill)}
          </div>
        )}
        <div className="mt-auto flex min-w-0 items-center gap-2.5 border-t border-border/70 pt-2.5">
          <span className="min-w-0">{renderRelease(issue)}</span>
          <span className="shrink-0"><PriorityLabel priority={issue.priority} /></span>
          <span className="ml-auto flex shrink-0 items-center gap-2">
            {claimButton(issue)}
            <AssigneeStack people={issue.assignees} me={me} />
          </span>
        </div>
      </div>
    );
  };

  // Board view: a compact card in its status column.
  const renderBoardCard = (issue: Issue) => {
    const href = issueHref(issue.number);
    const extra = issue.labels.length - 2;
    return (
      <div
        key={issue.id}
        onClick={(e) => openIssue(e, href)}
        className="flex cursor-pointer flex-col gap-2 rounded-[10px] border border-border bg-card px-3 py-2.5 shadow-[0_1px_2px_rgba(16,18,29,0.05)] transition-shadow hover:shadow-md"
      >
        <div className="flex items-center gap-1.5 text-[11.5px] text-muted-foreground">
          <IssueTypeBadge type={issue.type} hideTask />
          <span>#{issue.number}</span>
          {issue.isLocked && <Lock role="img" aria-label="Claimed" className="h-3 w-3 text-amber-700 dark:text-amber-300" />}
          <StatusSourceIcon source={issue.statusSource} by={issue.statusSetBy} at={issue.statusSetAt} note={issue.statusNote} />
          <span className="ml-auto" title={`Priority: ${PRIORITY_LABEL[issue.priority] ?? issue.priority}`}>
            <PriorityIcon priority={issue.priority} />
            <span className="sr-only">Priority: {PRIORITY_LABEL[issue.priority] ?? issue.priority}</span>
          </span>
        </div>
        <Link
          href={href}
          className="rounded-sm text-[13px] font-semibold leading-[18px] text-foreground outline-none hover:text-primary hover:underline focus-visible:ring-2 focus-visible:ring-ring"
        >
          {issue.title}
        </Link>
        {issue.labels.length > 0 && (
          <div className="flex flex-wrap gap-1">
            {issue.labels.slice(0, 2).map(labelPill)}
            {extra > 0 && (
              <span
                title={issue.labels.slice(2).map((l) => l.name).join(', ')}
                className="inline-flex h-[19px] items-center rounded-full border border-border px-1.5 text-[11px] font-semibold text-muted-foreground"
              >
                +{extra}
              </span>
            )}
          </div>
        )}
        <div className="flex min-w-0 items-center gap-2">
          <span className="min-w-0">{renderRelease(issue)}</span>
          <span className="ml-auto flex shrink-0 items-center gap-2">
            {claimButton(issue)}
            <AssigneeStack people={issue.assignees} me={me} size={22} />
          </span>
        </div>
      </div>
    );
  };

  return (
    // Edge to edge, like Documents: the headline, the search + filters, the tabs, then the issues
    // (which scroll on their own) with the closed Assistant strip on the right.
    <div className="flex min-h-0 flex-1 flex-col bg-card">
      {/* Headline — full width: title, project switcher, view switch and New issue. */}
      <header className="flex h-[52px] shrink-0 items-center gap-3 border-b border-border px-4">
        <h1 className="flex shrink-0 items-center gap-2 text-[18px] font-bold leading-none tracking-tight">
          <CircleDot aria-hidden className="h-[18px] w-[18px] text-primary" />
          Issues
        </h1>
        <ProjectSwitcher owner={owner} repo={repo} />
        <div className="ml-auto flex items-center gap-2.5">
          <TooltipProvider delayDuration={200}>
            <div className="inset-well flex items-center gap-0.5 rounded-[10px] p-0.5" role="group" aria-label="View">
              {VIEWS.map(([v, Icon, t]) => (
                <Tooltip key={v}>
                  <TooltipTrigger asChild>
                    <button
                      type="button"
                      aria-label={t}
                      aria-pressed={view === v}
                      onClick={() => changeView(v)}
                      className={cn(
                        'flex h-[26px] w-7 items-center justify-center rounded-[7px] outline-none transition-colors focus-visible:ring-2 focus-visible:ring-ring',
                        view === v ? 'inset-well-thumb' : 'text-muted-foreground hover:bg-card/50 hover:text-foreground',
                      )}
                    >
                      <Icon aria-hidden className="h-3.5 w-3.5" />
                    </button>
                  </TooltipTrigger>
                  <TooltipContent side="bottom">{t}</TooltipContent>
                </Tooltip>
              ))}
            </div>
          </TooltipProvider>
          <span aria-hidden className="h-5 w-px bg-foreground/15" />
          <div className="inset-well inline-flex h-8 items-center rounded-[10px] p-0.5">
            <button
              type="button"
              onClick={openNewIssue}
              aria-haspopup="dialog"
              className="inline-flex h-[26px] items-center gap-1.5 rounded-[7px] bg-primary px-3 text-[12.5px] font-semibold text-primary-foreground shadow-[0_1px_2px_rgba(16,18,29,0.18)] outline-none transition-colors hover:bg-primary/90 focus-visible:ring-2 focus-visible:ring-ring"
            >
              <Plus aria-hidden className="h-4 w-4" />
              New issue
            </button>
          </div>
        </div>
      </header>

      {/* Search on the left; the filters (with their names) and sort on the right. */}
      <div className="flex shrink-0 flex-wrap items-center gap-2 px-4 pb-2.5 pt-3">
        <div className="relative w-full min-w-[220px] max-w-[560px] flex-1">
          <Search aria-hidden className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted-foreground" />
          <Input
            value={searchQuery}
            onChange={(e) => handleFilterChange(setSearchQuery, e.target.value)}
            onKeyDown={(e) => { if (e.key === 'Escape' && searchQuery) { e.preventDefault(); handleFilterChange(setSearchQuery, ''); } }}
            placeholder="Search issues"
            aria-label="Search issues"
            aria-keyshortcuts={searchQuery ? 'Escape' : undefined}
            className={cn('h-8 w-full pl-8 text-[13px]', searchQuery && 'pr-[86px]')}
          />
          {searchQuery && (
            <button
              type="button"
              onClick={() => handleFilterChange(setSearchQuery, '')}
              aria-label="Clear search"
              className="absolute right-1.5 top-1/2 inline-flex -translate-y-1/2 items-center gap-1.5 rounded-md px-1.5 py-0.5 text-[11.5px] text-muted-foreground outline-none hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring"
            >
              clear
              <kbd className="rounded-[5px] border border-b-2 border-border bg-card px-1.5 font-sans text-[10.5px] leading-[16px]">Esc</kbd>
            </button>
          )}
        </div>

        <div className="ml-auto flex flex-wrap items-center gap-2">
          {/* Clear (icon) — only while a filter or search is in use. */}
          {hasActiveFilters && (
            <TooltipProvider delayDuration={200}>
              <Tooltip>
                <TooltipTrigger asChild>
                  <button
                    type="button"
                    onClick={clearFilters}
                    aria-label="Clear filters"
                    className="grid h-8 w-8 place-items-center rounded-md border border-dashed border-border text-muted-foreground outline-none transition-colors hover:border-solid hover:bg-muted hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring"
                  >
                    <RotateCcw aria-hidden className="h-4 w-4" />
                  </button>
                </TooltipTrigger>
                <TooltipContent side="bottom">Clear filters</TooltipContent>
              </Tooltip>
            </TooltipProvider>
          )}

          {/* Spec scope chip (deep-linked). Clearing it drops back to the full list. */}
          {specDocId && (
            <button
              type="button"
              onClick={() => { setSpecDocId(null); setSpecTitle(null); setSpecNumbers(null); setPage(1); }}
              title="Clear spec scope"
              className="inline-flex h-8 max-w-[240px] items-center gap-1.5 rounded-md border border-indigo-300 bg-indigo-50 px-2.5 text-[12.5px] font-medium text-indigo-700 outline-none hover:bg-indigo-100 focus-visible:ring-2 focus-visible:ring-ring dark:border-indigo-800 dark:bg-indigo-950/40 dark:text-indigo-300"
            >
              <Boxes aria-hidden className="h-3.5 w-3.5 shrink-0" />
              <span className="truncate">Spec: {specTitle || 'selected'}</span>
              <X aria-hidden className="h-3.5 w-3.5 shrink-0 opacity-70" />
            </button>
          )}

          <div role="group" aria-label="Filters" className="inset-well inline-flex h-8 items-center gap-0.5 rounded-[10px] p-0.5">
            {/* Label */}
            <DropdownMenu>
              <DropdownMenuTrigger className={filterBtn(!!labelFilter)} aria-label={labelFilter ? `Label: ${labelFilter}` : undefined}>
                <Tag aria-hidden className="h-3.5 w-3.5 shrink-0" />
                <span className="truncate">{labelFilter || 'Label'}</span>
                <ChevronDown aria-hidden className="h-3 w-3 shrink-0 opacity-60" />
              </DropdownMenuTrigger>
              <DropdownMenuContent align="end" className="max-h-80 overflow-y-auto">
                <DropdownMenuItem className="cursor-pointer" onClick={() => handleFilterChange(setLabelFilter, null)}>
                  All labels
                </DropdownMenuItem>
                <DropdownMenuSeparator />
                {allLabels.map((label) => (
                  <DropdownMenuItem
                    key={label.name}
                    className={cn('cursor-pointer', labelFilter === label.name && 'font-semibold')}
                    onClick={() => handleFilterChange(setLabelFilter, label.name)}
                  >
                    <span aria-hidden className="mr-2 inline-block h-2.5 w-2.5 rounded-full" style={{ backgroundColor: label.color }} />
                    {label.name}
                  </DropdownMenuItem>
                ))}
              </DropdownMenuContent>
            </DropdownMenu>
            {wellDivider}
            {/* Assignee */}
            <DropdownMenu>
              <DropdownMenuTrigger className={filterBtn(!!assigneeFilter)} aria-label={assigneeFilter ? `Assignee: ${assigneeFilter}` : undefined}>
                <User aria-hidden className="h-3.5 w-3.5 shrink-0" />
                <span className="truncate">{assigneeFilter || 'Assignee'}</span>
                <ChevronDown aria-hidden className="h-3 w-3 shrink-0 opacity-60" />
              </DropdownMenuTrigger>
              <DropdownMenuContent align="end" className="max-h-80 overflow-y-auto">
                <DropdownMenuItem className="cursor-pointer" onClick={() => handleFilterChange(setAssigneeFilter, null)}>
                  All assignees
                </DropdownMenuItem>
                <DropdownMenuSeparator />
                {allAssignees.map((a) => (
                  <DropdownMenuItem
                    key={a.username}
                    className={cn('cursor-pointer', assigneeFilter === a.username && 'font-semibold')}
                    onClick={() => handleFilterChange(setAssigneeFilter, a.username)}
                  >
                    <span className="mr-2"><AssigneeStack people={[a]} me={me} size={20} /></span>
                    {a.username}
                  </DropdownMenuItem>
                ))}
              </DropdownMenuContent>
            </DropdownMenu>
            {wellDivider}
            {/* Milestone */}
            <DropdownMenu>
              <DropdownMenuTrigger className={filterBtn(!!milestoneFilter)} aria-label={milestoneFilter ? `Milestone: ${milestoneFilter}` : undefined}>
                <Calendar aria-hidden className="h-3.5 w-3.5 shrink-0" />
                <span className="truncate">{milestoneFilter || 'Milestone'}</span>
                <ChevronDown aria-hidden className="h-3 w-3 shrink-0 opacity-60" />
              </DropdownMenuTrigger>
              <DropdownMenuContent align="end" className="max-h-80 overflow-y-auto">
                <DropdownMenuItem className="cursor-pointer" onClick={() => handleFilterChange(setMilestoneFilter, null)}>
                  All milestones
                </DropdownMenuItem>
                <DropdownMenuSeparator />
                {allMilestones.map((m) => (
                  <DropdownMenuItem
                    key={m.title}
                    className={cn('cursor-pointer', milestoneFilter === m.title && 'font-semibold')}
                    onClick={() => handleFilterChange(setMilestoneFilter, m.title)}
                  >
                    {m.title}
                  </DropdownMenuItem>
                ))}
              </DropdownMenuContent>
            </DropdownMenu>
            {wellDivider}
            {/* Release / Backlog */}
            <DropdownMenu>
              <DropdownMenuTrigger className={filterBtn(!!releaseFilter)} aria-label={releaseFilterName ? `Release: ${releaseFilterName}` : undefined}>
                <Rocket aria-hidden className="h-3.5 w-3.5 shrink-0" />
                <span className="truncate">{releaseFilterName || 'Release'}</span>
                <ChevronDown aria-hidden className="h-3 w-3 shrink-0 opacity-60" />
              </DropdownMenuTrigger>
              <DropdownMenuContent align="end" className="max-h-80 overflow-y-auto">
                <DropdownMenuItem className="cursor-pointer" onClick={() => handleFilterChange(setReleaseFilter, null)}>
                  All releases
                </DropdownMenuItem>
                <DropdownMenuItem className="cursor-pointer" onClick={() => handleFilterChange(setReleaseFilter, '__backlog__')}>
                  <Inbox className="mr-2 h-3.5 w-3.5" /> Backlog (no release)
                </DropdownMenuItem>
                {allReleases.length > 0 && <DropdownMenuSeparator />}
                {allReleases.map((r) => (
                  <DropdownMenuItem
                    key={r.id}
                    className={cn('cursor-pointer', releaseFilter === r.id && 'font-semibold')}
                    onClick={() => handleFilterChange(setReleaseFilter, r.id)}
                  >
                    {r.name}
                  </DropdownMenuItem>
                ))}
              </DropdownMenuContent>
            </DropdownMenu>
          </div>

          {/* Sort */}
          <div className="inset-well inline-flex h-8 items-center rounded-[10px] p-0.5">
            <DropdownMenu>
              <DropdownMenuTrigger className={filterBtn(false)} aria-label={`Sort: ${sortLabels[sortBy]}`}>
                <ArrowUpDown aria-hidden className="h-3.5 w-3.5 shrink-0" />
                <span className="truncate">{sortLabels[sortBy]}</span>
                <ChevronDown aria-hidden className="h-3 w-3 shrink-0 opacity-60" />
              </DropdownMenuTrigger>
              <DropdownMenuContent align="end">
                {(Object.keys(sortLabels) as SortKey[]).map((key) => (
                  <DropdownMenuItem
                    key={key}
                    className={cn('cursor-pointer', sortBy === key && 'font-semibold')}
                    onClick={() => setSortBy(key)}
                  >
                    {sortLabels[key]}
                  </DropdownMenuItem>
                ))}
              </DropdownMenuContent>
            </DropdownMenu>
          </div>
        </div>
      </div>

      {/* Open / Closed / All · Ready to work / Dev Done */}
      <div className="flex h-[42px] shrink-0 items-stretch gap-3 border-b border-border px-3">
      <div role="group" aria-label="Show issues" className="flex min-w-0 flex-1 items-stretch gap-0.5 overflow-x-auto">
        {stateTab('open', tabIcon(AlertCircle, 'open'), 'Open', loaded ? openCount : null, () => selectState('open'))}
        {stateTab('closed', tabIcon(CheckCircle, 'closed'), 'Closed', loaded ? closedCount : null, () => selectState('closed'))}
        {stateTab('all', tabIcon(CircleDot, 'all'), 'All', loaded ? issues.length : null, () => selectState('all'))}
        <span aria-hidden className="mx-1.5 h-[18px] w-px shrink-0 self-center bg-foreground/15" />
        {stateTab(
          'ready',
          <Zap aria-hidden className="h-4 w-4 text-amber-600 dark:text-amber-400" />,
          'Ready to work',
          readyMode && readyIssues ? readyIssues.length : null,
          selectReady,
          'Ready to work: open issues with no open blockers, priority-ordered — claimable by an agent.',
        )}
        {stateTab(
          'devdone',
          <CheckCircle aria-hidden className="h-4 w-4 text-violet-600 dark:text-violet-400" />,
          'Dev Done',
          loaded ? devDoneCount : null,
          selectDevDone,
          'Dev Done: agent-finished work awaiting human review and close.',
        )}
      </div>
      {/* Owners and admins change this repository's statuses (the board's columns) from here. */}
      {repoStatuses.canManage && (
        <div className="flex shrink-0 items-center">
          <Button type="button" variant="outline" size="sm" className="h-7 gap-1.5 px-2.5 text-[12.5px]"
            onClick={() => setEditStatusesOpen(true)} aria-haspopup="dialog">
            <Settings2 aria-hidden className="h-3.5 w-3.5" /> Edit statuses
          </Button>
        </div>
      )}
      </div>

      <div className="flex min-h-0 flex-1">
        <div className={cn('relative min-w-0 flex-1 px-4 pb-4 pt-3', view === 'board' && !isLoading ? 'flex flex-col overflow-hidden' : 'overflow-y-auto')}>
          {/* Notes: the Ready queue's rule, a capped list, a failed claim. */}
          {!isLoading && (readyMode || totalAvailable > issues.length || claimError) && (
            <div className="mb-3 space-y-1.5 text-[12.5px]">
              {readyMode && (
                <p className="flex items-center gap-1.5 text-amber-700 dark:text-amber-300">
                  <Zap aria-hidden className="h-3.5 w-3.5 shrink-0" />
                  Ready to work — open & unblocked, priority-ordered. Blocked issues are hidden until their dependencies close.
                </p>
              )}
              {!readyMode && totalAvailable > issues.length && (
                <p className="text-amber-700 dark:text-amber-300">
                  Showing the first {issues.length.toLocaleString()} of {totalAvailable.toLocaleString()} issues — narrow with filters to see the rest.
                </p>
              )}
              {claimError && (
                <p role="alert" className="rounded-md border border-red-200 bg-red-50 px-3 py-2 text-red-700 dark:border-red-900 dark:bg-red-950/30 dark:text-red-300">
                  {claimError}
                </p>
              )}
            </div>
          )}

          {isLoading ? (
            <div className="overflow-hidden rounded-xl border border-border">
              {Array.from({ length: 8 }).map((_, i) => (
                <Skeleton key={i} className="h-14 w-full rounded-none border-t border-border/70 first:border-t-0" />
              ))}
            </div>
          ) : filteredAndSorted.length === 0 ? (
            <div className="rounded-xl border border-border py-16 text-center">
              <CircleDot aria-hidden className="mx-auto mb-4 h-12 w-12 text-muted-foreground" />
              <h2 className="mb-1 text-lg font-semibold">No issues found</h2>
              <p className="mb-4 text-sm text-muted-foreground">
                {hasActiveFilters
                  ? 'Try adjusting your filters or search query.'
                  : readyMode
                  ? 'Nothing is ready to work right now — issues are either closed, already claimed, or blocked by open dependencies.'
                  : devDoneMode
                  ? 'Nothing is waiting for review.'
                  : stateFilter === 'open'
                  ? 'There are no open issues. Great job!'
                  : stateFilter === 'closed'
                  ? 'No closed issues yet.'
                  : 'No issues have been created yet.'}
              </p>
              {!hasActiveFilters && !readyMode && !devDoneMode && (
                <Button onClick={openNewIssue} aria-haspopup="dialog">
                  <Plus className="mr-2 h-4 w-4" />
                  Create an issue
                </Button>
              )}
            </div>
          ) : view === 'table' ? (
            // Table — full width; the Issue column takes the extra space, the others keep fixed widths.
            <div>
              <div className="flex items-center gap-3.5 px-3 pb-2 text-[10.5px] font-semibold uppercase tracking-wide text-muted-foreground">
                {hasTree && <span aria-hidden className="w-5 shrink-0" />}
                <span aria-hidden className="w-[38px] shrink-0" />
                <span aria-hidden className="w-4 shrink-0" />
                <span aria-hidden className="w-[22px] shrink-0" />
                <span className="flex-1">Issue</span>
              </div>
              <div className="overflow-hidden rounded-xl border border-border">
                {paginatedRoots.map((root) => renderNode(root, 0))}
              </div>
            </div>
          ) : view === 'cards' ? (
            <div className="grid gap-3.5 [grid-template-columns:repeat(auto-fill,minmax(276px,1fr))]">
              {pageItems.map(renderCard)}
            </div>
          ) : (
            // Board — one column per visible status of this repository, in its order; each column scrolls on its own.
            <div className="flex min-h-0 flex-1 flex-col">
            {(hiddenStatusCount > 0 || showHiddenStatuses) && (
              <div className="mb-2 flex min-h-7 items-center gap-3 text-[12.5px]">
                {(hiddenStatusCount > 0 || showHiddenStatuses) && (
                  <button
                    type="button"
                    onClick={() => setShowHiddenStatuses((v) => !v)}
                    aria-pressed={showHiddenStatuses}
                    className="inline-flex items-center gap-1.5 text-muted-foreground hover:text-foreground"
                  >
                    {showHiddenStatuses ? <EyeOff aria-hidden className="h-3.5 w-3.5" /> : <Eye aria-hidden className="h-3.5 w-3.5" />}
                    {showHiddenStatuses
                      ? 'Hide hidden statuses'
                      : `${hiddenStatusCount} issue${hiddenStatusCount === 1 ? '' : 's'} in hidden statuses`}
                  </button>
                )}
              </div>
            )}
            <DndContext sensors={boardSensors} onDragStart={onBoardDragStart} onDragEnd={onBoardDragEnd}
              onDragCancel={() => setDragging(null)}
              accessibility={{ screenReaderInstructions: { draggable: 'To move this issue to another status, press space, use the arrow keys to reach the column, then press space again. Press escape to cancel.' } }}>
            <div className="grid min-h-0 flex-1 auto-cols-[minmax(184px,1fr)] grid-flow-col gap-3 overflow-x-auto pb-1">
              {boardColumns.map((c) => {
                return (
                <BoardColumn
                  key={c.key}
                  id={c.key}
                  disabled={c.hidden}
                  label={`${c.label}${c.hidden ? ' (hidden)' : ''}: ${c.items.length} issue${c.items.length === 1 ? '' : 's'}`}
                  className={cn('flex min-h-0 flex-col rounded-xl bg-foreground/[0.035] p-2', c.hidden && 'opacity-70')}
                >
                  <h2 className="flex items-center gap-1.5 px-1 pb-2 pt-0.5 text-[10.5px] font-semibold uppercase tracking-wide text-muted-foreground">
                    <StatusGlyph statusKey={c.key} color={c.color} predefined={c.predefined} className="h-3.5 w-3.5" />
                    <span className="truncate">{c.label}</span>
                    {c.hidden && <EyeOff aria-label="Hidden" className="h-3 w-3 shrink-0" />}
                    <span className="ml-auto text-[11px] font-medium normal-case tracking-normal tabular-nums">{c.items.length}</span>
                  </h2>
                  {/* relative: keeps the cards' screen-reader text inside this scroll area (it is
                      absolutely positioned and would otherwise stretch the window). */}
                  <div className="relative flex min-h-0 flex-1 flex-col gap-2 overflow-y-auto">
                    {c.items.length ? (
                      c.items.map((i) => (
                        <BoardCardDrag key={i.id} number={i.number} label={`#${i.number} ${i.title}, in ${c.label}`}>
                          {renderBoardCard(i)}
                        </BoardCardDrag>
                      ))
                    ) : (
                      <div className="grid h-16 shrink-0 place-items-center rounded-[10px] border border-dashed border-border text-[12px] text-muted-foreground">
                        No issues
                      </div>
                    )}
                  </div>
                </BoardColumn>
                );
              })}
            </div>
            <DragOverlay dropAnimation={null}>
              {dragging && (
                <div style={{ width: dragging.width }} className="rotate-[1.5deg] cursor-grabbing rounded-[10px] shadow-xl ring-1 ring-primary/30">
                  {renderBoardCard(dragging.issue)}
                </div>
              )}
            </DragOverlay>
            </DndContext>
            </div>
          )}

          {/* Pagination + rows per page (table and cards), on the right under the list. */}
          {!isLoading && view !== 'board' && pageSource.length > 0 && (
            <div className="flex flex-col items-end gap-3 pt-3 sm:flex-row sm:items-center sm:justify-end sm:gap-4">
              <div className="flex flex-wrap items-center gap-3">
                <p className="text-[12.5px] text-muted-foreground">
                  Showing {(currentPage - 1) * pageSize + 1}–{Math.min(currentPage * pageSize, pageSource.length)} of{' '}
                  {pageSource.length}
                  {view === 'table' && treeMode && roots.length !== filteredAndSorted.length &&
                    ` top-level (${filteredAndSorted.length} total)`}
                </p>
                <DropdownMenu>
                  <DropdownMenuTrigger className="inline-flex h-8 items-center gap-1.5 rounded-md border px-2.5 text-[12.5px] font-medium outline-none transition-colors hover:bg-accent focus-visible:ring-2 focus-visible:ring-ring">
                    {pageSize} / page
                    <ChevronDown aria-hidden className="h-3.5 w-3.5 opacity-60" />
                  </DropdownMenuTrigger>
                  <DropdownMenuContent align="start">
                    {PAGE_SIZE_OPTIONS.map((n) => (
                      <DropdownMenuItem
                        key={n}
                        className={cn('cursor-pointer', n === pageSize && 'font-semibold')}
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
                  <Button variant="outline" size="sm" className="h-8" disabled={currentPage <= 1} onClick={() => setPage((p) => Math.max(1, p - 1))}>
                    <ChevronLeft className="h-4 w-4" />
                    Previous
                  </Button>
                  <span className="px-1 text-[12.5px] text-muted-foreground">
                    Page {currentPage} of {totalPages}
                  </span>
                  <Button variant="outline" size="sm" className="h-8" disabled={currentPage >= totalPages} onClick={() => setPage((p) => Math.min(totalPages, p + 1))}>
                    Next
                    <ChevronRight className="h-4 w-4" />
                  </Button>
                </div>
              )}
            </div>
          )}
        </div>
        {/* The Assistant: a slim strip, or (once opened) the pane — in this row, below the tabs. */}
        <AssistantSlot />
      </div>
      <NewIssueSheet
        owner={owner}
        repo={repo}
        open={newIssueOpen}
        onOpenChange={setNewIssueOpen}
        onCreated={() => setReloadKey((k) => k + 1)}
      />
      {repoStatuses.canManage && (
        <EditStatusesSheet
          owner={owner}
          repo={repo}
          open={editStatusesOpen}
          onOpenChange={setEditStatusesOpen}
          statuses={repoStatuses.statuses}
          onChanged={(payload, issuesMoved) => {
            repoStatuses.setData(payload);
            if (issuesMoved) setReloadKey((k) => k + 1);
          }}
        />
      )}
    </div>
  );
}
