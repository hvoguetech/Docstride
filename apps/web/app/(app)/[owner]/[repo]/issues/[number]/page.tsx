'use client';
import { formatDate, formatDateTime } from '@/lib/format-date';
import { toast } from 'sonner';

import { useState, useEffect, useMemo } from 'react';
import { useParams } from 'next/navigation';
import { apiFetch, API_URL, getToken } from '@/lib/use-api';
import { renderMarkdown } from '@/lib/markdown';
import { Breadcrumb } from '@/components/navigation/breadcrumb';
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
import { RichTextEditor } from '@/components/rich-text-editor';
import { IssueFoldersSection } from './issue-folders-section';
import { IssueLinksSection } from './issue-links-section';
import { IssueFilesSection } from './issue-files-section';
import { WorkCard, AddressedMark, type AgentActivity, type AgentLane, type JournalComment } from './agent-journal';
import { TeamCard } from './team-card';
import { LifecycleSection } from './lifecycle-section';
import { WhatsChangedBanner } from './whats-changed-banner';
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
import Link from 'next/link';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
import { Loader2, Lock, Search, Upload, ExternalLink, GitBranch, GitCommit, GitPullRequest, Shield, Bot } from 'lucide-react';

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
}

interface TimelineEvent {
  id: string;
  // 'comment', or any server event_type from the audit log (created/closed/reopened/
  // assigned/labeled/priority_changed/milestoned/title_changed/body_changed/...).
  type: string;
  user: UserData;
  body?: string;
  assignee?: UserData;
  labels?: LabelData[];
  milestone?: string;
  oldPriority?: Priority;
  newPriority?: Priority;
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
  createdAt: string;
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

function PriorityBadge({ priority }: { priority: Priority }) {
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

  const { label, className, icon } = config[priority];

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
  priority: Priority;
  author: { id?: string; username: string; avatarUrl: string | null };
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

export default function IssuePage() {
  const params = useParams<{ owner: string; repo: string; number: string }>();
  const owner = params.owner;
  const repo = params.repo;
  const number = params.number;
  const issueNumber = parseInt(number);
  const [apiIssue, setApiIssue] = useState<IssueData | null>(null);
  const [issueId, setIssueId] = useState<string | null>(null);
  const [notFound, setNotFound] = useState(false);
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
          priority: data.priority as Priority,
          labels: (data.labels || []).map((l: any) => ({ id: l.id, name: l.name, color: l.color, description: l.description || '' })),
          assignees: (data.assignees || []).map((a: any) => ({ id: a.id, username: a.username, avatarUrl: a.avatar_url })),
          author: data.author
            ? { id: data.author.id, username: data.author.username, avatarUrl: data.author.avatar_url ?? null }
            : { username: 'unknown', avatarUrl: null },
          createdAt: data.created_at,
        });
        setBodyAttachments(data.attachments || []);
        setAgentActivity(data.agent_activity || null);
        setAgentLanes(data.agent_lanes || []);
        setSubtaskRollup(data.subtasks || null);
        setMilestoneId(data.milestone_id || null);
        setMilestoneTitle(data.milestone ? data.milestone.title : null);
        setReleaseId(data.release_id || null);
        setIssueId(data.id || null);
        setNotFound(false);
      })
      .catch(() => setNotFound(true)); // issue list is real; a failed fetch means it doesn't exist
  }, [owner, repo, issueNumber]);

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
  const [title, setTitle] = useState('');
  const [body, setBody] = useState('');
  const [isEditingTitle, setIsEditingTitle] = useState(false);
  const [isEditingBody, setIsEditingBody] = useState(false);
  const [editTitle, setEditTitle] = useState(title);
  const [editBody, setEditBody] = useState(body);
  const [commentText, setCommentText] = useState('');
  const [commentAttachments, setCommentAttachments] = useState<UploadedAttachment[]>([]);
  // Description attachments: those already on the issue body, plus new ones picked while editing.
  const [bodyAttachments, setBodyAttachments] = useState<any[]>([]);
  // Agent work journal: latest agent progress, subtask rollup, and a tick to refetch the journal.
  const [agentActivity, setAgentActivity] = useState<AgentActivity | null>(null);
  const [agentLanes, setAgentLanes] = useState<AgentLane[]>([]);
  const [subtaskRollup, setSubtaskRollup] = useState<{ total: number; done: number; open: number } | null>(null);
  const [journalTick, setJournalTick] = useState(0);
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
      setTitle(apiIssue.title);
      setBody(apiIssue.body);
      setEditTitle(apiIssue.title);
      setEditBody(apiIssue.body);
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
    apiFetch<{ id: string; username: string; avatar_url: string | null }[]>(
      `/repos/${owner}/${repo}/members`
    )
      .then((members) => {
        if (cancelled || !Array.isArray(members)) return;
        setAvailableAssignees((prev) => {
          const byId = new Map<string, UserData>();
          for (const u of prev) if (u.id) byId.set(u.id, u);
          for (const m of members) {
            byId.set(m.id, { id: m.id, username: m.username, avatarUrl: m.avatar_url });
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
        ? apiFetch<{ entries: any[] }>(`/repos/${owner}/${repo}/tasks/activity?bead_id=${apiIssue.id}`).catch(() => ({ entries: [] as any[] }))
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
      };
      const activityEvents: TimelineEvent[] = ((act && act.entries) || []).map((e: any, i: number) => {
        const base = LABELS[e.event_type] || String(e.event_type).replace(/_/g, ' ');
        // PR/commit links render as a clickable ref instead of dumping the raw URL/sha
        // into the summary text.
        const isPrLink = e.event_type === 'pr_linked';
        const isCommitLink = e.event_type === 'commit_linked';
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
          summary: suppressExtra ? base : base + extra,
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
      setTimeline(
        [...commentEvents, ...activityEvents].sort(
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
      .then((d) => { setAgentActivity(d.agent_activity || null); setAgentLanes(d.agent_lanes || []); setSubtaskRollup(d.subtasks || null); })
      .catch(() => {});
  };

  const commentCount = timeline.filter((e) => e.type === 'comment').length;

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
      await apiFetch(`/repos/${owner}/${repo}/issues/${issueNumber}`, {
        method: 'PATCH',
        body: JSON.stringify(payload),
      });
    } catch (err: any) {
      revert();
      setFieldError(err?.message || 'Failed to save changes');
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
      () => { setBody(prev); setEditBody(prev); setBodyAttachments(prevAttachments); setEditBodyAttachments(added); },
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

    // Optimistic UI update
    setIssueState(newState);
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
      await apiFetch(`/repos/${owner}/${repo}/issues/${issueNumber}`, {
        method: 'PATCH',
        body: JSON.stringify({ state: newState }),
      });
    } catch (err: any) {
      setIssueState(prevState);
      setTimeline((prev) => prev.filter((e) => e.id !== event.id));
      setStateError(parseStateError(err, newState));
    }
  };

  // Assign / clear the issue's milestone (persists via PATCH milestone_id)
  const handleSetMilestone = async (mid: string | null) => {
    const prevId = milestoneId;
    const prevTitle = milestoneTitle;
    setMilestoneId(mid);
    setMilestoneTitle(mid ? (milestones.find((m) => m.id === mid)?.title ?? null) : null);
    try {
      await apiFetch(`/repos/${owner}/${repo}/issues/${issueNumber}`, {
        method: 'PATCH',
        body: JSON.stringify({ milestone_id: mid }),
      });
    } catch {
      setMilestoneId(prevId);
      setMilestoneTitle(prevTitle);
      toast.error('Failed to update milestone');
    }
  };

  // Add comment — POST to the comments endpoint, then reconcile from the server.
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

  // Toggle assignee — persists the full desired id list via PATCH {assignee_ids}
  const toggleAssignee = async (user: UserData) => {
    const prev = assignees;
    const next = prev.some((a) => a.username === user.username)
      ? prev.filter((a) => a.username !== user.username)
      : [...prev, user];
    const assigneeIds = next.map((a) => a.id).filter((id): id is string => !!id);
    await patchIssue(
      { assignee_ids: assigneeIds },
      () => setAssignees(next),
      () => setAssignees(prev),
    );
  };

  const breadcrumbs = [
    { title: 'Projects', href: '/repositories' },
    { title: owner, href: `/${owner}` },
    { title: repo, href: `/${owner}/${repo}` },
    { title: 'Issues', href: `/${owner}/${repo}/issues` },
    { title: `#${number}`, isCurrentPage: true },
  ];

  // No mock fallback: if the issue couldn't be loaded, show a not-found state.
  if (notFound && !apiIssue) {
    return (
      <div className="space-y-6">
        <Breadcrumb items={breadcrumbs} />
        <div className="flex flex-col items-center justify-center py-24 text-center">
          <h2 className="text-lg font-semibold mb-1">Issue not found</h2>
          <p className="text-sm text-muted-foreground mb-4">Issue #{number} doesn&apos;t exist or was removed.</p>
          <Link href={`/${owner}/${repo}/issues`} className="text-sm rounded-md border px-3 py-1.5 hover:bg-muted transition-colors">
            Back to Issues
          </Link>
        </div>
      </div>
    );
  }

  // Still fetching the real issue — show a loading state, never fabricated data.
  if (!issue) {
    return (
      <div className="space-y-6">
        <div className="container mx-auto px-4 py-4">
          <Breadcrumb items={breadcrumbs} />
        </div>
        <div className="flex flex-col items-center justify-center py-24 text-center">
          <Loader2 className="h-6 w-6 animate-spin text-muted-foreground mb-3" />
          <p className="text-sm text-muted-foreground">Loading issue #{number}…</p>
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <div className="container mx-auto px-4 py-4">
        <Breadcrumb items={breadcrumbs} />
      </div>

      <div className="container mx-auto px-4 py-6 space-y-6">
        {/* Issue header */}
        <div className="space-y-3">
          {/* Title */}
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
            <div className="flex items-start justify-between gap-4">
              <div className="flex items-baseline gap-2 flex-wrap">
                <h1 className="t-h1">{title}</h1>
                <span className="text-2xl text-muted-foreground font-light">#{issueNumber}</span>
              </div>
              <Button
                variant="outline"
                size="sm"
                className="flex-shrink-0"
                onClick={() => {
                  setEditTitle(title);
                  setIsEditingTitle(true);
                }}
              >
                <Edit3 className="h-4 w-4 mr-1.5" />
                Edit
              </Button>
            </div>
          )}

          {/* Meta line */}
          <div className="flex items-center gap-3 flex-wrap">
            {/* The redesigned page (docs/issue-details-redesign.md) lives beside this one for comparison. */}
            <Link href={`/${owner}/${repo}/issues/${issueNumber}/v2`} className="order-last ml-auto text-[12px] text-muted-foreground underline hover:text-foreground">
              Try the new issue page
            </Link>
            <IssueTypeBadge type={issue?.type} className="px-2 py-1 text-xs" />
            <span
              className={`inline-flex items-center gap-1.5 px-3 py-1 rounded-full text-sm font-medium ${
                issueState === 'open'
                  ? 'bg-green-100 text-green-800'
                  : 'bg-purple-100 text-purple-800'
              }`}
            >
              {issueState === 'open' ? (
                <AlertCircle className="h-4 w-4" />
              ) : (
                <CheckCircle className="h-4 w-4" />
              )}
              {issueState === 'open' ? 'Open' : 'Closed'}
            </span>
            <span className="text-sm text-muted-foreground">
              <strong>{issue.author.username}</strong> opened this issue{' '}
              {relativeTime(issue.createdAt)}
            </span>
            <span className="text-sm text-muted-foreground">
              - {commentCount} comment{commentCount !== 1 ? 's' : ''}
            </span>
          </div>

          {fieldError && (
            <div className="flex items-start gap-2 p-3 border rounded-lg bg-red-50/50 text-sm text-red-800">
              <AlertCircle className="h-4 w-4 mt-0.5 flex-shrink-0 text-red-500" />
              <span className="min-w-0">{fieldError}</span>
            </div>
          )}

          {/* What changed since this viewer last looked (or the latest changes on a first visit). */}
          <WhatsChangedBanner
            viewPath={`/repos/${owner}/${repo}/issues/${issueNumber}/view`}
            storageKey={`${owner}/${repo}#${issueNumber}`}
            events={timeline}
            staleDocs={linkedDocs.filter((d) => d.linkIsStale)}
            onUpdateDoc={(docId, n) => void linkDocument(docId, n)}
          />

          <Separator />
        </div>

        {/* Content grid */}
        <div className="grid gap-8 lg:grid-cols-[1fr_280px]">
          {/* Main content */}
          <div className="space-y-4 min-w-0">
            {/* Several agents on one parent: the team comes first (agent-readiness M5). */}
            {subtaskRollup && subtaskRollup.total > 0 && (
              <TeamCard owner={owner} repo={repo} issueNumber={issueNumber} />
            )}

            {/* Work: who's on it, the plan, questions both ways, and the progress log — one card.
                On a parent coordinated through subtasks it shrinks to one line until used. */}
            <WorkCard key={`work-${journalTick}`} owner={owner} repo={repo} issueNumber={issueNumber}
              activity={agentActivity} lanes={agentLanes} progress={progressItems} stepComments={stepComments} onChanged={refreshJournal}
              compactWhenEmpty={!!subtaskRollup && subtaskRollup.total > 0} />

            {/* Issue files with versions, and what each PR / hand-off was built from. */}
            <IssueFilesSection owner={owner} repo={repo} issueNumber={issueNumber} />

            {/* Issue body */}
            <div className="relative">
              {/* Connector line */}
              <div className="absolute left-5 top-12 bottom-0 w-px bg-border" />

              <Card className="relative">
                <CardHeader className="pb-3">
                  <div className="flex items-center justify-between">
                    <div className="flex items-center gap-3">
                      <Avatar className="h-8 w-8">
                        <AvatarFallback className="text-sm">
                          {issue.author.username.charAt(0).toUpperCase()}
                        </AvatarFallback>
                      </Avatar>
                      <div className="flex items-center gap-2 text-sm">
                        <span className="font-semibold">{issue.author.username}</span>
                        <span className="text-muted-foreground">
                          commented {relativeTime(issue.createdAt)}
                        </span>
                      </div>
                    </div>
                    {!isEditingBody && (
                      <DropdownMenu>
                        <DropdownMenuTrigger className="p-1 rounded hover:bg-muted transition-colors">
                          <MoreHorizontal className="h-4 w-4 text-muted-foreground" />
                        </DropdownMenuTrigger>
                        <DropdownMenuContent align="end">
                          <DropdownMenuItem
                            className="cursor-pointer"
                            onClick={() => {
                              setEditBody(body);
                              setIsEditingBody(true);
                            }}
                          >
                            <Pencil className="h-4 w-4 mr-2" />
                            Edit
                          </DropdownMenuItem>
                        </DropdownMenuContent>
                      </DropdownMenu>
                    )}
                  </div>
                </CardHeader>
                <CardContent>
                  {isEditingBody ? (
                    <div className="space-y-3">
                      <RichTextEditor
                        value={editBody}
                        onChange={setEditBody}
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
                  ) : (
                    <div
                      className="prose prose-sm max-w-none text-foreground"
                      dangerouslySetInnerHTML={{ __html: renderMarkdown(body) }}
                    />
                  )}
                  {!isEditingBody && <AttachmentList attachments={bodyAttachments} />}
                </CardContent>
              </Card>
            </div>

            {/* Timeline */}
            <div className="space-y-0">
              {timelineView.map((item) => ((event: TimelineEvent) => (
                <div key={event.id} className="relative">
                  {/* Connector line */}
                  <div className="absolute left-5 top-0 bottom-0 w-px bg-border" />

                  {event.type === 'comment' ? (
                    <Card className="relative ml-0 mb-4">
                      <CardHeader className="pb-3">
                        <div className="flex items-center gap-3">
                          <Avatar className="h-8 w-8">
                            <AvatarFallback className="text-sm">
                              {event.user.username.charAt(0).toUpperCase()}
                            </AvatarFallback>
                          </Avatar>
                          <div className="flex items-center gap-2 text-sm">
                            <span className="font-semibold">{event.user.username}</span>
                            <span className="text-muted-foreground">
                              commented {relativeTime(event.createdAt)}
                            </span>
                            {event.addressedAt && <AddressedMark by={event.addressedById ? usernameForId(event.addressedById) : null} />}
                          </div>
                        </div>
                      </CardHeader>
                      <CardContent>
                        <div
                          className="prose prose-sm max-w-none text-foreground"
                          dangerouslySetInnerHTML={{ __html: renderMarkdown(event.body || '') }}
                        />
                        <AttachmentList attachments={event.attachments as any} />
                      </CardContent>
                    </Card>
                  ) : (
                    <div className="flex items-center gap-3 py-3 pl-2 text-sm text-muted-foreground relative">
                      <div className="h-8 w-8 rounded-full bg-muted flex items-center justify-center flex-shrink-0 z-10">
                        {event.type === 'assigned' && <UserPlus className="h-3.5 w-3.5" />}
                        {event.type === 'unassigned' && <User className="h-3.5 w-3.5" />}
                        {event.type === 'labeled' && <Tag className="h-3.5 w-3.5" />}
                        {event.type === 'unlabeled' && <Tag className="h-3.5 w-3.5" />}
                        {event.type === 'closed' && <XCircle className="h-3.5 w-3.5 text-purple-600" />}
                        {event.type === 'reopened' && <RotateCcw className="h-3.5 w-3.5 text-green-600" />}
                        {event.type === 'milestoned' && <Calendar className="h-3.5 w-3.5" />}
                        {event.type === 'priority_changed' && <Flag className="h-3.5 w-3.5" />}
                        {event.type === 'pr_linked' && <GitPullRequest className="h-3.5 w-3.5 text-blue-600" />}
                        {event.type === 'commit_linked' && <GitCommit className="h-3.5 w-3.5 text-amber-600" />}
                        {(event.type === 'run_started' || event.type === 'run_completed') && <Bot className="h-3.5 w-3.5 text-indigo-600" />}
                      </div>
                      <div className="flex-1 flex items-center gap-1 flex-wrap">
                        <strong className="text-foreground">{event.user.username}</strong>
                        {(event.actorType === 'agent' || event.actorType === 'api_key') && (
                          <span className="inline-flex items-center gap-0.5 rounded bg-indigo-50 px-1 text-[10px] text-indigo-700 dark:bg-indigo-950/40 dark:text-indigo-300"
                            title={event.actorType === 'api_key' ? 'Made with an API key' : 'Made by an agent'}>
                            <Bot className="h-3 w-3" />{event.actorType === 'api_key' ? 'API key' : 'agent'}
                          </span>
                        )}
                        {event.summary && <span className={event.undoneAt ? 'line-through' : undefined}>{event.summary}</span>}
                        {event.undoneAt && <span className="text-xs">(undone)</span>}
                        {!event.summary && event.type === 'assigned' && event.assignee && (
                          <>
                            <span>assigned</span>
                            <strong className="text-foreground">{event.assignee.username}</strong>
                          </>
                        )}
                        {event.type === 'labeled' && event.labels && (
                          <>
                            <span>added</span>
                            {event.labels.map((l) => (
                              <Badge
                                key={l.name}
                                variant="outline"
                                className="text-[11px] px-1.5 py-0"
                                style={{
                                  backgroundColor: `${l.color}18`,
                                  borderColor: l.color,
                                  color: l.color,
                                }}
                              >
                                {l.name}
                              </Badge>
                            ))}
                            <span>label</span>
                          </>
                        )}
                        {event.type === 'milestoned' && (
                          <>
                            <span>added this to the</span>
                            <strong className="text-foreground">{event.milestone}</strong>
                            <span>milestone</span>
                          </>
                        )}
                        {event.type === 'priority_changed' && (
                          <>
                            <span>changed priority from</span>
                            <PriorityBadge priority={event.oldPriority!} />
                            <span>to</span>
                            <PriorityBadge priority={event.newPriority!} />
                          </>
                        )}
                        {!event.summary && event.type === 'closed' && <span>closed this issue</span>}
                        {!event.summary && event.type === 'reopened' && <span>reopened this issue</span>}
                        {event.type === 'pr_linked' && event.linkUrl && (
                          <a
                            href={event.linkUrl}
                            target="_blank"
                            rel="noopener noreferrer"
                            className="text-primary hover:underline inline-flex items-center gap-1"
                          >
                            {event.linkRef}
                            <ExternalLink className="h-3 w-3" />
                          </a>
                        )}
                        {event.type === 'commit_linked' && event.linkRef && (
                          <code className="bg-muted px-1 py-0.5 rounded text-[11px]">{event.linkRef}</code>
                        )}
                        {(event.type === 'run_started' || event.type === 'run_completed') && event.runId && (
                          <code className="text-[11px]" title={`Agent run ${event.runId}`}>{event.runId.slice(0, 8)}</code>
                        )}
                      </div>
                      <span className="text-xs flex-shrink-0">{relativeTime(event.createdAt)}</span>
                    </div>
                  )}
                </div>
              ))(item.event))}
            </div>

            {/* Add comment */}
            <div className="relative">
              <div className="absolute left-5 top-0 h-4 w-px bg-border" />
            </div>

            <Card>
              <CardHeader className="pb-3">
                <div className="flex items-center gap-3">
                  <Avatar className="h-8 w-8">
                    <AvatarFallback className="text-sm">Y</AvatarFallback>
                  </Avatar>
                  <span className="text-sm font-medium">Add a comment</span>
                </div>
              </CardHeader>
              <CardContent>
                <div className="space-y-3">
                  <RichTextEditor
                    value={commentText}
                    onChange={setCommentText}
                    minHeight="min-h-[120px]"
                    className="rounded-md border"
                  />

                  <p className="text-xs text-muted-foreground">
                    Rich text — headings, lists, bold, code. Type @username to mention someone.
                  </p>

                  <AttachmentUploader
                    owner={owner}
                    repo={repo}
                    issueNumber={Number(issueNumber)}
                    value={commentAttachments}
                    onChange={setCommentAttachments}
                  />

                  {stateError && (
                    <div className="flex items-start gap-2 p-3 border rounded-lg bg-red-50/50 text-sm text-red-800">
                      <AlertCircle className="h-4 w-4 mt-0.5 flex-shrink-0 text-red-500" />
                      <span className="min-w-0">{stateError}</span>
                    </div>
                  )}

                  <div className="flex items-center justify-between">
                    <div>
                      {issueState === 'open' ? (
                        <Button
                          variant="outline"
                          size="sm"
                          onClick={toggleIssueState}
                          disabled={checkingGates}
                          className="text-purple-700 border-purple-200 hover:bg-purple-50"
                        >
                          {checkingGates ? (
                            <Loader2 className="h-4 w-4 mr-1.5 animate-spin" />
                          ) : (
                            <CheckCircle className="h-4 w-4 mr-1.5" />
                          )}
                          Close issue
                        </Button>
                      ) : (
                        <Button
                          variant="outline"
                          size="sm"
                          onClick={toggleIssueState}
                          disabled={checkingGates}
                          className="text-green-700 border-green-200 hover:bg-green-50"
                        >
                          {checkingGates ? (
                            <Loader2 className="h-4 w-4 mr-1.5 animate-spin" />
                          ) : (
                            <AlertCircle className="h-4 w-4 mr-1.5" />
                          )}
                          Reopen issue
                        </Button>
                      )}
                    </div>
                    <Button
                      size="sm"
                      disabled={!commentText.trim()}
                      onClick={addComment}
                    >
                      <MessageSquare className="h-4 w-4 mr-1.5" />
                      Comment
                    </Button>
                  </div>
                </div>
              </CardContent>
            </Card>
          </div>

          {/* Sidebar */}
          <div className="space-y-1">
            {/* Assignees */}
            <div className="py-4 border-b">
              <div className="flex items-center justify-between mb-2">
                <h3 className="text-xs font-semibold text-muted-foreground uppercase tracking-wide">
                  Assignees
                </h3>
                <DropdownMenu>
                  <DropdownMenuTrigger className="p-1 rounded hover:bg-muted transition-colors">
                    <Settings2Icon />
                  </DropdownMenuTrigger>
                  <DropdownMenuContent align="end">
                    {availableAssignees.length === 0 && (
                      <DropdownMenuItem className="text-muted-foreground opacity-60">
                        No assignable users
                      </DropdownMenuItem>
                    )}
                    {availableAssignees.map((a) => (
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
                  </DropdownMenuContent>
                </DropdownMenu>
              </div>
              {assignees.length > 0 ? (
                <div className="space-y-2">
                  {assignees.map((a) => (
                    <div key={a.username} className="flex items-center gap-2">
                      <Avatar className="h-6 w-6">
                        <AvatarFallback className="text-xs">
                          {a.username.charAt(0).toUpperCase()}
                        </AvatarFallback>
                      </Avatar>
                      <span className="text-sm font-medium">{a.username}</span>
                    </div>
                  ))}
                </div>
              ) : (
                <p className="text-sm text-muted-foreground">
                  No one -- <button className="text-primary hover:underline">assign yourself</button>
                </p>
              )}
            </div>

            {/* Labels */}
            <div className="py-4 border-b">
              <div className="flex items-center justify-between mb-2">
                <h3 className="text-xs font-semibold text-muted-foreground uppercase tracking-wide">
                  Labels
                </h3>
                <DropdownMenu>
                  <DropdownMenuTrigger className="p-1 rounded hover:bg-muted transition-colors">
                    <Settings2Icon />
                  </DropdownMenuTrigger>
                  <DropdownMenuContent align="end">
                    {availableLabels.length === 0 && (
                      <DropdownMenuItem className="text-muted-foreground opacity-60">
                        No labels in this repo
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
                  </DropdownMenuContent>
                </DropdownMenu>
              </div>
              {labels.length > 0 ? (
                <div className="flex flex-wrap gap-1">
                  {labels.map((l) => (
                    <Badge
                      key={l.name}
                      variant="outline"
                      className="text-[11px]"
                      style={{
                        backgroundColor: `${l.color}18`,
                        borderColor: l.color,
                        color: l.color,
                      }}
                    >
                      {l.name}
                    </Badge>
                  ))}
                </div>
              ) : (
                <p className="text-sm text-muted-foreground">None yet</p>
              )}
            </div>

            {/* Priority */}
            <div className="py-4 border-b">
              <div className="flex items-center justify-between mb-2">
                <h3 className="text-xs font-semibold text-muted-foreground uppercase tracking-wide">
                  Priority
                </h3>
                <DropdownMenu>
                  <DropdownMenuTrigger className="p-1 rounded hover:bg-muted transition-colors">
                    <Settings2Icon />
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
              </div>
              <PriorityBadge priority={priority} />
            </div>

            {/* Milestone */}
            <div className="py-4 border-b">
              <div className="flex items-center justify-between mb-2">
                <h3 className="text-xs font-semibold text-muted-foreground uppercase tracking-wide">
                  Milestone
                </h3>
                <DropdownMenu>
                  <DropdownMenuTrigger className="p-1 rounded hover:bg-muted transition-colors">
                    <Settings2Icon />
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
              </div>
              {milestoneTitle ? (
                <div className="space-y-1">
                  <p className="text-sm font-medium">{milestoneTitle}</p>
                  {(() => {
                    const due = milestones.find((m) => m.id === milestoneId)?.due_date;
                    return due ? (
                      <p className="text-xs text-muted-foreground">Due {formatDate(due)}</p>
                    ) : null;
                  })()}
                </div>
              ) : (
                <p className="text-sm text-muted-foreground">No milestone</p>
              )}
            </div>

            {/* Release */}
            <div className="py-4 border-b">
              <div className="flex items-center justify-between mb-2">
                <h3 className="text-xs font-semibold text-muted-foreground uppercase tracking-wide">
                  Release
                </h3>
                <DropdownMenu>
                  <DropdownMenuTrigger className="p-1 rounded hover:bg-muted transition-colors">
                    <Settings2Icon />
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
              </div>
              {(() => {
                const rel = availableReleases.find((r) => r.id === releaseId);
                return rel ? (
                  <div className="flex items-center gap-2">
                    <Package className="h-4 w-4 text-muted-foreground" />
                    <span className="text-sm">{rel.name}</span>
                  </div>
                ) : (
                  <p className="text-sm text-muted-foreground">No release</p>
                );
              })()}
            </div>

            {/* Groups */}
            <div className="py-4 border-b">
              <div className="flex items-center justify-between mb-2">
                <h3 className="text-xs font-semibold text-muted-foreground uppercase tracking-wide">
                  Groups
                </h3>
                <DropdownMenu>
                  <DropdownMenuTrigger className="p-1 rounded hover:bg-muted transition-colors">
                    <Settings2Icon />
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
              </div>
              {groupIds.length > 0 ? (
                <div className="space-y-1">
                  {groupIds.map((gid) => {
                    const g = availableGroups.find((x) => x.id === gid);
                    return g ? (
                      <div key={gid} className="flex items-center gap-2">
                        <FolderTree className="h-3.5 w-3.5 text-muted-foreground" />
                        <span className="text-sm">{g.name}</span>
                      </div>
                    ) : null;
                  })}
                </div>
              ) : (
                <p className="text-sm text-muted-foreground">No groups</p>
              )}
            </div>

            {/* Sprint lifecycle (gstack 7-phase rail — atlas #384) */}
            <LifecycleSection owner={owner} repo={repo} issueNumber={issueNumber} />

            {/* Linked issues (blocks / blocked-by / parent / children / related) */}
            <IssueLinksSection owner={owner} repo={repo} issueNumber={issueNumber} subtasks={subtaskRollup} />

            {/* Attached folders (whole-folder links, resolve recursively) */}
            <IssueFoldersSection owner={owner} repo={repo} issueNumber={issueNumber} />

            {/* Linked Documents */}
            <div className="py-4 border-b">
              <div className="flex items-center justify-between mb-2">
                <h3 className="text-xs font-semibold text-muted-foreground uppercase tracking-wide">
                  Documents
                </h3>
                <button
                  className="p-1 rounded hover:bg-muted transition-colors"
                  onClick={async () => {
                    setShowDocDialog(true);
                    setLoadingDocs(true);
                    try {
                      const data = await apiFetch<any>(wsSlug ? `/workspaces/${wsSlug}/documents` : `/repos/${owner}/${repo}/documents`);
                      setAvailableDocs(Array.isArray(data) ? data : data.documents || []);
                    } catch { setAvailableDocs([]); }
                    finally { setLoadingDocs(false); }
                  }}
                >
                  <Plus className="h-3.5 w-3.5 text-muted-foreground" />
                </button>
              </div>
              {linkedDocs.length > 0 ? (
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
              ) : (
                <p className="text-sm text-muted-foreground">No documents linked</p>
              )}
              {docError && !showDocDialog && (
                <p className="mt-2 text-xs text-red-600">{docError}</p>
              )}
            </div>

            {/* Artifacts */}
            <div className="py-4 border-b">
              <AssetManager owner={owner} repo={repo} ownerType="issue" ownerRef={number} />
            </div>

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
  const [expanded, setExpanded] = useState(true);

  useEffect(() => {
    setLoading(true);
    apiFetch<any>(`/repos/${owner}/${repo}/agent/work-tree?issue_number=${issueNumber}`)
      .then((data) => { if (data.tree && data.tree.length > 0) setTree(data); })
      .catch(() => {})
      .finally(() => setLoading(false));
  }, [owner, repo, issueNumber]);

  if (loading) return (
    <div className="py-4 border-b">
      <h3 className="text-xs font-semibold text-muted-foreground uppercase tracking-wide mb-2">Agent Work</h3>
      <div className="flex items-center gap-2 text-xs text-muted-foreground"><Loader2 className="h-3 w-3 animate-spin" /> Loading...</div>
    </div>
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
    <div className="py-4 border-b">
      <div className="flex items-center justify-between mb-2">
        <h3 className="text-xs font-semibold text-muted-foreground uppercase tracking-wide flex items-center gap-1.5">
          <Bot className="h-3.5 w-3.5" />
          Agent Work ({tree.total_beads} tasks)
        </h3>
        <button className="text-xs text-muted-foreground hover:text-foreground" onClick={() => setExpanded(!expanded)}>
          {expanded ? '▾' : '▸'}
        </button>
      </div>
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
    </div>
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
      <div className="py-4 border-b">
        <h3 className="text-xs font-semibold text-muted-foreground uppercase tracking-wide mb-2">GitHub</h3>
        <p className="text-xs text-muted-foreground">
          <Link href="/settings" className="text-primary hover:underline">Install the GitHub App</Link> to link PRs and branches.
        </p>
      </div>
    );
  }

  // App installed, but this repo isn't linked to a GitHub repo yet.
  if (!linked) {
    return (
      <div className="py-4 border-b">
        <h3 className="text-xs font-semibold text-muted-foreground uppercase tracking-wide mb-2">GitHub</h3>
        <p className="text-xs text-muted-foreground">
          Link this project to a GitHub repository in <Link href="/settings" className="text-primary hover:underline">Settings</Link> to attach PRs and branches.
        </p>
      </div>
    );
  }

  return (
    <div className="py-4 border-b space-y-3">
      <h3 className="text-xs font-semibold text-muted-foreground uppercase tracking-wide">GitHub</h3>

      {ghFullName && (
        <p className="text-xs text-muted-foreground">{ghFullName}</p>
      )}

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
      <div className="py-4 border-b">
        <h3 className="text-xs font-semibold text-muted-foreground uppercase tracking-wide mb-2">Commits</h3>
        <p className="text-xs text-muted-foreground leading-relaxed">
          No linked commits yet. A commit whose message references this issue —{' '}
          <code className="bg-muted px-1 rounded text-[11px]">{`${owner}/${repo}#${issueNumber}`}</code> or{' '}
          <code className="bg-muted px-1 rounded text-[11px]">{`#${issueNumber}`}</code> — links here automatically.
        </p>
      </div>
    );
  }

  return (
    <div className="py-4 border-b">
      <h3 className="text-xs font-semibold text-muted-foreground uppercase tracking-wide mb-2">Commits</h3>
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
    </div>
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
      <div className="py-4 border-b">
        <h3 className="text-xs font-semibold text-muted-foreground uppercase tracking-wide mb-2">Pull Requests</h3>
        <p className="text-xs text-muted-foreground leading-relaxed">
          No linked pull requests yet. A PR whose title or body references this issue —{' '}
          <code className="bg-muted px-1 rounded text-[11px]">{`${owner}/${repo}#${issueNumber}`}</code> or{' '}
          <code className="bg-muted px-1 rounded text-[11px]">{`#${issueNumber}`}</code> — links here automatically.
        </p>
      </div>
    );
  }

  const stateColor = (s: string) =>
    s === 'merged' ? 'text-purple-600' : s === 'closed' ? 'text-red-600' : 'text-green-600';

  return (
    <div className="py-4 border-b">
      <h3 className="text-xs font-semibold text-muted-foreground uppercase tracking-wide mb-2">Pull Requests</h3>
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
    </div>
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
