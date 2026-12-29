'use client';
import { formatDate, formatDateTime } from '@/lib/format-date';

import { useState, useMemo, useEffect, useRef, Fragment } from 'react';
import { useParams, useRouter, useSearchParams } from 'next/navigation';
import { apiFetch, useApi } from '@/lib/use-api';
import { toast } from 'sonner';
import { Card, CardContent } from '@/components/ui/card';
import { Badge } from '@/components/ui/badge';
import { IssueTypeBadge } from '@/components/issue-type-badge';
import { Button } from '@/components/ui/button';
import { Skeleton } from '@/components/ui/skeleton';
import { Avatar, AvatarFallback } from '@/components/ui/avatar';
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from '@/components/ui/tooltip';
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover';
import { AssistantSlot } from '@/components/workspace/assistant-shell';
import { useCurrentUser } from '@/lib/use-current-user';
import { NewIssueSheet } from './new-issue-sheet';
import { EditStatusesSheet } from './edit-statuses-sheet';
import { BulkBar } from './bulk-bar';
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
  DropdownMenuLabel,
  DropdownMenuSub,
  DropdownMenuSubTrigger,
  DropdownMenuSubContent,
} from '@/components/ui/dropdown-menu';
import {
  Plus,
  MessageSquare,
  AlertCircle,
  CheckCircle,
  ChevronDown,
  ChevronRight,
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
  ListFilter,
  ListTree,
  SlidersHorizontal,
  Check,
  UserCircle2,
  PenLine,
  Bell,
  Layers,
  CalendarClock,
  Columns,
  Shapes,
  Triangle,
} from 'lucide-react';
import { ViewsMenu } from './views-menu';
import { readFilters, sameFilters, type SavedView, type ViewFilters } from '@/lib/saved-views';
import { DUE_FILTER_LABEL, DUE_TONE_CLASS, dueTone, formatDue, matchesDue, pointsLabel, type DueFilter } from '@/lib/issue-fields';
import { ISSUES_CHANGED, NEW_ISSUE, setPaletteTarget } from '@/lib/palette-bridge';
import { loadFavorites } from '@/lib/favorites';
import Link from '@/components/app-link';
import {
  DndContext, DragOverlay, KeyboardSensor, PointerSensor, useDraggable, useDroppable, useSensor, useSensors,
  type DragEndEvent, type DragStartEvent,
} from '@dnd-kit/core';
import { useIssueKey, issueHref as issueHrefOf } from '@/lib/issue-key';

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
  assignees: { id?: string; username: string; avatarUrl: string | null; userType?: string | null }[];
  labels: { id?: string; name: string; color: string; description?: string }[];
  milestone: { title: string; dueOn: string | null } | null;
  milestoneId: string | null;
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
  dueDate: string | null;
  estimate: number | null;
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
    labels: (iss.labels || []).map((l: any) => ({ id: l.id, name: l.name, color: l.color, description: l.description || '' })),
    assignees: (iss.assignees || []).map((a: any) => ({ id: a.id, username: a.username, avatarUrl: a.avatar_url, userType: a.user_type ?? null })),
    milestone: iss.milestone ? { title: iss.milestone.title, dueOn: iss.milestone.due_on ?? null } : null,
    milestoneId: iss.milestone_id ?? iss.milestone?.id ?? null,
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
    dueDate: iss.due_date ?? null,
    estimate: iss.estimate ?? null,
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

/** The rounded pills on the right of a table row (labels, milestone). */
const rowPill = 'inline-flex h-6 shrink-0 items-center gap-1.5 rounded-full border border-border bg-card px-2 text-[12px] text-foreground/90';
const labelColor = (c?: string | null) => (c ? (c.startsWith('#') ? c : `#${c}`) : 'hsl(var(--muted-foreground))');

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
type Involvement = 'all' | 'assigned' | 'created' | 'subscribed';
const VIEW_KEY = 'settings.issuesView';
// Display properties: which parts of a row (and card) show. Stored per browser; everything shows by default.
const PROPS_KEY = 'settings.issuesHiddenProps';
const SUBS_KEY = 'settings.issuesShowSubIssues';
const DISPLAY_PROPS = [
  ['id', 'ID'], ['priority', 'Priority'], ['status', 'Status'], ['subissues', 'Sub-issues'], ['labels', 'Labels'],
  ['milestone', 'Milestone'], ['due', 'Due date'], ['estimate', 'Estimate'], ['type', 'Type'], ['assignee', 'Assignee'], ['created', 'Created'],
] as const;
type DisplayProp = (typeof DISPLAY_PROPS)[number][0];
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


type SortKey = 'newest' | 'oldest' | 'recently-updated' | 'most-commented' | 'due' | 'estimate';

const sortLabels: Record<SortKey, string> = {
  newest: 'Newest',
  oldest: 'Oldest',
  'recently-updated': 'Recently updated',
  'most-commented': 'Most commented',
  due: 'Due date',
  estimate: 'Estimate',
};

// The API returns issues in windows (skip/limit + total). We load up to MAX_LOADED
// issues so the client-side filters, tab counts, and pagination below operate over
// the whole repo instead of a silent first-100 window (#214). Repos larger than
// MAX_LOADED surface an explicit notice — no silent truncation.
const PAGE = 100;
const MAX_LOADED = 2000;

/** The estimate as a small numbered pill. */
function EstimatePill({ value }: { value: number }) {
  return (
    <span className={cn(rowPill, 'tabular-nums')} title={pointsLabel(value)} aria-label={pointsLabel(value)}>
      <Triangle aria-hidden className="h-3 w-3 text-muted-foreground" />
      {value}
    </span>
  );
}

/** The due date: red once it has passed, amber when it is close. */
function DuePill({ day, state }: { day: string; state: string }) {
  const tone = dueTone(day, state);
  return (
    <span className={cn(rowPill, DUE_TONE_CLASS[tone])} title={`Due ${formatDue(day)}${tone === 'overdue' ? ' (overdue)' : ''}`}>
      <CalendarClock aria-hidden className="h-3.5 w-3.5 shrink-0" />
      {formatDue(day)}
    </span>
  );
}

// ---------- Component ----------

export default function IssuesPage() {
  const issueKeyOf = useIssueKey();
  const params = useParams<{ owner: string; repo: string }>();
  const owner = params.owner;
  const repo = params.repo;

  const [stateFilter, setStateFilter] = useState<'open' | 'closed' | 'all'>('open');
  // Linear-style view tabs: every issue, or only the ones assigned to / created by / subscribed to by me.
  const [involvement, setInvolvement] = useState<Involvement>('all');
  const [searchQuery, setSearchQuery] = useState('');
  const [labelFilter, setLabelFilter] = useState<string | null>(null);
  const [assigneeFilter, setAssigneeFilter] = useState<string | null>(null);
  const [milestoneFilter, setMilestoneFilter] = useState<string | null>(null);
  // Release filter: null = all, '__backlog__' = no release (uncommitted), else a release id.
  const [releaseFilter, setReleaseFilter] = useState<string | null>(null);
  const [movingNum, setMovingNum] = useState<number | null>(null);  // per-row release change in flight
  const [typeFilter, setTypeFilter] = useState<string | null>(null);
  const [statusFilter, setStatusFilter] = useState<string | null>(null);
  const [dueFilter, setDueFilter] = useState<DueFilter | null>(null);
  // Saved views of this project, and the one the list was last set from.
  const [views, setViews] = useState<SavedView[] | null>(null);
  const [activeViewId, setActiveViewId] = useState<string | null>(null);
  // Spec filter (deep-linked from a spec's coverage panel): scope the list to one document's
  // issues. `specNumbers` null = still loading / not set; a Set = the doc's issue numbers.
  const [specDocId, setSpecDocId] = useState<string | null>(null);
  const [specTitle, setSpecTitle] = useState<string | null>(null);
  const [specNumbers, setSpecNumbers] = useState<Set<number> | null>(null);
  const [sortBy, setSortBy] = useState<SortKey>('newest');
  const [page, setPage] = useState(1);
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
  // Display → "Show sub-issues": on (default), sub-issues sit under their parent; off, only top-level
  // issues are listed. Stored per browser.
  const [showSubIssues, setShowSubIssues] = useState(true);
  useEffect(() => {
    try { if (localStorage.getItem(SUBS_KEY) === 'off') setShowSubIssues(false); } catch { /* ignore */ }
  }, []);
  const toggleSubIssues = () => setShowSubIssues((v) => {
    try { localStorage.setItem(SUBS_KEY, v ? 'off' : 'on'); } catch { /* ignore */ }
    return !v;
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
  // Issue numbers I'm subscribed to here (the Subscribed tab); refetched with the list.
  const { data: subscribedResp } = useApi<{ numbers: number[] }>(`/repos/${owner}/${repo}/subscribed-issues?k=${reloadKey}`);
  const subscribedNums = useMemo(() => new Set(subscribedResp?.numbers ?? []), [subscribedResp]);
  const [view, setView] = useState<IssuesView>('table');
  useEffect(() => {
    try {
      const v = localStorage.getItem(VIEW_KEY);
      if (v === 'table' || v === 'cards' || v === 'board') setView(v);
    } catch { /* ignore */ }
  }, []);
  const [hiddenProps, setHiddenProps] = useState<Set<DisplayProp>>(new Set());
  // Table groups by status: which groups are folded, and the status a group's "+" will give the new issue.
  const [foldedGroups, setFoldedGroups] = useState<Set<string>>(new Set());
  const newIssueStatus = useRef<string | null>(null);
  useEffect(() => {
    try {
      const raw = JSON.parse(localStorage.getItem(PROPS_KEY) || '[]');
      if (Array.isArray(raw)) setHiddenProps(new Set(raw as DisplayProp[]));
    } catch { /* ignore */ }
  }, []);
  const show = (p: DisplayProp) => !hiddenProps.has(p);
  const toggleProp = (p: DisplayProp) => setHiddenProps((cur) => {
    const next = new Set(cur);
    next.has(p) ? next.delete(p) : next.add(p);
    try { localStorage.setItem(PROPS_KEY, JSON.stringify([...next])); } catch { /* ignore */ }
    return next;
  });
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

  // Saved views.
  useEffect(() => {
    let cancelled = false;
    setViews(null);
    setActiveViewId(null);
    apiFetch<{ views: SavedView[] }>(`/repos/${owner}/${repo}/views`)
      .then((r) => { if (!cancelled) setViews(r?.views ?? []); })
      .catch(() => { if (!cancelled) setViews([]); });
    return () => { cancelled = true; };
  }, [owner, repo]);

  const currentFilters: ViewFilters = {
    state: stateFilter, mode: readyMode ? 'ready' : devDoneMode ? 'devdone' : null, involvement,
    search: searchQuery, label: labelFilter, assignee: assigneeFilter, milestone: milestoneFilter,
    release: releaseFilter, type: typeFilter, status: statusFilter, due: dueFilter, layout: view,
  };
  const applyView = (v: SavedView) => {
    const f = readFilters(v.filters);
    setStateFilter(f.state);
    setReadyMode(f.mode === 'ready');
    setDevDoneMode(f.mode === 'devdone');
    setInvolvement(f.involvement);
    setSearchQuery(f.search);
    setLabelFilter(f.label);
    setAssigneeFilter(f.assignee);
    setMilestoneFilter(f.milestone);
    setReleaseFilter(f.release);
    setTypeFilter(f.type);
    setStatusFilter(f.status);
    setDueFilter(f.due);
    if (f.layout) setView(f.layout);   // not remembered: your own layout choice stays
    setPage(1);
    setActiveViewId(v.id);
  };
  const activeView = views?.find((v) => v.id === activeViewId) ?? null;
  const viewModified = !!activeView && !sameFilters(readFilters(activeView.filters), currentFilters);

  // ?view=<id> (a favourite or a copied link) applies that view, then leaves the address, so picking the
  // same favourite again re-applies it.
  const viewParam = searchParams.get('view');
  useEffect(() => {
    if (!viewParam || !views) return;
    const apply = (v: SavedView) => {
      applyView(v);
      window.history.replaceState(null, '', window.location.pathname);
    };
    const hit = views.find((v) => v.id === viewParam);
    if (hit) { apply(hit); return; }
    // Starred after this page loaded the list: look again before giving up.
    apiFetch<{ views: SavedView[] }>(`/repos/${owner}/${repo}/views`).then((r) => {
      const found = r?.views?.find((v) => v.id === viewParam);
      setViews(r?.views ?? []);
      if (found) apply(found); else toast.error('That view no longer exists, or is private.');
    }).catch(() => {});
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [viewParam, views === null]);

  // The ⌘K palette: what it changes is refetched here, and "Create issue" opens this page's sheet.
  useEffect(() => {
    const reload = () => setReloadKey((k) => k + 1);
    const create = (e: Event) => {
      const d = (e as CustomEvent<{ owner: string; repo: string }>).detail;
      if (d.owner === owner && d.repo === repo) { e.preventDefault(); setNewIssueOpen(true); }
    };
    window.addEventListener(ISSUES_CHANGED, reload);
    window.addEventListener(NEW_ISSUE, create);
    return () => { window.removeEventListener(ISSUES_CHANGED, reload); window.removeEventListener(NEW_ISSUE, create); };
  }, [owner, repo]);
  const wantsNew = searchParams.get('new') === '1';
  useEffect(() => {
    if (!wantsNew) return;
    setNewIssueOpen(true);
    window.history.replaceState(null, '', window.location.pathname);
  }, [wantsNew]);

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
      toast.success(`${issueKeyOf(issue.number)} moved to ${target.label}`);
    } catch (e: any) {
      patchLocalIssue(issue.number, before);
      const msg = typeof e?.message === 'string' && e.message !== '[object Object]' ? e.message : '';
      toast.error(
        key === 'closed' && e?.status === 409 && !/stale/i.test(msg)
          ? `${issueKeyOf(issue.number)} can't be closed yet: its close checks aren't met. Open the issue to see what's missing.`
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

    // Assigned / Created / Subscribed — relative to me.
    if (involvement === 'assigned') {
      result = result.filter((i) => !!me && i.assignees.some((a) => a.username === me));
    } else if (involvement === 'created') {
      result = result.filter((i) => !!me && i.author?.username === me);
    } else if (involvement === 'subscribed') {
      result = result.filter((i) => subscribedNums.has(i.number));
    }

    // Search
    if (searchQuery.trim()) {
      const q = searchQuery.toLowerCase();
      result = result.filter(
        (i) =>
          i.title.toLowerCase().includes(q) ||
          i.body.toLowerCase().includes(q) ||
          (`#${i.number}`.includes(q) || issueKeyOf(i.number).toLowerCase().includes(q))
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

    if (typeFilter) result = result.filter((i) => i.type === typeFilter);
    if (statusFilter) {
      const keys = repoStatuses.statuses.map((s) => s.key);
      result = result.filter((i) => columnOf(i, keys) === statusFilter);
    }
    if (dueFilter) result = result.filter((i) => matchesDue(dueFilter, i.dueDate, i.state));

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

    // Due date: soonest first; Estimate: largest first. Issues without one go last, in the order above.
    if (sortBy === 'due') result.sort((a, b) => (a.dueDate ?? '9999').localeCompare(b.dueDate ?? '9999'));
    if (sortBy === 'estimate') result.sort((a, b) => (b.estimate ?? -1) - (a.estimate ?? -1));

    return result;
  }, [baseList, readyMode, devDoneMode, stateFilter, involvement, me, subscribedNums, searchQuery, labelFilter, assigneeFilter, milestoneFilter, releaseFilter, specDocId, specNumbers, sortBy, typeFilter, statusFilter, dueFilter, repoStatuses.statuses]);

  // Epic→children tree. Only in the normal state views — Ready mode keeps the server's
  // priority order and Dev Done is a flat review queue, so both render flat.
  const treeMode = !readyMode && !devDoneMode;

  // Numbers present in the current filtered view: a child only nests when its parent is
  // also visible here (else it surfaces as its own top-level row so it's never lost).
  const presentNumbers = useMemo(
    () => new Set(filteredAndSorted.map((i) => i.number)),
    [filteredAndSorted]
  );

  // Every issue's sub-issues across the whole project (not just the ones on screen), for the sub-issue tag.
  const subIssueStats = useMemo(() => {
    const m = new Map<number, { total: number; done: number }>();
    for (const i of issues) {
      if (i.parentNumber == null) continue;
      const cur = m.get(i.parentNumber) ?? { total: 0, done: 0 };
      cur.total += 1;
      if (i.state === 'closed') cur.done += 1;
      m.set(i.parentNumber, cur);
    }
    return m;
  }, [issues]);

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

  // No pagination: the table lists every top-level row (children ride along under their parent), the
  // cards every issue, and the board shows them all grouped by status. The list scrolls on its own.
  // With "Show sub-issues" off, sub-issues are left out altogether (also ones whose parent isn't listed).
  const paginatedRoots = showSubIssues ? roots : roots.filter((r) => r.parentNumber == null);
  const pageItems = showSubIssues ? filteredAndSorted : filteredAndSorted.filter((r) => r.parentNumber == null);
  // The table reserves its expand / collapse column only when an epic on this page has children.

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
  const issueHrefFor = (n: number, title?: string) => issueHrefOf(owner, repo, n, title);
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

  // ── Select several issues and change them together (table view). Tick a row's box (or press X over it);
  // Shift-click ticks the range from the last ticked row. The BulkBar floats at the bottom while any are ticked.
  const [selected, setSelected] = useState<Set<number>>(new Set());
  const lastTicked = useRef<number | null>(null);
  const hoveredRow = useRef<number | null>(null);
  const rowOrder = useRef<number[]>([]);   // rows in the order shown, for Shift-click ranges
  const selecting = selected.size > 0;
  const toggleSelect = (n: number, range = false) => {
    setSelected((cur) => {
      const next = new Set(cur);
      const order = rowOrder.current;
      if (range && lastTicked.current != null && order.includes(lastTicked.current) && order.includes(n)) {
        const [a, b] = [order.indexOf(lastTicked.current), order.indexOf(n)].sort((x, y) => x - y);
        for (const k of order.slice(a, b + 1)) next.add(k);
      } else if (next.has(n)) next.delete(n);
      else next.add(n);
      return next;
    });
    lastTicked.current = n;
  };
  const setGroupSelected = (numbers: number[], on: boolean) =>
    setSelected((cur) => { const next = new Set(cur); for (const k of numbers) (on ? next.add(k) : next.delete(k)); return next; });
  const clearSelection = () => { setSelected(new Set()); lastTicked.current = null; };
  // Only the table selects; switching layout clears it. Ticked issues that leave the list (filters, deletes) drop out.
  useEffect(() => { if (view !== 'table') clearSelection(); }, [view]);
  const shownNumbers = useMemo(() => new Set(filteredAndSorted.map((i) => i.number)), [filteredAndSorted]);
  const selectedIssues = useMemo(
    () => filteredAndSorted.filter((i) => selected.has(i.number)),
    [filteredAndSorted, selected],
  );
  useEffect(() => {
    if ([...selected].some((k) => !shownNumbers.has(k))) setSelected((cur) => new Set([...cur].filter((k) => shownNumbers.has(k))));
  }, [shownNumbers, selected]);
  useEffect(() => setPaletteTarget(() => (
    selected.size === 0 && hoveredRow.current != null ? { owner, repo, number: hoveredRow.current } : null
  )), [owner, repo, selected]);
  // X ticks the row under the pointer (as in Linear).
  useEffect(() => {
    if (view !== 'table') return;
    const onKey = (e: KeyboardEvent) => {
      if (e.metaKey || e.ctrlKey || e.altKey || e.key.toLowerCase() !== 'x') return;
      const t = e.target as HTMLElement | null;
      if (t && t.closest('input, textarea, select, [contenteditable="true"], [role="dialog"], [role="menu"]')) return;
      if (hoveredRow.current != null) { e.preventDefault(); toggleSelect(hoveredRow.current, e.shiftKey); }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [view]);
  // The issue and its shown sub-issues, for a group's "select all".
  const withShownKids = (list: Issue[]): number[] => {
    const out: number[] = [];
    const walk = (i: Issue) => { out.push(i.number); if (showSubIssues) (childrenByParent.get(i.number) ?? []).forEach(walk); };
    list.forEach(walk);
    return out;
  };

  // A table row. `depth` indents nested children; a chevron toggles an epic/parent's children (that
  // column only shows when this page has epics). Children ride under their parent via renderNode.
  const renderIssueRow = (issue: Issue, depth: number, childCount: number) => {
    const href = issueHrefFor(issue.number, issue.title);
    const isSel = selected.has(issue.number);
    rowOrder.current.push(issue.number);
    return (
      <div
        key={issue.id}
        onClick={(e) => openIssue(e, href)}
        onMouseEnter={() => { hoveredRow.current = issue.number; }}
        onMouseLeave={() => { if (hoveredRow.current === issue.number) hoveredRow.current = null; }}
        aria-selected={selecting ? isSel : undefined}
        className={cn(
          'group/row relative flex cursor-pointer items-center gap-3.5 overflow-hidden rounded-lg py-2.5 pr-6 transition-colors [&:first-child_.row-line]:hidden',
          isSel ? 'bg-primary/[0.07] hover:bg-primary/10' : 'hover:bg-muted/70',
        )}
        style={{ paddingLeft: 44 + depth * 28 }}
      >
        {/* Tick box: shows on hover, and on every row once any is ticked. Shift-click ticks a range. */}
        <button
          type="button"
          role="checkbox"
          aria-checked={isSel}
          aria-label={`Select ${issueKeyOf(issue.number)}`}
          onClick={(e) => { e.preventDefault(); e.stopPropagation(); toggleSelect(issue.number, e.shiftKey); }}
          className={cn(
            'absolute left-3 top-1/2 z-[1] grid h-4 w-4 -translate-y-1/2 place-items-center rounded-[4.5px] border-[1.5px] outline-none transition-opacity focus-visible:opacity-100 focus-visible:ring-2 focus-visible:ring-ring',
            isSel ? 'border-primary bg-primary text-primary-foreground' : 'border-muted-foreground/45 bg-card',
            isSel || selecting ? 'opacity-100' : 'opacity-0 group-hover/row:opacity-100',
          )}
        >
          {isSel && <Check aria-hidden className="h-3 w-3" strokeWidth={3} />}
        </button>
        {/* A sub-issue hangs off its parent with a small elbow (└), one step in per level. */}
        {depth > 0 && (
          <span aria-hidden className="pointer-events-none absolute top-0 h-1/2 w-3 rounded-bl-md border-b border-l border-border"
            style={{ left: 44 + (depth - 1) * 28 + 6 }} />
        )}
        {/* The issue number, in front (as in Linear). */}
        {show('id') && <span className="-mr-1.5 min-w-[44px] shrink-0 whitespace-nowrap text-[12.5px] tabular-nums text-muted-foreground">{issueKeyOf(issue.number)}</span>}
        {show('priority') && <PriorityBars priority={issue.priority} />}
        {/* The status icon: hover for time in each status; click (or S on the card) to change it. */}
        {show('status') && <span onClick={(e) => e.stopPropagation()} className="contents">
          <StatusTimeCard
            owner={owner} repo={repo} number={issue.number}
            statusKey={columnOf(issue, repoStatuses.statuses.map((st) => st.key))}
            statuses={repoStatuses.statuses}
            renderIcon={statusIcon}
            onChange={(key) => void moveIssueToStatus(issue, key)}
          />
        </span>}

        <div className="relative flex min-w-0 flex-1 items-center gap-2">
          {/* A faint line between rows that starts at the title (the number and icons stay clear). */}
          <span aria-hidden className="row-line pointer-events-none absolute -top-2.5 left-0 h-px w-[200vw] bg-border/55" />
          {/* The whole row opens the issue; the title stays a real link (keyboard, ⌘-click, new tab) but
              shows no link styling or tooltip on hover. */}
          <Link
            href={href}
            className="min-w-0 truncate rounded-sm text-[14px] font-normal leading-snug text-foreground outline-none focus-visible:ring-2 focus-visible:ring-ring"
          >
            {issue.title}
          </Link>
          {/* Has sub-issues: a small indigo tag with the sub-issue icon and how many. */}
          {show('subissues') && (() => {
            const st = subIssueStats.get(issue.number);
            if (!st) return null;
            return (
              <span title={`${st.total} sub-issue${st.total === 1 ? '' : 's'}, ${st.done} done`}
                aria-label={`${st.total} sub-issue${st.total === 1 ? '' : 's'}, ${st.done} done`}
                className="inline-flex shrink-0 items-center gap-1 rounded-md bg-primary/10 px-1.5 py-px text-[12px] font-medium tabular-nums text-primary">
                <ListTree aria-hidden className="h-3 w-3" />
                {st.total}
              </span>
            );
          })()}
          {issueBadges(issue)}
        </div>

        {/* Sub-issue progress, labels and milestone as pills on the right (as in Linear). */}
        <span className="hidden shrink-0 items-center gap-1.5 md:flex">
          {show('labels') && issue.labels.slice(0, 2).map((l) => (
            <button key={l.name} type="button" title={l.description || `Filter by ${l.name}`}
              onClick={(e) => { e.preventDefault(); e.stopPropagation(); handleFilterChange(setLabelFilter, l.name); }}
              className={cn(rowPill, 'max-w-[130px] hover:bg-muted')}>
              <span aria-hidden className="h-2 w-2 shrink-0 rounded-full" style={{ background: labelColor(l.color) }} />
              <span className="truncate">{l.name}</span>
            </button>
          ))}
          {show('labels') && issue.labels.length > 2 && (
            <span className={rowPill} title={issue.labels.slice(2).map((l) => l.name).join(', ')}>+{issue.labels.length - 2}</span>
          )}
          {show('milestone') && issue.milestone && (
            <span className={cn(rowPill, 'max-w-[120px]')} title={issue.milestone.title}>
              <Target aria-hidden className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />
              <span className="truncate">{issue.milestone.title.split(' - ')[0]}</span>
            </span>
          )}
        </span>

        {show('estimate') && issue.estimate != null && <EstimatePill value={issue.estimate} />}
        {show('due') && issue.dueDate && <DuePill day={issue.dueDate} state={issue.state} />}
        {readyMode && <span className="flex w-[68px] shrink-0 justify-end">{claimButton(issue)}</span>}
        {/* Issue type (Bug, Epic, …; plain tasks show nothing), just before the assignee. */}
        {show('type') && <span className="hidden shrink-0 md:flex"><IssueTypeBadge type={issue.type} hideTask /></span>}
        {show('assignee') && <span className="flex min-w-[24px] shrink-0 justify-end"><AssigneeStack people={issue.assignees} me={me} /></span>}
        {show('created') && (
          <span
            className="w-[52px] shrink-0 text-right text-[12.5px] tabular-nums text-muted-foreground"
            title={`Opened ${formatDateTime(issue.createdAt)}`}
          >
            {shortDate(issue.createdAt)}
          </span>
        )}
      </div>
    );
  };

  // Recursively render an issue and (when sub-issues are shown) its children, indented one level deeper.
  const renderNode = (issue: Issue, depth: number) => {
    const kids = childrenByParent.get(issue.number) ?? [];
    return (
      <Fragment key={issue.id}>
        {renderIssueRow(issue, depth, kids.length)}
        {showSubIssues && kids.map((kid) => renderNode(kid, depth + 1))}
      </Fragment>
    );
  };

  const hasActiveFilters = labelFilter || assigneeFilter || milestoneFilter || releaseFilter || typeFilter || statusFilter || dueFilter || specDocId || searchQuery.trim();
  const clearFilters = () => {
    setSearchQuery('');
    setLabelFilter(null);
    setAssigneeFilter(null);
    setMilestoneFilter(null);
    setReleaseFilter(null);
    setTypeFilter(null);
    setStatusFilter(null);
    setDueFilter(null);
    setActiveViewId(null);
    setSpecDocId(null);
    setSpecTitle(null);
    setSpecNumbers(null);
    setPage(1);
  };

  // Toolbar buttons: small rounded-square icon buttons, shaped like the logo (Filters · Display · Edit statuses); hovering says what each does.
  const roundBtn = 'relative grid h-8 w-8 place-items-center rounded-[9px] border border-border bg-card text-foreground/70 shadow-[0_1px_2px_rgba(16,18,29,0.06)] outline-none transition-colors hover:bg-muted hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring data-[state=open]:bg-muted data-[state=open]:text-foreground';
  const iconTrigger = (icon: React.ReactNode, tip: string, active: boolean, Trigger: typeof DropdownMenuTrigger | typeof PopoverTrigger = DropdownMenuTrigger) => (
    <TooltipProvider delayDuration={150}>
      <Tooltip>
        <TooltipTrigger asChild>
          <Trigger aria-label={tip} className={cn(roundBtn, active && 'border-primary/40 text-primary')}>
            {icon}
            {active && <span aria-hidden className="absolute -right-0.5 -top-0.5 h-2 w-2 rounded-full border-2 border-card bg-primary" />}
          </Trigger>
        </TooltipTrigger>
        <TooltipContent side="bottom">{tip}</TooltipContent>
      </Tooltip>
    </TooltipProvider>
  );
  const releaseFilterName = releaseFilter === '__backlog__'
    ? 'Backlog'
    : releaseFilter ? releaseNameById.get(releaseFilter) ?? 'Release' : null;

  // Open / Closed / All · Ready to work / Dev Done — one Filter menu beside Sort. Counts come from
  // the full list (Ready's once its queue has loaded).
  const activeTab = readyMode ? 'ready' : devDoneMode ? 'devdone' : stateFilter;
  const loaded = apiIssues !== null;
  const stateOptions: { key: string; label: string; icon: React.ReactNode; count: number | null; onSelect: () => void; hint?: string }[] = [
    { key: 'open', label: 'Open', icon: <AlertCircle aria-hidden className="h-3.5 w-3.5" />, count: loaded ? openCount : null, onSelect: () => selectState('open') },
    { key: 'closed', label: 'Closed', icon: <CheckCircle aria-hidden className="h-3.5 w-3.5" />, count: loaded ? closedCount : null, onSelect: () => selectState('closed') },
    { key: 'all', label: 'All', icon: <CircleDot aria-hidden className="h-3.5 w-3.5" />, count: loaded ? issues.length : null, onSelect: () => selectState('all') },
    { key: 'ready', label: 'Ready to work', icon: <Zap aria-hidden className="h-3.5 w-3.5 text-amber-600 dark:text-amber-400" />,
      count: readyMode && readyIssues ? readyIssues.length : null, onSelect: selectReady, hint: 'Open and unblocked, priority-ordered' },
    { key: 'devdone', label: 'Dev Done', icon: <CheckCircle aria-hidden className="h-3.5 w-3.5 text-violet-600 dark:text-violet-400" />,
      count: loaded ? devDoneCount : null, onSelect: selectDevDone, hint: 'Agent-finished, awaiting review' },
  ];
  const activeState = stateOptions.find((o) => o.key === activeTab)!;
  // How many filters are in use (a non-default status counts as one), for the Filters button.
  const activeFilterCount = [labelFilter, assigneeFilter, milestoneFilter, releaseFilter, typeFilter, statusFilter, dueFilter].filter(Boolean).length + (activeTab !== 'open' ? 1 : 0);

  // All issues · Assigned · Created · Subscribed — the tabs under the search (Linear's "My issues").
  const viewTabs: { key: Involvement; label: string; icon: typeof AlertCircle }[] = [
    { key: 'all', label: 'All issues', icon: Layers },
    { key: 'assigned', label: 'Assigned', icon: UserCircle2 },
    { key: 'created', label: 'Created', icon: PenLine },
    { key: 'subscribed', label: 'Subscribed', icon: Bell },
  ];

  // Cards view: one card per issue.
  const renderCard = (issue: Issue) => {
    const href = issueHrefFor(issue.number, issue.title);
    const hasTags = issue.labels.length > 0 || issue.isLocked || issue.createdVia === 'agent' || (issue.type && issue.type !== 'task');
    return (
      <div
        key={issue.id}
        onClick={(e) => openIssue(e, href)}
        onMouseEnter={() => { hoveredRow.current = issue.number; }}
        onMouseLeave={() => { if (hoveredRow.current === issue.number) hoveredRow.current = null; }}
        className="flex cursor-pointer flex-col gap-2.5 rounded-[13px] border border-border bg-card p-4 transition-shadow hover:shadow-md"
      >
        <div className="flex min-w-0 items-center gap-1.5 text-[12px] text-muted-foreground">
          {show('status') && stateIcon(issue)}
          {show('id') && <span>{issueKeyOf(issue.number)}</span>}
          {show('milestone') && issue.milestone && (
            <>
              <span aria-hidden>·</span>
              <span className="truncate">{issue.milestone.title}</span>
            </>
          )}
          {show('created') && <span className="ml-auto shrink-0" title={formatDateTime(issue.createdAt)}>{relativeTime(issue.createdAt)}</span>}
        </div>
        <Link
          href={href}
          className="line-clamp-2 min-h-[38px] rounded-sm text-[14px] font-semibold leading-[19px] text-foreground outline-none hover:text-primary hover:underline focus-visible:ring-2 focus-visible:ring-ring"
        >
          {issue.title}
        </Link>
        {hasTags && (
          <div className="flex flex-wrap items-center gap-1.5">
            {show('type') && <IssueTypeBadge type={issue.type} hideTask />}
            {issueBadges(issue)}
            {show('labels') && issue.labels.map(labelPill)}
          </div>
        )}
        <div className="mt-auto flex min-w-0 items-center gap-2.5 border-t border-border/70 pt-2.5">
          <span className="min-w-0">{renderRelease(issue)}</span>
          <span className="shrink-0"><PriorityLabel priority={issue.priority} /></span>
          {show('estimate') && issue.estimate != null && <EstimatePill value={issue.estimate} />}
          {show('due') && issue.dueDate && <DuePill day={issue.dueDate} state={issue.state} />}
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
    const href = issueHrefFor(issue.number, issue.title);
    const extra = issue.labels.length - 2;
    return (
      <div
        key={issue.id}
        onClick={(e) => openIssue(e, href)}
        onMouseEnter={() => { hoveredRow.current = issue.number; }}
        onMouseLeave={() => { if (hoveredRow.current === issue.number) hoveredRow.current = null; }}
        className="flex cursor-pointer flex-col gap-2 rounded-[10px] border border-border bg-card px-3 py-2.5 shadow-[0_1px_2px_rgba(16,18,29,0.05)] transition-shadow hover:shadow-md"
      >
        <div className="flex items-center gap-1.5 text-[11.5px] text-muted-foreground">
          <IssueTypeBadge type={issue.type} hideTask />
          <span>{issueKeyOf(issue.number)}</span>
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
        {((show('estimate') && issue.estimate != null) || (show('due') && issue.dueDate)) && (
          <div className="flex items-center gap-1.5">
            {show('estimate') && issue.estimate != null && <EstimatePill value={issue.estimate} />}
            {show('due') && issue.dueDate && <DuePill day={issue.dueDate} state={issue.state} />}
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
    <div className="flex h-full min-h-0 flex-1 flex-col overflow-hidden bg-card">
      {/* Headline — full width: title and New issue. The project is in the sidebar; the layout is under Display. */}
      <header className="flex h-[52px] shrink-0 items-center gap-3 border-b border-border px-4">
        <h1 className="flex shrink-0 items-center gap-2 text-[18px] font-bold leading-none tracking-tight">
          <CircleDot aria-hidden className="h-[18px] w-[18px] text-primary" />
          Issues
        </h1>
        <div className="ml-auto flex items-center gap-2.5">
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

      {/* All issues · Assigned · Created · Subscribed */}
      <div className="flex h-[48px] shrink-0 items-stretch gap-3 border-b border-border px-3 pr-4">
      <div role="tablist" aria-label="Whose issues" className="flex min-w-0 flex-1 items-stretch gap-0.5 overflow-x-auto">
        {viewTabs.map(({ key, label, icon: Icon }) => {
          const on = involvement === key;
          return (
            <button
              key={key}
              type="button"
              role="tab"
              aria-selected={on}
              onClick={() => handleFilterChange(setInvolvement, key)}
              className={cn(
                'relative flex shrink-0 items-center gap-1.5 whitespace-nowrap px-2.5 text-[13px] outline-none transition-colors focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring',
                on
                  ? 'font-semibold text-foreground after:absolute after:inset-x-2 after:-bottom-px after:h-0.5 after:rounded-full after:bg-primary'
                  : 'font-medium text-foreground/70 hover:text-foreground',
              )}
            >
              <Icon aria-hidden className={cn('h-4 w-4', on && 'text-primary')} />
              {label}
            </button>
          );
        })}
      </div>
      {/* Filters · Display · Edit statuses, at the right end of the tabs (search is ⌘K in the top bar). */}
      <div className="ml-auto flex shrink-0 items-center gap-2 self-center">
        {/* Clear (icon) — only while a filter or search is in use. */}
        {hasActiveFilters && (
          <TooltipProvider delayDuration={200}>
            <Tooltip>
              <TooltipTrigger asChild>
                <button
                  type="button"
                  onClick={clearFilters}
                  aria-label="Clear filters"
                  className="grid h-8 w-8 place-items-center rounded-[9px] border border-dashed border-border text-muted-foreground outline-none transition-colors hover:border-solid hover:bg-muted hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring"
                >
                  <RotateCcw aria-hidden className="h-3.5 w-3.5" />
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

        <ViewsMenu
          owner={owner} repo={repo} views={views ?? []} active={activeView} modified={viewModified} current={currentFilters}
          onApply={applyView}
          onChanged={(v) => {
            setViews((cur) => {
              const rest = (cur ?? []).filter((x) => x.id !== (v?.id ?? activeViewId));
              return v ? [...rest, v].sort((a, b) => a.name.localeCompare(b.name)) : rest;
            });
            setActiveViewId(v?.id ?? null);
            void loadFavorites(true);
          }}
        />

        {/* Filters: status (Open / Closed / All · Ready to work / Dev Done), then label, assignee,
            milestone and release as sub-menus. */}
          <DropdownMenu>
            {iconTrigger(<ListFilter aria-hidden className="h-3.5 w-3.5" />, activeFilterCount ? `Filters (${activeFilterCount})` : 'Filters', activeFilterCount > 0)}
            <DropdownMenuContent align="end" className="w-[230px]">
              <DropdownMenuLabel className="text-[11px] font-medium text-muted-foreground">Filter by</DropdownMenuLabel>
              <DropdownMenuSub>
                <DropdownMenuSubTrigger className="cursor-pointer gap-2">
                  <CircleDot aria-hidden className="h-3.5 w-3.5 text-muted-foreground" />
                  <span className="flex-1">Status</span>
                  <span className={cn('max-w-[90px] truncate text-[11.5px] font-medium', activeTab !== 'open' ? 'text-primary' : 'text-muted-foreground')}>{activeState.label}</span>
                </DropdownMenuSubTrigger>
                <DropdownMenuSubContent className="w-[220px]">
                  {stateOptions.map((o, idx) => (
                    <Fragment key={o.key}>
                      {idx === 3 && <DropdownMenuSeparator />}
                      <DropdownMenuItem className="cursor-pointer gap-2" onClick={o.onSelect} title={o.hint}>
                        <span className="text-muted-foreground">{o.icon}</span>
                        <span className={cn('flex-1', activeTab === o.key && 'font-semibold')}>{o.label}</span>
                        {o.count != null && <span className="text-[11.5px] tabular-nums text-muted-foreground">{o.count}</span>}
                        <Check aria-hidden className={cn('h-3.5 w-3.5 text-primary', activeTab !== o.key && 'invisible')} />
                      </DropdownMenuItem>
                    </Fragment>
                  ))}
                </DropdownMenuSubContent>
              </DropdownMenuSub>
              <DropdownMenuSub>
                <DropdownMenuSubTrigger className="cursor-pointer gap-2">
                  <Tag aria-hidden className="h-3.5 w-3.5 text-muted-foreground" />
                  <span className="flex-1">Label</span>
                  {labelFilter && <span className="max-w-[90px] truncate text-[11.5px] font-medium text-primary">{labelFilter}</span>}
                </DropdownMenuSubTrigger>
                <DropdownMenuSubContent className="max-h-80 overflow-y-auto">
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
                </DropdownMenuSubContent>
              </DropdownMenuSub>
              <DropdownMenuSub>
                <DropdownMenuSubTrigger className="cursor-pointer gap-2">
                  <User aria-hidden className="h-3.5 w-3.5 text-muted-foreground" />
                  <span className="flex-1">Assignee</span>
                  {assigneeFilter && <span className="max-w-[90px] truncate text-[11.5px] font-medium text-primary">{assigneeFilter}</span>}
                </DropdownMenuSubTrigger>
                <DropdownMenuSubContent className="max-h-80 overflow-y-auto">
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
                </DropdownMenuSubContent>
              </DropdownMenuSub>
              <DropdownMenuSub>
                <DropdownMenuSubTrigger className="cursor-pointer gap-2">
                  <Calendar aria-hidden className="h-3.5 w-3.5 text-muted-foreground" />
                  <span className="flex-1">Milestone</span>
                  {milestoneFilter && <span className="max-w-[90px] truncate text-[11.5px] font-medium text-primary">{milestoneFilter}</span>}
                </DropdownMenuSubTrigger>
                <DropdownMenuSubContent className="max-h-80 overflow-y-auto">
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
                </DropdownMenuSubContent>
              </DropdownMenuSub>
              <DropdownMenuSub>
                <DropdownMenuSubTrigger className="cursor-pointer gap-2">
                  <Rocket aria-hidden className="h-3.5 w-3.5 text-muted-foreground" />
                  <span className="flex-1">Release</span>
                  {releaseFilterName && <span className="max-w-[90px] truncate text-[11.5px] font-medium text-primary">{releaseFilterName}</span>}
                </DropdownMenuSubTrigger>
                <DropdownMenuSubContent className="max-h-80 overflow-y-auto">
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
                </DropdownMenuSubContent>
              </DropdownMenuSub>
              {([
                { name: 'Type', Icon: Shapes, value: typeFilter, set: setTypeFilter, all: 'All types',
                  options: ['task', 'bug', 'feature', 'epic', 'chore', 'ticket'].map((t) => ({ key: t, label: t[0].toUpperCase() + t.slice(1) })) },
                { name: 'Board status', Icon: Columns, value: statusFilter, set: setStatusFilter, all: 'All board statuses',
                  options: repoStatuses.statuses.map((s) => ({ key: s.key, label: s.label })) },
                { name: 'Due date', Icon: CalendarClock, value: dueFilter, set: setDueFilter as (v: string | null) => void, all: 'Any due date',
                  options: (Object.keys(DUE_FILTER_LABEL) as DueFilter[]).map((k) => ({ key: k, label: DUE_FILTER_LABEL[k] })) },
              ]).map(({ name, Icon, value, set, all, options }) => (
                <DropdownMenuSub key={name}>
                  <DropdownMenuSubTrigger className="cursor-pointer gap-2">
                    <Icon aria-hidden className="h-3.5 w-3.5 text-muted-foreground" />
                    <span className="flex-1">{name}</span>
                    {value && <span className="max-w-[90px] truncate text-[11.5px] font-medium text-primary">{options.find((o) => o.key === value)?.label ?? value}</span>}
                  </DropdownMenuSubTrigger>
                  <DropdownMenuSubContent className="max-h-80 overflow-y-auto">
                    <DropdownMenuItem className="cursor-pointer" onClick={() => handleFilterChange(set, null)}>{all}</DropdownMenuItem>
                    <DropdownMenuSeparator />
                    {options.map((o) => (
                      <DropdownMenuItem key={o.key} className={cn('cursor-pointer', value === o.key && 'font-semibold')} onClick={() => handleFilterChange(set, o.key)}>
                        {o.label}
                      </DropdownMenuItem>
                    ))}
                  </DropdownMenuSubContent>
                </DropdownMenuSub>
              ))}
              {activeFilterCount > 0 && (
                <>
                  <DropdownMenuSeparator />
                  <DropdownMenuItem className="cursor-pointer gap-2 text-muted-foreground" onClick={() => { clearFilters(); selectState('open'); }}>
                    <X aria-hidden className="h-3.5 w-3.5" /> Clear filters
                  </DropdownMenuItem>
                </>
              )}
            </DropdownMenuContent>
          </DropdownMenu>

        {/* Display: the layout (table · cards · board) and which properties show. */}
          <Popover>
            {iconTrigger(<SlidersHorizontal aria-hidden className="h-3.5 w-3.5" />, `Display · ${VIEWS.find(([v]) => v === view)?.[2] ?? 'Table'} · ${sortLabels[sortBy]}`, hiddenProps.size > 0 || sortBy !== 'newest' || !showSubIssues, PopoverTrigger)}
            <PopoverContent align="end" className="w-[320px] p-0" onOpenAutoFocus={(e) => e.preventDefault()}>
              <div role="radiogroup" aria-label="Layout" className="grid grid-cols-3 gap-2 px-4 py-3.5">
                {VIEWS.map(([v, Icon, t]) => (
                  <button key={v} type="button" role="radio" aria-checked={view === v} onClick={() => changeView(v)}
                    className={cn('flex items-center justify-center gap-1.5 rounded-lg border py-1.5 text-[11px] font-medium outline-none transition-colors focus-visible:ring-2 focus-visible:ring-ring',
                      view === v ? 'border-border bg-muted text-foreground' : 'border-border/70 text-muted-foreground hover:bg-muted/50 hover:text-foreground')}>
                    <Icon aria-hidden className="h-3 w-3 shrink-0" />
                    {t === 'Board by status' ? 'Board' : t}
                  </button>
                ))}
              </div>
              {/* Ordering (was the separate sort button). */}
              <div className="space-y-2.5 border-t border-border px-3 py-2.5">
              <div className="flex items-center gap-3">
                <span className="flex-1 text-[13px] text-muted-foreground">Ordering</span>
                <DropdownMenu>
                  <DropdownMenuTrigger aria-label={`Ordering: ${sortLabels[sortBy]}`}
                    className="inline-flex h-8 min-w-[150px] items-center justify-between gap-2 rounded-md border border-border bg-card px-2.5 text-[13px] font-medium outline-none transition-colors hover:bg-muted focus-visible:ring-2 focus-visible:ring-ring data-[state=open]:bg-muted">
                    {sortLabels[sortBy]}
                    <ChevronDown aria-hidden className="h-3.5 w-3.5 opacity-60" />
                  </DropdownMenuTrigger>
                  <DropdownMenuContent align="end" className="w-[170px]">
                    {(Object.keys(sortLabels) as SortKey[]).map((key) => (
                      <DropdownMenuItem key={key} className="cursor-pointer gap-2" onClick={() => setSortBy(key)}>
                        <span className={cn('flex-1', sortBy === key && 'font-semibold')}>{sortLabels[key]}</span>
                        <Check aria-hidden className={cn('h-3.5 w-3.5 text-primary', sortBy !== key && 'invisible')} />
                      </DropdownMenuItem>
                    ))}
                  </DropdownMenuContent>
                </DropdownMenu>
              </div>
              <div className="flex items-center justify-between gap-3">
                <span className="text-[13px] text-muted-foreground">Show sub-issues</span>
                <button type="button" role="switch" aria-checked={showSubIssues} aria-label="Show sub-issues" onClick={toggleSubIssues}
                  className={cn('relative h-5 w-9 shrink-0 rounded-full outline-none transition-colors focus-visible:ring-2 focus-visible:ring-ring',
                    showSubIssues ? 'bg-primary' : 'bg-muted-foreground/30')}>
                  <span aria-hidden className={cn('absolute top-0.5 h-4 w-4 rounded-full bg-white shadow transition-[left]', showSubIssues ? 'left-[18px]' : 'left-0.5')} />
                </button>
              </div>
              </div>
              <div className="border-t border-border p-3">
                <p className="mb-2 text-[12px] font-medium text-muted-foreground">Display properties</p>
                <div className="flex flex-wrap gap-1.5">
                  {DISPLAY_PROPS.map(([key, label]) => {
                    const on = show(key);
                    return (
                      <button key={key} type="button" aria-pressed={on} onClick={() => toggleProp(key)}
                        className={cn('h-7 rounded-full border px-2.5 text-[12.5px] outline-none transition-colors focus-visible:ring-2 focus-visible:ring-ring',
                          on ? 'border-transparent bg-muted font-medium text-foreground' : 'border-border text-muted-foreground hover:text-foreground')}>
                        {label}
                      </button>
                    );
                  })}
                </div>
              </div>
            </PopoverContent>
          </Popover>

        {/* Owners and admins change this repository's statuses (the board's columns) from here. */}
        {repoStatuses.canManage && (
          <TooltipProvider delayDuration={150}>
            <Tooltip>
              <TooltipTrigger asChild>
                <button type="button" onClick={() => setEditStatusesOpen(true)} aria-haspopup="dialog" aria-label="Edit statuses" className={roundBtn}>
                  <Settings2 aria-hidden className="h-3.5 w-3.5" />
                </button>
              </TooltipTrigger>
              <TooltipContent side="bottom">Edit statuses</TooltipContent>
            </Tooltip>
          </TooltipProvider>
        )}
      </div>
      </div>

      <div className="relative flex min-h-0 flex-1">
        {view === 'table' && selectedIssues.length > 0 && (
          <BulkBar
            owner={owner}
            repo={repo}
            me={me}
            issues={selectedIssues.map((i) => ({
              number: i.number,
              statusKey: columnOf(i, repoStatuses.statuses.map((st) => st.key)),
              priority: i.priority,
              assignees: i.assignees,
              labels: i.labels,
              milestoneId: i.milestoneId,
            }))}
            statuses={repoStatuses.statuses}
            statusIcon={statusIcon}
            labels={(realLabels ?? []).map((l: any) => ({ id: l.id, name: l.name, color: l.color }))}
            milestones={(realMilestones ?? []).map((m: any) => ({ id: m.id, title: m.title }))}
            issueKeyOf={issueKeyOf}
            onClear={clearSelection}
            onChanged={() => { setReloadKey((x) => x + 1); void repoStatuses.reload(); }}
            onDeleted={(nums) => {
              const gone = new Set(nums);
              setApiIssues((cur) => (cur ? cur.filter((i) => !gone.has(i.number)) : cur));
              setReadyIssues((cur) => (cur ? cur.filter((i) => !gone.has(i.number)) : cur));
              setSelected((cur) => new Set([...cur].filter((x) => !gone.has(x))));
            }}
          />
        )}
        {/* The table runs edge to edge (no padding); cards and the board keep their margins. */}
        <div className={cn('relative min-w-0 flex-1', view === 'table' ? 'p-0' : 'px-4 pb-4 pt-3', view === 'board' && !isLoading ? 'flex flex-col overflow-hidden' : 'overflow-y-auto')}>
          {/* Notes: the Ready queue's rule, a capped list, a failed claim. */}
          {!isLoading && (readyMode || totalAvailable > issues.length || claimError) && (
            <div className={cn('mb-3 space-y-1.5 text-[12.5px]', view === 'table' && 'px-4 pt-3')}>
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
                  : involvement === 'assigned'
                  ? `Nothing ${activeState.label === 'All' ? '' : activeState.label.toLowerCase() + ' '}is assigned to you here.`
                  : involvement === 'created'
                  ? `You haven't created any ${activeState.label === 'All' ? '' : activeState.label.toLowerCase() + ' '}issues here.`
                  : involvement === 'subscribed'
                  ? `You aren't subscribed to any ${activeState.label === 'All' ? '' : activeState.label.toLowerCase() + ' '}issues here.`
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
              <div>
                {/* Grouped by status, like Linear: a band per status (fold it with the arrow; + adds an issue
                    with that status), then its issues. Sub-issues stay under their parent. */}
                {(() => {
                  rowOrder.current = [];
                  const keys = repoStatuses.statuses.map((st) => st.key);
                  const groups = new Map<string, Issue[]>();
                  for (const r of paginatedRoots) {
                    const k = columnOf(r, keys);
                    (groups.get(k) ?? groups.set(k, []).get(k)!).push(r);
                  }
                  const order = [...keys, ...[...groups.keys()].filter((k) => !keys.includes(k))];
                  return order.filter((k) => groups.has(k)).map((k) => {
                    const list = groups.get(k)!;
                    const folded = foldedGroups.has(k);
                    const label = repoStatuses.statuses.find((st) => st.key === k)?.label ?? k.replace(/_/g, ' ');
                    const groupNums = withShownKids(list);
                    const groupAll = groupNums.length > 0 && groupNums.every((x) => selected.has(x));
                    const groupSome = !groupAll && groupNums.some((x) => selected.has(x));
                    return (
                      <section key={k} aria-label={`${label}: ${list.length}`}>
                        <div className="group/band sticky top-0 z-[2] mx-2 mt-1.5 flex h-10 items-center gap-2.5 rounded-lg bg-muted/70 px-3 backdrop-blur-sm">
                          <button type="button" aria-expanded={!folded}
                            aria-label={folded ? `Show ${label}` : `Hide ${label}`}
                            onClick={() => setFoldedGroups((cur) => { const n = new Set(cur); n.has(k) ? n.delete(k) : n.add(k); return n; })}
                            className="flex min-w-0 flex-1 items-center gap-2.5 rounded-md text-left outline-none focus-visible:ring-2 focus-visible:ring-ring">
                            <ChevronRight aria-hidden className={cn('h-3.5 w-3.5 shrink-0 text-muted-foreground transition-transform', !folded && 'rotate-90')} />
                            {statusIcon(k)}
                            <span className="truncate text-[13.5px] font-semibold text-foreground">{label}</span>
                            <span className="text-[13px] tabular-nums text-muted-foreground">{list.length}</span>
                          </button>
                          {/* Select every issue in this status (shows on hover, or while selecting). */}
                          <button type="button" role="checkbox" aria-checked={groupAll ? true : groupSome ? 'mixed' : false}
                            aria-label={`Select all ${label}`} title={groupAll ? `Unselect all ${label}` : `Select all ${label}`}
                            onClick={() => setGroupSelected(groupNums, !groupAll)}
                            className={cn(
                              'grid h-4 w-4 shrink-0 place-items-center rounded-[4.5px] border-[1.5px] outline-none transition-opacity focus-visible:opacity-100 focus-visible:ring-2 focus-visible:ring-ring',
                              groupAll || groupSome ? 'border-primary bg-primary text-primary-foreground' : 'border-muted-foreground/45 bg-card',
                              selecting ? 'opacity-100' : 'opacity-0 group-hover/band:opacity-100',
                            )}>
                            {groupAll && <Check aria-hidden className="h-3 w-3" strokeWidth={3} />}
                            {groupSome && <span aria-hidden className="h-[2px] w-2 rounded bg-current" />}
                          </button>
                          {k !== 'closed' && (
                            <button type="button" aria-label={`New issue in ${label}`} title={`New issue in ${label}`}
                              onClick={() => { newIssueStatus.current = k; openNewIssue(); }}
                              className="grid h-7 w-7 place-items-center rounded-md text-muted-foreground outline-none transition-colors hover:bg-card hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring">
                              <Plus aria-hidden className="h-4 w-4" />
                            </button>
                          )}
                        </div>
                        {!folded && <div className="px-2 py-0.5">{list.map((root) => renderNode(root, 0))}</div>}
                      </section>
                    );
                  });
                })()}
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
                        <BoardCardDrag key={i.id} number={i.number} label={`${issueKeyOf(i.number)} ${i.title}, in ${c.label}`}>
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

        </div>
        {/* The Assistant: a slim strip, or (once opened) the pane — in this row, below the tabs. */}
        <AssistantSlot />
      </div>
      <NewIssueSheet
        owner={owner}
        repo={repo}
        open={newIssueOpen}
        onOpenChange={(o) => { setNewIssueOpen(o); if (o === false) setTimeout(() => { newIssueStatus.current = null; }, 1000); }}
        onCreated={async (n) => {
          // Made from a status group's "+": give it that status (the first status is the default anyway).
          const k = newIssueStatus.current;
          newIssueStatus.current = null;
          if (k && k !== repoStatuses.statuses[0]?.key) {
            try { await apiFetch(`/repos/${owner}/${repo}/issues/${n}`, { method: 'PATCH', body: JSON.stringify({ status: k }) }); }
            catch (e: any) { toast.error(e?.message || 'Created, but could not set its status'); }
          }
          setReloadKey((x) => x + 1);
        }}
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
