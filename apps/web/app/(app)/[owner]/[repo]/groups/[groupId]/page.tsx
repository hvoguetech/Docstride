'use client';
import { formatDate, formatDateTime } from '@/lib/format-date';

import { useParams } from 'next/navigation';
import { useState } from 'react';
import { useApi, apiFetch } from '@/lib/use-api';
import { Breadcrumb } from '@/components/navigation/breadcrumb';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Badge } from '@/components/ui/badge';
import { Progress } from '@/components/ui/progress';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Textarea } from '@/components/ui/textarea';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select';
import {
  Target,
  Edit,
  Plus,
  ChevronRight,
  GitBranch,
  Circle,
  CheckCircle2,
  ArrowUpRight,
  FolderTree,
  Clock,
  Layers,
  Loader2,
} from 'lucide-react';
import Link from 'next/link';

// Mock group data — used as fallback
const mockGroupData = {
  id: 'fallback',
  name: 'OAuth Integration',
  description:
    'Add OAuth providers (Google, GitHub, etc.) to support single sign-on and simplify the authentication flow for end users. This feature group tracks all provider integrations and the shared infrastructure needed.',
  kind: 'feature',
  color: '#10B981',
  state: 'open',
  position: 0,
  path: 'Authentication Epic / OAuth Integration',
  parentId: '1',
  createdAt: '2024-01-05T10:00:00Z',
  updatedAt: '2024-02-20T14:30:00Z',
  parent: {
    id: '1',
    name: 'Authentication Epic',
    kind: 'epic',
    color: '#3B82F6',
  },
  children: [
    {
      id: '3',
      name: 'Google OAuth',
      description: 'Implement Google OAuth sign-in flow',
      kind: 'feature',
      color: '#6366F1',
      state: 'closed',
      issueCount: 2,
      openIssueCount: 0,
    },
    {
      id: '4',
      name: 'GitHub OAuth',
      description: 'Implement GitHub OAuth sign-in flow',
      kind: 'feature',
      color: '#8B5CF6',
      state: 'open',
      issueCount: 3,
      openIssueCount: 2,
    },
  ],
  issues: [
    {
      id: 'ISS-101',
      number: 101,
      title: 'Set up OAuth2 provider abstraction layer',
      state: 'closed',
      priority: 'high',
      assignee: 'alice',
      labels: [{ name: 'backend', color: '#3B82F6' }],
      closedAt: '2024-02-01T09:00:00Z',
    },
    {
      id: 'ISS-102',
      number: 102,
      title: 'Create OAuth callback handling middleware',
      state: 'closed',
      priority: 'high',
      assignee: 'bob',
      labels: [{ name: 'backend', color: '#3B82F6' }],
      closedAt: '2024-02-05T14:00:00Z',
    },
    {
      id: 'ISS-103',
      number: 103,
      title: 'Design OAuth consent screen UI',
      state: 'closed',
      priority: 'medium',
      assignee: 'charlie',
      labels: [
        { name: 'frontend', color: '#10B981' },
        { name: 'design', color: '#EC4899' },
      ],
      closedAt: '2024-02-10T11:00:00Z',
    },
    {
      id: 'ISS-104',
      number: 104,
      title: 'Implement token refresh mechanism for OAuth providers',
      state: 'open',
      priority: 'high',
      assignee: 'alice',
      labels: [{ name: 'backend', color: '#3B82F6' }],
      closedAt: null,
    },
    {
      id: 'ISS-105',
      number: 105,
      title: 'Add OAuth error handling and user-facing error messages',
      state: 'open',
      priority: 'medium',
      assignee: null,
      labels: [
        { name: 'frontend', color: '#10B981' },
        { name: 'backend', color: '#3B82F6' },
      ],
      closedAt: null,
    },
  ],
  descendantIssueCount: 10,
  descendantOpenIssueCount: 4,
};

// Map API group response to the shape the UI expects
function mapApiGroup(apiGroup: any, groupId: string): any {
  return {
    id: apiGroup.id || groupId,
    name: apiGroup.name || '',
    description: apiGroup.description || '',
    kind: apiGroup.kind || 'feature',
    color: apiGroup.color || '#3B82F6',
    state: apiGroup.state || 'open',
    position: apiGroup.position ?? 0,
    path: apiGroup.path || '',
    parentId: apiGroup.parent_id ?? apiGroup.parentId ?? null,
    createdAt: apiGroup.created_at || apiGroup.createdAt || '',
    updatedAt: apiGroup.updated_at || apiGroup.updatedAt || '',
    parent: apiGroup.parent || null,
    children: (apiGroup.children || []).map((c: any) => ({
      id: c.id,
      name: c.name || '',
      description: c.description || '',
      kind: c.kind || 'feature',
      color: c.color || '#3B82F6',
      state: c.state || 'open',
      issueCount: c.issue_count ?? c.issueCount ?? 0,
      openIssueCount: c.issue_count_open ?? c.open_issue_count ?? c.openIssueCount ?? 0,
    })),
    issues: (apiGroup.issues || []).map((i: any) => ({
      id: i.id,
      number: i.number,
      title: i.title || '',
      state: i.state || 'open',
      priority: i.priority || 'medium',
      assignee: i.assignee?.username || i.assignee || null,
      labels: i.labels || [],
      closedAt: i.closed_at || i.closedAt || null,
    })),
    descendantIssueCount: apiGroup.descendant_issue_count ?? apiGroup.descendantIssueCount ?? 0,
    descendantOpenIssueCount: apiGroup.descendant_open_issue_count ?? apiGroup.descendantOpenIssueCount ?? 0,
  };
}

export default function GroupDetailPage() {
  const params = useParams();
  const owner = params.owner as string;
  const repo = params.repo as string;
  const groupId = params.groupId as string;

  const { data: apiGroup, loading, error, refetch } = useApi<any>(`/repos/${owner}/${repo}/groups/${groupId}`);

  // Edit group dialog state
  const [showEditDialog, setShowEditDialog] = useState(false);
  const [editName, setEditName] = useState('');
  const [editDescription, setEditDescription] = useState('');
  const [editKind, setEditKind] = useState('');
  const [editColor, setEditColor] = useState('');
  const [editSaving, setEditSaving] = useState(false);

  // Use API data when available, fallback to mock data
  const group = apiGroup
    ? mapApiGroup(apiGroup, groupId)
    : null;  // real data only — show not-found below instead of mock

  // Show loader while fetching
  if (loading) {
    return (
      <div className="flex items-center justify-center py-24">
        <Loader2 className="h-8 w-8 animate-spin text-muted-foreground" />
      </div>
    );
  }
  if (!group) {
    return (
      <div className="flex flex-col items-center justify-center py-24 text-center">
        <h2 className="text-lg font-semibold mb-1">Group not found</h2>
        <p className="text-sm text-muted-foreground">This group doesn&apos;t exist or was removed.</p>
      </div>
    );
  }

  const openEditDialog = () => {
    setEditName(group.name);
    setEditDescription(group.description || '');
    setEditKind(group.kind || 'feature');
    setEditColor(group.color || '#3B82F6');
    setShowEditDialog(true);
  };

  const handleSaveEdit = async () => {
    setEditSaving(true);
    try {
      await apiFetch(`/repos/${owner}/${repo}/groups/${groupId}`, {
        method: 'PATCH',
        body: JSON.stringify({
          name: editName.trim(),
          description: editDescription.trim(),
          kind: editKind,
          color: editColor,
        }),
      });
      setShowEditDialog(false);
      refetch();
    } catch (err) {
      console.error('Failed to update group:', err);
    } finally {
      setEditSaving(false);
    }
  };

  const handleAddChild = async () => {
    const name = prompt('Enter name for the new child group:');
    if (!name || !name.trim()) return;
    try {
      await apiFetch(`/repos/${owner}/${repo}/groups`, {
        method: 'POST',
        body: JSON.stringify({ name: name.trim(), parent_id: groupId }),
      });
      refetch();
    } catch (err) {
      console.error('Failed to create child group:', err);
    }
  };

  const totalIssues = group.issues.length;
  const closedIssues = group.issues.filter((i: any) => i.state === 'closed').length;
  const openIssues = group.issues.filter((i: any) => i.state === 'open').length;
  const progress = totalIssues > 0 ? Math.round((closedIssues / totalIssues) * 100) : 0;

  const descendantProgress =
    group.descendantIssueCount > 0
      ? Math.round(
          ((group.descendantIssueCount - group.descendantOpenIssueCount) /
            group.descendantIssueCount) *
            100
        )
      : 0;

  const breadcrumbs = [
    { title: 'Repositories', href: '/repositories' },
    { title: owner, href: `/${owner}` },
    { title: repo, href: `/${owner}/${repo}` },
    { title: 'Groups', href: `/${owner}/${repo}/groups` },
    { title: group.name, isCurrentPage: true },
  ];

  function getKindBadgeStyle(kind: string) {
    switch (kind) {
      case 'epic':
        return 'bg-purple-100 text-purple-800 border-purple-200';
      case 'feature':
        return 'bg-blue-100 text-blue-800 border-blue-200';
      case 'theme':
        return 'bg-amber-100 text-amber-800 border-amber-200';
      default:
        return 'bg-gray-100 text-gray-800 border-gray-200';
    }
  }

  function getPriorityStyle(priority: string) {
    switch (priority) {
      case 'high':
        return 'text-red-600';
      case 'medium':
        return 'text-yellow-600';
      case 'low':
        return 'text-green-600';
      default:
        return 'text-muted-foreground';
    }
  }

  return (
    <div className="space-y-6">
      <div className="container mx-auto px-4 py-4">
        <Breadcrumb items={breadcrumbs} />
      </div>

      {/* Error banner (still showing fallback data below) */}
      {error && (
        <div className="container mx-auto px-4">
          <div className="rounded-md bg-red-50 p-4">
            <p className="text-sm text-red-700">Failed to load group from API: {error}</p>
            <p className="text-xs text-red-500 mt-1">Showing mock data as fallback</p>
          </div>
        </div>
      )}

      <div className="container mx-auto px-4 py-6 space-y-6">
        {/* Header */}
        <div className="flex items-start justify-between">
          <div className="space-y-3">
            {/* Parent Breadcrumb Path */}
            {group.parent && (
              <div className="flex items-center space-x-1.5 text-sm text-muted-foreground">
                <FolderTree className="h-3.5 w-3.5" />
                <Link
                  href={`/${owner}/${repo}/groups/${group.parent.id}`}
                  className="hover:underline hover:text-foreground transition-colors"
                >
                  {group.parent.name}
                </Link>
                <ChevronRight className="h-3 w-3" />
                <span className="text-foreground font-medium">{group.name}</span>
              </div>
            )}

            <div className="flex items-center space-x-3">
              <div
                className="w-5 h-5 rounded-full ring-2 ring-offset-2 ring-offset-background flex-shrink-0"
                style={{ backgroundColor: group.color, ['--tw-ring-color' as any]: group.color }}
              />
              <h1 className="text-2xl font-bold">{group.name}</h1>
              {group.kind && (
                <span
                  className={`inline-flex items-center rounded-md border px-2 py-0.5 text-xs font-semibold uppercase tracking-wide ${getKindBadgeStyle(
                    group.kind
                  )}`}
                >
                  {group.kind}
                </span>
              )}
              <Badge variant={group.state === 'open' ? 'default' : 'secondary'}>
                {group.state}
              </Badge>
            </div>

            {group.description && (
              <p className="text-muted-foreground max-w-2xl leading-relaxed">
                {group.description}
              </p>
            )}

            <div className="flex items-center space-x-4 text-xs text-muted-foreground">
              {group.createdAt && (
                <span className="flex items-center space-x-1">
                  <Clock className="h-3 w-3" />
                  <span>Created {formatDate(group.createdAt)}</span>
                </span>
              )}
              {group.updatedAt && (
                <span className="flex items-center space-x-1">
                  <Clock className="h-3 w-3" />
                  <span>Updated {formatDate(group.updatedAt)}</span>
                </span>
              )}
            </div>
          </div>

          <div className="flex items-center space-x-2">
            <Button variant="outline" onClick={openEditDialog}>
              <Edit className="h-4 w-4 mr-2" />
              Edit Group
            </Button>
            <Button onClick={handleAddChild}>
              <Plus className="h-4 w-4 mr-2" />
              Add Child Group
            </Button>
          </div>
        </div>

        {/* Progress Cards */}
        <div className="grid gap-4 md:grid-cols-3">
          <Card>
            <CardContent className="p-6">
              <div className="space-y-3">
                <div className="flex items-center justify-between">
                  <span className="text-sm font-medium">Direct Issues</span>
                  <span className="text-2xl font-bold">{progress}%</span>
                </div>
                <Progress value={progress} className="h-2" />
                <div className="flex items-center justify-between text-xs text-muted-foreground">
                  <span className="flex items-center space-x-1">
                    <CheckCircle2 className="h-3 w-3 text-green-500" />
                    <span>{closedIssues} closed</span>
                  </span>
                  <span className="flex items-center space-x-1">
                    <Circle className="h-3 w-3 text-blue-500" />
                    <span>{openIssues} open</span>
                  </span>
                  <span>{totalIssues} total</span>
                </div>
              </div>
            </CardContent>
          </Card>
          <Card>
            <CardContent className="p-6">
              <div className="space-y-3">
                <div className="flex items-center justify-between">
                  <span className="text-sm font-medium">Including Descendants</span>
                  <span className="text-2xl font-bold">{descendantProgress}%</span>
                </div>
                <Progress value={descendantProgress} className="h-2" />
                <div className="flex items-center justify-between text-xs text-muted-foreground">
                  <span>
                    {group.descendantIssueCount - group.descendantOpenIssueCount} closed
                  </span>
                  <span>{group.descendantOpenIssueCount} open</span>
                  <span>{group.descendantIssueCount} total</span>
                </div>
              </div>
            </CardContent>
          </Card>
          <Card>
            <CardContent className="p-6">
              <div className="space-y-3">
                <div className="flex items-center justify-between">
                  <span className="text-sm font-medium">Child Groups</span>
                  <span className="text-2xl font-bold">{group.children.length}</span>
                </div>
                <div className="flex items-center space-x-2 text-xs text-muted-foreground">
                  <Layers className="h-3 w-3" />
                  <span>
                    {group.children.filter((c: any) => c.state === 'open').length} open,{' '}
                    {group.children.filter((c: any) => c.state === 'closed').length} closed
                  </span>
                </div>
              </div>
            </CardContent>
          </Card>
        </div>

        {/* Child Groups */}
        {group.children.length > 0 && (
          <Card>
            <CardHeader>
              <CardTitle className="text-lg">Child Groups</CardTitle>
              <CardDescription>
                Sub-groups within {group.name}
              </CardDescription>
            </CardHeader>
            <CardContent>
              <div className="space-y-2">
                {group.children.map((child: any) => {
                  const childProgress =
                    child.issueCount > 0
                      ? Math.round(
                          ((child.issueCount - child.openIssueCount) / child.issueCount) *
                            100
                        )
                      : 0;
                  return (
                    <div
                      key={child.id}
                      className="flex items-center justify-between p-3 rounded-lg border hover:bg-muted/50 transition-colors"
                    >
                      <div className="flex items-center space-x-3 min-w-0">
                        <div
                          className="w-3 h-3 rounded-full flex-shrink-0 ring-1 ring-inset ring-black/10"
                          style={{ backgroundColor: child.color }}
                        />
                        <Link
                          href={`/${owner}/${repo}/groups/${child.id}`}
                          className="font-medium hover:underline truncate text-sm"
                        >
                          {child.name}
                        </Link>
                        <span
                          className={`inline-flex items-center rounded-md border px-1.5 py-0.5 text-[10px] font-semibold uppercase tracking-wide ${getKindBadgeStyle(
                            child.kind
                          )}`}
                        >
                          {child.kind}
                        </span>
                        <Badge
                          variant={child.state === 'open' ? 'default' : 'secondary'}
                          className="text-[10px] px-1.5"
                        >
                          {child.state}
                        </Badge>
                      </div>
                      <div className="flex items-center space-x-4 flex-shrink-0">
                        <div className="flex items-center space-x-2 w-32">
                          <Progress value={childProgress} className="h-1.5 flex-1" />
                          <span className="text-xs text-muted-foreground w-8 text-right">
                            {childProgress}%
                          </span>
                        </div>
                        <div className="flex items-center space-x-1 text-xs text-muted-foreground">
                          <GitBranch className="h-3.5 w-3.5" />
                          <span>
                            {child.openIssueCount}/{child.issueCount}
                          </span>
                        </div>
                        <Link href={`/${owner}/${repo}/groups/${child.id}`}>
                          <ArrowUpRight className="h-4 w-4 text-muted-foreground hover:text-foreground" />
                        </Link>
                      </div>
                    </div>
                  );
                })}
              </div>
            </CardContent>
          </Card>
        )}

        {/* Issues */}
        <Card>
          <CardHeader>
            <div className="flex items-center justify-between">
              <div>
                <CardTitle className="text-lg">Issues</CardTitle>
                <CardDescription>
                  Issues directly assigned to this group
                </CardDescription>
              </div>
              <div className="flex items-center space-x-2">
                <Badge variant="outline" className="cursor-pointer hover:bg-secondary/50 px-3 py-1">
                  Direct only
                </Badge>
                <Badge variant="secondary" className="cursor-pointer hover:bg-secondary/80 px-3 py-1">
                  Include descendants
                </Badge>
              </div>
            </div>
          </CardHeader>
          <CardContent>
            {/* Open Issues */}
            {openIssues > 0 && (
              <div className="mb-6">
                <h4 className="text-sm font-semibold text-muted-foreground uppercase tracking-wide mb-3 flex items-center space-x-2">
                  <Circle className="h-3.5 w-3.5 text-green-500" />
                  <span>Open ({openIssues})</span>
                </h4>
                <div className="space-y-1">
                  {group.issues
                    .filter((i: any) => i.state === 'open')
                    .map((issue: any) => (
                      <div
                        key={issue.id}
                        className="flex items-center justify-between p-3 rounded-lg hover:bg-muted/50 transition-colors"
                      >
                        <div className="flex items-center space-x-3 min-w-0">
                          <Circle className="h-4 w-4 text-green-500 flex-shrink-0" />
                          <Link
                            href={`/${owner}/${repo}/issues/${issue.number}`}
                            className="font-medium hover:underline truncate text-sm"
                          >
                            {issue.title}
                          </Link>
                          <span className="text-xs text-muted-foreground flex-shrink-0">
                            #{issue.number}
                          </span>
                          {issue.labels.map((label: any) => (
                            <span
                              key={label.name}
                              className="inline-flex items-center rounded-full px-2 py-0.5 text-[10px] font-medium border"
                              style={{
                                backgroundColor: label.color + '20',
                                color: label.color,
                                borderColor: label.color + '40',
                              }}
                            >
                              {label.name}
                            </span>
                          ))}
                        </div>
                        <div className="flex items-center space-x-3 flex-shrink-0">
                          <span className={`text-xs font-medium ${getPriorityStyle(issue.priority)}`}>
                            {issue.priority}
                          </span>
                          {issue.assignee && (
                            <span className="text-xs text-muted-foreground">
                              @{issue.assignee}
                            </span>
                          )}
                        </div>
                      </div>
                    ))}
                </div>
              </div>
            )}

            {/* Closed Issues */}
            {closedIssues > 0 && (
              <div>
                <h4 className="text-sm font-semibold text-muted-foreground uppercase tracking-wide mb-3 flex items-center space-x-2">
                  <CheckCircle2 className="h-3.5 w-3.5 text-purple-500" />
                  <span>Closed ({closedIssues})</span>
                </h4>
                <div className="space-y-1">
                  {group.issues
                    .filter((i: any) => i.state === 'closed')
                    .map((issue: any) => (
                      <div
                        key={issue.id}
                        className="flex items-center justify-between p-3 rounded-lg hover:bg-muted/50 transition-colors opacity-70"
                      >
                        <div className="flex items-center space-x-3 min-w-0">
                          <CheckCircle2 className="h-4 w-4 text-purple-500 flex-shrink-0" />
                          <Link
                            href={`/${owner}/${repo}/issues/${issue.number}`}
                            className="font-medium hover:underline truncate text-sm line-through decoration-muted-foreground/40"
                          >
                            {issue.title}
                          </Link>
                          <span className="text-xs text-muted-foreground flex-shrink-0">
                            #{issue.number}
                          </span>
                          {issue.labels.map((label: any) => (
                            <span
                              key={label.name}
                              className="inline-flex items-center rounded-full px-2 py-0.5 text-[10px] font-medium border"
                              style={{
                                backgroundColor: label.color + '20',
                                color: label.color,
                                borderColor: label.color + '40',
                              }}
                            >
                              {label.name}
                            </span>
                          ))}
                        </div>
                        <div className="flex items-center space-x-3 flex-shrink-0">
                          {issue.closedAt && (
                            <span className="text-xs text-muted-foreground">
                              closed {formatDate(issue.closedAt)}
                            </span>
                          )}
                          {issue.assignee && (
                            <span className="text-xs text-muted-foreground">
                              @{issue.assignee}
                            </span>
                          )}
                        </div>
                      </div>
                    ))}
                </div>
              </div>
            )}
          </CardContent>
        </Card>
      </div>

      {/* Edit Group Dialog */}
      <Dialog open={showEditDialog} onOpenChange={setShowEditDialog}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Edit Group</DialogTitle>
            <DialogDescription>Update group details.</DialogDescription>
          </DialogHeader>
          <div className="space-y-4 py-2">
            <div className="space-y-2">
              <Label>Name</Label>
              <Input value={editName} onChange={(e) => setEditName(e.target.value)} />
            </div>
            <div className="space-y-2">
              <Label>Description</Label>
              <Textarea
                value={editDescription}
                onChange={(e) => setEditDescription(e.target.value)}
                rows={3}
              />
            </div>
            <div className="space-y-2">
              <Label>Kind</Label>
              <Select value={editKind} onValueChange={setEditKind}>
                <SelectTrigger>
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="epic">Epic</SelectItem>
                  <SelectItem value="feature">Feature</SelectItem>
                  <SelectItem value="theme">Theme</SelectItem>
                </SelectContent>
              </Select>
            </div>
            <div className="space-y-2">
              <Label>Color</Label>
              <div className="flex items-center space-x-2 flex-wrap gap-y-2">
                {['#3B82F6', '#10B981', '#EF4444', '#F59E0B', '#8B5CF6', '#EC4899', '#06B6D4', '#F97316', '#84CC16', '#64748B'].map((c) => (
                  <button
                    key={c}
                    className={`w-7 h-7 rounded-full border-2 transition-all ${
                      editColor === c
                        ? 'border-foreground scale-110 ring-2 ring-offset-2 ring-foreground/20'
                        : 'border-transparent hover:scale-105'
                    }`}
                    style={{ backgroundColor: c }}
                    onClick={() => setEditColor(c)}
                  />
                ))}
                <Input
                  type="color"
                  value={editColor}
                  onChange={(e) => setEditColor(e.target.value)}
                  className="w-9 h-7 p-0.5 cursor-pointer"
                />
              </div>
            </div>
          </div>
          <DialogFooter>
            <Button variant="outline" onClick={() => setShowEditDialog(false)}>Cancel</Button>
            <Button onClick={handleSaveEdit} disabled={!editName.trim() || editSaving}>
              {editSaving ? <Loader2 className="h-4 w-4 mr-2 animate-spin" /> : null}
              Save Changes
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}
