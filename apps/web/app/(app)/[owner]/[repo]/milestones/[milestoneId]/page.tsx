'use client';
import { formatDate, formatDateTime } from '@/lib/format-date';

import { useState } from 'react';
import { useParams } from 'next/navigation';
import { useApi, apiFetch } from '@/lib/use-api';
import { Breadcrumb } from '@/components/navigation/breadcrumb';
import { AssetManager } from '@/components/artifacts/asset-manager';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Badge } from '@/components/ui/badge';
import { Progress } from '@/components/ui/progress';
import { Avatar, AvatarFallback } from '@/components/ui/avatar';
import { Input } from '@/components/ui/input';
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
  Calendar,
  CheckCircle,
  Circle,
  Clock,
  AlertCircle,
  Plus,
  Edit,
  Loader2,
  Package,
  Search,
  X,
  ArrowLeft,
} from 'lucide-react';
import Link from '@/components/app-link';
import { useIssueKey, issueHref } from '@/lib/issue-key';

interface Milestone {
  id: string;
  title: string;
  description: string;
  state: 'open' | 'closed';
  due_date: string | null;
  release_id: string | null;
  created_at: string;
  updated_at: string;
}

interface Issue {
  id: string;
  number: number;
  title: string;
  state: 'open' | 'closed';
  priority: string;
  milestone_id: string | null;
  labels: { name: string; color: string }[];
  assignees: { username: string }[];
  created_at: string;
  closed_at: string | null;
}

export default function MilestoneDetailPage() {
  const issueKeyOf = useIssueKey();
  const params = useParams();
  const owner = params.owner as string;
  const repo = params.repo as string;
  const milestoneId = params.milestoneId as string;

  // Fetch milestones and find the current one
  const { data: milestonesData, loading: loadingMilestones, error: milestonesError, refetch: refetchMilestones } = useApi<any[]>(
    `/repos/${owner}/${repo}/issues/milestones`
  );

  // Fetch all issues to filter by milestone
  const { data: issuesData, loading: loadingIssues, refetch: refetchIssues } = useApi<{ issues: Issue[] }>(
    `/repos/${owner}/${repo}/issues?limit=100`
  );

  // Fetch releases for the release selector
  const { data: releasesData } = useApi<{ releases: any[] }>(`/repos/${owner}/${repo}/releases`);
  const availableReleases = releasesData?.releases || [];

  // Edit dialog state
  const [showEditDialog, setShowEditDialog] = useState(false);
  const [editTitle, setEditTitle] = useState('');
  const [editDescription, setEditDescription] = useState('');
  const [editDueDate, setEditDueDate] = useState('');
  const [editReleaseId, setEditReleaseId] = useState<string>('none');
  const [saving, setSaving] = useState(false);

  // Add issue dialog state
  const [showAddIssueDialog, setShowAddIssueDialog] = useState(false);
  const [issueSearch, setIssueSearch] = useState('');
  const [addingIssueNumber, setAddingIssueNumber] = useState<number | null>(null);

  // Close/reopen loading
  const [togglingState, setTogglingState] = useState(false);

  // Find milestone from the list
  const milestone = milestonesData?.find((m: any) => m.id === milestoneId) || null;

  // Filter issues belonging to this milestone
  const allIssues = issuesData?.issues || [];
  const milestoneIssues = allIssues.filter((i) => i.milestone_id === milestoneId);
  const openIssues = milestoneIssues.filter((i) => i.state === 'open');
  const closedIssues = milestoneIssues.filter((i) => i.state === 'closed');
  const totalIssues = milestoneIssues.length;
  const progress = totalIssues > 0 ? Math.round((closedIssues.length / totalIssues) * 100) : 0;

  // Issues available to add (not already in this milestone)
  const availableIssues = allIssues.filter((i) => i.milestone_id !== milestoneId);
  const filteredAvailableIssues = availableIssues.filter((i) =>
    !issueSearch ||
    i.title?.toLowerCase().includes(issueSearch.toLowerCase()) ||
    String(i.number).includes(issueSearch)
  );

  // Loading state
  if (loadingMilestones || !milestonesData) {
    return (
      <div className="flex items-center justify-center py-24">
        <Loader2 className="h-8 w-8 animate-spin text-muted-foreground" />
      </div>
    );
  }

  // Milestone not found
  if (!milestone) {
    return (
      <div className="space-y-6">
        <div className="container mx-auto px-4 py-4">
          <Link href={`/${owner}/${repo}/milestones`} className="flex items-center gap-2 text-sm text-muted-foreground hover:text-primary">
            <ArrowLeft className="h-4 w-4" />
            Back to milestones
          </Link>
        </div>
        <div className="container mx-auto px-4 py-12 text-center">
          <Target className="h-10 w-10 text-muted-foreground mx-auto mb-3" />
          <h3 className="text-lg font-semibold mb-1">Milestone not found</h3>
          <p className="text-muted-foreground text-sm mb-4">
            {milestonesError ? `Error: ${milestonesError}` : 'The milestone you are looking for does not exist.'}
          </p>
          <Button asChild>
            <Link href={`/${owner}/${repo}/milestones`}>View all milestones</Link>
          </Button>
        </div>
      </div>
    );
  }

  const isOverdue = milestone.due_date && new Date(milestone.due_date) < new Date() && milestone.state !== 'closed';
  const dueDate = milestone.due_date ? new Date(milestone.due_date) : null;

  const breadcrumbs = [
    { title: 'Repositories', href: '/repositories' },
    { title: owner, href: `/${owner}` },
    { title: repo, href: `/${owner}/${repo}` },
    { title: 'Milestones', href: `/${owner}/${repo}/milestones` },
    { title: milestone.title, isCurrentPage: true },
  ];

  // Edit dialog
  const openEditDialog = () => {
    setEditTitle(milestone.title);
    setEditDescription(milestone.description || '');
    setEditDueDate(milestone.due_date ? milestone.due_date.split('T')[0] : '');
    setEditReleaseId(milestone.release_id || 'none');
    setShowEditDialog(true);
  };

  const handleSaveEdit = async () => {
    setSaving(true);
    try {
      await apiFetch(`/repos/${owner}/${repo}/issues/milestones/${milestoneId}`, {
        method: 'PATCH',
        body: JSON.stringify({
          title: editTitle.trim(),
          description: editDescription.trim(),
          due_date: editDueDate || null,
          release_id: editReleaseId === 'none' ? null : editReleaseId,
        }),
      });
      setShowEditDialog(false);
      refetchMilestones();
    } catch (err) {
      console.error('Failed to update milestone:', err);
    } finally {
      setSaving(false);
    }
  };

  // Toggle close/reopen
  const handleToggleState = async () => {
    setTogglingState(true);
    try {
      const newState = milestone.state === 'open' ? 'closed' : 'open';
      await apiFetch(`/repos/${owner}/${repo}/issues/milestones/${milestoneId}`, {
        method: 'PATCH',
        body: JSON.stringify({ state: newState }),
      });
      refetchMilestones();
    } catch (err) {
      console.error('Failed to toggle milestone state:', err);
    } finally {
      setTogglingState(false);
    }
  };

  // Add issue to milestone
  const handleAddIssue = async (issueNumber: number) => {
    setAddingIssueNumber(issueNumber);
    try {
      await apiFetch(`/repos/${owner}/${repo}/issues/${issueNumber}`, {
        method: 'PATCH',
        body: JSON.stringify({ milestone_id: milestoneId }),
      });
      refetchIssues();
      refetchMilestones();
    } catch (err) {
      console.error('Failed to add issue to milestone:', err);
    } finally {
      setAddingIssueNumber(null);
    }
  };

  // Remove issue from milestone
  const handleRemoveIssue = async (issueNumber: number) => {
    try {
      await apiFetch(`/repos/${owner}/${repo}/issues/${issueNumber}`, {
        method: 'PATCH',
        body: JSON.stringify({ milestone_id: null }),
      });
      refetchIssues();
      refetchMilestones();
    } catch (err) {
      console.error('Failed to remove issue from milestone:', err);
    }
  };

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

      <div className="container mx-auto px-4 py-6 space-y-6">
        {/* Header */}
        <div className="flex items-start justify-between">
          <div className="space-y-3">
            <div className="flex items-center space-x-3 flex-wrap gap-y-2">
              <Target className="h-6 w-6 text-muted-foreground" />
              <h1 className="t-h1">{milestone.title}</h1>
              <Badge
                className={
                  milestone.state === 'open'
                    ? 'bg-green-100 text-green-800 dark:bg-green-900/30 dark:text-green-300'
                    : 'bg-purple-100 text-purple-800 dark:bg-purple-900/30 dark:text-purple-300'
                }
              >
                {milestone.state === 'open' ? (
                  <Circle className="h-3 w-3 mr-1" />
                ) : (
                  <CheckCircle className="h-3 w-3 mr-1" />
                )}
                {milestone.state}
              </Badge>
              {isOverdue && (
                <Badge variant="destructive" className="text-xs">
                  <AlertCircle className="h-3 w-3 mr-1" />
                  Overdue
                </Badge>
              )}
              {milestone.release_id && (() => {
                const rel = availableReleases.find((r: any) => r.id === milestone.release_id);
                return rel ? (
                  <Link
                    href={`/${owner}/${repo}/releases/${rel.id}`}
                    className="flex items-center gap-1 text-xs px-2 py-0.5 rounded-full bg-muted hover:bg-muted/80 transition-colors"
                  >
                    <Package className="h-3 w-3" />
                    {rel.name}
                  </Link>
                ) : null;
              })()}
            </div>

            {milestone.description && (
              <p className="text-muted-foreground max-w-2xl leading-relaxed">
                {milestone.description}
              </p>
            )}

            <div className="flex items-center space-x-6 text-sm text-muted-foreground">
              {dueDate && (
                <div className="flex items-center space-x-1.5">
                  <Calendar className="h-3.5 w-3.5" />
                  <span>
                    Due:{' '}
                    {formatDate(dueDate)}
                  </span>
                </div>
              )}
              {!dueDate && (
                <div className="flex items-center space-x-1.5">
                  <Calendar className="h-3.5 w-3.5" />
                  <span className="italic">No due date</span>
                </div>
              )}
              {milestone.release_id && (
                <div className="flex items-center space-x-1.5">
                  <Package className="h-3.5 w-3.5" />
                  <span>Linked to a release</span>
                </div>
              )}
              {milestone.created_at && (
                <div className="flex items-center space-x-1.5">
                  <Clock className="h-3.5 w-3.5" />
                  <span>
                    Created{' '}
                    {formatDate(milestone.created_at)}
                  </span>
                </div>
              )}
            </div>
          </div>

          <div className="flex items-center space-x-2 flex-shrink-0">
            <Button variant="outline" onClick={openEditDialog}>
              <Edit className="h-4 w-4 mr-2" />
              Edit Milestone
            </Button>
            <Button
              variant={milestone.state === 'open' ? 'secondary' : 'default'}
              onClick={handleToggleState}
              disabled={togglingState}
            >
              {togglingState ? (
                <Loader2 className="h-4 w-4 mr-2 animate-spin" />
              ) : milestone.state === 'open' ? (
                <CheckCircle className="h-4 w-4 mr-2" />
              ) : (
                <Circle className="h-4 w-4 mr-2" />
              )}
              {milestone.state === 'open' ? 'Close Milestone' : 'Reopen Milestone'}
            </Button>
          </div>
        </div>

        {/* Progress Bar */}
        <Card>
          <CardContent className="p-6">
            <div className="space-y-4">
              <div className="flex items-center justify-between">
                <div>
                  <h3 className="text-lg font-semibold">Milestone Progress</h3>
                  <p className="text-sm text-muted-foreground">
                    {closedIssues.length} of {totalIssues} issues completed
                  </p>
                </div>
                <div className="text-right">
                  <span className="text-3xl font-bold">{progress}%</span>
                  <p className="text-sm text-muted-foreground">complete</p>
                </div>
              </div>
              <Progress value={progress} className="h-3" />
              <div className="grid grid-cols-3 gap-4 pt-2">
                <div className="text-center p-3 bg-muted/30 rounded-lg">
                  <div className="text-lg font-bold text-green-600">{openIssues.length}</div>
                  <div className="text-xs text-muted-foreground">Open</div>
                </div>
                <div className="text-center p-3 bg-muted/30 rounded-lg">
                  <div className="text-lg font-bold text-purple-600">{closedIssues.length}</div>
                  <div className="text-xs text-muted-foreground">Closed</div>
                </div>
                <div className="text-center p-3 bg-muted/30 rounded-lg">
                  <div className="text-lg font-bold">{totalIssues}</div>
                  <div className="text-xs text-muted-foreground">Total</div>
                </div>
              </div>
            </div>
          </CardContent>
        </Card>

        {/* Shipped artifacts — the builds released against this milestone (atlas #506) */}
        <Card>
          <CardHeader>
            <div className="flex items-center space-x-2">
              <Package className="h-4 w-4 text-muted-foreground" />
              <CardTitle className="text-lg">Shipped artifacts</CardTitle>
            </div>
          </CardHeader>
          <CardContent>
            <AssetManager owner={owner} repo={repo} ownerType="milestone" ownerRef={milestoneId} />
          </CardContent>
        </Card>

        {/* Open Issues */}
        <Card>
          <CardHeader>
            <div className="flex items-center justify-between">
              <div className="flex items-center space-x-2">
                <Circle className="h-4 w-4 text-green-500" />
                <CardTitle className="text-lg">Open Issues ({openIssues.length})</CardTitle>
              </div>
              <div className="flex items-center gap-2">
                <Badge variant="outline">{openIssues.length} remaining</Badge>
                <Button variant="outline" size="sm" onClick={() => { setIssueSearch(''); setShowAddIssueDialog(true); }}>
                  <Plus className="h-3 w-3 mr-1" />
                  Add Issue
                </Button>
              </div>
            </div>
          </CardHeader>
          <CardContent>
            {loadingIssues ? (
              <div className="py-8 text-center">
                <Loader2 className="h-6 w-6 animate-spin mx-auto text-muted-foreground" />
                <p className="text-sm text-muted-foreground mt-2">Loading issues...</p>
              </div>
            ) : openIssues.length === 0 ? (
              <div className="py-8 text-center text-sm text-muted-foreground">
                No open issues in this milestone.
              </div>
            ) : (
              <div className="space-y-1">
                {openIssues.map((issue) => (
                  <div
                    key={issue.id}
                    className="flex items-center justify-between p-3 rounded-lg hover:bg-muted/50 transition-colors"
                  >
                    <div className="flex items-center space-x-3 min-w-0">
                      <Circle className="h-4 w-4 text-green-500 flex-shrink-0" />
                      <Link
                        href={issueHref(owner, repo, issue.number, issue.title)}
                        className="font-medium hover:underline truncate text-sm"
                      >
                        {issue.title}
                      </Link>
                      <span className="text-xs text-muted-foreground flex-shrink-0">
                        {issueKeyOf(issue.number)}
                      </span>
                      {(issue.labels || []).map((label) => (
                        <span
                          key={label.name}
                          className="hidden sm:inline-flex items-center rounded-full px-2 py-0.5 text-[10px] font-medium border flex-shrink-0"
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
                      {issue.assignees && issue.assignees.length > 0 && (
                        <Avatar className="h-5 w-5">
                          <AvatarFallback className="text-[9px]">
                            {issue.assignees[0].username.charAt(0).toUpperCase()}
                          </AvatarFallback>
                        </Avatar>
                      )}
                      <Button
                        variant="ghost"
                        size="sm"
                        className="h-6 w-6 p-0 text-muted-foreground hover:text-red-500"
                        onClick={() => handleRemoveIssue(issue.number)}
                        title="Remove from milestone"
                      >
                        <X className="h-3 w-3" />
                      </Button>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </CardContent>
        </Card>

        {/* Closed Issues */}
        <Card>
          <CardHeader>
            <div className="flex items-center justify-between">
              <div className="flex items-center space-x-2">
                <CheckCircle className="h-4 w-4 text-purple-500" />
                <CardTitle className="text-lg">Closed Issues ({closedIssues.length})</CardTitle>
              </div>
              <Badge variant="secondary">{closedIssues.length} completed</Badge>
            </div>
          </CardHeader>
          <CardContent>
            {loadingIssues ? (
              <div className="py-8 text-center">
                <Loader2 className="h-6 w-6 animate-spin mx-auto text-muted-foreground" />
              </div>
            ) : closedIssues.length === 0 ? (
              <div className="py-8 text-center text-sm text-muted-foreground">
                No closed issues in this milestone.
              </div>
            ) : (
              <div className="space-y-1">
                {closedIssues.map((issue) => (
                  <div
                    key={issue.id}
                    className="flex items-center justify-between p-3 rounded-lg hover:bg-muted/50 transition-colors opacity-70"
                  >
                    <div className="flex items-center space-x-3 min-w-0">
                      <CheckCircle className="h-4 w-4 text-purple-500 flex-shrink-0" />
                      <Link
                        href={issueHref(owner, repo, issue.number, issue.title)}
                        className="font-medium hover:underline truncate text-sm line-through decoration-muted-foreground/40"
                      >
                        {issue.title}
                      </Link>
                      <span className="text-xs text-muted-foreground flex-shrink-0">
                        {issueKeyOf(issue.number)}
                      </span>
                    </div>
                    <div className="flex items-center space-x-3 flex-shrink-0">
                      {issue.closed_at && (
                        <span className="text-xs text-muted-foreground">
                          {formatDate(issue.closed_at)}
                        </span>
                      )}
                      {issue.assignees && issue.assignees.length > 0 && (
                        <Avatar className="h-5 w-5">
                          <AvatarFallback className="text-[9px]">
                            {issue.assignees[0].username.charAt(0).toUpperCase()}
                          </AvatarFallback>
                        </Avatar>
                      )}
                      <Button
                        variant="ghost"
                        size="sm"
                        className="h-6 w-6 p-0 text-muted-foreground hover:text-red-500"
                        onClick={() => handleRemoveIssue(issue.number)}
                        title="Remove from milestone"
                      >
                        <X className="h-3 w-3" />
                      </Button>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </CardContent>
        </Card>
      </div>

      {/* Add Issue Dialog */}
      <Dialog open={showAddIssueDialog} onOpenChange={setShowAddIssueDialog}>
        <DialogContent className="max-w-lg max-h-[70vh] flex flex-col">
          <DialogHeader>
            <DialogTitle>Add Issues to Milestone</DialogTitle>
            <DialogDescription>
              Search and add issues to {milestone.title}
            </DialogDescription>
          </DialogHeader>
          <div className="py-2">
            <div className="relative">
              <Search className="absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-muted-foreground" />
              <Input
                placeholder="Search issues by title or number..."
                value={issueSearch}
                onChange={(e) => setIssueSearch(e.target.value)}
                className="pl-9"
              />
            </div>
          </div>
          <div className="overflow-y-auto space-y-1" style={{ maxHeight: '50vh' }}>
            {loadingIssues && (
              <div className="py-8 text-center">
                <Loader2 className="h-6 w-6 animate-spin mx-auto text-muted-foreground" />
                <p className="text-sm text-muted-foreground mt-2">Loading issues...</p>
              </div>
            )}
            {!loadingIssues && filteredAvailableIssues.map((issue) => (
              <div
                key={issue.id}
                className="flex items-center justify-between p-2.5 rounded-lg hover:bg-muted/50 border"
              >
                <div className="flex items-center gap-2 min-w-0 flex-1">
                  {issue.state === 'open' ? (
                    <Circle className="h-4 w-4 text-green-500 flex-shrink-0" />
                  ) : (
                    <CheckCircle className="h-4 w-4 text-purple-500 flex-shrink-0" />
                  )}
                  <span className="text-xs text-muted-foreground flex-shrink-0">{issueKeyOf(issue.number)}</span>
                  <span className="text-sm font-medium truncate">{issue.title}</span>
                  {(issue.labels || []).slice(0, 2).map((l) => (
                    <Badge
                      key={l.name}
                      variant="outline"
                      className="text-[10px] px-1.5 py-0 flex-shrink-0"
                      style={{ borderColor: l.color, color: l.color }}
                    >
                      {l.name}
                    </Badge>
                  ))}
                </div>
                <Button
                  variant="outline"
                  size="sm"
                  className="flex-shrink-0 ml-2"
                  disabled={addingIssueNumber === issue.number}
                  onClick={() => handleAddIssue(issue.number)}
                >
                  {addingIssueNumber === issue.number ? (
                    <Loader2 className="h-3 w-3 animate-spin" />
                  ) : (
                    <Plus className="h-3 w-3" />
                  )}
                </Button>
              </div>
            ))}
            {!loadingIssues && filteredAvailableIssues.length === 0 && (
              <div className="py-8 text-center text-sm text-muted-foreground">
                {issueSearch
                  ? 'No issues match your search.'
                  : 'No available issues to add. All issues are already in this milestone.'}
              </div>
            )}
          </div>
          <DialogFooter>
            <Button variant="outline" onClick={() => setShowAddIssueDialog(false)}>
              Done
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      {/* Edit Milestone Dialog */}
      <Dialog open={showEditDialog} onOpenChange={setShowEditDialog}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Edit Milestone</DialogTitle>
            <DialogDescription>Update milestone details.</DialogDescription>
          </DialogHeader>
          <div className="space-y-4 py-2">
            <div className="space-y-1">
              <label className="text-sm font-medium">Title</label>
              <Input value={editTitle} onChange={(e) => setEditTitle(e.target.value)} />
            </div>
            <div className="space-y-1">
              <label className="text-sm font-medium">Description</label>
              <textarea
                className="flex min-h-[80px] w-full rounded-md border border-input bg-background px-3 py-2 text-sm ring-offset-background placeholder:text-muted-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2"
                value={editDescription}
                onChange={(e) => setEditDescription(e.target.value)}
              />
            </div>
            <div className="space-y-1">
              <label className="text-sm font-medium">Due Date</label>
              <Input type="date" value={editDueDate} onChange={(e) => setEditDueDate(e.target.value)} />
            </div>
            <div className="space-y-1">
              <label className="text-sm font-medium">Release</label>
              <Select value={editReleaseId} onValueChange={setEditReleaseId}>
                <SelectTrigger>
                  <SelectValue placeholder="Assign to a release" />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="none">No release</SelectItem>
                  {availableReleases.map((r: any) => (
                    <SelectItem key={r.id} value={r.id}>
                      <span className="flex items-center gap-2">
                        <Package className="h-3.5 w-3.5" />
                        {r.name}
                      </span>
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
              <p className="text-xs text-muted-foreground">Link this milestone to a release for rollup progress tracking.</p>
            </div>
          </div>
          <DialogFooter>
            <Button variant="outline" onClick={() => setShowEditDialog(false)}>Cancel</Button>
            <Button onClick={handleSaveEdit} disabled={!editTitle.trim() || saving}>
              {saving ? <Loader2 className="h-4 w-4 mr-2 animate-spin" /> : null}
              Save Changes
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}
