'use client';
import { formatDate, formatDateTime } from '@/lib/format-date';
import { toast } from 'sonner';

import { useState, useEffect, useMemo, useRef } from 'react';
import { useParams, useRouter } from 'next/navigation';
import { useDialogs } from '@/components/ui/prompt-dialog';
import { useRepoIdentifier, issueKey, branchNameFor, issueHref, issuePath } from '@/lib/issue-key';
import { apiFetch, API_URL, getToken } from '@/lib/use-api';
// The same renderer as documents: tables, checklists, callouts, collapsible sections, diagrams, images.
import { renderMarkdown } from '@/lib/render-markdown';
import { useMermaidHydration } from '@/components/documents/use-mermaid-hydration';
import { useAuthedImages } from '@/lib/authed-image';
import { AssetManager } from '@/components/artifacts/asset-manager';
import { AttachmentUploader, type UploadedAttachment } from '@/components/attachments/attachment-uploader';
import { AttachmentList } from '@/components/attachments/attachment-list';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Badge } from '@/components/ui/badge';
import { IssueTypeBadge } from '@/components/issue-type-badge';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Avatar, AvatarFallback } from '@/components/ui/avatar';
import { Separator } from '@/components/ui/separator';
import { Textarea } from '@/components/ui/textarea';
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover';
import { EmojiPicker } from '@/components/emoji-picker';
import { RichTextEditor } from '@/components/rich-text-editor';
import { IssueFoldersSection } from './issue-folders-section';
import { IssueLinksSection } from './issue-links-section';
import { IssueFilesSection } from './issue-files-section';
import { WorkCard, AddressedMark, type AgentActivity, type AgentLane, type JournalComment } from './agent-journal';
import { TeamCard } from './team-card';
import { DonePanel } from './done-panel';
import { FeedbackCard } from './feedback-card';
import { SplitDialog } from './split-dialog';
import { FlowCard, WhoSection, SpecReadiness, TrackChip, useIssueNext, handoffTargets } from './issue-flow';
import { CustomizePhasesDialog } from './customize-phases-dialog';
import { trackName, type TrackRef } from '@/lib/phases';
import { WhatsChangedBanner } from './whats-changed-banner';
import { IssueSubscribers } from './issue-subscribers';
import { IssueReactions, IssueToolsBar, TOOL_ICONS, useIssueToolCounts } from './issue-tools';
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip';
import { SideAction, SideHeading, SideSection } from './side-section';
import { AssistantSlot } from '@/components/workspace/assistant-shell';
import { useCurrentUser } from '@/lib/use-current-user';
import { columnOf, useRepoStatuses } from '@/lib/repo-statuses';
import { StatusGlyph } from '@/components/issues/status-glyph';
import { FavoriteStar } from '@/components/favorites/favorite-star';
import { findIssue, toggleIssueFavorite, useFavorites } from '@/lib/favorites';
import type { StatusSource } from '@/components/issues/status-source';

const statusInfoOf = (d: any): StatusSource => ({
  source: d?.status_source ?? null, by: d?.status_set_by ?? null, at: d?.status_set_at ?? null, note: d?.status_note ?? null,
});
import { cn } from '@/lib/utils';
import {
  DropdownMenu,
  DropdownMenuTrigger,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
} from '@/components/ui/dropdown-menu';
import {
  AlertCircle,
  CheckCircle,
  Calendar,
  MessageSquare,
  Edit3,
  Tag,
  User,
  X,
  Check,
  ChevronDown,
  ListFilter,
  MoreHorizontal,
  Pencil,
  Flame,
  ArrowUp,
  ArrowDown,
  Minus,
  Flag,
  Package,
  FolderTree,
  UserPlus,
  XCircle,
  RotateCcw,
  FileText,
  Plus,
} from 'lucide-react';
import { DUE_TONE_CLASS, ESTIMATES, dueTone, formatDue, pointsLabel } from '@/lib/issue-fields';
import { ISSUES_CHANGED, setPaletteTarget } from '@/lib/palette-bridge';
import Link from '@/components/app-link';
import {
  CheckCircle2 as ActCheck, CircleDot as ActOpen, PlusCircle as ActCreated, Pencil as ActEdit, Shapes as ActType,
  Route as ActRoute, FileText as ActDoc, Tag as ActTag, UserPlus as ActAssign, ArrowRightLeft as ActHandOff,
  Info as ActInfo, MessageSquare as ActFeedback, Target as ActMilestone, Rocket as ActRelease, Flag as ActFlag,
  GitPullRequest as ActPr, GitCommit as ActCommit, Bot as ActBot,
} from 'lucide-react';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
import { SmilePlus, Reply as ReplyIcon, ArrowUp as SendIcon, Trash2, Loader2, Lock, Search, Upload, ExternalLink, GitBranch, Copy as CopyIcon, Hash, GitCommit, GitPullRequest, Shield, Bot, Split, ChevronLeft, ChevronRight, Github, Link2, Link as LinkIcon, Target, Rocket } from 'lucide-react';

// ---------- Types ----------

type Priority = 'critical' | 'high' | 'normal' | 'low';
type IssueState = 'open' | 'closed';

interface LabelData {
  id?: string;
  name: string;
  color: string;
  description?: string;
}

interface UserData {
  id?: string;
  username: string;
  avatarUrl: string | null;
  userType?: string | null;   // "agent" for an agent routed to the issue
}

interface TimelineEvent {
  id: string;
  // status_changed: the status keys (shown with this repository's names) and why it moved.
  statusFrom?: string | null;
  statusTo?: string | null;
  statusWhy?: string | null;
  // Server audit events: the raw values, for the one-line description in the activity list.
  oldValue?: string | null;
  newValue?: string | null;
  note?: string | null;
  // 'comment', or any server event_type from the audit log (created/closed/reopened/
  // assigned/labeled/priority_changed/milestoned/title_changed/body_changed/...).
  type: string;
  user: UserData;
  body?: string;
  assignee?: UserData;
  labels?: LabelData[];
  milestone?: string;
  oldPriority?: Priority | null;
  newPriority?: Priority | null;
  summary?: string;  // pre-rendered description for server audit events
  linkUrl?: string;  // pr_linked: the PR URL (clickable)
  linkRef?: string;  // pr_linked: short PR ref; commit_linked: short sha
  runId?: string;  // run_started/run_completed: the agent run id (links to the run page)
  actorType?: string | null;  // human | agent | api_key (agent-readiness M2)
  undoneAt?: string | null;   // a person undid this change
  attachments?: any[];  // comment: files attached to this comment
  // Agent work journal: comment | progress | question | answer, its metadata, and addressed marks.
  kind?: string;
  meta?: Record<string, any> | null;
  addressedAt?: string | null;
  addressedById?: string | null;
  // Replies: the top-level comment this answers. Reactions: [{emoji, count, mine, users}].
  parentId?: string | null;
  reactions?: CommentReaction[];
  createdAt: string;
}
type CommentReaction = { emoji: string; count: number; mine: boolean; users: string[] };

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

// Produce a readable message from a failed state-change request. The backend
// returns 409 with detail = { message, blockers }, but apiFetch coerces detail
// through `new Error(data.detail || ...)`, so an object detail becomes
// "[object Object]". Fall back to a sensible gate message in that case.
function parseStateError(err: any, targetState: string): string {
  const msg = err?.message;
  if (msg && msg !== '[object Object]') return msg;
  return `Cannot move to "${targetState}": this issue is blocked by transition gate rules.`;
}

function stateDisplayLabel(state: string): string {
  const labels: Record<string, string> = {
    open: 'Open',
    closed: 'Closed',
    in_progress: 'In Progress',
    dev_done: 'Dev Done',
    in_review: 'In Review',
  };
  return labels[state] || state;
}

function PriorityBadge({ priority }: { priority?: Priority | string | null }) {
  const config: Record<Priority, { label: string; className: string; icon: React.ReactNode }> = {
    critical: {
      label: 'Critical',
      className: 'bg-red-100 text-red-800 border-red-200',
      icon: <Flame className="h-3 w-3" />,
    },
    high: {
      label: 'High',
      className: 'bg-orange-100 text-orange-800 border-orange-200',
      icon: <ArrowUp className="h-3 w-3" />,
    },
    normal: {
      label: 'Normal',
      className: 'bg-blue-100 text-blue-800 border-blue-200',
      icon: <Minus className="h-3 w-3" />,
    },
    low: {
      label: 'Low',
      className: 'bg-gray-100 text-gray-600 border-gray-200',
      icon: <ArrowDown className="h-3 w-3" />,
    },
  };

  // Unknown or missing values (e.g. no priority before the first change) get a neutral badge.
  const { label, className, icon } = (priority && config[priority as Priority]) || {
    label: priority ? String(priority).charAt(0).toUpperCase() + String(priority).slice(1) : 'None',
    className: 'bg-muted text-muted-foreground border-border',
    icon: null,
  };

  return (
    <span className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-xs font-medium border ${className}`}>
      {icon}
      {label}
    </span>
  );
}

// ---------- Issue shape ----------

interface IssueData {
  id: string;
  number: number;
  title: string;
  body: string;
  type: string;
  state: IssueState;
  status?: string | null;
  statusInfo?: StatusSource;
  priority: Priority;
  author: { id?: string; username: string; avatarUrl: string | null };
  authorIsAgent?: boolean;
  parent?: { number: number; title: string } | null;
  assignees: UserData[];
  labels: LabelData[];
  createdAt: string;
}

// ---------- Component ----------

// Documents linked to an issue are VERSION-SPECIFIC: each link pins the revision it refers to.
interface LinkedDocView {
  id: string; title: string; isLocked?: boolean; lockedByUsername?: string | null;
  linkedRevisionNumber: number | null;   // null = an older unpinned link (follows latest)
  currentRevisionNumber: number | null;
  linkIsStale: boolean;                  // a newer version than the pinned one exists
}
const toLinkedDoc = (d: any): LinkedDocView => ({
  id: d.id,
  title: d.title,
  isLocked: d.is_locked,
  lockedByUsername: d.locked_by_username,
  linkedRevisionNumber: d.linked_revision_number ?? null,
  currentRevisionNumber: d.current_revision_number ?? null,
  linkIsStale: !!d.link_is_stale,
});
// File types the workspace upload converts into a real (versioned) document.
const READABLE_UPLOAD_EXTS = ['.md', '.markdown', '.txt', '.html', '.htm', '.pdf', '.docx'];

// The Activity filter menu (header, right end).
const ACTIVITY_FILTERS: { key: 'all' | 'comments' | 'changes'; label: string }[] = [
  { key: 'all', label: 'All activity' },
  { key: 'comments', label: 'Comments' },
  { key: 'changes', label: 'Changes' },
];

export default function IssuePage() {
  const params = useParams<{ owner: string; repo: string; number: string }>();
  // The project's identifier: this issue is DP-9 rather than #9.
  const repoIdent = useRepoIdentifier(params.owner, params.repo);
  const issueKeyOf = (n: number | string) => issueKey(repoIdent, n);
  const owner = params.owner;
  const repo = params.repo;
  const number = params.number;
  const issueNumber = parseInt(number);
  const [apiIssue, setApiIssue] = useState<IssueData | null>(null);
  const [issueId, setIssueId] = useState<string | null>(null);
  const [notFound, setNotFound] = useState(false);
  // Bumped to re-read the issue (e.g. after a save was refused because someone else changed it).
  const [issueTick, setIssueTick] = useState(0);
  // The issue version last read. Every save echoes it back (expected_version), so a save based on
  // an out-of-date copy is refused with 409 instead of silently overwriting someone else's change.
  const issueVersion = useRef<number | null>(null);
  // Real data only — never a fabricated fallback. Null while loading / not found.
  const issue = apiIssue;

  // Milestone assignment (real, wired to the API)
  const [milestones, setMilestones] = useState<{ id: string; title: string; due_date?: string | null }[]>([]);
  const [milestoneId, setMilestoneId] = useState<string | null>(null);
  const [milestoneTitle, setMilestoneTitle] = useState<string | null>(null);

  // Option lists fetched from the API (mirrors the create-issue form)
  const [availableLabels, setAvailableLabels] = useState<LabelData[]>([]);
  const [availableAssignees, setAvailableAssignees] = useState<UserData[]>([]);
  const [availableReleases, setAvailableReleases] = useState<{ id: string; name: string }[]>([]);
  const [availableGroups, setAvailableGroups] = useState<{ id: string; name: string; path: string }[]>([]);

  const [dueDate, setDueDate] = useState<string | null>(null);
  const [estimate, setEstimate] = useState<number | null>(null);
  const [dueDraft, setDueDraft] = useState<string | null>(null);   // what is being typed

  // Release & group membership (wired to PATCH release_id / group_ids)
  const [releaseId, setReleaseId] = useState<string | null>(null);
  const [groupIds, setGroupIds] = useState<string[]>([]);

  // Surface field-save failures to the user instead of swallowing them.
  const [fieldError, setFieldError] = useState<string | null>(null);

  // Fetch real issue data from API
  useEffect(() => {
    apiFetch<any>(`/repos/${owner}/${repo}/issues/${issueNumber}`)
      .then((data) => {
        setApiIssue({
          id: data.id,
          number: data.number,
          title: data.title,
          body: data.body || '',
          type: data.type || 'task',
          state: data.state as IssueState,
          status: data.status ?? null,
          statusInfo: statusInfoOf(data),
          priority: data.priority as Priority,
          labels: (data.labels || []).map((l: any) => ({ id: l.id, name: l.name, color: l.color, description: l.description || '' })),
          assignees: (data.assignees || []).map((a: any) => ({ id: a.id, username: a.username, avatarUrl: a.avatar_url, userType: a.user_type ?? null })),
          author: data.author
            ? { id: data.author.id, username: data.author.username, avatarUrl: data.author.avatar_url ?? null }
            : { username: 'unknown', avatarUrl: null },
          createdAt: data.created_at,
          authorIsAgent: data.author?.user_type === 'agent',
          parent: data.parent ? { number: data.parent.number, title: data.parent.title } : null,
        });
        setBodyAttachments(data.attachments || []);
        setAgentActivity(data.agent_activity || null);
        setAgentLanes(data.agent_lanes || []);
        setSubtaskRollup(data.subtasks || null);
        setMilestoneId(data.milestone_id || null);
        setMilestoneTitle(data.milestone ? data.milestone.title : null);
        setReleaseId(data.release_id || null);
        setDueDate(data.due_date ?? null);
        setEstimate(data.estimate ?? null);
        setIssueId(data.id || null);
        issueVersion.current = typeof data.version === 'number' ? data.version : null;
        setNotFound(false);
      })
      .catch(() => setNotFound(true)); // issue list is real; a failed fetch means it doesn't exist
  }, [owner, repo, issueNumber, issueTick]);

  // The ⌘K palette acts on this issue, and this page refetches what it changed.
  useEffect(() => setPaletteTarget(() => ({ owner, repo, number: Number(issueNumber) })), [owner, repo, issueNumber]);
  useEffect(() => {
    const reload = () => setIssueTick((t) => t + 1);
    window.addEventListener(ISSUES_CHANGED, reload);
    return () => window.removeEventListener(ISSUES_CHANGED, reload);
  }, []);

  // Fetch the repo's milestones for the assignment dropdown
  useEffect(() => {
    apiFetch<any[]>(`/repos/${owner}/${repo}/issues/milestones`)
      .then((data) => setMilestones((data || []).map((m) => ({ id: m.id, title: m.title, due_date: m.due_date }))))
      .catch(() => {});
  }, [owner, repo]);

  // Fetch real option lists (labels, releases, groups) for the sidebar editors.
  useEffect(() => {
    apiFetch<any[]>(`/repos/${owner}/${repo}/issues/labels`)
      .then((data) => setAvailableLabels((data || []).map((l) => ({ id: l.id, name: l.name, color: l.color, description: l.description || '' }))))
      .catch(() => {});
    apiFetch<{ releases: any[] }>(`/repos/${owner}/${repo}/releases`)
      .then((data) => setAvailableReleases((data?.releases || []).map((r) => ({ id: r.id, name: r.name }))))
      .catch(() => {});
    apiFetch<{ groups: any[] }>(`/repos/${owner}/${repo}/groups`)
      .then((data) => setAvailableGroups((data?.groups || []).map((g) => ({ id: g.id, name: g.name, path: g.path }))))
      .catch(() => {});
  }, [owner, repo]);

  // Fetch the issue's linked documents on load
  useEffect(() => {
    let cancelled = false;
    apiFetch<any[]>(`/repos/${owner}/${repo}/issues/${issueNumber}/documents`)
      .then((data) => {
        if (cancelled) return;
        setLinkedDocs((data || []).map(toLinkedDoc));
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, [owner, repo, issueNumber]);


  // Editable state — seeded empty and synced from apiIssue once it loads.
  const [issueState, setIssueState] = useState<IssueState>('open');
  // The issue's status in this repository's statuses (the board column); state stays the open / closed axis.
  const [issueStatus, setIssueStatus] = useState<string | null>(null);
  const [statusInfo, setStatusInfo] = useState<StatusSource>({});
  const repoStatuses = useRepoStatuses(owner, repo);
  // Diagrams (```mermaid) in the description and comments render as pictures.
  const contentRef = useRef<HTMLDivElement>(null);
  useMermaidHydration(contentRef);
  useAuthedImages(contentRef);   // images uploaded into the text need the token to load
  // "Attach files…" in the comment box's "/" menu opens its file picker.
  const commentPickerRef = useRef<(() => void) | null>(null);
  // Counts on the section buttons (feedback, files); refreshed when a section's dialog closes.
  const [toolsTick, setToolsTick] = useState(0);
  const toolCounts = useIssueToolCounts(owner, repo, Number(issueNumber), toolsTick);
  const [title, setTitle] = useState('');
  const [body, setBody] = useState('');
  const [isEditingTitle, setIsEditingTitle] = useState(false);
  const [isEditingBody, setIsEditingBody] = useState(false);
  const [editTitle, setEditTitle] = useState(title);
  const [editBody, setEditBody] = useState(body);
  const [commentText, setCommentText] = useState('');
  // The comment box starts as one line ("Leave a comment…") and opens into the full editor.
  const { user: currentUser } = useCurrentUser();
  const [commentAttachments, setCommentAttachments] = useState<UploadedAttachment[]>([]);
  // Description attachments: those already on the issue body, plus new ones picked while editing.
  const [bodyAttachments, setBodyAttachments] = useState<any[]>([]);
  // Agent work journal: latest agent progress, subtask rollup, and a tick to refetch the journal.
  const [agentActivity, setAgentActivity] = useState<AgentActivity | null>(null);
  const [agentLanes, setAgentLanes] = useState<AgentLane[]>([]);
  const [subtaskRollup, setSubtaskRollup] = useState<{ total: number; done: number; open: number } | null>(null);
  const [journalTick, setJournalTick] = useState(0);
  // The issue's flow — stage, Next up, definition of done, who — from GET /issues/{n}/next, kept live.
  const { next: flow, reload: reloadFlow } = useIssueNext(owner, repo, issueNumber);
  const [splitOpen, setSplitOpen] = useState(false);
  // "Split into subtasks" chosen from the ⋯ menu: the dialog opens when the menu has closed.
  const splitFromMenu = useRef(false);
  const splitOpenedFromMenu = useRef(false);
  const moreActionsRef = useRef<HTMLButtonElement>(null);
  const [activityFilter, setActivityFilter] = useState<'all' | 'comments' | 'changes'>('all');
  // Comment threads: which comment's reply box is open, and the drafts typed in them.
  const [replyOpen, setReplyOpen] = useState<string | null>(null);
  const [replyDrafts, setReplyDrafts] = useState<Record<string, string>>({});
  const [reactOpen, setReactOpen] = useState<string | null>(null);
  const [editBodyAttachments, setEditBodyAttachments] = useState<UploadedAttachment[]>([]);
  const [linkedDocs, setLinkedDocs] = useState<LinkedDocView[]>([]);
  // Documents live at the workspace level: resolve this repo's workspace for the picker, uploads,
  // version lists and links.
  const [wsSlug, setWsSlug] = useState<string | null>(null);
  // Published version numbers per linked document (newest first), for the version picker.
  const [docVersions, setDocVersions] = useState<Record<string, number[]>>({});

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const r = await apiFetch<{ workspace_id?: string | null }>(`/repos/${owner}/${repo}`);
        if (!r?.workspace_id) return;
        const { workspaces } = await apiFetch<{ workspaces: { id: string; slug: string }[] }>('/workspaces');
        const ws = (workspaces || []).find((w) => w.id === r.workspace_id);
        if (!cancelled && ws) setWsSlug(ws.slug);
      } catch { /* no workspace → repo-scoped fallbacks */ }
    })();
    return () => { cancelled = true; };
  }, [owner, repo]);

  // A document's published version numbers (newest first), fetched once and cached — for the version
  // pickers in the sidebar and the Attach dialog. Workspace docs list revisions with the document;
  // repo docs fall back to the repo revisions endpoint.
  const loadVersions = async (docId: string) => {
    if (docVersions[docId]) return;
    try {
      let nums: number[];
      if (wsSlug) {
        const doc = await apiFetch<{ revisions?: { revision_number: number; is_draft?: boolean }[] }>(`/workspaces/${wsSlug}/documents/${docId}`);
        nums = (doc?.revisions ?? []).filter((r) => !r.is_draft).map((r) => r.revision_number);
      } else {
        const revs = await apiFetch<{ revision_number: number }[]>(`/repos/${owner}/${repo}/documents/${docId}/revisions`);
        nums = (revs ?? []).map((r) => r.revision_number);
      }
      setDocVersions((prev) => ({ ...prev, [docId]: [...new Set(nums)].sort((a, b) => b - a) }));
    } catch { /* picker stays on its current value */ }
  };
  // Version chosen in the Attach dialog per document ('' = latest).
  const [pickedVersion, setPickedVersion] = useState<Record<string, string>>({});
  useEffect(() => {
    for (const d of linkedDocs) void loadVersions(d.id);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [wsSlug, linkedDocs]);
  const [docError, setDocError] = useState<string | null>(null);
  const [unlinkingDocId, setUnlinkingDocId] = useState<string | null>(null);
  const [showDocDialog, setShowDocDialog] = useState(false);
  const [availableDocs, setAvailableDocs] = useState<any[]>([]);
  const [loadingDocs, setLoadingDocs] = useState(false);
  const [linkingDocId, setLinkingDocId] = useState<string | null>(null);
  const [newDocTitle, setNewDocTitle] = useState('');
  const [creatingDoc, setCreatingDoc] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [uploadedFiles, setUploadedFiles] = useState<{ name: string; id: string }[]>([]);
  const [labels, setLabels] = useState<LabelData[]>([]);
  const [assignees, setAssignees] = useState<UserData[]>([]);
  const [priority, setPriority] = useState<Priority>('normal');

  // Gate blocker state
  const [showBlockerDialog, setShowBlockerDialog] = useState(false);
  const [blockers, setBlockers] = useState<{ gate: string; condition: string; message: string; details?: Record<string, any> }[]>([]);
  const [blockerTargetState, setBlockerTargetState] = useState<IssueState>('closed');
  const [checkingGates, setCheckingGates] = useState(false);
  const [stateError, setStateError] = useState<string | null>(null);

  // Update state when API data arrives
  useEffect(() => {
    if (apiIssue) {
      setIssueState(apiIssue.state);
      setIssueStatus(apiIssue.status ?? null);
      setStatusInfo(apiIssue.statusInfo ?? {});
      setTitle(apiIssue.title);
      setBody(apiIssue.body);
      setEditTitle(apiIssue.title);
      // Don't replace a description that's being edited (e.g. when the issue is re-read after a refused save).
      if (!isEditingBody) setEditBody(apiIssue.body);
      setLabels(apiIssue.labels);
      setAssignees(apiIssue.assignees);
      setPriority(apiIssue.priority);
      // The backend has no repo-wide users-with-ids endpoint; the issue's own
      // assignees are the only real source of {id, username}. Seed the option
      // list with them so the assignee editor can toggle (remove) real users.
      setAvailableAssignees((prev) => {
        const byId = new Map<string, UserData>();
        for (const u of [...prev, ...apiIssue.assignees]) {
          if (u.id) byId.set(u.id, u);
        }
        return Array.from(byId.values());
      });
    }
  }, [apiIssue]);

  // Populate the assignee picker with the repo's assignable team (users WITH ids),
  // so any teammate can be added — not just the issue's current assignees (#213).
  // Merges with the seeding above; falls back to it if the request fails.
  useEffect(() => {
    let cancelled = false;
    apiFetch<{ id: string; username: string; avatar_url: string | null; user_type?: string | null }[]>(
      `/repos/${owner}/${repo}/members`
    )
      .then((members) => {
        if (cancelled || !Array.isArray(members)) return;
        setAvailableAssignees((prev) => {
          const byId = new Map<string, UserData>();
          for (const u of prev) if (u.id) byId.set(u.id, u);
          for (const m of members) {
            byId.set(m.id, { id: m.id, username: m.username, avatarUrl: m.avatar_url, userType: m.user_type ?? null });
          }
          return Array.from(byId.values());
        });
      })
      .catch(() => {}); // graceful: picker still has the current-assignee options
    return () => {
      cancelled = true;
    };
  }, [owner, repo]);

  // Real timeline: starts empty and is populated from the comments endpoint.
  // State transitions performed in this session are appended optimistically.
  const [timeline, setTimeline] = useState<TimelineEvent[]>([]);

  // Resolve a comment's author_id (the only identity the comments API returns)
  // to a username using identities we already know from the issue payload.
  const usernameForId = (authorId?: string | null): string => {
    if (!authorId) return 'user';
    if (apiIssue) {
      for (const a of apiIssue.assignees) {
        if (a.id === authorId) return a.username;
      }
    }
    return 'user';
  };

  // Build the timeline from BOTH the comments endpoint and the durable audit log
  // (issue_events) so field changes — who/when/old→new for state, title, labels,
  // assignees, priority, milestone — show up, not just comments.
  useEffect(() => {
    let cancelled = false;
    Promise.all([
      apiFetch<any[]>(`/repos/${owner}/${repo}/issues/${issueNumber}/comments`).catch(() => []),
      // The activity endpoint resolves the issue by UUID/external_ref (NOT the number) —
      // passing the number falls back to repo-wide activity, so wait for apiIssue.id.
      apiIssue?.id
        ? apiFetch<{ entries: any[] }>(`/repos/${owner}/${repo}/tasks/activity?bead_id=${apiIssue.id}&limit=500`).catch(() => ({ entries: [] as any[] }))
        : Promise.resolve({ entries: [] as any[] }),
    ]).then(([comments, act]) => {
      if (cancelled) return;
      const commentEvents: TimelineEvent[] = (comments || []).map((c: any) => ({
        id: c.id,
        type: 'comment',
        user: { username: c.author?.username ?? usernameForId(c.author_id), avatarUrl: c.author?.avatar_url ?? null },
        actorType: c.author?.user_type === 'agent' ? 'agent' : undefined,
        body: c.body,
        attachments: c.attachments,
        kind: c.kind || 'comment',
        meta: c.meta || null,
        addressedAt: c.addressed_at || null,
        addressedById: c.addressed_by_id || null,
        parentId: c.parent_id || null,
        reactions: c.reactions || [],
        createdAt: c.created_at,
      }));
      const LABELS: Record<string, string> = {
        created: 'created this issue', closed: 'closed this issue', reopened: 'reopened this issue',
        state_changed: 'changed the state', assigned: 'changed assignees', labeled: 'changed labels',
        priority_changed: 'changed the priority', milestoned: 'changed the milestone',
        title_changed: 'edited the title', body_changed: 'edited the description',
        release_changed: 'changed the release', status_changed: 'changed the status',
        blocker_reported: 'reported a blocker', run_started: 'started a run', run_completed: 'completed a run',
        run_cancelled: 'cancelled a run', run_requeued: 'requeued the issue',
        pr_linked: 'linked a pull request', commit_linked: 'linked a commit',
        artifact_added: 'attached an artifact',
        doc_linked: 'linked a document', doc_unlinked: 'unlinked a document',
        doc_version_changed: 'changed the document version', type_changed: 'changed the type',
        due_date_changed: 'changed the due date', estimate_changed: 'changed the estimate',
        track_changed: 'changed the track', round_opened: 'opened a round', handed_off: 'handed off', check_recorded: 'recorded a check', artifact_recorded: 'recorded a build', feedback_added: 'gave feedback', feedback_addressed: 'addressed feedback', feedback_updated: 'updated feedback', phases_changed: 'changed the phases', spec_change_decided: 'handled a spec change',
      };
      const activityEvents: TimelineEvent[] = ((act && act.entries) || []).map((e: any, i: number) => {
        const base = LABELS[e.event_type] || String(e.event_type).replace(/_/g, ' ');
        // PR/commit links render as a clickable ref instead of dumping the raw URL/sha
        // into the summary text.
        const isPrLink = e.event_type === 'pr_linked';
        const isCommitLink = e.event_type === 'commit_linked';
        const isPriority = e.event_type === 'priority_changed';
        const isStatus = e.event_type === 'status_changed' && !!e.new_value;
        // Run events carry the run id in their comment ("run <uuid>" / "run <uuid> <status>").
        // Pull it out so we can deep-link to the run page instead of printing a raw uuid.
        const isRunEvent = e.event_type === 'run_started' || e.event_type === 'run_completed';
        const runId = isRunEvent
          ? (String(e.comment || '').match(/\brun\s+([0-9a-f-]{36})\b/i)?.[1] || undefined)
          : undefined;
        let extra = '';
        if (e.event_type === 'doc_version_changed') extra = ` of ${e.comment || 'a document'}: ${e.old_value ?? '?'} → ${e.new_value ?? '?'}`;
        else if (e.old_value && e.new_value) extra = `: ${e.old_value} → ${e.new_value}`;
        else if (e.new_value) extra = `: ${e.new_value}`;
        else if (e.comment) extra = ` — ${e.comment}`;
        // When we have a linkable run id, keep the summary to just the base label ("started
        // a run") and render the id as a link; otherwise fall back to the raw comment text.
        const suppressExtra = isPrLink || isCommitLink || (isRunEvent && !!runId);
        return {
          id: e.id || `act-${i}`,
          type: e.event_type || 'event',
          user: { username: e.actor || 'system', avatarUrl: null },
          summary: isPriority ? undefined : suppressExtra ? base : base + extra,
          ...(isStatus ? { summary: base, statusFrom: e.old_value || null, statusTo: e.new_value, statusWhy: e.comment || null } : {}),
          oldValue: e.old_value ?? null,
          newValue: e.new_value ?? null,
          note: e.comment ?? null,
          oldPriority: isPriority ? (e.old_value || null) : undefined,
          newPriority: isPriority ? (e.new_value || null) : undefined,
          linkUrl: isPrLink ? (e.new_value || undefined) : undefined,
          linkRef: isPrLink ? (e.comment || 'pull request')
                 : isCommitLink ? String(e.new_value || '').slice(0, 8)
                 : undefined,
          runId,
          actorType: e.actor_type,
          undoneAt: e.undone_at,
          createdAt: e.created_at,
        } as TimelineEvent;
      });
      // Day 0: every issue starts with who created it and when. Issues made before the audit trail
      // existed (or imported) have no 'created' event, so add one from the issue itself.
      const createdEvents: TimelineEvent[] =
        apiIssue && !activityEvents.some((e) => e.type === 'created')
          ? [{
              id: `created-${apiIssue.id}`,
              type: 'created',
              user: { username: apiIssue.author?.username || 'someone', avatarUrl: apiIssue.author?.avatarUrl ?? null },
              actorType: apiIssue.authorIsAgent ? 'agent' : undefined,
              createdAt: apiIssue.createdAt,
            } as TimelineEvent]
          : [];
      setTimeline(
        [...createdEvents, ...commentEvents, ...activityEvents].sort(
          (a, b) => new Date(a.createdAt).getTime() - new Date(b.createdAt).getTime()
        )
      );
    });
    return () => {
      cancelled = true;
    };
    // usernameForId depends on apiIssue; re-run when it loads so authors resolve.
  }, [owner, repo, issueNumber, apiIssue, journalTick]);

  // Journal view of the timeline: plan-step comments, questions (with answers/follow-ups) and progress
  // updates live in the Work card, so the timeline stays the conversation + audit trail.
  const { timelineView, stepComments, progressItems } = useMemo(() => {
    const toJ = (e: TimelineEvent): JournalComment => ({
      id: e.id, kind: e.kind, body: e.body, meta: e.meta, addressed_at: e.addressedAt,
      addressed_by_id: e.addressedById, user: e.user, createdAt: e.createdAt,
    });
    const steps: Record<string, JournalComment[]> = {};
    const progress: JournalComment[] = [];
    const view: { key: string; event: TimelineEvent }[] = [];
    for (const e of timeline) {
      if (e.type === 'comment' && e.parentId) continue;   // shown inside its comment's card
      if (e.type === 'comment') {
        if (e.kind === 'progress') { progress.push(toJ(e)); continue; }
        if (e.meta?.step_id) { (steps[e.meta.step_id] ??= []).push(toJ(e)); continue; }
        if (e.kind === 'answer' || e.kind === 'question' || e.kind === 'followup') continue;
      }
      view.push({ key: e.id, event: e });
    }
    return { timelineView: view, stepComments: steps, progressItems: progress };
  }, [timeline]);
  const refreshJournal = () => {
    setJournalTick((t) => t + 1);
    apiFetch<any>(`/repos/${owner}/${repo}/issues/${issueNumber}`)
      .then((d) => {
        setAgentActivity(d.agent_activity || null); setAgentLanes(d.agent_lanes || []); setSubtaskRollup(d.subtasks || null);
        if (d.state === 'open' || d.state === 'closed') setIssueState(d.state);
        if (typeof d.status === 'string') setIssueStatus(d.status);
        setStatusInfo(statusInfoOf(d));
        if (typeof d.version === 'number') issueVersion.current = d.version;
      })
      .catch(() => {});
  };
  // After a flow action (pick up, route, hand to, split, close…): refresh the flow and the work — and the linked
  // documents, since starting a round after a spec change (or keeping going) moves the pin to the new version.
  const onFlowChanged = () => { refreshJournal(); void reloadFlow(); void refetchLinkedDocs().catch(() => {}); };
  // Tracks and phases (docs/agent-loop-plan.md, step 1): the tracks this issue can move to and whether it
  // picked one itself (null = it follows the project's default).
  const [customizeOpen, setCustomizeOpen] = useState(false);
  const customizeOpener = useRef<HTMLElement | null>(null);
  const [trackInfo, setTrackInfo] = useState<{ tracks: TrackRef[]; issue_track_id: string | null } | null>(null);
  const flowTrackKey = `${flow?.phases?.track?.id ?? ''}:${flow?.phases?.source ?? ''}`;
  useEffect(() => {
    let cancelled = false;
    apiFetch<{ tracks: TrackRef[]; issue_track_id: string | null }>(`/repos/${owner}/${repo}/issues/${issueNumber}/phases`)
      .then((d) => { if (!cancelled) setTrackInfo({ tracks: d.tracks ?? [], issue_track_id: d.issue_track_id ?? null }); })
      .catch(() => {});
    return () => { cancelled = true; };
  }, [owner, repo, issueNumber, flowTrackKey]);
  const setIssueTrack = async (trackId: string | null) => {
    try {
      await apiFetch(`/repos/${owner}/${repo}/issues/${issueNumber}/track`, { method: 'PUT', body: JSON.stringify({ track_id: trackId }) });
      onFlowChanged();
    } catch (err: any) {
      toast.error(err?.message || 'Could not change the track');
    }
  };
  // Closing / reopening moves the stage — keep the flow in step.
  const lastIssueState = useRef(issueState);
  useEffect(() => {
    if (lastIssueState.current === issueState) return;
    lastIssueState.current = issueState;
    void reloadFlow();
  }, [issueState, reloadFlow]);

  const commentCount = timeline.filter((e) => e.type === 'comment').length;

  // A save refused because the issue changed since we read it (optimistic concurrency).
  const isStaleWrite = (err: any) => err?.status === 409 && /stale update/i.test(err?.message || '');
  const STALE_MESSAGE = 'Someone else changed this issue while you were working. The page now shows their changes. Make your change again.';
  const reloadAfterStaleWrite = () => { setIssueTick((t) => t + 1); refreshJournal(); };
  // PATCH the issue, echoing the version we last read, and keep that version current from the reply.
  const sendIssuePatch = async (payload: Record<string, any>) => {
    const res = await apiFetch<any>(`/repos/${owner}/${repo}/issues/${issueNumber}`, {
      method: 'PATCH',
      body: JSON.stringify(issueVersion.current != null ? { ...payload, expected_version: issueVersion.current } : payload),
    });
    if (typeof res?.version === 'number') issueVersion.current = res.version;
    return res;
  };

  // Generic PATCH helper: optimistically apply, persist the changed field(s),
  // and revert + surface the error on failure.
  const patchIssue = async (
    payload: Record<string, any>,
    apply: () => void,
    revert: () => void,
  ) => {
    setFieldError(null);
    apply();
    try {
      await sendIssuePatch(payload);
    } catch (err: any) {
      revert();
      if (isStaleWrite(err)) {
        setFieldError(STALE_MESSAGE);
        reloadAfterStaleWrite();
      } else {
        setFieldError(err?.message || 'Failed to save changes');
      }
    }
  };

  // Title editing — persists via PATCH {title}
  const saveTitle = async () => {
    const next = editTitle.trim();
    if (!next || next === title) {
      setIsEditingTitle(false);
      return;
    }
    const prev = title;
    setIsEditingTitle(false);
    await patchIssue(
      { title: next },
      () => setTitle(next),
      () => { setTitle(prev); setEditTitle(prev); },
    );
  };

  const cancelTitleEdit = () => {
    setEditTitle(title);
    setIsEditingTitle(false);
  };

  // Body editing — persists via PATCH {body}
  const saveBody = async () => {
    const next = editBody;
    const added = editBodyAttachments;
    if (next === body && added.length === 0) {
      setIsEditingBody(false);
      return;
    }
    const prev = body;
    const prevAttachments = bodyAttachments;
    setIsEditingBody(false);
    setEditBodyAttachments([]);
    await patchIssue(
      { ...(next !== body ? { body: next } : {}), ...(added.length ? { attachment_ids: added.map((a) => a.id) } : {}) },
      () => { setBody(next); setBodyAttachments([...prevAttachments, ...added.map((a) => ({ ...a, url: a.url || '' }))]); },
      // On failure keep what was typed: reopen the editor with the draft so it can be saved again.
      () => { setBody(prev); setEditBody(next); setIsEditingBody(true); setBodyAttachments(prevAttachments); setEditBodyAttachments(added); },
    );
  };

  const cancelBodyEdit = () => {
    setEditBody(body);
    setEditBodyAttachments([]);
    setIsEditingBody(false);
  };

  // Priority — persists via PATCH {priority}
  const handleSetPriority = async (p: Priority) => {
    if (p === priority) return;
    const prev = priority;
    await patchIssue(
      { priority: p },
      () => setPriority(p),
      () => setPriority(prev),
    );
  };

  // Type — persists via PATCH {type}
  const handleSetType = async (t: string) => {
    if (!apiIssue || t === apiIssue.type) return;
    const prev = apiIssue.type;
    await patchIssue(
      { type: t },
      () => setApiIssue((i) => (i ? { ...i, type: t } : i)),
      () => setApiIssue((i) => (i ? { ...i, type: prev } : i)),
    );
  };

  // Release — persists via PATCH {release_id}
  const handleSetRelease = async (rid: string | null) => {
    if (rid === releaseId) return;
    const prev = releaseId;
    await patchIssue(
      { release_id: rid },
      () => setReleaseId(rid),
      () => setReleaseId(prev),
    );
  };

  // Group membership — persists the full desired id list via PATCH {group_ids}
  const toggleGroup = async (groupId: string) => {
    const prev = groupIds;
    const next = prev.includes(groupId)
      ? prev.filter((g) => g !== groupId)
      : [...prev, groupId];
    await patchIssue(
      { group_ids: next },
      () => setGroupIds(next),
      () => setGroupIds(prev),
    );
  };

  // Issue state toggle with gate check
  const toggleIssueState = async () => {
    const newState: IssueState = issueState === 'open' ? 'closed' : 'open';
    setStateError(null);

    // Check gates before transitioning
    setCheckingGates(true);
    try {
      const result = await apiFetch<{ allowed: boolean; blockers: any[] }>(
        `/repos/${owner}/${repo}/issues/${issueNumber}/check-transition`,
        {
          method: 'POST',
          body: JSON.stringify({ to_state: newState }),
        }
      );

      if (!result.allowed && result.blockers.length > 0) {
        setBlockers(result.blockers);
        setBlockerTargetState(newState);
        setShowBlockerDialog(true);
        setCheckingGates(false);
        return;
      }
    } catch {
      // If check fails (e.g. no gates configured), proceed with transition
    }
    setCheckingGates(false);

    applyStateChange(newState);
  };

  const applyStateChange = async (newState: IssueState) => {
    const prevState = issueState;
    setStateError(null);

    // Optimistic UI update (the server keeps status in step: Closed on close, To do on reopen)
    const prevStatus = issueStatus;
    setIssueState(newState);
    setIssueStatus(newState === 'closed' ? 'closed' : issueStatus === 'closed' ? 'open' : issueStatus);
    const event: TimelineEvent = {
      id: `t-${Date.now()}`,
      type: newState === 'closed' ? 'closed' : 'reopened',
      user: { username: 'you', avatarUrl: null },
      createdAt: new Date().toISOString(),
    };
    setTimeline((prev) => [...prev, event]);

    // Persist via API. On failure (e.g. a 409 gate block), revert the optimistic
    // change and surface the error instead of swallowing it.
    try {
      const res = await sendIssuePatch({ state: newState });
      if (res) setStatusInfo(statusInfoOf(res));
    } catch (err: any) {
      setIssueState(prevState);
      setIssueStatus(prevStatus);
      setTimeline((prev) => prev.filter((e) => e.id !== event.id));
      if (isStaleWrite(err)) {
        setStateError(STALE_MESSAGE);
        reloadAfterStaleWrite();
      } else {
        setStateError(parseStateError(err, newState));
      }
    }
  };

  // Status — one of this repository's statuses. Closed goes through the close path (gate check); any other
  // status on a closed issue reopens it.
  const statusKeys = repoStatuses.statuses.map((s) => s.key);
  const currentStatusKey = columnOf({ state: issueState, status: issueStatus }, statusKeys);
  // Your favourites (for the star in the top bar).
  const favorites = useFavorites();
  const currentStatus = repoStatuses.statuses.find((s) => s.key === currentStatusKey);
  // A status key as this repository names it (a deleted status shows its key).
  const statusLabel = (key: string) => repoStatuses.statuses.find((s) => s.key === key)?.label ?? key.replace(/_/g, ' ');
  const handleSetStatus = async (key: string) => {
    if (key === currentStatusKey) return;
    if (key === 'closed') { await toggleIssueState(); return; }
    const prev = { state: issueState, status: issueStatus };
    const event: TimelineEvent = {
      id: `s-${Date.now()}`,
      type: issueState === 'closed' ? 'reopened' : 'status_changed',
      user: { username: 'you', avatarUrl: null },
      ...(issueState === 'closed' ? {} : { summary: 'changed the status', statusFrom: currentStatusKey, statusTo: key }),
      createdAt: new Date().toISOString(),
    };
    setStateError(null);
    setIssueStatus(key);
    setIssueState('open');
    setTimeline((t) => [...t, event]);
    const prevInfo = statusInfo;
    setStatusInfo({ source: 'person', by: me, at: new Date().toISOString(), note: null });
    try {
      const res = await sendIssuePatch({ status: key });
      if (res) setStatusInfo(statusInfoOf(res));
      void repoStatuses.reload();
    } catch (err: any) {
      setIssueState(prev.state);
      setIssueStatus(prev.status);
      setStatusInfo(prevInfo);
      setTimeline((t) => t.filter((e) => e.id !== event.id));
      if (isStaleWrite(err)) {
        setStateError(STALE_MESSAGE);
        reloadAfterStaleWrite();
      } else {
        setStateError(err?.message || 'Could not change the status');
      }
    }
  };

  const handleSetDueDate = async (next: string | null) => {
    const prev = dueDate;
    if (next === prev) return;
    await patchIssue({ due_date: next }, () => setDueDate(next), () => setDueDate(prev));
  };
  const handleSetEstimate = async (next: number | null) => {
    const prev = estimate;
    if (next === prev) return;
    await patchIssue({ estimate: next }, () => setEstimate(next), () => setEstimate(prev));
  };

  // Assign / clear the issue's milestone (persists via PATCH milestone_id)
  const handleSetMilestone = async (mid: string | null) => {
    const prevId = milestoneId;
    const prevTitle = milestoneTitle;
    setMilestoneId(mid);
    setMilestoneTitle(mid ? (milestones.find((m) => m.id === mid)?.title ?? null) : null);
    try {
      await sendIssuePatch({ milestone_id: mid });
    } catch (err: any) {
      setMilestoneId(prevId);
      setMilestoneTitle(prevTitle);
      if (isStaleWrite(err)) {
        setFieldError(STALE_MESSAGE);
        reloadAfterStaleWrite();
      } else {
        toast.error('Failed to update milestone');
      }
    }
  };

  // Add comment — POST to the comments endpoint, then reconcile from the server.
  // "Insert media…" in the editors' "/" menu: upload the image as an attachment and put it in the text.
  const uploadInlineImage = async (file: File): Promise<string | null> => {
    try {
      const fd = new FormData();
      fd.append('file', file);
      const res = await fetch(`${API_URL}/api/v1/repos/${owner}/${repo}/attachments`, {
        method: 'POST', headers: { Authorization: `Bearer ${getToken()}` }, body: fd,
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.detail || `Upload failed (${res.status})`);
      // Keep the stable API path in the text (a signed storage link would expire); it's shown with the token.
      return data.id ? `/api/v1/repos/${owner}/${repo}/attachments/${data.id}/download` : (data.url || null);
    } catch (e: any) {
      toast.error(e?.message || 'Could not upload the image');
      return null;
    }
  };

  const addComment = async () => {
    if (!commentText.trim()) return;
    const body = commentText.trim();
    const attachmentIds = commentAttachments.map((a) => a.id);
    setFieldError(null);

    // Optimistic UI update
    const tempId = `t-${Date.now()}`;
    const event: TimelineEvent = {
      id: tempId,
      type: 'comment',
      user: { username: 'you', avatarUrl: null },
      body,
      attachments: commentAttachments.map((a) => ({ ...a, url: a.url || '' })),
      createdAt: new Date().toISOString(),
    };
    setTimeline((prev) => [...prev, event]);
    setCommentText('');
    setCommentAttachments([]);

    // Persist to API, then replace the optimistic entry with the real comment.
    try {
      const created = await apiFetch<any>(`/repos/${owner}/${repo}/issues/${issueNumber}/comments`, {
        method: 'POST',
        body: JSON.stringify({ body, attachment_ids: attachmentIds }),
      });
      setTimeline((prev) =>
        prev.map((e) =>
          e.id === tempId
            ? { ...e, id: created.id, createdAt: created.created_at, body: created.body, attachments: created.attachments }
            : e
        )
      );
    } catch (err: any) {
      // Roll back the optimistic comment and surface the failure.
      setTimeline((prev) => prev.filter((e) => e.id !== tempId));
      setCommentText(body);
      setCommentAttachments(commentAttachments);
      setFieldError(err?.message || 'Failed to post comment');
    }
  };

  // Refetch the issue's linked documents from the server
  const refetchLinkedDocs = async () => {
    const data = await apiFetch<any[]>(`/repos/${owner}/${repo}/issues/${issueNumber}/documents`);
    setLinkedDocs((data || []).map(toLinkedDoc));
  };

  // Link an existing document: POST .../documents/{id}, then sync from server. A link pins the
  // document's current version; pass a revision number to pin (or re-pin) a specific version.
  const linkDocument = async (documentId: string, revisionNumber?: number | null) => {
    setDocError(null);
    setLinkingDocId(documentId);
    try {
      const q = revisionNumber != null ? `?revision_number=${revisionNumber}` : '';
      await apiFetch(`/repos/${owner}/${repo}/issues/${issueNumber}/documents/${documentId}${q}`, {
        method: 'POST',
      });
      await refetchLinkedDocs();
    } catch (err: any) {
      setDocError(err?.message || 'Failed to link document');
    } finally {
      setLinkingDocId(null);
    }
  };

  // Unlink a document: DELETE .../documents/{id}, then sync from server.
  const unlinkDocument = async (documentId: string) => {
    setDocError(null);
    setUnlinkingDocId(documentId);
    try {
      await apiFetch(`/repos/${owner}/${repo}/issues/${issueNumber}/documents/${documentId}`, {
        method: 'DELETE',
      });
      await refetchLinkedDocs();
    } catch (err: any) {
      setDocError(err?.message || 'Failed to unlink document');
    } finally {
      setUnlinkingDocId(null);
    }
  };

  // Toggle label — persists the full desired id list via PATCH {label_ids}
  const toggleLabel = async (label: LabelData) => {
    const prev = labels;
    const next = prev.some((l) => l.name === label.name)
      ? prev.filter((l) => l.name !== label.name)
      : [...prev, label];
    const labelIds = next.map((l) => l.id).filter((id): id is string => !!id);
    await patchIssue(
      { label_ids: labelIds },
      () => setLabels(next),
      () => setLabels(prev),
    );
  };

  // One person per issue: picking someone replaces the current person (who stays subscribed); picking the
  // current person unassigns them. An agent routed to the issue stays. Persists via PATCH {assignee_ids}.
  const toggleAssignee = async (user: UserData) => {
    const prev = assignees;
    const agents = prev.filter((a) => a.userType === 'agent');
    const next = prev.some((a) => a.username === user.username)
      ? prev.filter((a) => a.username !== user.username)
      : [...agents, user];
    const assigneeIds = next.map((a) => a.id).filter((id): id is string => !!id);
    await patchIssue(
      { assignee_ids: assigneeIds },
      () => setAssignees(next),
      () => setAssignees(prev),
    );
  };

  // ── Layout A: a slim top bar · the issue (title, description, work, activity) · a properties panel.
  // ⋯ → Delete issue: confirm, delete, back to the list.
  const dialogs = useDialogs();

  // "New label…" in the label picker: name it, give it the next palette colour, create it on this
  // project, then put it on the issue straight away.
  const LABEL_PALETTE = ['#6366f1', '#0ea5e9', '#10b981', '#f59e0b', '#ef4444', '#ec4899', '#8b5cf6', '#14b8a6', '#64748b'];
  const createLabel = async () => {
    const name = await dialogs.prompt({ title: 'New label', label: 'Label name', placeholder: 'e.g. Bug', confirmText: 'Create' });
    if (!name) return;
    const existing = availableLabels.find((l) => l.name.toLowerCase() === name.toLowerCase());
    if (existing) {
      if (!labels.some((l) => l.name === existing.name)) await toggleLabel(existing);
      return;
    }
    const color = LABEL_PALETTE[availableLabels.length % LABEL_PALETTE.length];
    try {
      const created = await apiFetch<any>(`/repos/${owner}/${repo}/issues/labels`, {
        method: 'POST',
        body: JSON.stringify({ name, color }),
      });
      const label: LabelData = { id: created.id, name: created.name, color: created.color, description: created.description || '' };
      setAvailableLabels((prev) => [...prev, label]);
      await toggleLabel(label);
      toast.success(`Label "${label.name}" created`);
    } catch (err: any) {
      toast.error(err?.message || 'Could not create the label');
    }
  };
  const router = useRouter();
  const deleteIssue = async () => {
    const ok = await dialogs.confirm({
      title: `Delete ${issueKeyOf(issueNumber)}?`,
      description: `"${title}" and its comments, history and attachments will be deleted for everyone. Sub-issues stay. This can't be undone.`,
      confirmText: 'Delete issue',
      destructive: true,
    });
    if (!ok) return;
    try {
      await apiFetch(`/repos/${owner}/${repo}/issues/${issueNumber}`, { method: 'DELETE' });
      toast.success(`Deleted ${issueKeyOf(issueNumber)}`);
      router.push(`/${owner}/${repo}/issues`);
    } catch (e: any) {
      toast.error(e?.message || 'Could not delete this issue');
    }
  };

  // Copy helpers for the side panel (link · id · branch), each with a Linear-style toast.
  const copyText = async (text: string, what: string, hint: string) => {
    try {
      await navigator.clipboard.writeText(text);
      toast(text, { description: hint, icon: <CopyIcon aria-hidden className="h-4 w-4" /> });
    } catch {
      toast.error(`Could not copy the ${what}`);
    }
  };
  // The issue's address: /demo-project/issue/DP-9.
  const copyLink = () => copyText(`${window.location.origin}${issuePath(repoIdent, owner, repo, issueNumber, title)}`, 'link', 'Link copied to clipboard.');
  // Keep the address's title part current (/demo-project/issue/DP-9/<title>): after a rename, or when the issue
  // was opened by an older link. Only the address bar changes — no reload, no new history entry.
  useEffect(() => {
    if (!repoIdent || !title) return;
    const want = issuePath(repoIdent, owner, repo, issueNumber, title);
    const here = window.location.pathname;
    if (want !== here && /\/issue\/[^/]+(\/[^/]*)?$/.test(here) && !want.includes('/issues/')) {
      window.history.replaceState(window.history.state, '', want + window.location.search + window.location.hash);
    }
  }, [repoIdent, owner, repo, issueNumber, title]);
  // A GitHub-style reference: works in commit messages, PRs and chat.
  // The issue ID (DP-9) — works in commit messages, branch names, search and chat.
  const issueRef = repoIdent ? issueKeyOf(issueNumber) : `${owner}/${repo}#${issueNumber}`;
  const copyId = () => copyText(issueRef, 'ID', 'Issue ID copied to clipboard.');
  // feature/<number>-<title words>, lower-case, at most ~60 characters.
  const branchName = branchNameFor(repoIdent, issueNumber, title);
  const copyBranch = () => copyText(branchName, 'branch name', 'Branch name copied to clipboard. Paste it into your favourite git client.');
  const openDocDialog = async () => {
    setShowDocDialog(true);
    setLoadingDocs(true);
    try {
      const data = await apiFetch<any>(wsSlug ? `/workspaces/${wsSlug}/documents` : `/repos/${owner}/${repo}/documents`);
      setAvailableDocs(Array.isArray(data) ? data : data.documents || []);
    } catch { setAvailableDocs([]); }
    finally { setLoadingDocs(false); }
  };
  const startEditBody = () => {
    setEditBody(body);
    setIsEditingBody(true);
  };
  const me = currentUser?.username ?? null;

  // Flat items inside the top bar's pressed-in group (they rise on hover, like the Documents header).
  const plainIcon = 'grid h-7 w-7 place-items-center rounded-md text-muted-foreground outline-none transition-colors hover:bg-muted hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring data-[state=open]:bg-muted data-[state=open]:text-foreground';

  // Top bar: back to Issues and where you are; the issue's actions (copy link · edit · more) with
  // Close / Reopen as the main button.
  const topBar = (
    <header className="flex h-[52px] shrink-0 items-center gap-2 border-b border-border px-4">
      <Link
        href={`/${owner}/${repo}/issues`}
        className="inline-flex h-7 shrink-0 items-center gap-1 rounded-md pl-1 pr-2 text-[13px] font-medium text-foreground/75 outline-none transition-colors hover:bg-muted hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring"
      >
        <ChevronLeft aria-hidden className="h-4 w-4" />
        Issues
      </Link>
      <nav aria-label="Breadcrumb" className="flex min-w-0 items-center gap-1.5 text-[13px] text-muted-foreground">
        <span aria-hidden>/</span>
        <Link href={`/${owner}/${repo}`} className="truncate rounded-sm outline-none hover:text-foreground hover:underline focus-visible:ring-2 focus-visible:ring-ring">
          {repo}
        </Link>
        <span aria-hidden>/</span>
        <span aria-current="page" className="shrink-0 font-semibold text-foreground">{issueKeyOf(number)}</span>
      </nav>
      {/* Like Linear: star and ⋯ sit right after the issue's id. */}
      {issue && (
        <div className="flex shrink-0 items-center gap-0.5">
          <FavoriteStar
            active={!!(favorites && findIssue(owner, repo, issueNumber))}
            onToggle={() => toggleIssueFavorite(owner, repo, { number: issueNumber, title, state: issueState, status: currentStatusKey })}
            what="this issue"
            className={cn(plainIcon, favorites && findIssue(owner, repo, issueNumber) ? 'text-amber-400 hover:text-amber-400' : '')}
            size="h-3.5 w-3.5"
          />
        <DropdownMenu>
          <DropdownMenuTrigger ref={moreActionsRef} aria-label="More actions" title="More actions" className={plainIcon}>
            <MoreHorizontal aria-hidden className="h-4 w-4" />
          </DropdownMenuTrigger>
          <DropdownMenuContent
            align="end"
            onCloseAutoFocus={(e) => {
              // Open the dialog once the menu has let go of focus, so the dialog's first field gets it.
              if (!splitFromMenu.current) return;
              e.preventDefault();
              splitFromMenu.current = false;
              splitOpenedFromMenu.current = true;
              setSplitOpen(true);
            }}
          >
            <DropdownMenuItem
              className="cursor-pointer text-red-600 focus:bg-red-50 focus:text-red-700 dark:text-red-400 dark:focus:bg-red-950/40"
              onClick={deleteIssue}
            >
              <Trash2 className="mr-2 h-4 w-4" /> Delete issue
            </DropdownMenuItem>
          </DropdownMenuContent>
        </DropdownMenu>
        </div>
      )}
    </header>
  );

  // No mock fallback: if the issue couldn't be loaded, show a not-found state.
  if (notFound && !apiIssue) {
    return (
      <div className="flex min-h-0 flex-1 flex-col bg-card">
        {topBar}
        <div className="flex flex-col items-center justify-center py-24 text-center">
          <h1 className="mb-1 text-lg font-semibold">Issue not found</h1>
          <p className="mb-4 text-sm text-muted-foreground">Issue {issueKeyOf(number)} doesn&apos;t exist or was removed.</p>
          <Link href={`/${owner}/${repo}/issues`} className="rounded-md border px-3 py-1.5 text-sm transition-colors hover:bg-muted">
            Back to Issues
          </Link>
        </div>
      </div>
    );
  }

  // Still fetching the real issue — show a loading state, never fabricated data.
  if (!issue) {
    return (
      <div className="flex min-h-0 flex-1 flex-col bg-card">
        {topBar}
        <div className="flex flex-col items-center justify-center py-24 text-center">
          <Loader2 className="mb-3 h-6 w-6 animate-spin text-muted-foreground" />
          <p className="text-sm text-muted-foreground">Loading issue {issueKeyOf(number)}…</p>
        </div>
      </div>
    );
  }

  const PRIORITY_META: Record<Priority, { label: string; icon: React.ReactNode }> = {
    critical: { label: 'Critical', icon: <Flame aria-hidden className="h-4 w-4 text-red-600" /> },
    high: { label: 'High', icon: <ArrowUp aria-hidden className="h-4 w-4 text-orange-600" /> },
    normal: { label: 'Normal', icon: <Minus aria-hidden className="h-4 w-4 text-blue-600" /> },
    low: { label: 'Low', icon: <ArrowDown aria-hidden className="h-4 w-4 text-muted-foreground" /> },
  };
  // A property row: its name, and its value — which is also the button that changes it (no gear icons).
  const propValue = 'flex min-h-[30px] w-full min-w-0 flex-wrap items-center gap-1.5 rounded-md px-1.5 py-1 text-left text-[13px] outline-none transition-colors hover:bg-muted focus-visible:ring-2 focus-visible:ring-ring data-[state=open]:bg-muted';
  const propRow = (label: string, control: React.ReactNode) => (
    <div className="grid grid-cols-[88px_minmax(0,1fr)] items-center gap-2">
      <span aria-hidden className="text-[12.5px] text-muted-foreground">{label}</span>
      <div className="-ml-1.5 min-w-0">{control}</div>
    </div>
  );
  const srName = (label: string) => <span className="sr-only">{label}: </span>;
  const addHint = (text: string) => (
    <span className="inline-flex items-center gap-1 text-muted-foreground">
      <Plus aria-hidden className="h-3.5 w-3.5" />
      {text}
    </span>
  );
  const milestoneDue = milestones.find((m) => m.id === milestoneId)?.due_date;
  const releaseName = availableReleases.find((r) => r.id === releaseId)?.name;
  const specById = new Map((flow?.spec.linked ?? []).map((d) => [d.id, d]));
  // ── Activity, Linear-style: changes are one quiet line each (icon, who, what, when) joined by a thin line;
  // comments are cards. ──
  const Strong = ({ children }: { children: React.ReactNode }) => <span className="font-medium text-foreground">{children}</span>;
  const nameOf = (ev: TimelineEvent) => (ev.user.username === 'you' ? (me || 'you') : ev.user.username);
  const agentMark = (ev: TimelineEvent) => (ev.actorType === 'agent' || ev.actorType === 'api_key') && (
    <span title={ev.actorType === 'api_key' ? 'Made with an API key' : 'Made by an agent'}
      className="ml-1 inline-flex translate-y-[2px] items-center text-indigo-600 dark:text-indigo-400">
      <ActBot aria-label={ev.actorType === 'api_key' ? '(API key)' : '(agent)'} className="h-3.5 w-3.5" />
    </span>
  );
  const none = (v?: string | null) => !v || v === '(none)';
  const changeIcon = (ev: TimelineEvent): React.ReactNode => {
    const muted = 'h-4 w-4 text-muted-foreground';
    switch (ev.type) {
      case 'status_changed': {
        // Older history entries stored the status's name rather than its key.
        const st = repoStatuses.statuses.find((x) => x.key === ev.statusTo)
          ?? repoStatuses.statuses.find((x) => x.label.toLowerCase() === (ev.statusTo || '').toLowerCase());
        return <StatusGlyph statusKey={st?.key ?? ev.statusTo ?? 'open'} color={st?.color} predefined={!st || st.predefined} className="h-3.5 w-3.5" />;
      }
      case 'closed': return <ActCheck className="h-4 w-4 text-violet-600 dark:text-violet-400" />;
      case 'reopened': return <ActOpen className="h-4 w-4 text-emerald-600 dark:text-emerald-400" />;
      case 'created': return <ActCreated className={muted} />;
      case 'priority_changed': return (ev.newPriority && PRIORITY_META[ev.newPriority as Priority]?.icon) || <ActFlag className={muted} />;
      case 'assigned': case 'unassigned': return <ActAssign className={muted} />;
      case 'labeled': case 'unlabeled': return <ActTag className={muted} />;
      case 'milestoned': return <ActMilestone className={muted} />;
      case 'release_changed': return <ActRelease className={muted} />;
      case 'title_changed': case 'body_changed': return <ActEdit className={muted} />;
      case 'type_changed': return <ActType className={muted} />;
      case 'track_changed': case 'phases_changed': return <ActRoute className={muted} />;
      case 'round_opened': case 'handed_off': return <ActHandOff className={muted} />;
      case 'feedback_added': case 'feedback_addressed': case 'feedback_updated': return <ActFeedback className={muted} />;
      case 'pr_linked': return <ActPr className="h-4 w-4 text-blue-600 dark:text-blue-400" />;
      case 'commit_linked': return <ActCommit className="h-4 w-4 text-amber-600 dark:text-amber-400" />;
      case 'run_started': case 'run_completed': case 'run_cancelled': case 'run_requeued': return <ActBot className="h-4 w-4 text-indigo-600 dark:text-indigo-400" />;
      case 'doc_linked': case 'doc_unlinked': case 'doc_version_changed': return <ActDoc className={muted} />;
      default: return <span className="h-1.5 w-1.5 rounded-full bg-muted-foreground/50" />;
    }
  };
  const describe = (ev: TimelineEvent): React.ReactNode => {
    const n = ev.newValue, o = ev.oldValue;
    switch (ev.type) {
      case 'status_changed':
        return ev.statusFrom
          ? <>moved from <Strong>{statusLabel(ev.statusFrom)}</Strong> to <Strong>{statusLabel(ev.statusTo || '')}</Strong></>
          : <>moved to <Strong>{statusLabel(ev.statusTo || '')}</Strong></>;
      case 'closed': return <>closed</>;
      case 'reopened': return <>reopened</>;
      case 'created': return <>created</>;
      case 'priority_changed': {
        const p = ev.newPriority as Priority | null | undefined;
        return p ? <>set priority to <Strong>{PRIORITY_META[p]?.label ?? p}</Strong></> : <>removed the priority</>;
      }
      case 'assigned':
        if (ev.assignee && !ev.summary) return <>assigned <Strong>{ev.assignee.username}</Strong></>;
        return none(n) ? <>removed the assignees</> : <>set assignees to <Strong>{n}</Strong></>;
      case 'labeled':
        if (ev.labels?.length) return <>added {ev.labels.map((l) => <Strong key={l.name}>{l.name} </Strong>)}</>;
        return none(n) ? <>removed the labels</> : <>set labels to <Strong>{n}</Strong></>;
      case 'title_changed': return n ? <>renamed the issue to <Strong>{n}</Strong></> : <>renamed the issue</>;
      case 'body_changed': return <>edited the description</>;
      case 'type_changed': return n ? <>changed the type{o ? <> from <Strong>{o}</Strong></> : null} to <Strong>{n}</Strong></> : <>changed the type</>;
      case 'milestoned': return ev.milestone ? <>added this to <Strong>{ev.milestone}</Strong></> : <>changed the milestone</>;
      case 'release_changed': return <>changed the release</>;
      case 'due_date_changed': return none(n) ? <>removed the due date</> : <>set the due date to <Strong>{formatDue(n as string)}</Strong></>;
      case 'estimate_changed': return none(n) ? <>removed the estimate</> : <>set the estimate to <Strong>{pointsLabel(Number(n))}</Strong></>;
      case 'pr_linked':
        return <>linked {ev.linkUrl
          ? <a href={ev.linkUrl} target="_blank" rel="noopener noreferrer" className="font-medium text-foreground hover:text-primary hover:underline">{ev.linkRef}</a>
          : <Strong>a pull request</Strong>}</>;
      case 'commit_linked': return <>linked commit <code className="rounded bg-muted px-1 py-0.5 text-[11.5px]">{ev.linkRef}</code></>;
      case 'run_started': case 'run_completed':
        return <>{ev.type === 'run_started' ? 'started a run' : 'completed a run'}{ev.runId && <> <code className="text-[11.5px]" title={`Agent run ${ev.runId}`}>{ev.runId.slice(0, 8)}</code></>}</>;
      default: return <>{ev.summary || ev.type.replace(/_/g, ' ')}</>;
    }
  };
  const renderChange = (ev: TimelineEvent, joinUp: boolean, joinDown: boolean) => {
    const why = ev.type === 'status_changed' ? ev.statusWhy : null;
    return (
      // pl-[17px] + gap-2: the icon sits on the same vertical line as a comment's avatar
      // (card border 1px + px-4), and the name lines up with the comment author's name.
      <div key={ev.id} className="flex items-stretch gap-2 pl-[17px] text-[13px] font-medium text-muted-foreground">
        <div className="relative flex w-5 shrink-0 justify-center">
          {joinUp && <span aria-hidden className="absolute left-1/2 top-0 h-[9px] w-px -translate-x-1/2 bg-border" />}
          {joinDown && <span aria-hidden className="absolute bottom-0 left-1/2 top-[27px] w-px -translate-x-1/2 bg-border" />}
          <span aria-hidden className="relative mt-[9px] grid h-[18px] w-[18px] place-items-center">{changeIcon(ev)}</span>
        </div>
        <p className={cn('min-w-0 flex-1 py-2 leading-5', ev.undoneAt && 'line-through')}>
          <span className="text-foreground/70">{nameOf(ev)}</span>{agentMark(ev)} {describe(ev)}
          {why && (
            <span title={why} className="ml-1 inline-flex translate-y-[2px] text-muted-foreground/80">
              <ActInfo aria-label={why} className="h-3.5 w-3.5" />
            </span>
          )}
          <span className="text-muted-foreground/80" title={new Date(ev.createdAt).toLocaleString()}> · {relativeTime(ev.createdAt)}</span>
          {ev.undoneAt && <span className="ml-1 text-xs no-underline">(undone)</span>}
        </p>
      </div>
    );
  };
  // ---- Comment actions: react, reply, delete ----
  const commentsUrl = `/repos/${owner}/${repo}/issues/${issueNumber}/comments`;
  const canDeleteComment = (ev: TimelineEvent) => ev.user.username === 'you' || ev.user.username === me || repoStatuses.canManage;
  const reactTo = async (ev: TimelineEvent, emoji: string) => {
    const bump = (list: CommentReaction[] = []): CommentReaction[] => {
      const hit = list.find((r) => r.emoji === emoji);
      if (!hit) return [...list, { emoji, count: 1, mine: true, users: me ? [me] : [] }];
      const count = hit.count + (hit.mine ? -1 : 1);
      return count <= 0 ? list.filter((r) => r.emoji !== emoji) : list.map((r) => (r.emoji === emoji ? { ...r, count, mine: !r.mine } : r));
    };
    setTimeline((prev) => prev.map((e) => (e.id === ev.id ? { ...e, reactions: bump(e.reactions) } : e)));
    try {
      const res = await apiFetch<{ reactions: CommentReaction[] }>(`${commentsUrl}/${ev.id}/reactions`, { method: 'POST', body: JSON.stringify({ emoji }) });
      setTimeline((prev) => prev.map((e) => (e.id === ev.id ? { ...e, reactions: res?.reactions ?? [] } : e)));
    } catch (e: any) {
      toast.error(e?.message || 'Could not react');
      setTimeline((prev) => prev.map((x) => (x.id === ev.id ? { ...x, reactions: ev.reactions } : x)));
    }
  };
  const removeComment = async (ev: TimelineEvent) => {
    const replies = timeline.filter((e) => e.parentId === ev.id).length;
    const ok = await dialogs.confirm({
      title: ev.parentId ? 'Delete this reply?' : 'Delete this comment?',
      description: replies
        ? `Its ${replies} ${replies === 1 ? 'reply' : 'replies'} will be deleted too. This can't be undone.`
        : "This can't be undone.",
      confirmText: 'Delete',
      destructive: true,
    });
    if (!ok) return;
    try {
      await apiFetch(`${commentsUrl}/${ev.id}`, { method: 'DELETE' });
      setTimeline((prev) => prev.filter((e) => e.id !== ev.id && e.parentId !== ev.id));
      toast.success(ev.parentId ? 'Reply deleted' : 'Comment deleted');
    } catch (e: any) {
      toast.error(e?.message || 'Could not delete the comment');
    }
  };
  const sendReply = async (parent: TimelineEvent) => {
    const body = (replyDrafts[parent.id] || '').trim();
    if (!body) return;
    const tempId = `t-${Date.now()}`;
    setTimeline((prev) => [...prev, { id: tempId, type: 'comment', user: { username: me || 'you', avatarUrl: null }, body, parentId: parent.id, reactions: [], createdAt: new Date().toISOString() }]);
    setReplyDrafts((d) => ({ ...d, [parent.id]: '' }));
    try {
      const created = await apiFetch<any>(commentsUrl, { method: 'POST', body: JSON.stringify({ body, parent_id: parent.id }) });
      setTimeline((prev) => prev.map((e) => (e.id === tempId ? { ...e, id: created.id, createdAt: created.created_at } : e)));
    } catch (e: any) {
      setTimeline((prev) => prev.filter((x) => x.id !== tempId));
      setReplyDrafts((d) => ({ ...d, [parent.id]: body }));
      toast.error(e?.message || 'Could not post the reply');
    }
  };
  const copyCommentLink = (ev: TimelineEvent) =>
    copyText(`${window.location.origin}${window.location.pathname}#comment-${ev.id}`, 'link', 'Link to the comment copied to clipboard.');

  const actionBtn = 'grid h-7 w-7 place-items-center rounded-md text-muted-foreground outline-none transition-colors hover:bg-muted hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring data-[state=open]:bg-muted data-[state=open]:text-foreground';
  // Hover actions on a comment (or reply): react · reply · ⋯ (copy link, delete).
  const commentActions = (ev: TimelineEvent, threadId: string) => (
    <div className={cn('ml-auto flex items-center gap-0.5 opacity-0 transition-opacity focus-within:opacity-100 group-hover/c:opacity-100',
      reactOpen === ev.id && 'opacity-100')}>
      <Popover open={reactOpen === ev.id} onOpenChange={(o) => setReactOpen(o ? ev.id : null)}>
        <PopoverTrigger aria-label="Add reaction" title="Add reaction" className={actionBtn}>
          <SmilePlus aria-hidden className="h-4 w-4" />
        </PopoverTrigger>
        <PopoverContent align="end" className="w-auto p-0">
          <EmojiPicker onPick={(e) => { setReactOpen(null); reactTo(ev, e); }} />
        </PopoverContent>
      </Popover>
      <button type="button" aria-label="Reply" title="Reply" className={actionBtn}
        onClick={() => { setReplyOpen(threadId); setTimeout(() => document.getElementById(`reply-${threadId}`)?.focus(), 30); }}>
        <ReplyIcon aria-hidden className="h-4 w-4" />
      </button>
      <DropdownMenu>
        <DropdownMenuTrigger aria-label="Comment options" title="Comment options" className={actionBtn}>
          <MoreHorizontal aria-hidden className="h-4 w-4" />
        </DropdownMenuTrigger>
        <DropdownMenuContent align="end">
          <DropdownMenuItem className="cursor-pointer" onClick={() => copyCommentLink(ev)}>
            <LinkIcon className="mr-2 h-4 w-4" /> Copy link
          </DropdownMenuItem>
          {canDeleteComment(ev) && (
            <>
              <DropdownMenuSeparator />
              <DropdownMenuItem className="cursor-pointer text-red-600 focus:bg-red-50 focus:text-red-700 dark:text-red-400 dark:focus:bg-red-950/40"
                onClick={() => removeComment(ev)}>
                <Trash2 className="mr-2 h-4 w-4" /> Delete
              </DropdownMenuItem>
            </>
          )}
        </DropdownMenuContent>
      </DropdownMenu>
    </div>
  );
  const reactionChips = (ev: TimelineEvent) => !!ev.reactions?.length && (
    <div className="mt-2 flex flex-wrap gap-1.5">
      {ev.reactions.map((r) => (
        <button key={r.emoji} type="button" onClick={() => reactTo(ev, r.emoji)} aria-pressed={r.mine}
          title={r.users.length ? `${r.users.join(', ')} reacted with ${r.emoji}` : undefined}
          className={cn('inline-flex h-6 items-center gap-1 rounded-full border px-2 text-[12px] outline-none transition-colors focus-visible:ring-2 focus-visible:ring-ring',
            r.mine ? 'border-primary/40 bg-primary/10' : 'border-border bg-card hover:bg-muted')}>
          <span aria-hidden className="text-[13px] leading-none">{r.emoji}</span>
          <span className="font-semibold tabular-nums text-muted-foreground">{r.count}</span>
        </button>
      ))}
    </div>
  );
  const commentHead = (ev: TimelineEvent, threadId: string) => (
    <div className="mb-1.5 flex flex-wrap items-center gap-2 text-[14px]">
      <span aria-hidden className="grid h-5 w-5 shrink-0 place-items-center rounded-full bg-accent text-[9px] font-semibold text-accent-foreground">
        {nameOf(ev).slice(0, 2).toUpperCase()}
      </span>
      <span className="font-medium text-foreground">{nameOf(ev)}</span>
      {ev.actorType === 'agent' && (
        <span className="inline-flex items-center gap-0.5 rounded bg-indigo-50 px-1 text-[10.5px] font-medium text-indigo-700 dark:bg-indigo-950/40 dark:text-indigo-300">
          <ActBot aria-hidden className="h-3 w-3" />agent
        </span>
      )}
      <span className="text-[13px] text-muted-foreground" title={new Date(ev.createdAt).toLocaleString()}>{relativeTime(ev.createdAt)}</span>
      {ev.addressedAt && <AddressedMark by={ev.addressedById ? usernameForId(ev.addressedById) : null} />}
      {!ev.id.startsWith('t-') && commentActions(ev, threadId)}
    </div>
  );
  const commentBody = (ev: TimelineEvent) => (
    <>
      <div
        className={cn('prose prose-sm max-w-none text-[14px] leading-[1.6] text-foreground [&_br:has(+li)]:hidden [&_li+br]:hidden [&_li]:my-0.5',
          '[&>:first-child]:mt-0 [&>:last-child]:mb-0 [&_p]:my-1.5 [&_h1]:mb-1.5 [&_h1]:mt-3 [&_h1]:text-[17px] [&_h2]:mb-1 [&_h2]:mt-3 [&_h2]:text-[15px] [&_h3]:mb-1 [&_h3]:mt-2.5 [&_h3]:text-[14px]',
          '[&_pre]:my-2 [&_pre]:text-[12px] [&_table]:text-[12.5px] [&_img]:my-2 [&_img]:max-h-80 [&_img]:rounded-md [&_img]:border [&_.task-list-item]:list-none [&_.task-list-item_input]:mr-1.5')}
        dangerouslySetInnerHTML={{ __html: renderMarkdown(ev.body || '', { mentions: true }) }}
      />
      <AttachmentList attachments={ev.attachments as any} />
      {reactionChips(ev)}
    </>
  );
  const renderComment = (ev: TimelineEvent) => {
    const replies = timeline.filter((e) => e.type === 'comment' && e.parentId === ev.id);
    const showReplyBox = replies.length > 0 || replyOpen === ev.id;
    const draft = replyDrafts[ev.id] || '';
    return (
      <div key={ev.id} id={`comment-${ev.id}`} className="my-3 overflow-hidden rounded-xl border border-border bg-card shadow-[0_1px_2px_rgba(16,18,29,0.05)]">
        <div className="group/c px-4 py-3">
          {commentHead(ev, ev.id)}
          {commentBody(ev)}
        </div>
        {/* Replies, like Linear: the text is indented to line up with the name, and the lines between
            replies start there too (the first one spans the card). */}
        {replies.map((r, i) => (
          <div key={r.id} id={`comment-${r.id}`}
            className={cn('group/c relative px-4 py-3',
              i === 0 ? 'border-t border-border/70' : 'before:absolute before:left-11 before:right-0 before:top-0 before:h-px before:bg-border/70')}>
            {commentHead(r, ev.id)}
            <div className="pl-7">{commentBody(r)}</div>
          </div>
        ))}
        {showReplyBox && (
          <div className="flex items-center gap-2 border-t border-border/70 bg-muted/20 px-4 py-2">
            <span aria-hidden className="grid h-5 w-5 shrink-0 place-items-center rounded-full bg-accent text-[9px] font-semibold text-accent-foreground">
              {(me || 'you').slice(0, 2).toUpperCase()}
            </span>
            <input
              id={`reply-${ev.id}`}
              value={draft}
              onChange={(e) => setReplyDrafts((d) => ({ ...d, [ev.id]: e.target.value }))}
              onKeyDown={(e) => {
                if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); void sendReply(ev); }
                if (e.key === 'Escape' && !draft && !replies.length) setReplyOpen(null);
              }}
              placeholder="Leave a reply…"
              aria-label="Leave a reply"
              className="h-8 min-w-0 flex-1 bg-transparent text-[13.5px] outline-none placeholder:text-muted-foreground"
            />
            <button type="button" onClick={() => sendReply(ev)} disabled={!draft.trim()} aria-label="Send reply" title="Send reply"
              className="grid h-7 w-7 place-items-center rounded-full text-muted-foreground outline-none transition-colors hover:bg-muted hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-40">
              <SendIcon aria-hidden className="h-4 w-4" />
            </button>
          </div>
        )}
      </div>
    );
  };

  const visibleTimeline = timelineView.filter(
    (item) => activityFilter === 'all' || (activityFilter === 'comments') === (item.event.type === 'comment'),
  );

  return (
    <div className="flex min-h-0 flex-1 flex-col bg-card">
      {topBar}
      {dialogs.node}
      {flow?.phases && (
        <CustomizePhasesDialog owner={owner} repo={repo} issueNumber={issueNumber} phases={flow.phases}
          open={customizeOpen} onOpenChange={setCustomizeOpen} onSaved={onFlowChanged}
          onCloseAutoFocus={(e) => {
            // Give focus back to the button that opened the dialog (Radix doesn't manage it here).
            const el = customizeOpener.current;
            customizeOpener.current = null;
            if (el?.isConnected) { e.preventDefault(); el.focus(); }
          }}
          people={flow.people.people.map((p) => p.username)} agents={flow.people.routable_agents.map((a) => a.username)} />
      )}
      <SplitDialog owner={owner} repo={repo} issueNumber={issueNumber} hideTrigger open={splitOpen} onOpenChange={setSplitOpen}
        targets={flow ? handoffTargets(flow) : { people: [], agents: [] }} onCreated={onFlowChanged}
        onCloseAutoFocus={(e) => {
          // Opened from the ⋯ menu: return focus to that button. Otherwise the button that opened it gets it back.
          if (!splitOpenedFromMenu.current) return;
          splitOpenedFromMenu.current = false;
          e.preventDefault();
          moreActionsRef.current?.focus();
        }} />

      <div className="flex min-h-0 flex-1 flex-col overflow-y-auto lg:flex-row lg:overflow-hidden">
        {/* The issue: title, description, the agent's work, then the activity and a comment box. */}
        <div className="min-w-0 flex-1 lg:overflow-y-auto">
          <div ref={contentRef} className="mx-auto w-full max-w-[980px] space-y-6 px-8 pb-10 pt-8 lg:px-14">
            <div>
              {isEditingTitle ? (
                <div className="flex items-center gap-2">
                  <Input
                    value={editTitle}
                    onChange={(e) => setEditTitle(e.target.value)}
                    className="text-xl font-bold flex-1"
                    autoFocus
                    onKeyDown={(e) => {
                      if (e.key === 'Enter') saveTitle();
                      if (e.key === 'Escape') cancelTitleEdit();
                    }}
                  />
                  <Button size="sm" onClick={saveTitle}>
                    <Check className="h-4 w-4" />
                  </Button>
                  <Button variant="outline" size="sm" onClick={cancelTitleEdit}>
                    <X className="h-4 w-4" />
                  </Button>
                </div>
              ) : (
                <h1
                  className="-mx-1.5 cursor-text rounded-md px-1.5 text-[22px] font-bold leading-7 tracking-tight transition-colors hover:bg-muted/60"
                  title="Click to edit the title"
                  onClick={() => { setEditTitle(title); setIsEditingTitle(true); }}
                >
                  {title}
                </h1>
              )}
              {/* No meta row under the title (state, type, track, author, comment count all live in the side
                  panel and the activity). Only what isn't shown elsewhere: the parent issue and who holds it. */}
              {(issue.parent || flow?.people.holder) && (
                <div className="mt-2 flex flex-wrap items-center gap-2 text-[13px] text-muted-foreground">
                  {issue.parent && (
                    <Link
                      href={issueHref(owner, repo, issue.parent.number, issue.parent.title)}
                      title={issue.parent.title}
                      className="rounded-sm outline-none hover:text-foreground hover:underline focus-visible:ring-2 focus-visible:ring-ring"
                    >
                      Subtask of {issueKeyOf(issue.parent.number)}
                    </Link>
                  )}
                  {issue.parent && flow?.people.holder && <span aria-hidden>·</span>}
                  {flow?.people.holder && (
                    <span className="inline-flex items-center gap-1">
                      <Lock aria-hidden className="h-3 w-3" /> Claimed by {flow.people.holder.username}
                    </span>
                  )}
                </div>
              )}
              {fieldError && (
                <div className="mt-3 flex items-start gap-2 rounded-lg border bg-red-50/50 p-3 text-sm text-red-800">
                  <AlertCircle className="mt-0.5 h-4 w-4 flex-shrink-0 text-red-500" />
                  <span className="min-w-0">{fieldError}</span>
                </div>
              )}
              {stateError && (
                <div className="mt-3 flex items-start gap-2 rounded-lg border bg-red-50/50 p-3 text-sm text-red-800">
                  <AlertCircle className="mt-0.5 h-4 w-4 flex-shrink-0 text-red-500" />
                  <span className="min-w-0">{stateError}</span>
                </div>
              )}
            </div>

            {/* Description — the issue's own text (edit it from the pencil on hover, or "⋯ → Edit description"). */}
            <section aria-label="Description" className="group relative">
              {isEditingBody ? (
                <div className="space-y-3">
                  <RichTextEditor
                    value={editBody}
                    onChange={setEditBody}
                    mentions={{ owner, repo }}
                    blocks={{ uploadImage: uploadInlineImage }}
                    minHeight="min-h-[240px]"
                    className="rounded-md border"
                  />
                  <AttachmentList attachments={bodyAttachments} />
                  <AttachmentUploader
                    owner={owner}
                    repo={repo}
                    issueNumber={Number(issueNumber)}
                    value={editBodyAttachments}
                    onChange={setEditBodyAttachments}
                  />
                  <div className="flex items-center justify-end gap-2">
                    <Button variant="outline" size="sm" onClick={cancelBodyEdit}>
                      Cancel
                    </Button>
                    <Button size="sm" onClick={saveBody}>
                      Update
                    </Button>
                  </div>
                </div>
              ) : body.trim() ? (
                <>
                  <div
                    className="prose prose-sm max-w-none pr-8 text-foreground [&_br:has(+li)]:hidden [&_li+br]:hidden [&_li]:my-0.5"
                    dangerouslySetInnerHTML={{ __html: renderMarkdown(body, { mentions: true }) }}
                  />
                  <button
                    type="button"
                    onClick={startEditBody}
                    aria-label="Edit description"
                    title="Edit description"
                    className="absolute right-0 top-0 grid h-7 w-7 place-items-center rounded-md text-muted-foreground opacity-0 outline-none transition-opacity hover:bg-muted hover:text-foreground focus-visible:opacity-100 focus-visible:ring-2 focus-visible:ring-ring group-hover:opacity-100"
                  >
                    <Pencil aria-hidden className="h-3.5 w-3.5" />
                  </button>
                </>
              ) : (
                <button
                  type="button"
                  onClick={startEditBody}
                  className="inline-flex items-center gap-1.5 rounded-md text-[13px] text-muted-foreground outline-none hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring"
                >
                  <Plus aria-hidden className="h-3.5 w-3.5" /> Add a description
                </button>
              )}
              {!isEditingBody && <AttachmentList attachments={bodyAttachments} />}
            </section>

            {/* Where the issue stands and who's on the hook: the stage rail and the Next-up ledger,
                with "Split into subtasks" beside the ledger's actions. */}
            {flow && (
              <FlowCard owner={owner} repo={repo} next={flow} onChanged={onFlowChanged}
                onSplit={issueState === 'open' ? () => setSplitOpen(true) : undefined}
                onCustomize={() => { customizeOpener.current = document.activeElement as HTMLElement | null; setCustomizeOpen(true); }} />
            )}

            {/* Several agents on one parent: the team comes first (agent-readiness M5). */}
            {subtaskRollup && subtaskRollup.total > 0 && (
              <TeamCard key={`team-${journalTick}`} owner={owner} repo={repo} issueNumber={issueNumber}
                targets={flow ? handoffTargets(flow) : undefined} onChanged={onFlowChanged} />
            )}

            {/* Definition of done, Feedback, Agent work and Files — one line of buttons; each opens its section in a
                dialog. */}
            <IssueToolsBar
              onClosed={() => setToolsTick((t) => t + 1)}
              extra={<IssueReactions owner={owner} repo={repo} issueNumber={Number(issueNumber)} />}
              // What changed since this viewer last looked — a colourful pill at the right end.
              trailing={(
                <WhatsChangedBanner
                  variant="pill"
                  viewPath={`/repos/${owner}/${repo}/issues/${issueNumber}/view`}
                  storageKey={`${owner}/${repo}#${issueNumber}`}
                  events={timeline.map((e) => (e.statusTo
                    ? { ...e, summary: `${e.summary}: ${e.statusFrom ? `${statusLabel(e.statusFrom)} → ` : ''}${statusLabel(e.statusTo)}` }
                    : e))}
                  staleDocs={linkedDocs.filter((d) => d.linkIsStale)}
                  onUpdateDoc={(docId, n) => void linkDocument(docId, n)}
                />
              )}
              tools={[
                ...(flow && issueState === 'open' ? [{
                  key: 'done', label: 'Definition of done', icon: TOOL_ICONS.done,
                  badge: flow.done.can_close ? 'Ready' : `${flow.done.items.filter((i) => i.ok).length}/${flow.done.items.length}`,
                  tone: (flow.done.can_close ? 'good' : 'default') as 'good' | 'default',
                  title: 'Definition of done',
                  description: 'What must be true before this issue can close.',
                  render: () => <DonePanel done={flow.done} stage={flow.stage.key} defaultOpen />,
                }] : []),
                {
                  key: 'feedback', label: 'Feedback', icon: TOOL_ICONS.feedback,
                  badge: toolCounts.feedbackOpen ? `${toolCounts.feedbackOpen} open` : null,
                  tone: toolCounts.blockers ? 'warn' : 'default',
                  title: 'Feedback',
                  description: 'Remarks on the work — each with its type, what it is about and where it stands.',
                  render: () => (
                    <FeedbackCard owner={owner} repo={repo} issueNumber={issueNumber}
                      onChanged={() => { onFlowChanged(); setToolsTick((t) => t + 1); }} closed={issueState !== 'open'} />
                  ),
                },
                {
                  key: 'work', label: 'Agent work', icon: TOOL_ICONS.work,
                  badge: progressItems.length ? `${progressItems.length}` : null,
                  title: 'Agent work',
                  description: "Who's on it, the plan, questions both ways, and the progress log.",
                  render: () => (
                    <WorkCard key={`work-${journalTick}`} owner={owner} repo={repo} issueNumber={issueNumber}
                      activity={agentActivity} lanes={agentLanes} progress={progressItems} stepComments={stepComments} onChanged={refreshJournal}
                      compactWhenEmpty={false} round={flow?.round} rounds={flow?.rounds} />
                  ),
                },
                {
                  key: 'files', label: 'Files', icon: TOOL_ICONS.files,
                  badge: toolCounts.files ? `${toolCounts.files}` : null,
                  title: 'Files',
                  description: 'Files on the issue with their versions, and what each pull request or hand-off was built from.',
                  render: () => <IssueFilesSection owner={owner} repo={repo} issueNumber={issueNumber} />,
                },
              ]}
            />

            {/* A rule between the issue's details and its activity. */}
            <hr aria-hidden className="border-border" />

            {/* Activity — comments and changes, then the comment box. */}
            <section aria-labelledby="issue-activity">
              <div className="mb-3 flex items-center gap-3">
                <h2 id="issue-activity" className="text-[15px] font-semibold tracking-tight text-foreground">
                  Activity
                </h2>
                {/* Right end, like Linear: a quiet filter menu, then Subscribe / Unsubscribe and who is subscribed. */}
                <div className="ml-auto flex items-center gap-1.5">
                  <DropdownMenu>
                    <DropdownMenuTrigger
                      aria-label={`Show in activity: ${ACTIVITY_FILTERS.find((x) => x.key === activityFilter)!.label}`}
                      className="inline-flex h-7 items-center gap-1.5 rounded-md px-2 text-[12.5px] font-medium text-muted-foreground outline-none transition-colors hover:bg-muted hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring data-[state=open]:bg-muted data-[state=open]:text-foreground"
                    >
                      <ListFilter aria-hidden className="h-3.5 w-3.5" />
                      {ACTIVITY_FILTERS.find((x) => x.key === activityFilter)!.label}
                      <ChevronDown aria-hidden className="h-3 w-3 opacity-60" />
                    </DropdownMenuTrigger>
                    <DropdownMenuContent align="end" className="w-[190px]">
                      {ACTIVITY_FILTERS.map((f) => {
                        const n = f.key === 'all' ? timelineView.length
                          : timelineView.filter((it) => (f.key === 'comments') === (it.event.type === 'comment')).length;
                        return (
                          <DropdownMenuItem key={f.key} className="cursor-pointer gap-2" onClick={() => setActivityFilter(f.key)}>
                            <span className={cn('flex-1', activityFilter === f.key && 'font-semibold')}>{f.label}</span>
                            <span className="text-[11.5px] tabular-nums text-muted-foreground">{n}</span>
                            <Check aria-hidden className={cn('h-3.5 w-3.5 text-primary', activityFilter !== f.key && 'invisible')} />
                          </DropdownMenuItem>
                        );
                      })}
                    </DropdownMenuContent>
                  </DropdownMenu>
                  <span aria-hidden className="mx-1 h-3.5 w-px bg-border" />
                  {/* Subscribe / Unsubscribe, and who is subscribed (they hear about this issue's changes). */}
                  <IssueSubscribers owner={owner} repo={repo} issueNumber={issueNumber} me={me} refreshKey={timeline.length} />
                </div>
              </div>
              <div>
                {visibleTimeline.length === 0 && activityFilter !== 'all' && (
                  <p className="text-[13px] text-muted-foreground">No {activityFilter} yet.</p>
                )}
                {visibleTimeline.map((item, idx) => {
                  const ev = item.event;
                  if (ev.type === 'comment') return renderComment(ev);
                  const isChange = (i: number) => i >= 0 && i < visibleTimeline.length && visibleTimeline[i].event.type !== 'comment';
                  return renderChange(ev, isChange(idx - 1), isChange(idx + 1));
                })}
              </div>

              {/* Comment box, Linear-style: type (markdown shortcuts and @ to mention), attach files or something from
                  Atlas with the icons, send with the arrow or ⌘↵. */}
              <div className="mt-4">
                <AttachmentUploader
                  variant="compact"
                  owner={owner}
                  repo={repo}
                  issueNumber={Number(issueNumber)}
                  value={commentAttachments}
                  onChange={setCommentAttachments}
                  openPickerRef={commentPickerRef}
                  trailing={
                    <Tooltip>
                      <TooltipTrigger asChild>
                        <button
                          type="button"
                          aria-label="Comment"
                          disabled={!commentText.trim()}
                          onClick={addComment}
                          className="ml-1 grid h-8 w-8 place-items-center rounded-full bg-primary text-primary-foreground outline-none transition-opacity hover:opacity-90 focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 disabled:bg-muted disabled:text-muted-foreground"
                        >
                          <ArrowUp aria-hidden className="h-4 w-4" />
                        </button>
                      </TooltipTrigger>
                      <TooltipContent side="top">Comment · ↵ (⇧↵ for a new line)</TooltipContent>
                    </Tooltip>
                  }
                >
                  <RichTextEditor
                    value={commentText}
                    onChange={setCommentText}
                    mentions={{ owner, repo }}
                    toolbar={false}
                    blocks={{ onAttachFiles: () => commentPickerRef.current?.(), uploadImage: uploadInlineImage }}
                    placeholder="Leave a comment…"
                    contentClassName="px-3.5 pt-3 pb-1 text-[13px]"
                    minHeight="min-h-[48px]"
                    onSubmit={addComment}
                    submitOnEnter
                  />
                </AttachmentUploader>
              </div>
            </section>
          </div>
        </div>

        {/* Side panel: who's on it, the issue's fields, what it links to, and its development. */}
        <aside aria-label="Issue details" className="shrink-0 border-t border-border lg:w-[320px] lg:overflow-y-auto lg:border-l lg:border-t-0">
          <div className="space-y-5 px-4 py-4">
            {/* Quick copy, like Linear's side panel: link · issue ID · git branch name. */}
            <div className="-mb-2 -mt-1 flex justify-end gap-1.5">
              {([
                { label: 'Copy link', onClick: copyLink, icon: LinkIcon },
                { label: `Copy ID (${issueRef})`, onClick: copyId, icon: Hash },
                { label: `Copy branch name (${branchName})`, onClick: copyBranch, icon: GitBranch },
              ] as const).map(({ label, onClick, icon: Icon }) => (
                <button key={label} type="button" onClick={onClick} aria-label={label} title={label}
                  className="grid h-8 w-8 place-items-center rounded-full bg-muted/70 text-muted-foreground outline-none transition-colors hover:bg-muted hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring">
                  <Icon aria-hidden className="h-3.5 w-3.5" />
                </button>
              ))}
            </div>
            {flow && (
              <>
                <WhoSection owner={owner} repo={repo} issueNumber={issueNumber} next={flow} onChanged={onFlowChanged} />
                <div aria-hidden className="h-px bg-border" />
              </>
            )}
            <div>
              <SideHeading>Properties</SideHeading>
              <div className="mt-1 space-y-0.5">
                {flow?.phases && trackInfo && trackInfo.tracks.length > 0 && propRow('Track', (
                  <DropdownMenu>
                    <DropdownMenuTrigger className={propValue}>
                      {srName('Track')}
                      {flow.phases.track ? <TrackChip label={flow.phases.track.label} parent={flow.phases.track.parent?.label} /> : <span className="text-muted-foreground">None</span>}
                      {!trackInfo.issue_track_id && <span className="text-[12px] text-muted-foreground">project default</span>}
                    </DropdownMenuTrigger>
                    <DropdownMenuContent align="end">
                      <DropdownMenuItem className="cursor-pointer" role="menuitemradio" aria-checked={!trackInfo.issue_track_id} onClick={() => setIssueTrack(null)}>
                        <span className="flex-1">Follow the project default</span>
                        {!trackInfo.issue_track_id && <Check aria-hidden className="ml-2 h-4 w-4 text-primary" />}
                      </DropdownMenuItem>
                      <DropdownMenuSeparator />
                      {trackInfo.tracks.map((t) => (
                        <DropdownMenuItem key={t.id} className="cursor-pointer" role="menuitemradio" aria-checked={trackInfo.issue_track_id === t.id} onClick={() => setIssueTrack(t.id)}>
                          <span className="flex-1">{trackName(t)}</span>
                          {trackInfo.issue_track_id === t.id && <Check aria-hidden className="ml-2 h-4 w-4 text-primary" />}
                        </DropdownMenuItem>
                      ))}
                    </DropdownMenuContent>
                  </DropdownMenu>
                ))}
                {propRow('Status', (
                  <DropdownMenu>
                    <DropdownMenuTrigger className={propValue}>
                      {srName('Status')}
                      <span className="inline-flex min-w-0 items-center gap-1.5 font-medium">
                        <StatusGlyph statusKey={currentStatus?.key ?? (issueState === 'closed' ? 'closed' : 'open')} color={currentStatus?.color} predefined={currentStatus?.predefined ?? true} />
                        <span className="truncate">{currentStatus?.label ?? (issueState === 'closed' ? 'Closed' : 'To do')}</span>
                        {currentStatus?.hidden && <span className="text-[11.5px] font-normal text-muted-foreground">(hidden)</span>}
                      </span>
                      <ChevronDown aria-hidden className="h-3.5 w-3.5 text-muted-foreground" />
                    </DropdownMenuTrigger>
                    <DropdownMenuContent align="start" className="min-w-[200px]">
                      {repoStatuses.statuses.filter((s) => !s.hidden || s.key === currentStatusKey).map((s) => (
                        <DropdownMenuItem
                          key={s.key}
                          className="cursor-pointer"
                          role="menuitemradio"
                          aria-checked={s.key === currentStatusKey}
                          disabled={checkingGates || (s.hidden && s.key === currentStatusKey)}
                          onClick={() => handleSetStatus(s.key)}
                        >
                          <StatusGlyph statusKey={s.key} color={s.color} predefined={s.predefined} className="mr-2 h-4 w-4" />
                          <span className="flex-1">{s.label}</span>
                          {s.key === currentStatusKey && <Check aria-hidden className="ml-2 h-4 w-4 text-primary" />}
                        </DropdownMenuItem>
                      ))}
                    </DropdownMenuContent>
                  </DropdownMenu>
                ))}
                {propRow('Assignee', (
                  <DropdownMenu>
                    <DropdownMenuTrigger className={propValue}>
                      {srName('Assignee')}
                      {assignees.length > 0 ? assignees.map((a) => (
                        <span key={a.username} className="inline-flex items-center gap-1.5">
                          <span
                            aria-hidden
                            className={cn(
                              'grid h-[22px] w-[22px] place-items-center rounded-full text-[9.5px] font-semibold',
                              a.username === me
                                ? 'bg-primary text-primary-foreground dark:bg-accent dark:text-accent-foreground dark:ring-1 dark:ring-inset dark:ring-primary'
                                : 'bg-accent text-accent-foreground',
                            )}
                          >
                            {a.username.slice(0, 2).toUpperCase()}
                          </span>
                          {a.username}
                        </span>
                      )) : addHint('Assign')}
                    </DropdownMenuTrigger>
                      <DropdownMenuContent align="end">
                                          {availableAssignees.length === 0 && (
                                            <DropdownMenuItem className="text-muted-foreground opacity-60">
                                              No assignable users
                                            </DropdownMenuItem>
                                          )}
                                          {availableAssignees.filter((a) => a.userType !== 'agent').map((a) => (
                                            <DropdownMenuItem
                                              key={a.username}
                                              className="cursor-pointer"
                                              onClick={() => toggleAssignee(a)}
                                            >
                                              <div className="flex items-center gap-2 w-full">
                                                <Avatar className="h-5 w-5">
                                                  <AvatarFallback className="text-[10px]">
                                                    {a.username.charAt(0).toUpperCase()}
                                                  </AvatarFallback>
                                                </Avatar>
                                                <span className="flex-1">{a.username}</span>
                                                {assignees.some((x) => x.username === a.username) && (
                                                  <Check className="h-4 w-4 text-primary" />
                                                )}
                                              </div>
                                            </DropdownMenuItem>
                                          ))}
                                          <div className="mt-1 max-w-[220px] border-t border-border px-2 pb-1 pt-2 text-[11.5px] leading-snug text-muted-foreground">
                                            One person per issue. Add anyone else as a subscriber.
                                          </div>
                                        </DropdownMenuContent>
                  </DropdownMenu>
                ))}
                {propRow('Labels', (
                  <DropdownMenu>
                    <DropdownMenuTrigger className={propValue}>
                      {srName('Labels')}
                      {labels.length > 0 ? labels.map((l) => (
                        <span
                          key={l.name}
                          style={{ '--lc': l.color } as React.CSSProperties}
                          className="issue-label inline-flex h-5 items-center rounded-full border px-2 text-[11px] font-semibold"
                        >
                          {l.name}
                        </span>
                      )) : addHint('Add labels')}
                    </DropdownMenuTrigger>
                      <DropdownMenuContent align="end">
                                          {availableLabels.length === 0 && (
                                            <DropdownMenuItem className="text-muted-foreground opacity-60">
                                              No labels in this project
                                            </DropdownMenuItem>
                                          )}
                                          {availableLabels.map((l) => (
                                            <DropdownMenuItem
                                              key={l.name}
                                              className="cursor-pointer"
                                              onClick={() => toggleLabel(l)}
                                            >
                                              <div className="flex items-center gap-2 w-full">
                                                <span
                                                  className="h-3 w-3 rounded-full inline-block flex-shrink-0"
                                                  style={{ backgroundColor: l.color }}
                                                />
                                                <span className="flex-1">{l.name}</span>
                                                {labels.some((x) => x.name === l.name) && (
                                                  <Check className="h-4 w-4 text-primary" />
                                                )}
                                              </div>
                                            </DropdownMenuItem>
                                          ))}
                                          <DropdownMenuSeparator />
                                          <DropdownMenuItem className="cursor-pointer text-muted-foreground" onClick={createLabel}>
                                            <div className="flex items-center gap-2 w-full">
                                              <Plus className="h-3.5 w-3.5" />
                                              <span>New label…</span>
                                            </div>
                                          </DropdownMenuItem>
                                        </DropdownMenuContent>
                  </DropdownMenu>
                ))}
                {propRow('Type', (
                  <DropdownMenu>
                    <DropdownMenuTrigger className={propValue}>
                      {srName('Type')}
                      <IssueTypeBadge type={issue?.type} className="px-2 py-0.5" />
                    </DropdownMenuTrigger>
                    <DropdownMenuContent align="end">
                      {['task', 'bug', 'feature', 'epic', 'chore', 'ticket'].map((t) => (
                        <DropdownMenuItem key={t} className="cursor-pointer" onClick={() => handleSetType(t)}>
                          <div className="flex w-full items-center gap-2">
                            <IssueTypeBadge type={t} className="px-2 py-0.5" />
                            {(issue?.type || 'task') === t && <Check className="ml-auto h-4 w-4 text-primary" />}
                          </div>
                        </DropdownMenuItem>
                      ))}
                    </DropdownMenuContent>
                  </DropdownMenu>
                ))}
                {propRow('Priority', (
                  <DropdownMenu>
                    <DropdownMenuTrigger className={propValue}>
                      {srName('Priority')}
                      {PRIORITY_META[priority]?.icon}
                      {PRIORITY_META[priority]?.label ?? priority}
                    </DropdownMenuTrigger>
                      <DropdownMenuContent align="end">
                                          {(['critical', 'high', 'normal', 'low'] as Priority[]).map((p) => (
                                            <DropdownMenuItem
                                              key={p}
                                              className="cursor-pointer"
                                              onClick={() => handleSetPriority(p)}
                                            >
                                              <div className="flex items-center gap-2 w-full">
                                                <PriorityBadge priority={p} />
                                                {priority === p && (
                                                  <Check className="h-4 w-4 text-primary ml-auto" />
                                                )}
                                              </div>
                                            </DropdownMenuItem>
                                          ))}
                                        </DropdownMenuContent>
                  </DropdownMenu>
                ))}
                {propRow('Due date', (
                  <span className={cn(propValue, 'gap-2')}>
                    <input
                      type="date"
                      aria-label="Due date"
                      // Saves as soon as a whole date is in (a half-typed year like 0202 is not one);
                      // emptying the field clears it when you leave.
                      value={dueDraft ?? dueDate ?? ''}
                      onChange={(e) => {
                        const v = e.target.value;
                        setDueDraft(v);
                        if (v >= '2000') void handleSetDueDate(v);
                      }}
                      onBlur={() => { if (dueDraft === '') void handleSetDueDate(null); setDueDraft(null); }}
                      className={cn('bg-transparent text-[13px] outline-none dark:[color-scheme:dark]', dueDate && DUE_TONE_CLASS[dueTone(dueDate, issueState)])}
                    />
                    {dueDate && dueTone(dueDate, issueState) === 'overdue' && <span className="text-[12px] text-red-600 dark:text-red-400">overdue</span>}
                    {dueDate && (
                      <button type="button" aria-label="Clear due date" onClick={() => { setDueDraft(null); void handleSetDueDate(null); }} className="ml-auto text-muted-foreground hover:text-foreground">
                        <X aria-hidden className="h-3.5 w-3.5" />
                      </button>
                    )}
                  </span>
                ))}
                {propRow('Estimate', (
                  <DropdownMenu>
                    <DropdownMenuTrigger className={propValue}>
                      {srName('Estimate')}
                      {estimate != null ? pointsLabel(estimate) : addHint('Set estimate')}
                    </DropdownMenuTrigger>
                    <DropdownMenuContent align="end">
                      <DropdownMenuItem className="cursor-pointer text-muted-foreground" onClick={() => void handleSetEstimate(null)}>No estimate</DropdownMenuItem>
                      <DropdownMenuSeparator />
                      {ESTIMATES.map((n) => (
                        <DropdownMenuItem key={n} className="cursor-pointer" onClick={() => void handleSetEstimate(n)}>
                          <span className="flex-1">{pointsLabel(n)}</span>
                          {estimate === n && <Check aria-hidden className="ml-2 h-4 w-4 text-primary" />}
                        </DropdownMenuItem>
                      ))}
                    </DropdownMenuContent>
                  </DropdownMenu>
                ))}
                {propRow('Milestone', (
                  <DropdownMenu>
                    <DropdownMenuTrigger className={propValue}>
                      {srName('Milestone')}
                      {milestoneTitle ? (
                        <>
                          <Target aria-hidden className="h-4 w-4 shrink-0 text-muted-foreground" />
                          <span className="truncate">{milestoneTitle}</span>
                          {milestoneDue && <span className="text-[12px] text-muted-foreground">· due {formatDate(milestoneDue)}</span>}
                        </>
                      ) : addHint('Set milestone')}
                    </DropdownMenuTrigger>
                      <DropdownMenuContent align="end">
                                          <DropdownMenuItem
                                            className="cursor-pointer text-muted-foreground"
                                            onClick={() => handleSetMilestone(null)}
                                          >
                                            No milestone
                                          </DropdownMenuItem>
                                          {milestones.length > 0 && <DropdownMenuSeparator />}
                                          {milestones.map((m) => (
                                            <DropdownMenuItem
                                              key={m.id}
                                              className={`cursor-pointer ${m.id === milestoneId ? 'font-semibold' : 'font-medium'}`}
                                              onClick={() => handleSetMilestone(m.id)}
                                            >
                                              {m.id === milestoneId ? '✓ ' : ''}{m.title}
                                            </DropdownMenuItem>
                                          ))}
                                          {milestones.length === 0 && (
                                            <DropdownMenuItem className="text-muted-foreground opacity-60">
                                              No milestones in this repo
                                            </DropdownMenuItem>
                                          )}
                                        </DropdownMenuContent>
                  </DropdownMenu>
                ))}
                {propRow('Release', (
                  <DropdownMenu>
                    <DropdownMenuTrigger className={propValue}>
                      {srName('Release')}
                      {releaseName ? (
                        <>
                          <Rocket aria-hidden className="h-4 w-4 shrink-0 text-muted-foreground" />
                          <span className="truncate">{releaseName}</span>
                        </>
                      ) : addHint('Add to release')}
                    </DropdownMenuTrigger>
                      <DropdownMenuContent align="end">
                                          <DropdownMenuItem
                                            className="cursor-pointer text-muted-foreground"
                                            onClick={() => handleSetRelease(null)}
                                          >
                                            {releaseId === null ? '✓ ' : ''}No release
                                          </DropdownMenuItem>
                                          {availableReleases.length > 0 && <DropdownMenuSeparator />}
                                          {availableReleases.map((r) => (
                                            <DropdownMenuItem
                                              key={r.id}
                                              className={`cursor-pointer ${r.id === releaseId ? 'font-semibold' : ''}`}
                                              onClick={() => handleSetRelease(r.id)}
                                            >
                                              {r.id === releaseId ? '✓ ' : ''}{r.name}
                                            </DropdownMenuItem>
                                          ))}
                                          {availableReleases.length === 0 && (
                                            <DropdownMenuItem className="text-muted-foreground opacity-60">
                                              No releases in this repo
                                            </DropdownMenuItem>
                                          )}
                                        </DropdownMenuContent>
                  </DropdownMenu>
                ))}
                {propRow('Groups', (
                  <DropdownMenu>
                    <DropdownMenuTrigger className={propValue}>
                      {srName('Groups')}
                      {groupIds.length > 0 ? groupIds.map((gid) => {
                        const g = availableGroups.find((x) => x.id === gid);
                        return g ? (
                          <span key={gid} className="inline-flex items-center gap-1.5">
                            <FolderTree aria-hidden className="h-3.5 w-3.5 text-muted-foreground" />
                            {g.name}
                          </span>
                        ) : null;
                      }) : addHint('Add to group')}
                    </DropdownMenuTrigger>
                      <DropdownMenuContent align="end">
                                          {availableGroups.length === 0 && (
                                            <DropdownMenuItem className="text-muted-foreground opacity-60">
                                              No groups in this repo
                                            </DropdownMenuItem>
                                          )}
                                          {availableGroups.map((g) => (
                                            <DropdownMenuItem
                                              key={g.id}
                                              className="cursor-pointer"
                                              onClick={() => toggleGroup(g.id)}
                                            >
                                              <div className="flex items-center gap-2 w-full">
                                                <FolderTree className="h-3.5 w-3.5 text-muted-foreground flex-shrink-0" />
                                                <span className="flex-1">{g.name}</span>
                                                {groupIds.includes(g.id) && (
                                                  <Check className="h-4 w-4 text-primary" />
                                                )}
                                              </div>
                                            </DropdownMenuItem>
                                          ))}
                                        </DropdownMenuContent>
                  </DropdownMenu>
                ))}
              </div>
            </div>

            <div aria-hidden className="h-px bg-border" />
            <div>
              <SideHeading>Links</SideHeading>
              <div className="mt-1">
                {/* Linked issues (blocks / blocked-by / parent / children / related) */}
                <IssueLinksSection key={`links-${journalTick}`} owner={owner} repo={repo} issueNumber={issueNumber} subtasks={subtaskRollup} />
                {/* Attached folders (whole-folder links, resolve recursively) */}
                <IssueFoldersSection owner={owner} repo={repo} issueNumber={issueNumber} />
                {/* Linked documents (each pinned to a version) */}
                <SideSection
                  icon={FileText}
                  title="Documents"
                  count={linkedDocs.length}
                  action={
                    <SideAction label="Link a document" onClick={() => { void openDocDialog(); }}>
                      <Plus aria-hidden className="h-4 w-4" />
                    </SideAction>
                  }
                >
                  {linkedDocs.length > 0 || (docError && !showDocDialog) ? (
                    <>
                      {linkedDocs.length > 0 && (
                          <div className="space-y-1">
                            {linkedDocs.map((doc) => (
                              <div key={doc.id} className="group">
                              <div className="flex items-center gap-2">
                                <Link
                                  href={wsSlug
                                    ? `/workspaces/${wsSlug}/docs/${doc.id}${doc.linkedRevisionNumber != null ? `?v=${doc.linkedRevisionNumber}` : ''}`
                                    : `/${owner}/${repo}/docs/${doc.id}`}
                                  className="flex items-center gap-2 text-sm hover:text-primary transition-colors min-w-0 flex-1"
                                >
                                  <FileText className="h-3.5 w-3.5 text-muted-foreground flex-shrink-0" />
                                  <span className="truncate">{doc.title}</span>
                                  {doc.isLocked && (
                                    <span className="flex items-center gap-1 shrink-0" title={`Locked by ${doc.lockedByUsername}`}>
                                      <Lock className="h-3 w-3 text-amber-600" />
                                      <span className="text-[10px] text-amber-600">
                                        Locked by {doc.lockedByUsername}
                                      </span>
                                    </span>
                                  )}
                                  {specById.get(doc.id) && (
                                    <SpecReadiness readiness={specById.get(doc.id)!.readiness} locked={specById.get(doc.id)!.locked} />
                                  )}
                                </Link>
                                <button
                                  type="button"
                                  title="Unlink document"
                                  disabled={unlinkingDocId === doc.id}
                                  className="p-0.5 rounded hover:bg-muted text-muted-foreground hover:text-red-600 transition-colors flex-shrink-0 disabled:opacity-50"
                                  onClick={() => unlinkDocument(doc.id)}
                                >
                                  {unlinkingDocId === doc.id ? (
                                    <Loader2 className="h-3 w-3 animate-spin" />
                                  ) : (
                                    <X className="h-3 w-3" />
                                  )}
                                </button>
                              </div>
                              {/* Version pin — which version of the document this issue refers to. */}
                              <div className="ml-5 mt-0.5 flex items-center gap-1.5 text-[11px] text-muted-foreground">
                                {docVersions[doc.id]?.length ? (
                                  <select
                                    aria-label={`Version of ${doc.title} this issue refers to`}
                                    value={doc.linkedRevisionNumber ?? ''}
                                    disabled={linkingDocId === doc.id}
                                    onChange={(e) => { if (e.target.value !== '') void linkDocument(doc.id, Number(e.target.value)); }}
                                    className="h-5 rounded border border-border bg-background px-1 text-[11px] text-foreground"
                                  >
                                    {doc.linkedRevisionNumber == null && <option value="">Latest</option>}
                                    {docVersions[doc.id].map((n) => (
                                      <option key={n} value={n}>v{n}{n === doc.currentRevisionNumber ? ' (latest)' : ''}</option>
                                    ))}
                                  </select>
                                ) : (
                                  <span className="rounded bg-muted px-1 font-mono">
                                    {doc.linkedRevisionNumber != null ? `v${doc.linkedRevisionNumber}` : 'Latest'}
                                  </span>
                                )}
                                {doc.linkIsStale && doc.currentRevisionNumber != null && (
                                  <button
                                    type="button"
                                    disabled={linkingDocId === doc.id}
                                    title="Point this issue at the latest version"
                                    onClick={() => void linkDocument(doc.id, doc.currentRevisionNumber)}
                                    className="rounded px-1 text-amber-600 hover:bg-amber-500/10 disabled:opacity-50"
                                  >
                                    v{doc.currentRevisionNumber} available · Update
                                  </button>
                                )}
                                {linkingDocId === doc.id && <Loader2 className="h-3 w-3 animate-spin" />}
                              </div>
                              </div>
                            ))}
                          </div>
                      )}
                      {docError && !showDocDialog && <p className="mt-2 text-xs text-red-600">{docError}</p>}
                    </>
                  ) : null}
                </SideSection>
                {/* Artifacts */}
                <AssetManager owner={owner} repo={repo} ownerType="issue" ownerRef={number} compact />
              </div>
            </div>

            <div aria-hidden className="h-px bg-border" />
            <div>
              <SideHeading>Development</SideHeading>
              <div className="mt-1">
                {/* Agent Work Tree (Beads) */}
                <BeadsWorkTree owner={owner} repo={repo} issueNumber={issueNumber} />
                {/* GitHub: PRs & Branches */}
                <GitHubSection owner={owner} repo={repo} issueNumber={issueNumber} issueId={issueId} />
                {/* Linked commits (agent- or human-linked; independent of the GitHub App) */}
                <LinkedCommitsSection owner={owner} repo={repo} issueNumber={issueNumber} />
                {/* Linked pull requests (explicit links + webhook auto-links from #refs) */}
                <LinkedPRsSection owner={owner} repo={repo} issueNumber={issueNumber} />
              </div>
            </div>
          </div>
        </aside>

        {/* The Assistant: a slim strip, or (once opened) the pane — beside the issue, under the top bar. */}
        <AssistantSlot />
      </div>

      {/* Gate Blocker Dialog */}
      <Dialog open={showBlockerDialog} onOpenChange={(open) => { setShowBlockerDialog(open); if (!open) setStateError(null); }}>
        <DialogContent className="max-w-lg">
          <DialogHeader>
            <DialogTitle className="flex items-center gap-2 text-amber-600">
              <Shield className="h-5 w-5" />
              Cannot move to &ldquo;{stateDisplayLabel(blockerTargetState)}&rdquo;
            </DialogTitle>
            <DialogDescription>
              The following transition gate conditions are not met:
            </DialogDescription>
          </DialogHeader>

          <div className="space-y-2 py-2">
            {blockers.map((b, i) => (
              <div key={i} className="flex items-start gap-2 p-3 border rounded-lg bg-red-50/50">
                <XCircle className="h-4 w-4 text-red-500 mt-0.5 flex-shrink-0" />
                <div className="min-w-0">
                  <p className="text-sm font-medium text-red-800">{b.message}</p>
                  <p className="text-xs text-muted-foreground mt-0.5">
                    Gate: {b.gate}
                  </p>
                </div>
              </div>
            ))}
          </div>

          {stateError && (
            <div className="flex items-start gap-2 p-3 border rounded-lg bg-red-50/50 text-sm text-red-800">
              <AlertCircle className="h-4 w-4 mt-0.5 flex-shrink-0 text-red-500" />
              <div className="min-w-0">
                <p>{stateError}</p>
                <p className="text-xs text-red-600 mt-1">
                  This gate is enforced by the server and cannot be bypassed from the UI.
                </p>
              </div>
            </div>
          )}

          <DialogFooter>
            <Button variant="outline" onClick={() => setShowBlockerDialog(false)}>
              Close
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      {/* Link Document Dialog */}
      <Dialog open={showDocDialog} onOpenChange={setShowDocDialog}>
        <DialogContent className="max-w-lg">
          <DialogHeader>
            <DialogTitle>Attach Document</DialogTitle>
            <DialogDescription>Link an existing document or create a new one for this issue.</DialogDescription>
          </DialogHeader>

          {docError && (
            <div className="flex items-start gap-2 p-3 border rounded-lg bg-red-50/50 text-sm text-red-800">
              <AlertCircle className="h-4 w-4 mt-0.5 flex-shrink-0 text-red-500" />
              <span className="min-w-0">{docError}</span>
            </div>
          )}

          {/* Create new document */}
          <div className="flex items-center gap-2 pb-3 border-b">
            <Input
              placeholder="New document title..."
              value={newDocTitle}
              onChange={(e) => setNewDocTitle(e.target.value)}
              className="flex-1"
            />
            <Button
              size="sm"
              disabled={!newDocTitle.trim() || creatingDoc}
              onClick={async () => {
                setDocError(null);
                setCreatingDoc(true);
                try {
                  const doc = await apiFetch<any>(`/repos/${owner}/${repo}/documents`, {
                    method: 'POST',
                    body: JSON.stringify({
                      title: newDocTitle.trim(),
                      content_json: { type: 'doc', content: [] },
                      content_html: '',
                      content_text: '',
                    }),
                  });
                  // Link it to the issue, then sync from server
                  await apiFetch(`/repos/${owner}/${repo}/issues/${issueNumber}/documents/${doc.id}`, { method: 'POST' });
                  await refetchLinkedDocs();
                  setNewDocTitle('');
                } catch (err: any) {
                  setDocError(err?.message || 'Failed to create document');
                } finally {
                  setCreatingDoc(false);
                }
              }}
            >
              {creatingDoc ? <Loader2 className="h-3 w-3 animate-spin" /> : <Plus className="h-3 w-3 mr-1" />}
              Create & Link
            </Button>
          </div>

          {/* Upload file */}
          <div className="pb-3 border-b">
            <p className="text-xs text-muted-foreground mb-2">Or upload a file:</p>
            <label className="flex flex-col items-center justify-center w-full h-24 border-2 border-dashed rounded-lg cursor-pointer hover:bg-muted/50 transition-colors">
              <div className="flex flex-col items-center justify-center pt-2 pb-2">
                {uploading ? (
                  <Loader2 className="h-6 w-6 animate-spin text-muted-foreground" />
                ) : (
                  <>
                    <Upload className="h-6 w-6 text-muted-foreground mb-1" />
                    <p className="text-xs text-muted-foreground">Click to upload or drag and drop</p>
                    <p className="text-[10px] text-muted-foreground">Markdown, HTML, PDF or Word — converted into a versioned document</p>
                  </>
                )}
              </div>
              <input
                type="file"
                className="hidden"
                multiple
                accept={READABLE_UPLOAD_EXTS.join(',')}
                onChange={async (e) => {
                  const files = Array.from(e.target.files || []);
                  if (files.length === 0) return;
                  setDocError(null);
                  setUploading(true);
                  try {
                    // Real upload: the workspace stores the original and converts it into a proper,
                    // versioned document (parsed off the request path), which we then link here.
                    if (!wsSlug) throw new Error('This project has no workspace — attach files under Artifacts instead.');
                    const token = getToken();
                    const auth: Record<string, string> = token ? { Authorization: `Bearer ${token}` } : {};
                    const skipped: string[] = [];
                    for (const file of files) {
                      const ext = file.name.includes('.') ? `.${file.name.split('.').pop()!.toLowerCase()}` : '';
                      if (!READABLE_UPLOAD_EXTS.includes(ext)) { skipped.push(file.name); continue; }
                      const fd = new FormData();
                      fd.append('file', file);
                      const r = await fetch(`${API_URL}/api/v1/workspaces/${wsSlug}/documents/from-upload`, { method: 'POST', headers: auth, body: fd });
                      if (!r.ok) {
                        const detail = await r.json().then((j) => j?.detail).catch(() => null);
                        throw new Error(`Couldn't upload “${file.name}”${detail ? ` — ${detail}` : ''}`);
                      }
                      const doc = await r.json();
                      await apiFetch(`/repos/${owner}/${repo}/issues/${issueNumber}/documents/${doc.id}`, { method: 'POST' });
                      setUploadedFiles((prev) => [...prev, { name: file.name, id: doc.id }]);
                    }
                    await refetchLinkedDocs();
                    if (skipped.length) {
                      setDocError(`Not a readable document: ${skipped.join(', ')}. Attach images and other files under Artifacts instead.`);
                    }
                  } catch (err: any) {
                    setDocError(err?.message || 'Failed to upload file');
                  } finally {
                    setUploading(false);
                    e.target.value = '';
                  }
                }}
              />
            </label>
            {uploadedFiles.length > 0 && (
              <div className="mt-2 space-y-1">
                {uploadedFiles.map((f) => (
                  <div key={f.id} className="flex items-center gap-2 text-xs text-green-600">
                    <CheckCircle className="h-3 w-3" />
                    <span>{f.name} uploaded & linked</span>
                  </div>
                ))}
              </div>
            )}
          </div>

          {/* Existing documents */}
          <div className="overflow-y-auto space-y-1" style={{ maxHeight: '40vh' }}>
            {loadingDocs && (
              <div className="py-6 text-center">
                <Loader2 className="h-5 w-5 animate-spin mx-auto text-muted-foreground" />
                <p className="text-xs text-muted-foreground mt-2">Loading documents...</p>
              </div>
            )}
            {!loadingDocs && availableDocs.length > 0 && (
              <p className="text-xs text-muted-foreground mb-2">Or link an existing document:</p>
            )}
            {!loadingDocs && availableDocs.map((doc: any) => {
              const alreadyLinked = linkedDocs.some((d) => d.id === doc.id);
              return (
                <div
                  key={doc.id}
                  className="flex items-center justify-between p-2 rounded-lg hover:bg-muted/50 border"
                >
                  <div className="flex items-center gap-2 min-w-0 flex-1">
                    <FileText className="h-4 w-4 text-muted-foreground flex-shrink-0" />
                    <span className="text-sm truncate">{doc.title}</span>
                  </div>
                  {alreadyLinked ? (
                    <Badge variant="secondary" className="text-xs flex-shrink-0">
                      Linked{(() => { const n = linkedDocs.find((d) => d.id === doc.id)?.linkedRevisionNumber; return n != null ? ` · v${n}` : ''; })()}
                    </Badge>
                  ) : (
                    <div className="ml-2 flex flex-shrink-0 items-center gap-1.5">
                      {/* Which version this issue will refer to — latest by default. */}
                      <select
                        aria-label={`Version of ${doc.title} to link`}
                        value={pickedVersion[doc.id] ?? ''}
                        onFocus={() => void loadVersions(doc.id)}
                        onMouseDown={() => void loadVersions(doc.id)}
                        onChange={(e) => setPickedVersion((prev) => ({ ...prev, [doc.id]: e.target.value }))}
                        className="h-8 rounded-md border border-border bg-background px-1.5 text-xs"
                      >
                        <option value="">Latest{docVersions[doc.id]?.length ? ` (v${docVersions[doc.id][0]})` : ''}</option>
                        {(docVersions[doc.id] ?? []).map((n) => <option key={n} value={String(n)}>v{n}</option>)}
                      </select>
                      <Button
                        variant="outline"
                        size="sm"
                        disabled={linkingDocId === doc.id}
                        onClick={() => linkDocument(doc.id, pickedVersion[doc.id] ? Number(pickedVersion[doc.id]) : null)}
                      >
                        {linkingDocId === doc.id ? <Loader2 className="h-3 w-3 animate-spin" /> : 'Link'}
                      </Button>
                    </div>
                  )}
                </div>
              );
            })}
            {!loadingDocs && availableDocs.length === 0 && (
              <p className="py-4 text-center text-sm text-muted-foreground">
                No documents yet. Create one above.
              </p>
            )}
          </div>

          <DialogFooter>
            <Button variant="outline" onClick={() => setShowDocDialog(false)}>Done</Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}

// Beads Work Tree — shows agent's decomposed tasks
function BeadsWorkTree({ owner, repo, issueNumber }: { owner: string; repo: string; issueNumber: number }) {
  const [tree, setTree] = useState<any>(null);
  const [loading, setLoading] = useState(false);
  const [expanded, setExpanded] = useState(false);  // one row ("Agent work · N tasks"); open to see them

  useEffect(() => {
    setLoading(true);
    apiFetch<any>(`/repos/${owner}/${repo}/agent/work-tree?issue_number=${issueNumber}`)
      .then((data) => { if (data.tree && data.tree.length > 0) setTree(data); })
      .catch(() => {})
      .finally(() => setLoading(false));
  }, [owner, repo, issueNumber]);

  if (loading) return (
    <SideSection icon={Bot} title="Agent work" count={<Loader2 role="img" aria-label="Loading" className="ml-auto h-3 w-3 animate-spin" />} />
  );

  if (!tree || tree.tree.length === 0) return null;

  const statusIcon = (status: string) => {
    switch (status) {
      case 'closed': return <CheckCircle className="h-3.5 w-3.5 text-green-500" />;
      case 'dev_done': return <CheckCircle className="h-3.5 w-3.5 text-violet-500" />;
      case 'in_progress': return <div className="h-3.5 w-3.5 rounded-full border-2 border-blue-500 border-t-transparent animate-spin" />;
      case 'blocked': return <AlertCircle className="h-3.5 w-3.5 text-red-500" />;
      default: return <div className="h-3.5 w-3.5 rounded-full border-2 border-gray-300" />;
    }
  };

  const renderNode = (node: any, depth: number = 0) => (
    <div key={node.id} style={{ marginLeft: depth * 16 }}>
      <div className="flex items-center gap-1.5 py-1">
        {statusIcon(node.status)}
        <span className={`text-xs ${node.status === 'closed' ? 'line-through text-muted-foreground' : 'font-medium'}`}>
          {node.title}
        </span>
        {node.assignee && (
          <span className="text-[10px] text-muted-foreground">@{node.assignee}</span>
        )}
      </div>
      {node.close_reason && (
        <p className="text-[10px] text-muted-foreground ml-5">"{node.close_reason}"</p>
      )}
      {node.children && node.children.map((child: any) => renderNode(child, depth + 1))}
    </div>
  );

  return (
    <SideSection
      icon={Bot}
      title="Agent work"
      count={`${tree.total_beads} task${tree.total_beads === 1 ? '' : 's'}`}
      action={
        <SideAction label={expanded ? 'Hide agent tasks' : 'Show agent tasks'} expanded={expanded} onClick={() => setExpanded(!expanded)}>
          {expanded ? <ChevronDown aria-hidden className="h-4 w-4" /> : <ChevronRight aria-hidden className="h-4 w-4" />}
        </SideAction>
      }
    >
      {expanded && (
        <div className="space-y-0.5">
          {tree.tree.map((node: any) => renderNode(node))}
          {tree.activity && tree.activity.length > 0 && (
            <details className="mt-2">
              <summary className="text-[10px] text-muted-foreground cursor-pointer hover:text-foreground">
                Activity ({tree.activity.length} events)
              </summary>
              <div className="mt-1 space-y-0.5 pl-2 border-l border-muted">
                {tree.activity.slice(0, 10).map((e: any, i: number) => (
                  <div key={i} className="text-[10px] text-muted-foreground">
                    <span className="font-medium">{e.actor || 'agent'}</span>
                    {' '}{e.event_type}{' '}
                    {e.bead_title && <span className="italic">{e.bead_title}</span>}
                    {e.comment && <span> — "{e.comment}"</span>}
                  </div>
                ))}
              </div>
            </details>
          )}
        </div>
      )}
    </SideSection>
  );
}

// GitHub section for issue sidebar
function GitHubSection({ owner, repo, issueNumber, issueId }: { owner: string; repo: string; issueNumber: number; issueId: string | null }) {
  // The GitHub repo this internal repo is linked to ("ghOwner/ghRepo"), resolved by the
  // backend from the workspace's GitHub App install — no browser token.
  const [ghFullName, setGhFullName] = useState<string>('');
  const [linked, setLinked] = useState(false);
  const [prs, setPrs] = useState<any[]>([]);
  const [branches, setBranches] = useState<any[]>([]);
  // Linked PRs are persisted server-side; normalized to { id, number, title, state, html_url }.
  const [linkedPRs, setLinkedPRs] = useState<any[]>([]);
  const [linkedBranch, setLinkedBranch] = useState<string>('');
  const [loadingPRs, setLoadingPRs] = useState(false);
  const [loadingBranches, setLoadingBranches] = useState(false);
  const [showPRPicker, setShowPRPicker] = useState(false);
  const [showBranchPicker, setShowBranchPicker] = useState(false);
  const [connected, setConnected] = useState(false);   // App installed for this repo's workspace
  const [linkingPRNumber, setLinkingPRNumber] = useState<number | null>(null);
  const [unlinkingPRId, setUnlinkingPRId] = useState<string | null>(null);
  const [prError, setPrError] = useState<string | null>(null);

  // Resolve install + link state from the backend (tokenless GitHub App).
  useEffect(() => {
    let cancelled = false;
    import('@/lib/github').then(({ getRepoGitHubStatus }) =>
      getRepoGitHubStatus(owner, repo)
        .then((s) => {
          if (cancelled) return;
          setConnected(s.connected);
          setLinked(s.linked);
          if (s.github_owner && s.github_repo) setGhFullName(`${s.github_owner}/${s.github_repo}`);
        })
        .catch(() => { if (!cancelled) { setConnected(false); setLinked(false); } })
    );
    return () => { cancelled = true; };
  }, [owner, repo]);

  // Normalize a LinkedPRResponse into the shape the render uses.
  const normalizePR = (p: any) => ({
    id: p.id,
    number: p.github_pr_number,
    title: p.title,
    state: p.state,
    html_url: p.github_pr_url,
    ci_status: p.ci_status,  // GitHub workflow status for the PR (from the workflow_run webhook)
  });

  // Fetch the issue's linked PRs on load.
  useEffect(() => {
    let cancelled = false;
    apiFetch<any[]>(`/repos/${owner}/${repo}/issues/${issueNumber}/prs`)
      .then((data) => {
        if (cancelled) return;
        setLinkedPRs((data || []).map(normalizePR));
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, [owner, repo, issueNumber]);

  // Link a GitHub PR (from the picker) to this issue via the backend.
  const linkPR = async (pr: any) => {
    if (!issueId) {
      setPrError('Issue is still loading; try again in a moment.');
      return;
    }
    setPrError(null);
    setLinkingPRNumber(pr.number);
    try {
      const created = await apiFetch<any>(`/repos/${owner}/${repo}/issues/${issueNumber}/prs`, {
        method: 'POST',
        body: JSON.stringify({
          issue_id: issueId,
          github_pr_number: pr.number,
          github_pr_url: pr.html_url || (ghFullName ? `https://github.com/${ghFullName}/pull/${pr.number}` : ''),
          title: pr.title,
          state: pr.state === 'closed' || pr.state === 'merged' ? pr.state : 'open',
          author: pr.author ?? null,
          branch: pr.branch ?? null,
        }),
      });
      const normalized = normalizePR(created);
      setLinkedPRs((prev) => [...prev.filter((p) => p.number !== normalized.number), normalized]);
      setShowPRPicker(false);
    } catch (err: any) {
      setPrError(err?.message || 'Failed to link pull request');
    } finally {
      setLinkingPRNumber(null);
    }
  };

  // Unlink a previously linked PR.
  const unlinkPR = async (prId: string) => {
    setPrError(null);
    setUnlinkingPRId(prId);
    try {
      await apiFetch(`/repos/${owner}/${repo}/issues/${issueNumber}/prs/${prId}`, { method: 'DELETE' });
      setLinkedPRs((prev) => prev.filter((p) => p.id !== prId));
    } catch (err: any) {
      setPrError(err?.message || 'Failed to unlink pull request');
    } finally {
      setUnlinkingPRId(null);
    }
  };

  const fetchPRs = async () => {
    if (!linked) return;
    setShowPRPicker(true);
    setLoadingPRs(true);
    try {
      const { listPRs } = await import('@/lib/github');
      const data = await listPRs(owner, repo, 'open');
      setPrs(data);
    } catch { setPrs([]); }
    finally { setLoadingPRs(false); }
  };

  const fetchBranches = async () => {
    if (!linked) return;
    setShowBranchPicker(true);
    setLoadingBranches(true);
    try {
      const { listBranches } = await import('@/lib/github');
      const data = await listBranches(owner, repo);
      setBranches(data);
    } catch { setBranches([]); }
    finally { setLoadingBranches(false); }
  };

  // App not installed for this repo's workspace → point the owner at Settings to install it.
  if (!connected) {
    return (
      <SideSection
        icon={Github}
        title="GitHub"
        hint="Install the GitHub App to link PRs and branches."
        count={<Link href="/settings" className="text-primary hover:underline dark:text-accent-foreground">Install app</Link>}
      />
    );
  }

  // App installed, but this repo isn't linked to a GitHub repo yet.
  if (!linked) {
    return (
      <SideSection
        icon={Github}
        title="GitHub"
        hint="Link this project to a GitHub repository in Settings to attach PRs and branches."
        count={<Link href="/settings" className="text-primary hover:underline dark:text-accent-foreground">Link a repository</Link>}
      />
    );
  }

  return (
    <SideSection icon={Github} title="GitHub" count={ghFullName || undefined} hint={ghFullName || undefined}>
      <div className="space-y-3">

      {/* Linked PRs */}
      <div>
        <div className="flex items-center justify-between mb-1">
          <span className="text-xs text-muted-foreground">Pull Requests</span>
          <button className="p-0.5 rounded hover:bg-muted" onClick={fetchPRs}>
            <Plus className="h-3 w-3 text-muted-foreground" />
          </button>
        </div>
        {linkedPRs.length > 0 ? (
          <div className="space-y-1">
            {linkedPRs.map((pr) => (
              <div key={pr.id ?? pr.number} className="flex items-center gap-1.5">
                <a
                  href={pr.html_url}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="flex items-center gap-1.5 text-xs hover:text-primary transition-colors min-w-0 flex-1"
                >
                  <GitBranch className="h-3 w-3 text-muted-foreground flex-shrink-0" />
                  <span className="truncate">#{pr.number} {pr.title}</span>
                  <Badge variant={pr.state === 'open' ? 'default' : 'secondary'} className="text-[9px] px-1 py-0 flex-shrink-0">{pr.state}</Badge>
                  {pr.ci_status && (
                    <Badge
                      variant="outline"
                      className="text-[9px] px-1 py-0 flex-shrink-0 capitalize"
                      title={`CI: ${pr.ci_status}`}
                      style={{
                        borderColor: pr.ci_status === 'passed' ? '#10B981' : pr.ci_status === 'failed' ? '#EF4444' : '#F59E0B',
                        color: pr.ci_status === 'passed' ? '#10B981' : pr.ci_status === 'failed' ? '#EF4444' : '#F59E0B',
                      }}
                    >
                      CI: {pr.ci_status}
                    </Badge>
                  )}
                </a>
                {pr.id && (
                  <button
                    type="button"
                    title="Unlink PR"
                    disabled={unlinkingPRId === pr.id}
                    className="p-0.5 rounded hover:bg-muted text-muted-foreground hover:text-red-600 transition-colors flex-shrink-0 disabled:opacity-50"
                    onClick={() => unlinkPR(pr.id)}
                  >
                    {unlinkingPRId === pr.id ? <Loader2 className="h-3 w-3 animate-spin" /> : <X className="h-3 w-3" />}
                  </button>
                )}
              </div>
            ))}
          </div>
        ) : (
          <p className="text-[11px] text-muted-foreground">No PRs linked</p>
        )}
        {prError && <p className="mt-1 text-[11px] text-red-600">{prError}</p>}
      </div>

      {/* Linked Branch */}
      <div>
        <div className="flex items-center justify-between mb-1">
          <span className="text-xs text-muted-foreground">Branch</span>
          <button className="p-0.5 rounded hover:bg-muted" onClick={fetchBranches}>
            <Plus className="h-3 w-3 text-muted-foreground" />
          </button>
        </div>
        {linkedBranch ? (
          <a
            href={`https://github.com/${ghFullName}/tree/${linkedBranch}`}
            target="_blank"
            rel="noopener noreferrer"
            className="flex items-center gap-1.5 text-xs hover:text-primary"
          >
            <GitBranch className="h-3 w-3 text-muted-foreground" />
            <code className="bg-muted px-1 py-0.5 rounded text-[11px]">{linkedBranch}</code>
            <ExternalLink className="h-2.5 w-2.5" />
          </a>
        ) : (
          <p className="text-[11px] text-muted-foreground">No branch linked</p>
        )}
      </div>

      {/* PR Picker Dialog */}
      {showPRPicker && (
        <Dialog open={showPRPicker} onOpenChange={setShowPRPicker}>
          <DialogContent className="max-w-lg">
            <DialogHeader>
              <DialogTitle className="text-base">Link Pull Request</DialogTitle>
              <DialogDescription>Select a PR from {ghFullName}</DialogDescription>
            </DialogHeader>
            {prError && (
              <p className="text-xs text-red-600 px-1">{prError}</p>
            )}
            <div className="overflow-y-auto space-y-1" style={{ maxHeight: '40vh' }}>
              {loadingPRs && (
                <div className="py-6 text-center"><Loader2 className="h-5 w-5 animate-spin mx-auto" /><p className="text-xs text-muted-foreground mt-1">Loading PRs...</p></div>
              )}
              {!loadingPRs && prs.map((pr) => (
                <div key={pr.number} className="flex items-center justify-between p-2 border rounded hover:bg-muted/50">
                  <div className="flex items-center gap-2 min-w-0 flex-1">
                    <GitBranch className="h-3.5 w-3.5 text-muted-foreground flex-shrink-0" />
                    <span className="text-xs text-muted-foreground">#{pr.number}</span>
                    <span className="text-sm truncate">{pr.title}</span>
                    {pr.draft && <Badge variant="outline" className="text-[9px]">Draft</Badge>}
                  </div>
                  <Button
                    variant="outline"
                    size="sm"
                    disabled={linkingPRNumber === pr.number}
                    onClick={() => linkPR(pr)}
                  >
                    {linkingPRNumber === pr.number ? <Loader2 className="h-3 w-3 animate-spin" /> : 'Link'}
                  </Button>
                </div>
              ))}
              {!loadingPRs && prs.length === 0 && (
                <p className="py-4 text-center text-xs text-muted-foreground">No open PRs found.</p>
              )}
            </div>
            <DialogFooter>
              <Button variant="outline" size="sm" onClick={() => setShowPRPicker(false)}>Cancel</Button>
            </DialogFooter>
          </DialogContent>
        </Dialog>
      )}

      {/* Branch Picker Dialog */}
      {showBranchPicker && (
        <Dialog open={showBranchPicker} onOpenChange={setShowBranchPicker}>
          <DialogContent className="max-w-md">
            <DialogHeader>
              <DialogTitle className="text-base">Link Branch</DialogTitle>
              <DialogDescription>Select a branch from {ghFullName}</DialogDescription>
            </DialogHeader>
            <div className="overflow-y-auto space-y-1" style={{ maxHeight: '40vh' }}>
              {loadingBranches && (
                <div className="py-6 text-center"><Loader2 className="h-5 w-5 animate-spin mx-auto" /><p className="text-xs text-muted-foreground mt-1">Loading branches...</p></div>
              )}
              {!loadingBranches && branches.map((b) => (
                <div key={b.name} className="flex items-center justify-between p-2 border rounded hover:bg-muted/50">
                  <div className="flex items-center gap-2">
                    <GitBranch className="h-3.5 w-3.5 text-muted-foreground" />
                    <code className="text-sm">{b.name}</code>
                    {b.protected && <Badge variant="outline" className="text-[9px]">Protected</Badge>}
                  </div>
                  <Button variant="outline" size="sm" onClick={() => {
                    setLinkedBranch(b.name);
                    setShowBranchPicker(false);
                  }}>Link</Button>
                </div>
              ))}
              {!loadingBranches && branches.length === 0 && (
                <p className="py-4 text-center text-xs text-muted-foreground">No branches found.</p>
              )}
            </div>
            <DialogFooter>
              <Button variant="outline" size="sm" onClick={() => setShowBranchPicker(false)}>Cancel</Button>
            </DialogFooter>
          </DialogContent>
        </Dialog>
      )}
      </div>
    </SideSection>
  );
}

// Linked commits sidebar — read-only list of commits attached to this issue (agents link
// them via MCP; humans can unlink). Independent of the GitHub App: commits are linked
// through the backend regardless of whether a GitHub App is installed.
function LinkedCommitsSection({ owner, repo, issueNumber }: { owner: string; repo: string; issueNumber: number }) {
  const [commits, setCommits] = useState<any[]>([]);
  const [unlinkingId, setUnlinkingId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    apiFetch<any[]>(`/repos/${owner}/${repo}/issues/${issueNumber}/commits`)
      .then((data) => { if (!cancelled) setCommits(data || []); })
      .catch(() => {});
    return () => { cancelled = true; };
  }, [owner, repo, issueNumber]);

  const unlink = async (id: string) => {
    setError(null);
    setUnlinkingId(id);
    try {
      await apiFetch(`/repos/${owner}/${repo}/issues/${issueNumber}/commits/${id}`, { method: 'DELETE' });
      setCommits((prev) => prev.filter((c) => c.id !== id));
    } catch (err: any) {
      setError(err?.message || 'Failed to unlink commit');
    } finally {
      setUnlinkingId(null);
    }
  };

  // Empty state: keep the field visible so the capability is discoverable and users
  // learn how linking happens (a commit referencing this issue attaches automatically).
  if (commits.length === 0) {
    return (
      <SideSection
        icon={GitCommit}
        title="Commits"
        count={0}
        hint={`No linked commits yet. A commit whose message references this issue — ${owner}/${repo}#${issueNumber} or #${issueNumber} — links here automatically.`}
      />
    );
  }

  return (
    <SideSection icon={GitCommit} title="Commits" count={commits.length}>
      <div className="space-y-1">
        {commits.map((c) => {
          const shortSha = String(c.commit_sha || '').slice(0, 8);
          const firstLine = String(c.message || '').split('\n')[0];
          return (
            <div key={c.id ?? c.commit_sha} className="flex items-center gap-1.5">
              {c.commit_url ? (
                <a
                  href={c.commit_url}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="flex items-center gap-1.5 text-xs hover:text-primary transition-colors min-w-0 flex-1"
                >
                  <GitCommit className="h-3 w-3 text-muted-foreground flex-shrink-0" />
                  <code className="bg-muted px-1 py-0.5 rounded text-[11px] flex-shrink-0">{shortSha}</code>
                  {firstLine && <span className="truncate">{firstLine}</span>}
                  <ExternalLink className="h-2.5 w-2.5 flex-shrink-0" />
                </a>
              ) : (
                <span className="flex items-center gap-1.5 text-xs min-w-0 flex-1">
                  <GitCommit className="h-3 w-3 text-muted-foreground flex-shrink-0" />
                  <code className="bg-muted px-1 py-0.5 rounded text-[11px] flex-shrink-0">{shortSha}</code>
                  {firstLine && <span className="truncate">{firstLine}</span>}
                </span>
              )}
              {c.id && (
                <button
                  type="button"
                  title="Unlink commit"
                  disabled={unlinkingId === c.id}
                  className="p-0.5 rounded hover:bg-muted text-muted-foreground hover:text-red-600 transition-colors flex-shrink-0 disabled:opacity-50"
                  onClick={() => unlink(c.id)}
                >
                  {unlinkingId === c.id ? <Loader2 className="h-3 w-3 animate-spin" /> : <X className="h-3 w-3" />}
                </button>
              )}
            </div>
          );
        })}
      </div>
      {error && <p className="mt-1 text-[11px] text-red-600">{error}</p>}
    </SideSection>
  );
}

// Linked pull requests sidebar — the PR-level analogue of LinkedCommitsSection.
// Lists PRs attached to this issue (explicitly linked, or auto-linked by the GitHub
// webhook from #refs), with state badge + unlink. Hidden when there are none.
function LinkedPRsSection({ owner, repo, issueNumber }: { owner: string; repo: string; issueNumber: number }) {
  const [prs, setPrs] = useState<any[]>([]);
  const [unlinkingId, setUnlinkingId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    apiFetch<any[]>(`/repos/${owner}/${repo}/issues/${issueNumber}/prs`)
      .then((data) => { if (!cancelled) setPrs(data || []); })
      .catch(() => {});
    return () => { cancelled = true; };
  }, [owner, repo, issueNumber]);

  const unlink = async (id: string) => {
    setError(null);
    setUnlinkingId(id);
    try {
      await apiFetch(`/repos/${owner}/${repo}/issues/${issueNumber}/prs/${id}`, { method: 'DELETE' });
      setPrs((prev) => prev.filter((p) => p.id !== id));
    } catch (err: any) {
      setError(err?.message || 'Failed to unlink pull request');
    } finally {
      setUnlinkingId(null);
    }
  };

  // Empty state: keep the field visible (see LinkedCommitsSection).
  if (prs.length === 0) {
    return (
      <SideSection
        icon={GitPullRequest}
        title="Pull requests"
        count={0}
        hint={`No linked pull requests yet. A PR whose title or body references this issue — ${owner}/${repo}#${issueNumber} or #${issueNumber} — links here automatically.`}
      />
    );
  }

  const stateColor = (s: string) =>
    s === 'merged' ? 'text-purple-600' : s === 'closed' ? 'text-red-600' : 'text-green-600';

  return (
    <SideSection icon={GitPullRequest} title="Pull requests" count={prs.length}>
      <div className="space-y-1">
        {prs.map((p) => {
          const label = `#${p.github_pr_number}`;
          const inner = (
            <>
              <GitPullRequest className={`h-3 w-3 flex-shrink-0 ${stateColor(p.state)}`} />
              <code className="bg-muted px-1 py-0.5 rounded text-[11px] flex-shrink-0">{label}</code>
              {p.title && <span className="truncate">{p.title}</span>}
              {p.spec_revision_number != null && (
                <span
                  title={p.spec_is_stale
                    ? 'The linked spec has advanced past the revision this PR was built against'
                    : 'Spec revision this PR was built against'}
                  className={`ml-1 flex-shrink-0 rounded px-1 py-0.5 text-[10px] ${
                    p.spec_is_stale
                      ? 'bg-amber-100 text-amber-800 dark:bg-amber-950 dark:text-amber-300'
                      : 'bg-muted text-muted-foreground'
                  }`}
                >
                  spec v{p.spec_revision_number}{p.spec_is_stale ? ' · stale' : ''}
                </span>
              )}
            </>
          );
          return (
            <div key={p.id ?? p.github_pr_number} className="flex items-center gap-1.5">
              {p.github_pr_url ? (
                <a
                  href={p.github_pr_url}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="flex items-center gap-1.5 text-xs hover:text-primary transition-colors min-w-0 flex-1"
                >
                  {inner}
                  <ExternalLink className="h-2.5 w-2.5 flex-shrink-0" />
                </a>
              ) : (
                <span className="flex items-center gap-1.5 text-xs min-w-0 flex-1">{inner}</span>
              )}
              {p.id && (
                <button
                  type="button"
                  title="Unlink pull request"
                  disabled={unlinkingId === p.id}
                  className="p-0.5 rounded hover:bg-muted text-muted-foreground hover:text-red-600 transition-colors flex-shrink-0 disabled:opacity-50"
                  onClick={() => unlink(p.id)}
                >
                  {unlinkingId === p.id ? <Loader2 className="h-3 w-3 animate-spin" /> : <X className="h-3 w-3" />}
                </button>
              )}
            </div>
          );
        })}
      </div>
      {error && <p className="mt-1 text-[11px] text-red-600">{error}</p>}
    </SideSection>
  );
}

// Small settings gear icon used throughout the sidebar
function Settings2Icon() {
  return (
    <svg
      xmlns="http://www.w3.org/2000/svg"
      width="14"
      height="14"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
      className="text-muted-foreground"
    >
      <path d="M12.22 2h-.44a2 2 0 0 0-2 2v.18a2 2 0 0 1-1 1.73l-.43.25a2 2 0 0 1-2 0l-.15-.08a2 2 0 0 0-2.73.73l-.22.38a2 2 0 0 0 .73 2.73l.15.1a2 2 0 0 1 1 1.72v.51a2 2 0 0 1-1 1.74l-.15.09a2 2 0 0 0-.73 2.73l.22.38a2 2 0 0 0 2.73.73l.15-.08a2 2 0 0 1 2 0l.43.25a2 2 0 0 1 1 1.73V20a2 2 0 0 0 2 2h.44a2 2 0 0 0 2-2v-.18a2 2 0 0 1 1-1.73l.43-.25a2 2 0 0 1 2 0l.15.08a2 2 0 0 0 2.73-.73l.22-.39a2 2 0 0 0-.73-2.73l-.15-.08a2 2 0 0 1-1-1.74v-.5a2 2 0 0 1 1-1.74l.15-.09a2 2 0 0 0 .73-2.73l-.22-.38a2 2 0 0 0-2.73-.73l-.15.08a2 2 0 0 1-2 0l-.43-.25a2 2 0 0 1-1-1.73V4a2 2 0 0 0-2-2z" />
      <circle cx="12" cy="12" r="3" />
    </svg>
  );
}
