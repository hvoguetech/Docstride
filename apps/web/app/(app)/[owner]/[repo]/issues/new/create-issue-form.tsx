'use client';
import { formatDate, formatDateTime } from '@/lib/format-date';

import { useState, useTransition } from 'react';
import { useRouter } from 'next/navigation';
import { apiFetch, useApi } from '@/lib/use-api';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Textarea } from '@/components/ui/textarea';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Badge } from '@/components/ui/badge';
import { Avatar, AvatarFallback } from '@/components/ui/avatar';
import {
  DropdownMenu,
  DropdownMenuTrigger,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
} from '@/components/ui/dropdown-menu';
import {
  X,
  Check,
  ChevronDown,
  ChevronRight,
  Tag,
  User,
  Calendar,
  Flag,
  Package,
  FolderTree,
  Flame,
  ArrowUp,
  ArrowDown,
  Minus,
  Eye,
  Pencil,
} from 'lucide-react';

// ---------- Types ----------

type Priority = 'low' | 'normal' | 'high' | 'critical';

interface LabelOption {
  name: string;
  color: string;
  description: string;
}

interface AssigneeOption {
  username: string;
  email: string;
  avatarUrl?: string | null;
}

interface MilestoneOption {
  title: string;
  dueOn: string | null;
  description: string;
}

interface ReleaseOption {
  title: string;
  tagName: string;
}

interface GroupNode {
  name: string;
  path: string;
  children?: GroupNode[];
}

interface UserProp {
  id: string;
  username: string;
  email: string;
}

interface CreateIssueFormProps {
  owner: string;
  repo: string;
  user: UserProp;
}

// ---------- Mock Data ----------

const availableLabels: LabelOption[] = [
  { name: 'bug', color: '#EF4444', description: 'Something is broken' },
  { name: 'enhancement', color: '#84CC16', description: 'New feature or request' },
  { name: 'documentation', color: '#8B5CF6', description: 'Improvements or additions to documentation' },
  { name: 'ui', color: '#3B82F6', description: 'User interface related' },
  { name: 'help wanted', color: '#0EA5E9', description: 'Extra attention is needed' },
  { name: 'good first issue', color: '#10B981', description: 'Good for newcomers' },
  { name: 'priority:high', color: '#DC2626', description: 'High priority issue' },
  { name: 'priority:critical', color: '#991B1B', description: 'Critical priority issue' },
];

const availableAssignees: AssigneeOption[] = [
  { username: 'alice', email: 'alice@example.com' },
  { username: 'bob', email: 'bob@example.com' },
  { username: 'charlie', email: 'charlie@example.com' },
  { username: 'diana', email: 'diana@example.com' },
];

const availableMilestones: MilestoneOption[] = [
  { title: 'v1.2.1', dueOn: '2024-02-01', description: 'Patch release' },
  { title: 'v2.0.0', dueOn: '2024-03-15', description: 'Major release with new features' },
  { title: 'Future', dueOn: null, description: 'Items for future consideration' },
];

const availableReleases: ReleaseOption[] = [
  { title: 'v2.0.0-beta.1', tagName: 'v2.0.0-beta.1' },
  { title: 'v1.2.1', tagName: 'v1.2.1' },
  { title: 'v1.2.0', tagName: 'v1.2.0' },
];

const availableGroups: GroupNode[] = [
  {
    name: 'Frontend',
    path: 'frontend',
    children: [
      { name: 'UI / Design System', path: 'frontend/design-system' },
      { name: 'Components', path: 'frontend/components' },
      { name: 'Pages', path: 'frontend/pages' },
    ],
  },
  {
    name: 'Backend',
    path: 'backend',
    children: [
      { name: 'API', path: 'backend/api' },
      { name: 'Database', path: 'backend/database' },
      { name: 'Auth', path: 'backend/auth' },
    ],
  },
  {
    name: 'Infrastructure',
    path: 'infrastructure',
    children: [
      { name: 'CI/CD', path: 'infrastructure/ci-cd' },
      { name: 'Monitoring', path: 'infrastructure/monitoring' },
    ],
  },
];

// ---------- Helpers ----------

function PriorityIcon({ priority }: { priority: Priority }) {
  switch (priority) {
    case 'critical':
      return <Flame className="h-4 w-4 text-red-600" />;
    case 'high':
      return <ArrowUp className="h-4 w-4 text-orange-500" />;
    case 'normal':
      return <Minus className="h-4 w-4 text-blue-500" />;
    case 'low':
      return <ArrowDown className="h-4 w-4 text-gray-400" />;
  }
}

const priorityConfig: Record<Priority, { label: string; className: string }> = {
  critical: { label: 'Critical', className: 'text-red-700' },
  high: { label: 'High', className: 'text-orange-600' },
  normal: { label: 'Normal', className: 'text-blue-600' },
  low: { label: 'Low', className: 'text-gray-500' },
};

function renderMarkdownPreview(text: string): string {
  let html = text;
  html = html.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
  html = html.replace(/^### (.+)$/gm, '<h3 class="text-base font-semibold mt-4 mb-2">$1</h3>');
  html = html.replace(/^## (.+)$/gm, '<h2 class="text-lg font-semibold mt-4 mb-2">$1</h2>');
  html = html.replace(/^# (.+)$/gm, '<h1 class="text-xl font-bold mt-4 mb-2">$1</h1>');
  html = html.replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>');
  html = html.replace(/\*(.+?)\*/g, '<em>$1</em>');
  html = html.replace(/`([^`]+)`/g, '<code class="px-1.5 py-0.5 rounded bg-muted text-sm font-mono">$1</code>');
  html = html.replace(/^- \[x\] (.+)$/gm, '<div class="flex items-center gap-2 my-1"><input type="checkbox" checked disabled class="rounded" /><span>$1</span></div>');
  html = html.replace(/^- \[ \] (.+)$/gm, '<div class="flex items-center gap-2 my-1"><input type="checkbox" disabled class="rounded" /><span>$1</span></div>');
  html = html.replace(/^- (.+)$/gm, '<li class="ml-4 list-disc">$1</li>');
  html = html.replace(/^(\d+)\. (.+)$/gm, '<li class="ml-4 list-decimal">$2</li>');
  html = html.replace(/\n\n/g, '</p><p class="mb-3">');
  html = html.replace(/\n/g, '<br/>');
  return `<p class="mb-3">${html}</p>`;
}

// ---------- Group Tree Component ----------

function GroupTreeItem({
  node,
  selectedPaths,
  onToggle,
  depth,
}: {
  node: GroupNode;
  selectedPaths: Set<string>;
  onToggle: (path: string, name: string) => void;
  depth: number;
}) {
  const [expanded, setExpanded] = useState(true);
  const isSelected = selectedPaths.has(node.path);
  const hasChildren = node.children && node.children.length > 0;

  return (
    <div>
      <div
        className="flex items-center gap-1 py-1 px-1 rounded hover:bg-muted/50 cursor-pointer"
        style={{ paddingLeft: `${depth * 16 + 4}px` }}
      >
        {hasChildren && (
          <button
            onClick={(e) => {
              e.stopPropagation();
              setExpanded(!expanded);
            }}
            className="p-0.5 rounded hover:bg-muted"
          >
            <ChevronRight
              className={`h-3 w-3 text-muted-foreground transition-transform ${
                expanded ? 'rotate-90' : ''
              }`}
            />
          </button>
        )}
        {!hasChildren && <span className="w-4" />}
        <div
          className="flex items-center gap-2 flex-1"
          onClick={() => onToggle(node.path, node.name)}
        >
          <div
            className={`h-4 w-4 rounded border flex items-center justify-center ${
              isSelected ? 'bg-primary border-primary' : 'border-input'
            }`}
          >
            {isSelected && <Check className="h-3 w-3 text-primary-foreground" />}
          </div>
          <FolderTree className="h-3.5 w-3.5 text-muted-foreground" />
          <span className="text-sm">{node.name}</span>
        </div>
      </div>
      {hasChildren && expanded && (
        <div>
          {node.children!.map((child) => (
            <GroupTreeItem
              key={child.path}
              node={child}
              selectedPaths={selectedPaths}
              onToggle={onToggle}
              depth={depth + 1}
            />
          ))}
        </div>
      )}
    </div>
  );
}

// ---------- Main Form Component ----------

export function CreateIssueForm({ owner, repo, user }: CreateIssueFormProps) {
  const [title, setTitle] = useState('');
  const [body, setBody] = useState('');
  const [selectedLabels, setSelectedLabels] = useState<string[]>([]);
  const [selectedAssignees, setSelectedAssignees] = useState<string[]>([]);
  const [selectedMilestone, setSelectedMilestone] = useState<string>('');
  const [selectedPriority, setSelectedPriority] = useState<Priority>('normal');
  const [selectedRelease, setSelectedRelease] = useState<string>('');
  const [selectedGroups, setSelectedGroups] = useState<{ path: string; name: string }[]>([]);
  const [showPreview, setShowPreview] = useState(false);
  const [error, setError] = useState<string>('');
  const [isPending, startTransition] = useTransition();
  const router = useRouter();

  // Real labels & milestones (shadow the mock option lists) so selections persist on create.
  const { data: realLabels } = useApi<any[]>(`/repos/${owner}/${repo}/issues/labels`);
  const { data: realMilestones } = useApi<any[]>(`/repos/${owner}/${repo}/issues/milestones`);
  const availableLabels = (realLabels ?? []).map((l: any) => ({ name: l.name, color: l.color, description: l.description || '' }));
  const availableMilestones = (realMilestones ?? []).map((m: any) => ({ title: m.title, dueOn: m.due_date || null, description: m.description || '' }));
  // Real releases & groups (shadow the mock lists). Release selection stores the real id
  // in `tagName`; groups map selected ltree paths back to ids for the payload.
  const { data: realReleases } = useApi<{ releases: any[] }>(`/repos/${owner}/${repo}/releases`);
  // /groups returns GroupListResponse ({ groups, total }), NOT a bare array — read .groups.
  const { data: realGroups } = useApi<{ groups: any[] }>(`/repos/${owner}/${repo}/groups`);

  // Real assignees: the backend has no user-list endpoint that exposes ids, so we derive
  // candidate assignees (id + username) from the assignees already present on this repo's
  // issues, and always include the current user. `selectedAssignees` stores user ids.
  const { data: issuesData } = useApi<{ issues: any[] }>(`/repos/${owner}/${repo}/issues?state=all&limit=100`);
  const assigneeById: Record<string, { id: string; username: string; avatarUrl?: string | null }> = {};
  if (user?.id) assigneeById[user.id] = { id: user.id, username: user.username, avatarUrl: null };
  (issuesData?.issues ?? []).forEach((iss: any) =>
    (iss.assignees ?? []).forEach((a: any) => {
      if (a?.id) assigneeById[a.id] = { id: a.id, username: a.username, avatarUrl: a.avatar_url || null };
    })
  );
  const availableAssignees = Object.values(assigneeById);
  const availableReleases = (realReleases?.releases ?? []).map((r: any) => ({ title: r.name, tagName: r.id }));
  const groupPathToId: Record<string, string> = {};
  const mapGroupNode = (n: any): GroupNode => {
    if (n.path && n.id) groupPathToId[n.path] = n.id;
    return { name: n.name, path: n.path, children: (n.children || []).map(mapGroupNode) };
  };
  const availableGroups = (realGroups?.groups ?? []).map(mapGroupNode);

  const selectedGroupPaths = new Set(selectedGroups.map((g) => g.path));

  // Handlers
  const toggleLabel = (labelName: string) => {
    setSelectedLabels((prev) =>
      prev.includes(labelName) ? prev.filter((l) => l !== labelName) : [...prev, labelName]
    );
  };

  // selectedAssignees holds user ids (the payload expects assignee_ids).
  const toggleAssignee = (userId: string) => {
    setSelectedAssignees((prev) =>
      prev.includes(userId) ? prev.filter((u) => u !== userId) : [...prev, userId]
    );
  };

  const toggleGroup = (path: string, name: string) => {
    setSelectedGroups((prev) =>
      prev.some((g) => g.path === path)
        ? prev.filter((g) => g.path !== path)
        : [...prev, { path, name }]
    );
  };

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setError('');

    if (!title.trim()) {
      setError('Title is required');
      return;
    }

    startTransition(async () => {
      try {
        const result = await apiFetch<any>(`/repos/${owner}/${repo}/issues`, {
          method: 'POST',
          body: JSON.stringify({
            title: title.trim(),
            body: body.trim() || null,
            priority: selectedPriority || 'normal',
            label_ids: (realLabels ?? []).filter((l: any) => selectedLabels.includes(l.name)).map((l: any) => l.id),
            assignee_ids: selectedAssignees,
            milestone_id: (realMilestones ?? []).find((m: any) => m.title === selectedMilestone)?.id ?? null,
            release_id: selectedRelease || null,
            group_ids: selectedGroups.map((g) => groupPathToId[g.path]).filter(Boolean),
          }),
        });

        router.push(`/${owner}/${repo}/issues/${result.number}`);
      } catch (err: any) {
        setError(err.message || 'Failed to create issue. Please try again.');
      }
    });
  }

  return (
    <div className="grid gap-6 lg:grid-cols-[1fr_300px]">
      {/* Main form */}
      <form onSubmit={handleSubmit} className="space-y-6">
        <Card>
          <CardContent className="pt-6 space-y-4">
            {/* Title */}
            <div className="space-y-2">
              <Label htmlFor="title" className="text-sm font-medium">
                Title <span className="text-destructive">*</span>
              </Label>
              <Input
                id="title"
                value={title}
                onChange={(e) => setTitle(e.target.value)}
                placeholder="Brief description of the issue"
                className="text-base"
                required
              />
            </div>

            {/* Body with Write/Preview tabs */}
            <div className="space-y-2">
              <Label className="text-sm font-medium">Description</Label>
              <div className="border rounded-lg overflow-hidden">
                {/* Tabs */}
                <div className="flex border-b bg-muted/30">
                  <button
                    type="button"
                    className={`flex items-center gap-1.5 px-4 py-2 text-sm font-medium border-b-2 -mb-px transition-colors ${
                      !showPreview
                        ? 'border-primary text-primary bg-background'
                        : 'border-transparent text-muted-foreground hover:text-foreground'
                    }`}
                    onClick={() => setShowPreview(false)}
                  >
                    <Pencil className="h-3.5 w-3.5" />
                    Write
                  </button>
                  <button
                    type="button"
                    className={`flex items-center gap-1.5 px-4 py-2 text-sm font-medium border-b-2 -mb-px transition-colors ${
                      showPreview
                        ? 'border-primary text-primary bg-background'
                        : 'border-transparent text-muted-foreground hover:text-foreground'
                    }`}
                    onClick={() => setShowPreview(true)}
                  >
                    <Eye className="h-3.5 w-3.5" />
                    Preview
                  </button>
                </div>

                {/* Content */}
                {showPreview ? (
                  <div className="p-4 min-h-[240px]">
                    {body.trim() ? (
                      <div
                        className="prose prose-sm max-w-none text-foreground"
                        dangerouslySetInnerHTML={{ __html: renderMarkdownPreview(body) }}
                      />
                    ) : (
                      <p className="text-muted-foreground text-sm">Nothing to preview</p>
                    )}
                  </div>
                ) : (
                  <Textarea
                    value={body}
                    onChange={(e) => setBody(e.target.value)}
                    placeholder="Describe the issue in detail... (supports Markdown)"
                    rows={10}
                    className="min-h-[240px] border-0 rounded-none focus-visible:ring-0 resize-y"
                  />
                )}
              </div>
              <p className="text-xs text-muted-foreground">
                Supports Markdown formatting -- headings, lists, task lists, bold, italic, and inline code.
              </p>
            </div>
          </CardContent>
        </Card>

        {/* Error */}
        {error && (
          <div className="rounded-lg border border-red-200 bg-red-50 p-4">
            <p className="text-sm text-red-700">{error}</p>
          </div>
        )}

        {/* Actions */}
        <div className="flex items-center justify-end gap-3">
          <Button variant="outline" type="button" onClick={() => router.back()}>
            Cancel
          </Button>
          <Button type="submit" disabled={isPending}>
            {isPending ? 'Creating...' : 'Create issue'}
          </Button>
        </div>
      </form>

      {/* Sidebar */}
      <div className="space-y-1 lg:sticky lg:top-6 lg:self-start">
        {/* Labels */}
        <div className="py-4 border-b">
          <div className="flex items-center justify-between mb-2">
            <h3 className="text-xs font-semibold text-muted-foreground uppercase tracking-wide">
              Labels
            </h3>
          </div>
          <div className="space-y-1">
            {availableLabels.map((label) => {
              const isSelected = selectedLabels.includes(label.name);
              return (
                <button
                  key={label.name}
                  type="button"
                  className={`flex items-center gap-2 w-full px-2 py-1.5 rounded-md text-left text-sm transition-colors ${
                    isSelected ? 'bg-muted' : 'hover:bg-muted/50'
                  }`}
                  onClick={() => toggleLabel(label.name)}
                >
                  <span
                    className="h-3 w-3 rounded-full flex-shrink-0"
                    style={{ backgroundColor: label.color }}
                  />
                  <span className="flex-1 truncate">{label.name}</span>
                  {isSelected && <Check className="h-4 w-4 text-primary flex-shrink-0" />}
                </button>
              );
            })}
          </div>
          {selectedLabels.length > 0 && (
            <div className="flex flex-wrap gap-1 mt-2 pt-2 border-t">
              {selectedLabels.map((labelName) => {
                const label = availableLabels.find((l) => l.name === labelName);
                return label ? (
                  <Badge
                    key={labelName}
                    variant="outline"
                    className="text-[11px] pr-1 cursor-pointer"
                    style={{
                      backgroundColor: `${label.color}18`,
                      borderColor: label.color,
                      color: label.color,
                    }}
                    onClick={() => toggleLabel(labelName)}
                  >
                    {label.name}
                    <X className="h-3 w-3 ml-1" />
                  </Badge>
                ) : null;
              })}
            </div>
          )}
        </div>

        {/* Assignees */}
        <div className="py-4 border-b">
          <div className="flex items-center justify-between mb-2">
            <h3 className="text-xs font-semibold text-muted-foreground uppercase tracking-wide">
              Assignees
            </h3>
          </div>
          <div className="space-y-1">
            {availableAssignees.map((assignee) => {
              const isSelected = selectedAssignees.includes(assignee.id);
              return (
                <button
                  key={assignee.id}
                  type="button"
                  className={`flex items-center gap-2 w-full px-2 py-1.5 rounded-md text-left text-sm transition-colors ${
                    isSelected ? 'bg-muted' : 'hover:bg-muted/50'
                  }`}
                  onClick={() => toggleAssignee(assignee.id)}
                >
                  <Avatar className="h-5 w-5">
                    <AvatarFallback className="text-[10px]">
                      {assignee.username.charAt(0).toUpperCase()}
                    </AvatarFallback>
                  </Avatar>
                  <span className="flex-1">{assignee.username}</span>
                  {isSelected && <Check className="h-4 w-4 text-primary flex-shrink-0" />}
                </button>
              );
            })}
          </div>
          {selectedAssignees.length > 0 && (
            <div className="flex flex-wrap gap-1 mt-2 pt-2 border-t">
              {selectedAssignees.map((userId) => {
                const username = assigneeById[userId]?.username ?? userId;
                return (
                  <span
                    key={userId}
                    className="inline-flex items-center gap-1 text-xs bg-muted px-2 py-0.5 rounded-full cursor-pointer hover:bg-muted/80"
                    onClick={() => toggleAssignee(userId)}
                  >
                    <Avatar className="h-4 w-4">
                      <AvatarFallback className="text-[8px]">
                        {username.charAt(0).toUpperCase()}
                      </AvatarFallback>
                    </Avatar>
                    {username}
                    <X className="h-3 w-3" />
                  </span>
                );
              })}
            </div>
          )}
        </div>

        {/* Milestone */}
        <div className="py-4 border-b">
          <div className="flex items-center justify-between mb-2">
            <h3 className="text-xs font-semibold text-muted-foreground uppercase tracking-wide">
              Milestone
            </h3>
          </div>
          <div className="space-y-1">
            {availableMilestones.map((milestone) => {
              const isSelected = selectedMilestone === milestone.title;
              return (
                <button
                  key={milestone.title}
                  type="button"
                  className={`flex items-center gap-2 w-full px-2 py-1.5 rounded-md text-left text-sm transition-colors ${
                    isSelected ? 'bg-muted' : 'hover:bg-muted/50'
                  }`}
                  onClick={() =>
                    setSelectedMilestone(isSelected ? '' : milestone.title)
                  }
                >
                  <Calendar className="h-3.5 w-3.5 text-muted-foreground flex-shrink-0" />
                  <div className="flex-1 min-w-0">
                    <p className="font-medium truncate">{milestone.title}</p>
                    <p className="text-xs text-muted-foreground truncate">
                      {milestone.description}
                      {milestone.dueOn &&
                        ` - Due ${formatDate(milestone.dueOn)}`}
                    </p>
                  </div>
                  {isSelected && <Check className="h-4 w-4 text-primary flex-shrink-0" />}
                </button>
              );
            })}
          </div>
        </div>

        {/* Priority */}
        <div className="py-4 border-b">
          <div className="flex items-center justify-between mb-2">
            <h3 className="text-xs font-semibold text-muted-foreground uppercase tracking-wide">
              Priority
            </h3>
          </div>
          <div className="space-y-1">
            {(['low', 'normal', 'high', 'critical'] as Priority[]).map((p) => {
              const isSelected = selectedPriority === p;
              const config = priorityConfig[p];
              return (
                <button
                  key={p}
                  type="button"
                  className={`flex items-center gap-2 w-full px-2 py-1.5 rounded-md text-left text-sm transition-colors ${
                    isSelected ? 'bg-muted' : 'hover:bg-muted/50'
                  }`}
                  onClick={() => setSelectedPriority(p)}
                >
                  <PriorityIcon priority={p} />
                  <span className={`flex-1 ${config.className}`}>{config.label}</span>
                  {isSelected && <Check className="h-4 w-4 text-primary flex-shrink-0" />}
                </button>
              );
            })}
          </div>
        </div>

        {/* Release */}
        <div className="py-4 border-b">
          <div className="flex items-center justify-between mb-2">
            <h3 className="text-xs font-semibold text-muted-foreground uppercase tracking-wide">
              Release
            </h3>
          </div>
          <div className="space-y-1">
            <button
              type="button"
              className={`flex items-center gap-2 w-full px-2 py-1.5 rounded-md text-left text-sm transition-colors ${
                selectedRelease === '' ? 'bg-muted' : 'hover:bg-muted/50'
              } text-muted-foreground`}
              onClick={() => setSelectedRelease('')}
            >
              <Package className="h-3.5 w-3.5" />
              <span className="flex-1">No release</span>
              {selectedRelease === '' && <Check className="h-4 w-4 text-primary flex-shrink-0" />}
            </button>
            {availableReleases.map((release) => {
              const isSelected = selectedRelease === release.tagName;
              return (
                <button
                  key={release.tagName}
                  type="button"
                  className={`flex items-center gap-2 w-full px-2 py-1.5 rounded-md text-left text-sm transition-colors ${
                    isSelected ? 'bg-muted' : 'hover:bg-muted/50'
                  }`}
                  onClick={() => setSelectedRelease(isSelected ? '' : release.tagName)}
                >
                  <Package className="h-3.5 w-3.5 text-muted-foreground" />
                  <span className="flex-1">{release.title}</span>
                  {isSelected && <Check className="h-4 w-4 text-primary flex-shrink-0" />}
                </button>
              );
            })}
          </div>
        </div>

        {/* Groups (tree view) */}
        <div className="py-4">
          <div className="flex items-center justify-between mb-2">
            <h3 className="text-xs font-semibold text-muted-foreground uppercase tracking-wide">
              Groups
            </h3>
          </div>
          <div className="space-y-0">
            {availableGroups.map((group) => (
              <GroupTreeItem
                key={group.path}
                node={group}
                selectedPaths={selectedGroupPaths}
                onToggle={toggleGroup}
                depth={0}
              />
            ))}
          </div>
          {selectedGroups.length > 0 && (
            <div className="flex flex-wrap gap-1 mt-2 pt-2 border-t">
              {selectedGroups.map((g) => (
                <span
                  key={g.path}
                  className="inline-flex items-center gap-1 text-xs bg-muted px-2 py-0.5 rounded-full cursor-pointer hover:bg-muted/80"
                  onClick={() => toggleGroup(g.path, g.name)}
                >
                  <FolderTree className="h-3 w-3" />
                  {g.name}
                  <X className="h-3 w-3" />
                </span>
              ))}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
