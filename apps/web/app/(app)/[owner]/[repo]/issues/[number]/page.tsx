'use client';
import { formatDate, formatDateTime } from '@/lib/format-date';

import { useState, useEffect } from 'react';
import { useParams } from 'next/navigation';
import { apiFetch } from '@/lib/use-api';
import { Breadcrumb } from '@/components/navigation/breadcrumb';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Avatar, AvatarFallback } from '@/components/ui/avatar';
import { Separator } from '@/components/ui/separator';
import { Textarea } from '@/components/ui/textarea';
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
import { Loader2, Lock, Search, Upload, ExternalLink, GitBranch, Shield, Bot } from 'lucide-react';

// ---------- Types ----------

type Priority = 'critical' | 'high' | 'normal' | 'low';
type IssueState = 'open' | 'closed';

interface LabelData {
  name: string;
  color: string;
  description?: string;
}

interface UserData {
  username: string;
  avatarUrl: string | null;
}

interface TimelineEvent {
  id: string;
  type: 'comment' | 'assigned' | 'unassigned' | 'labeled' | 'unlabeled' | 'closed' | 'reopened' | 'milestoned' | 'priority_changed';
  user: UserData;
  body?: string;
  assignee?: UserData;
  labels?: LabelData[];
  milestone?: string;
  oldPriority?: Priority;
  newPriority?: Priority;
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

function renderMarkdown(text: string): string {
  // Simple markdown rendering for display
  let html = text;

  // Escape HTML entities
  html = html.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');

  // Headers
  html = html.replace(/^### (.+)$/gm, '<h3 class="text-base font-semibold mt-4 mb-2">$1</h3>');
  html = html.replace(/^## (.+)$/gm, '<h2 class="text-lg font-semibold mt-4 mb-2">$1</h2>');
  html = html.replace(/^# (.+)$/gm, '<h1 class="text-xl font-bold mt-4 mb-2">$1</h1>');

  // Bold
  html = html.replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>');

  // Italic
  html = html.replace(/\*(.+?)\*/g, '<em>$1</em>');

  // Inline code
  html = html.replace(/`([^`]+)`/g, '<code class="px-1.5 py-0.5 rounded bg-muted text-sm font-mono">$1</code>');

  // Task list items
  html = html.replace(/^- \[x\] (.+)$/gm, '<div class="flex items-center gap-2 my-1"><input type="checkbox" checked disabled class="rounded" /><span>$1</span></div>');
  html = html.replace(/^- \[ \] (.+)$/gm, '<div class="flex items-center gap-2 my-1"><input type="checkbox" disabled class="rounded" /><span>$1</span></div>');

  // Unordered list items
  html = html.replace(/^- (.+)$/gm, '<li class="ml-4 list-disc">$1</li>');

  // Ordered list items
  html = html.replace(/^(\d+)\. (.+)$/gm, '<li class="ml-4 list-decimal">$2</li>');

  // Paragraphs (double newlines)
  html = html.replace(/\n\n/g, '</p><p class="mb-3">');

  // Single newlines
  html = html.replace(/\n/g, '<br/>');

  return `<p class="mb-3">${html}</p>`;
}

function stateDisplayLabel(state: string): string {
  const labels: Record<string, string> = {
    open: 'Open',
    closed: 'Closed',
    in_progress: 'In Progress',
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

// ---------- Mock Data ----------

function getMockIssue(issueNumber: number) {
  return {
    id: '1',
    number: issueNumber,
    title: 'Add dark mode support across all components',
    body: `Users have requested the ability to switch between light and dark themes throughout the application.

## Requirements

- [ ] Add theme toggle in header
- [ ] Persist theme preference in localStorage
- [x] Update all components to support dark mode
- [ ] Add dark mode variants for all colors

## Additional Context

This should integrate with the existing design system and not break any existing functionality.

Screenshots and mockups would be helpful to ensure consistency across the application.

## Acceptance Criteria

1. Users can toggle between light and dark mode
2. Theme preference persists across sessions
3. All components render correctly in both themes
4. No flash of unstyled content on page load`,
    state: 'open' as IssueState,
    priority: 'high' as Priority,
    author: { username: 'alice', avatarUrl: null },
    assignees: [
      { username: 'bob', avatarUrl: null },
      { username: 'diana', avatarUrl: null },
    ],
    labels: [
      { name: 'enhancement', color: '#84CC16', description: 'New feature or request' },
      { name: 'ui', color: '#3B82F6', description: 'User interface related' },
      { name: 'help wanted', color: '#0EA5E9', description: 'Extra attention is needed' },
    ],
    milestone: {
      title: 'v2.0.0',
      description: 'Major release with new features',
      dueOn: '2024-03-15',
      state: 'open' as const,
      progress: 65,
    },
    release: {
      title: 'v2.0.0-beta.1',
      tagName: 'v2.0.0-beta.1',
    },
    groups: [
      { name: 'Frontend', path: 'frontend' },
      { name: 'UI / Design System', path: 'frontend/design-system' },
    ],
    createdAt: '2024-01-20T10:00:00Z',
    updatedAt: '2024-01-25T14:30:00Z',
    closedAt: null,
  };
}

function getMockTimeline(): TimelineEvent[] {
  return [
    {
      id: 't1',
      type: 'comment',
      user: { username: 'alice', avatarUrl: null },
      body: `I think this is a great idea! We should definitely implement dark mode.

Here are some references:
- [Tailwind dark mode docs](https://tailwindcss.com/docs/dark-mode)
- The current design tokens should be extended

Let me know if anyone wants to pick this up.`,
      createdAt: '2024-01-20T11:00:00Z',
    },
    {
      id: 't2',
      type: 'assigned',
      user: { username: 'alice', avatarUrl: null },
      assignee: { username: 'bob', avatarUrl: null },
      createdAt: '2024-01-20T12:00:00Z',
    },
    {
      id: 't3',
      type: 'labeled',
      user: { username: 'alice', avatarUrl: null },
      labels: [{ name: 'help wanted', color: '#0EA5E9' }],
      createdAt: '2024-01-20T12:30:00Z',
    },
    {
      id: 't4',
      type: 'milestoned',
      user: { username: 'alice', avatarUrl: null },
      milestone: 'v2.0.0',
      createdAt: '2024-01-20T12:35:00Z',
    },
    {
      id: 't5',
      type: 'priority_changed',
      user: { username: 'alice', avatarUrl: null },
      oldPriority: 'normal',
      newPriority: 'high',
      createdAt: '2024-01-20T13:00:00Z',
    },
    {
      id: 't6',
      type: 'comment',
      user: { username: 'bob', avatarUrl: null },
      body: `I can work on this! Here is my initial approach:

1. Create a \`ThemeProvider\` context
2. Add toggle button to the header component
3. Update CSS variables for dark mode
4. Test across all pages

I will start with a PR for step 1 and 2 this week.`,
      createdAt: '2024-01-20T14:30:00Z',
    },
    {
      id: 't7',
      type: 'assigned',
      user: { username: 'bob', avatarUrl: null },
      assignee: { username: 'diana', avatarUrl: null },
      createdAt: '2024-01-21T09:00:00Z',
    },
    {
      id: 't8',
      type: 'comment',
      user: { username: 'diana', avatarUrl: null },
      body: `Happy to help with the CSS variables part. I have been working on the design system so I know where all the color tokens are defined.

- [ ] Audit all color usages
- [ ] Define dark mode palette
- [ ] Update CSS custom properties`,
      createdAt: '2024-01-22T10:15:00Z',
    },
    {
      id: 't9',
      type: 'comment',
      user: { username: 'charlie', avatarUrl: null },
      body: 'Just a heads up - we should make sure the dark mode toggle does not cause a flash of unstyled content. We should read the preference from a cookie or localStorage *before* React hydrates. See how Next.js themes package handles this.',
      createdAt: '2024-01-23T16:00:00Z',
    },
  ];
}

// ---------- Available options for sidebar editing ----------

const allLabels: LabelData[] = [
  { name: 'bug', color: '#EF4444', description: 'Something is broken' },
  { name: 'enhancement', color: '#84CC16', description: 'New feature or request' },
  { name: 'documentation', color: '#8B5CF6', description: 'Improvements or additions' },
  { name: 'ui', color: '#3B82F6', description: 'User interface related' },
  { name: 'help wanted', color: '#0EA5E9', description: 'Extra attention is needed' },
  { name: 'good first issue', color: '#10B981', description: 'Good for newcomers' },
  { name: 'priority:high', color: '#DC2626', description: 'High priority' },
  { name: 'priority:critical', color: '#991B1B', description: 'Critical priority' },
];

const allAssignees: UserData[] = [
  { username: 'alice', avatarUrl: null },
  { username: 'bob', avatarUrl: null },
  { username: 'charlie', avatarUrl: null },
  { username: 'diana', avatarUrl: null },
];

// ---------- Component ----------

export default function IssuePage() {
  const params = useParams<{ owner: string; repo: string; number: string }>();
  const owner = params.owner;
  const repo = params.repo;
  const number = params.number;
  const issueNumber = parseInt(number);
  const mockIssue = getMockIssue(issueNumber);
  const [apiIssue, setApiIssue] = useState<typeof mockIssue | null>(null);
  const [notFound, setNotFound] = useState(false);
  const issue = apiIssue || mockIssue;

  // Milestone assignment (real, wired to the API)
  const [milestones, setMilestones] = useState<{ id: string; title: string; due_date?: string | null }[]>([]);
  const [milestoneId, setMilestoneId] = useState<string | null>(null);
  const [milestoneTitle, setMilestoneTitle] = useState<string | null>(null);

  // Fetch real issue data from API
  useEffect(() => {
    apiFetch<any>(`/repos/${owner}/${repo}/issues/${issueNumber}`)
      .then((data) => {
        setApiIssue({
          ...mockIssue,
          title: data.title,
          body: data.body || '',
          state: data.state as IssueState,
          priority: data.priority as Priority,
          labels: (data.labels || []).map((l: any) => ({ name: l.name, color: l.color, description: l.description || '' })),
          assignees: (data.assignees || []).map((a: any) => ({ username: a.username, avatarUrl: a.avatar_url })),
          number: data.number,
          author: mockIssue.author,
          createdAt: data.created_at,
        });
        setMilestoneId(data.milestone_id || null);
        setMilestoneTitle(data.milestone ? data.milestone.title : null);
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

  // Editable state
  const [issueState, setIssueState] = useState<IssueState>(issue.state);
  const [title, setTitle] = useState(issue.title);
  const [body, setBody] = useState(issue.body);
  const [isEditingTitle, setIsEditingTitle] = useState(false);
  const [isEditingBody, setIsEditingBody] = useState(false);
  const [editTitle, setEditTitle] = useState(title);
  const [editBody, setEditBody] = useState(body);
  const [commentText, setCommentText] = useState('');
  const [linkedDocs, setLinkedDocs] = useState<{ id: string; title: string; isLocked?: boolean; lockedByUsername?: string | null }[]>([]);
  const [showDocDialog, setShowDocDialog] = useState(false);
  const [availableDocs, setAvailableDocs] = useState<any[]>([]);
  const [loadingDocs, setLoadingDocs] = useState(false);
  const [linkingDocId, setLinkingDocId] = useState<string | null>(null);
  const [newDocTitle, setNewDocTitle] = useState('');
  const [creatingDoc, setCreatingDoc] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [uploadedFiles, setUploadedFiles] = useState<{ name: string; id: string }[]>([]);
  const [showPreview, setShowPreview] = useState(false);
  const [labels, setLabels] = useState<LabelData[]>(issue.labels);
  const [assignees, setAssignees] = useState<UserData[]>(issue.assignees);
  const [priority, setPriority] = useState<Priority>(issue.priority);

  // Gate blocker state
  const [showBlockerDialog, setShowBlockerDialog] = useState(false);
  const [blockers, setBlockers] = useState<{ gate: string; condition: string; message: string; details?: Record<string, any> }[]>([]);
  const [blockerTargetState, setBlockerTargetState] = useState<IssueState>('closed');
  const [checkingGates, setCheckingGates] = useState(false);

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
    }
  }, [apiIssue]);

  const [timeline, setTimeline] = useState<TimelineEvent[]>(getMockTimeline());

  const commentCount = timeline.filter((e) => e.type === 'comment').length;

  // Title editing
  const saveTitle = () => {
    if (editTitle.trim()) {
      setTitle(editTitle.trim());
      setIsEditingTitle(false);
    }
  };

  const cancelTitleEdit = () => {
    setEditTitle(title);
    setIsEditingTitle(false);
  };

  // Body editing
  const saveBody = () => {
    setBody(editBody);
    setIsEditingBody(false);
  };

  const cancelBodyEdit = () => {
    setEditBody(body);
    setIsEditingBody(false);
  };

  // Issue state toggle with gate check
  const toggleIssueState = async () => {
    const newState: IssueState = issueState === 'open' ? 'closed' : 'open';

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

  const applyStateChange = (newState: IssueState) => {
    setIssueState(newState);

    const event: TimelineEvent = {
      id: `t-${Date.now()}`,
      type: newState === 'closed' ? 'closed' : 'reopened',
      user: { username: 'you', avatarUrl: null },
      createdAt: new Date().toISOString(),
    };
    setTimeline((prev) => [...prev, event]);

    // Persist via API
    apiFetch(`/repos/${owner}/${repo}/issues/${issueNumber}`, {
      method: 'PATCH',
      body: JSON.stringify({ state: newState }),
    }).catch(() => {});
  };

  const forceStateChange = () => {
    setShowBlockerDialog(false);
    setBlockers([]);
    // Force move: directly set state without API gate check
    setIssueState(blockerTargetState);
    const event: TimelineEvent = {
      id: `t-${Date.now()}`,
      type: blockerTargetState === 'closed' ? 'closed' : 'reopened',
      user: { username: 'you', avatarUrl: null },
      createdAt: new Date().toISOString(),
    };
    setTimeline((prev) => [...prev, event]);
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
      alert('Failed to update milestone');
    }
  };

  // Add comment
  const addComment = async () => {
    if (!commentText.trim()) return;
    const body = commentText.trim();

    // Optimistic UI update
    const event: TimelineEvent = {
      id: `t-${Date.now()}`,
      type: 'comment',
      user: { username: 'you', avatarUrl: null },
      body,
      createdAt: new Date().toISOString(),
    };
    setTimeline((prev) => [...prev, event]);
    setCommentText('');
    setShowPreview(false);

    // Persist to API
    try {
      await apiFetch(`/repos/${owner}/${repo}/issues/${issueNumber}/comments`, {
        method: 'POST',
        body: JSON.stringify({ body }),
      });
    } catch (err) {
      console.error('Failed to save comment:', err);
    }
  };

  // Toggle label
  const toggleLabel = (label: LabelData) => {
    setLabels((prev) =>
      prev.some((l) => l.name === label.name)
        ? prev.filter((l) => l.name !== label.name)
        : [...prev, label]
    );
  };

  // Toggle assignee
  const toggleAssignee = (user: UserData) => {
    setAssignees((prev) =>
      prev.some((a) => a.username === user.username)
        ? prev.filter((a) => a.username !== user.username)
        : [...prev, user]
    );
  };

  const breadcrumbs = [
    { title: 'Repositories', href: '/repositories' },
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
                <h1 className="text-2xl font-bold leading-tight">{title}</h1>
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
              <strong>{mockIssue.author.username}</strong> opened this issue{' '}
              {relativeTime(mockIssue.createdAt)}
            </span>
            <span className="text-sm text-muted-foreground">
              - {commentCount} comment{commentCount !== 1 ? 's' : ''}
            </span>
          </div>

          <Separator />
        </div>

        {/* Content grid */}
        <div className="grid gap-8 lg:grid-cols-[1fr_280px]">
          {/* Main content */}
          <div className="space-y-4 min-w-0">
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
                          {mockIssue.author.username.charAt(0).toUpperCase()}
                        </AvatarFallback>
                      </Avatar>
                      <div className="flex items-center gap-2 text-sm">
                        <span className="font-semibold">{mockIssue.author.username}</span>
                        <span className="text-muted-foreground">
                          commented {relativeTime(mockIssue.createdAt)}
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
                      <Textarea
                        value={editBody}
                        onChange={(e) => setEditBody(e.target.value)}
                        rows={12}
                        className="font-mono text-sm"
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
                </CardContent>
              </Card>
            </div>

            {/* Timeline */}
            <div className="space-y-0">
              {timeline.map((event) => (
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
                          </div>
                        </div>
                      </CardHeader>
                      <CardContent>
                        <div
                          className="prose prose-sm max-w-none text-foreground"
                          dangerouslySetInnerHTML={{ __html: renderMarkdown(event.body || '') }}
                        />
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
                      </div>
                      <div className="flex-1 flex items-center gap-1 flex-wrap">
                        <strong className="text-foreground">{event.user.username}</strong>
                        {event.type === 'assigned' && event.assignee && (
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
                        {event.type === 'closed' && <span>closed this issue</span>}
                        {event.type === 'reopened' && <span>reopened this issue</span>}
                      </div>
                      <span className="text-xs flex-shrink-0">{relativeTime(event.createdAt)}</span>
                    </div>
                  )}
                </div>
              ))}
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
                  {/* Write / Preview tabs */}
                  <div className="flex border-b">
                    <button
                      className={`px-3 py-1.5 text-sm font-medium border-b-2 -mb-px transition-colors ${
                        !showPreview
                          ? 'border-primary text-primary'
                          : 'border-transparent text-muted-foreground hover:text-foreground'
                      }`}
                      onClick={() => setShowPreview(false)}
                    >
                      Write
                    </button>
                    <button
                      className={`px-3 py-1.5 text-sm font-medium border-b-2 -mb-px transition-colors ${
                        showPreview
                          ? 'border-primary text-primary'
                          : 'border-transparent text-muted-foreground hover:text-foreground'
                      }`}
                      onClick={() => setShowPreview(true)}
                    >
                      Preview
                    </button>
                  </div>

                  {showPreview ? (
                    <div className="min-h-[120px] p-3 border rounded-md">
                      {commentText.trim() ? (
                        <div
                          className="prose prose-sm max-w-none text-foreground"
                          dangerouslySetInnerHTML={{ __html: renderMarkdown(commentText) }}
                        />
                      ) : (
                        <p className="text-muted-foreground text-sm">Nothing to preview</p>
                      )}
                    </div>
                  ) : (
                    <Textarea
                      value={commentText}
                      onChange={(e) => setCommentText(e.target.value)}
                      placeholder="Leave a comment..."
                      rows={4}
                      className="min-h-[120px]"
                    />
                  )}

                  <p className="text-xs text-muted-foreground">
                    Supports Markdown formatting.
                  </p>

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
                    {allAssignees.map((a) => (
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
                    {allLabels.map((l) => (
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
                        onClick={() => setPriority(p)}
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
                    <DropdownMenuItem className="cursor-pointer text-muted-foreground">
                      No release
                    </DropdownMenuItem>
                    <DropdownMenuSeparator />
                    <DropdownMenuItem className="cursor-pointer">
                      v2.0.0-beta.1
                    </DropdownMenuItem>
                    <DropdownMenuItem className="cursor-pointer">
                      v1.2.1
                    </DropdownMenuItem>
                  </DropdownMenuContent>
                </DropdownMenu>
              </div>
              {mockIssue.release && (
                <div className="flex items-center gap-2">
                  <Package className="h-4 w-4 text-muted-foreground" />
                  <span className="text-sm">{mockIssue.release.title}</span>
                </div>
              )}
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
                    <DropdownMenuItem className="cursor-pointer text-muted-foreground">
                      No groups
                    </DropdownMenuItem>
                    <DropdownMenuSeparator />
                    <DropdownMenuItem className="cursor-pointer">Frontend</DropdownMenuItem>
                    <DropdownMenuItem className="cursor-pointer ml-4 text-muted-foreground">
                      UI / Design System
                    </DropdownMenuItem>
                    <DropdownMenuItem className="cursor-pointer ml-4 text-muted-foreground">
                      Components
                    </DropdownMenuItem>
                    <DropdownMenuItem className="cursor-pointer">Backend</DropdownMenuItem>
                    <DropdownMenuItem className="cursor-pointer ml-4 text-muted-foreground">
                      API
                    </DropdownMenuItem>
                    <DropdownMenuItem className="cursor-pointer">Infrastructure</DropdownMenuItem>
                  </DropdownMenuContent>
                </DropdownMenu>
              </div>
              {mockIssue.groups.length > 0 && (
                <div className="space-y-1">
                  {mockIssue.groups.map((g) => (
                    <div key={g.path} className="flex items-center gap-2">
                      <FolderTree className="h-3.5 w-3.5 text-muted-foreground" />
                      <span className="text-sm">{g.name}</span>
                    </div>
                  ))}
                </div>
              )}
            </div>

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
                      const data = await apiFetch<any>(`/repos/${owner}/${repo}/documents`);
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
                    <Link
                      key={doc.id}
                      href={`/${owner}/${repo}/docs/${doc.id}`}
                      className="flex items-center gap-2 text-sm hover:text-primary transition-colors"
                    >
                      <FileText className="h-3.5 w-3.5 text-muted-foreground" />
                      <span className="truncate flex-1">{doc.title}</span>
                      {doc.isLocked && (
                        <span className="flex items-center gap-1 shrink-0" title={`Locked by ${doc.lockedByUsername}`}>
                          <Lock className="h-3 w-3 text-amber-600" />
                          <span className="text-[10px] text-amber-600">
                            Locked by {doc.lockedByUsername}
                          </span>
                        </span>
                      )}
                    </Link>
                  ))}
                </div>
              ) : (
                <p className="text-sm text-muted-foreground">No documents linked</p>
              )}
            </div>

            {/* Agent Work Tree (Beads) */}
            <BeadsWorkTree owner={owner} repo={repo} issueNumber={issueNumber} />

            {/* GitHub: PRs & Branches */}
            <GitHubSection owner={owner} repo={repo} issueNumber={issueNumber} />

            {/* Notifications */}
            <div className="py-4">
              <h3 className="text-xs font-semibold text-muted-foreground uppercase tracking-wide mb-2">
                Notifications
              </h3>
              <Button variant="outline" size="sm" className="w-full">
                Subscribe
              </Button>
              <p className="text-xs text-muted-foreground mt-1.5">
                You are not receiving notifications from this issue.
              </p>
            </div>
          </div>
        </div>
      </div>

      {/* Gate Blocker Dialog */}
      <Dialog open={showBlockerDialog} onOpenChange={setShowBlockerDialog}>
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

          <DialogFooter className="gap-2 sm:gap-0">
            <Button variant="outline" onClick={() => setShowBlockerDialog(false)}>
              Cancel
            </Button>
            <Button
              variant="destructive"
              size="sm"
              onClick={forceStateChange}
            >
              Force Move (admin only)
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
                  // Link it to the issue
                  await apiFetch(`/repos/${owner}/${repo}/issues/${issueNumber}/documents/${doc.id}`, { method: 'POST' });
                  setLinkedDocs((prev) => [...prev, { id: doc.id, title: doc.title }]);
                  setNewDocTitle('');
                } catch (err) {
                  console.error('Failed to create document:', err);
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
                    <p className="text-[10px] text-muted-foreground">PDF, images, docs up to 50MB</p>
                  </>
                )}
              </div>
              <input
                type="file"
                className="hidden"
                multiple
                onChange={async (e) => {
                  const files = Array.from(e.target.files || []);
                  if (files.length === 0) return;
                  setUploading(true);
                  try {
                    for (const file of files) {
                      const doc = await apiFetch<any>(`/repos/${owner}/${repo}/documents`, {
                        method: 'POST',
                        body: JSON.stringify({
                          title: file.name,
                          content_json: { type: 'doc', content: [{ type: 'paragraph', content: [{ type: 'text', text: `Uploaded file: ${file.name} (${(file.size / 1024).toFixed(1)} KB) — ${file.type || 'unknown type'}` }] }] },
                          content_html: `<p>Uploaded file: ${file.name} (${(file.size / 1024).toFixed(1)} KB)</p>`,
                          content_text: `Uploaded file: ${file.name}`,
                          summary: `File upload: ${file.name}`,
                        }),
                      });
                      await apiFetch(`/repos/${owner}/${repo}/issues/${issueNumber}/documents/${doc.id}`, { method: 'POST' });
                      setLinkedDocs((prev) => [...prev, { id: doc.id, title: file.name }]);
                      setUploadedFiles((prev) => [...prev, { name: file.name, id: doc.id }]);
                    }
                  } catch (err) {
                    console.error('Failed to upload file:', err);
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
                    <Badge variant="secondary" className="text-xs flex-shrink-0">Linked</Badge>
                  ) : (
                    <Button
                      variant="outline"
                      size="sm"
                      className="flex-shrink-0 ml-2"
                      disabled={linkingDocId === doc.id}
                      onClick={async () => {
                        setLinkingDocId(doc.id);
                        try {
                          await apiFetch(`/repos/${owner}/${repo}/issues/${issueNumber}/documents/${doc.id}`, { method: 'POST' });
                          setLinkedDocs((prev) => [...prev, { id: doc.id, title: doc.title, isLocked: doc.is_locked, lockedByUsername: doc.locked_by_username }]);
                        } catch (err) {
                          console.error('Failed to link document:', err);
                        } finally {
                          setLinkingDocId(null);
                        }
                      }}
                    >
                      {linkingDocId === doc.id ? <Loader2 className="h-3 w-3 animate-spin" /> : 'Link'}
                    </Button>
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
function GitHubSection({ owner, repo, issueNumber }: { owner: string; repo: string; issueNumber: number }) {
  const [ghRepos, setGhRepos] = useState<any[]>([]);
  const [selectedRepo, setSelectedRepo] = useState<string>('');
  const [prs, setPrs] = useState<any[]>([]);
  const [branches, setBranches] = useState<any[]>([]);
  const [linkedPRs, setLinkedPRs] = useState<any[]>([]);
  const [linkedBranch, setLinkedBranch] = useState<string>('');
  const [loadingPRs, setLoadingPRs] = useState(false);
  const [loadingBranches, setLoadingBranches] = useState(false);
  const [showPRPicker, setShowPRPicker] = useState(false);
  const [showBranchPicker, setShowBranchPicker] = useState(false);
  const [connected, setConnected] = useState(false);

  useEffect(() => {
    if (typeof window === 'undefined') return;
    const token = localStorage.getItem('githubToken');
    setConnected(!!token);
    const saved = JSON.parse(localStorage.getItem('githubRepos') || '[]');
    setGhRepos(saved);
    if (saved.length > 0) setSelectedRepo(saved[0].full_name);
  }, []);

  const fetchPRs = async () => {
    if (!selectedRepo) return;
    setShowPRPicker(true);
    setLoadingPRs(true);
    try {
      const { listPRs } = await import('@/lib/github');
      const [ghOwner, ghRepo] = selectedRepo.split('/');
      const data = await listPRs(ghOwner, ghRepo, 'open');
      setPrs(data);
    } catch { setPrs([]); }
    finally { setLoadingPRs(false); }
  };

  const fetchBranches = async () => {
    if (!selectedRepo) return;
    setShowBranchPicker(true);
    setLoadingBranches(true);
    try {
      const { listBranches } = await import('@/lib/github');
      const [ghOwner, ghRepo] = selectedRepo.split('/');
      const data = await listBranches(ghOwner, ghRepo);
      setBranches(data);
    } catch { setBranches([]); }
    finally { setLoadingBranches(false); }
  };

  if (!connected || ghRepos.length === 0) {
    return (
      <div className="py-4 border-b">
        <h3 className="text-xs font-semibold text-muted-foreground uppercase tracking-wide mb-2">GitHub</h3>
        <p className="text-xs text-muted-foreground">
          <Link href="/settings" className="text-primary hover:underline">Connect GitHub</Link> to link PRs and branches.
        </p>
      </div>
    );
  }

  return (
    <div className="py-4 border-b space-y-3">
      <h3 className="text-xs font-semibold text-muted-foreground uppercase tracking-wide">GitHub</h3>

      {/* Repo selector */}
      {ghRepos.length > 1 && (
        <select
          className="w-full text-xs border rounded px-2 py-1 bg-background"
          value={selectedRepo}
          onChange={(e) => setSelectedRepo(e.target.value)}
        >
          {ghRepos.map((r: any) => (
            <option key={r.full_name} value={r.full_name}>{r.full_name}</option>
          ))}
        </select>
      )}
      {ghRepos.length === 1 && (
        <p className="text-xs text-muted-foreground">{ghRepos[0].full_name}</p>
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
              <a
                key={pr.number}
                href={pr.html_url}
                target="_blank"
                rel="noopener noreferrer"
                className="flex items-center gap-1.5 text-xs hover:text-primary transition-colors"
              >
                <GitBranch className="h-3 w-3 text-muted-foreground" />
                <span className="truncate">#{pr.number} {pr.title}</span>
                <Badge variant={pr.state === 'open' ? 'default' : 'secondary'} className="text-[9px] px-1 py-0">{pr.state}</Badge>
              </a>
            ))}
          </div>
        ) : (
          <p className="text-[11px] text-muted-foreground">No PRs linked</p>
        )}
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
            href={`https://github.com/${selectedRepo}/tree/${linkedBranch}`}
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
              <DialogDescription>Select a PR from {selectedRepo}</DialogDescription>
            </DialogHeader>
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
                  <Button variant="outline" size="sm" onClick={() => {
                    setLinkedPRs((prev) => [...prev.filter((p) => p.number !== pr.number), pr]);
                    setShowPRPicker(false);
                  }}>Link</Button>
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
              <DialogDescription>Select a branch from {selectedRepo}</DialogDescription>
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
