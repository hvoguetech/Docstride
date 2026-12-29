'use client';

import { useState, useEffect } from 'react';
import { useParams } from 'next/navigation';
import { apiFetch } from '@/lib/use-api';
import { RepoPage, RepoPrimaryButton, RepoSearch, RepoTab, RepoEmpty } from '@/components/shell/repo-page';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Badge } from '@/components/ui/badge';
import { Progress } from '@/components/ui/progress';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select';
import {
  Plus,
  Search,
  Calendar,
  MoreHorizontal,
  Edit,
  Trash2,
  CheckCircle,
  AlertCircle,
  Clock,
  Target,
  Archive,
  Package,
  ArrowRight,
} from 'lucide-react';
import Link from '@/components/app-link';

interface Release {
  id: string;
  name: string;
  state: string;
}

interface Milestone {
  id: string;
  title: string;
  description: string;
  state: 'open' | 'closed';
  dueDate: string | null;
  openIssues: number;
  closedIssues: number;
  releaseId: string | null;
  createdAt: string;
  updatedAt: string;
}

function relativeTime(dateStr: string): string {
  const date = new Date(dateStr);
  const now = new Date();
  const days = Math.floor((now.getTime() - date.getTime()) / (1000 * 60 * 60 * 24));
  if (days === 0) return 'today';
  if (days === 1) return 'yesterday';
  if (days < 30) return `${days} days ago`;
  const months = Math.floor(days / 30);
  return months === 1 ? '1 month ago' : `${months} months ago`;
}

function daysUntil(dateStr: string): { text: string; overdue: boolean } {
  const days = Math.ceil((new Date(dateStr).getTime() - Date.now()) / (1000 * 60 * 60 * 24));
  if (days < 0) return { text: `${Math.abs(days)} days overdue`, overdue: true };
  if (days === 0) return { text: 'Due today', overdue: false };
  if (days === 1) return { text: 'Due tomorrow', overdue: false };
  return { text: `${days} days remaining`, overdue: false };
}

const releaseStateBadge = (state: string) => {
  switch (state) {
    case 'in_progress': return <Badge className="bg-blue-100 text-blue-700 border-blue-200">In Progress</Badge>;
    case 'planned': return <Badge className="bg-amber-100 text-amber-700 border-amber-200">Planned</Badge>;
    case 'released': return <Badge className="bg-green-100 text-green-700 border-green-200">Released</Badge>;
    default: return <Badge variant="secondary">{state}</Badge>;
  }
};

export default function MilestonesPage() {
  const params = useParams();
  const owner = params.owner as string;
  const repo = params.repo as string;

  const [milestones, setMilestones] = useState<Milestone[]>([]);

  // Fetch milestones from API
  useEffect(() => {
    apiFetch<any[]>(`/repos/${owner}/${repo}/issues/milestones`)
      .then((data) => {
        if (data && data.length > 0) {
          const mapped: Milestone[] = data.map((m: any) => ({
            id: m.id,
            title: m.title,
            description: m.description || '',
            state: m.state as 'open' | 'closed',
            dueDate: m.due_date ? m.due_date.split('T')[0] : null,
            openIssues: 0, // API doesn't return counts yet
            closedIssues: 0,
            releaseId: m.release_id || null,
            createdAt: m.created_at?.split('T')[0] || '',
            updatedAt: m.updated_at?.split('T')[0] || '',
          }));
          setMilestones(mapped);
        }
      })
      .catch(() => {}); // Fallback to mock
  }, [owner, repo]);

  // Fetch releases from API (replace hardcoded mock)
  const [apiReleases, setApiReleases] = useState<Release[]>([]);
  useEffect(() => {
    apiFetch<{ releases: any[] }>(`/repos/${owner}/${repo}/releases`)
      .then((data) => {
        if (data.releases) {
          setApiReleases(data.releases.map((r: any) => ({
            id: r.id,
            name: r.name,
            state: r.state,
          })));
        }
      })
      .catch(() => {});
  }, [owner, repo]);

  // Real releases only; empty when none
  const activeReleases = apiReleases;

  const [search, setSearch] = useState('');
  const [stateFilter, setStateFilter] = useState<'open' | 'closed'>('open');
  const [releaseFilter, setReleaseFilter] = useState<string>('all');
  const [showCreateDialog, setShowCreateDialog] = useState(false);
  const [editingMilestone, setEditingMilestone] = useState<Milestone | null>(null);

  // Form state
  const [formTitle, setFormTitle] = useState('');
  const [formDescription, setFormDescription] = useState('');
  const [formDueDate, setFormDueDate] = useState('');
  const [formReleaseId, setFormReleaseId] = useState<string>('none');

  const filtered = milestones.filter((m) => {
    if (m.state !== stateFilter) return false;
    if (search && !m.title.toLowerCase().includes(search.toLowerCase())) return false;
    if (releaseFilter !== 'all') {
      if (releaseFilter === 'unassigned' && m.releaseId !== null) return false;
      if (releaseFilter !== 'unassigned' && m.releaseId !== releaseFilter) return false;
    }
    return true;
  });

  const openCount = milestones.filter((m) => m.state === 'open').length;
  const closedCount = milestones.filter((m) => m.state === 'closed').length;

  // Group milestones by release for the grouped view
  const groupedByRelease = activeReleases
    .map((release) => ({
      release,
      milestones: filtered.filter((m) => m.releaseId === release.id),
    }))
    .filter((g) => g.milestones.length > 0);

  const unassigned = filtered.filter((m) => m.releaseId === null);

  const handleCreate = async () => {
    if (!formTitle.trim()) return;
    const newMilestone: Milestone = {
      id: `ms-${Date.now()}`,
      title: formTitle.trim(),
      description: formDescription.trim(),
      state: 'open',
      dueDate: formDueDate || null,
      openIssues: 0,
      closedIssues: 0,
      releaseId: formReleaseId === 'none' ? null : formReleaseId,
      createdAt: new Date().toISOString().split('T')[0],
      updatedAt: new Date().toISOString().split('T')[0],
    };
    setMilestones((prev) => [newMilestone, ...prev]);
    resetForm();
    setShowCreateDialog(false);
    try {
      await apiFetch(`/repos/${owner}/${repo}/issues/milestones`, {
        method: 'POST',
        body: JSON.stringify({
          title: newMilestone.title, description: newMilestone.description,
          due_date: newMilestone.dueDate || null, release_id: newMilestone.releaseId,
        }),
      });
    } catch (err) {
      // Keep optimistic UI even if API fails
      console.error('Failed to create milestone via API:', err);
    }
  };

  const handleEdit = async () => {
    if (!editingMilestone || !formTitle.trim()) return;
    const id = editingMilestone.id;
    const title = formTitle.trim();
    const description = formDescription.trim();
    const due_date = formDueDate || null;
    const release_id = formReleaseId === 'none' ? null : formReleaseId;
    setMilestones((prev) =>
      prev.map((m) => (m.id === id ? { ...m, title, description, dueDate: due_date, releaseId: release_id } : m))
    );
    resetForm();
    setEditingMilestone(null);
    try {
      await apiFetch(`/repos/${owner}/${repo}/issues/milestones/${id}`, {
        method: 'PATCH',
        body: JSON.stringify({ title, description, due_date, release_id }),
      });
    } catch (err) {
      console.error('Failed to update milestone via API:', err);
    }
  };

  const handleToggleState = async (id: string) => {
    const current = milestones.find((m) => m.id === id);
    const next = current && current.state === 'open' ? 'closed' : 'open';
    setMilestones((prev) => prev.map((m) => (m.id === id ? { ...m, state: next } : m)));
    try {
      await apiFetch(`/repos/${owner}/${repo}/issues/milestones/${id}`, {
        method: 'PATCH',
        body: JSON.stringify({ state: next }),
      });
    } catch (err) {
      console.error('Failed to update milestone state via API:', err);
    }
  };

  const handleDelete = async (id: string) => {
    setMilestones((prev) => prev.filter((m) => m.id !== id));
    try {
      await apiFetch(`/repos/${owner}/${repo}/issues/milestones/${id}`, { method: 'DELETE' });
    } catch (err) {
      console.error('Failed to delete milestone via API:', err);
    }
  };

  const resetForm = () => {
    setFormTitle('');
    setFormDescription('');
    setFormDueDate('');
    setFormReleaseId('none');
  };

  const openEditDialog = (milestone: Milestone) => {
    setFormTitle(milestone.title);
    setFormDescription(milestone.description);
    setFormDueDate(milestone.dueDate || '');
    setFormReleaseId(milestone.releaseId || 'none');
    setEditingMilestone(milestone);
  };

  const renderMilestoneCard = (milestone: Milestone) => {
    const totalIssues = milestone.openIssues + milestone.closedIssues;
    const progress = totalIssues > 0 ? Math.round((milestone.closedIssues / totalIssues) * 100) : 0;
    const due = milestone.dueDate ? daysUntil(milestone.dueDate) : null;
    const release = milestone.releaseId
      ? activeReleases.find((r) => r.id === milestone.releaseId)
      : null;

    return (
      <div key={milestone.id} className="rounded-[13px] border border-border bg-card p-4 transition-shadow hover:shadow-md">
        <div className="flex items-start justify-between mb-2">
          <div className="flex-1 min-w-0">
            <div className="flex items-center gap-2 flex-wrap">
              <Link href={`/${owner}/${repo}/milestones/${milestone.id}`} className="text-[15px] font-semibold flex items-center gap-2 hover:text-primary">
                <Calendar className="h-4 w-4 text-muted-foreground flex-shrink-0" />
                {milestone.title}
              </Link>
              {release && (
                <Link
                  href={`/${owner}/${repo}/releases`}
                  className="flex items-center gap-1 text-xs px-2 py-0.5 rounded-full bg-muted hover:bg-muted/80 transition-colors"
                >
                  <Package className="h-3 w-3" />
                  {release.name}
                </Link>
              )}
            </div>
            {milestone.description && (
              <p className="text-sm text-muted-foreground mt-1 max-w-2xl">{milestone.description}</p>
            )}
          </div>

          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <Button variant="ghost" size="sm" className="h-8 w-8 p-0 flex-shrink-0">
                <MoreHorizontal className="h-4 w-4" />
              </Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end">
              <DropdownMenuItem onClick={() => openEditDialog(milestone)}>
                <Edit className="h-4 w-4 mr-2" />
                Edit
              </DropdownMenuItem>
              <DropdownMenuItem onClick={() => handleToggleState(milestone.id)}>
                <Archive className="h-4 w-4 mr-2" />
                {milestone.state === 'open' ? 'Close' : 'Reopen'}
              </DropdownMenuItem>
              <DropdownMenuSeparator />
              <DropdownMenuItem className="text-red-600" onClick={() => handleDelete(milestone.id)}>
                <Trash2 className="h-4 w-4 mr-2" />
                Delete
              </DropdownMenuItem>
            </DropdownMenuContent>
          </DropdownMenu>
        </div>

        <div className="mt-3 mb-2">
          <Progress value={progress} className="h-2" />
        </div>

        <div className="flex items-center justify-between text-sm">
          <div className="flex items-center gap-4 text-muted-foreground">
            <span className="font-medium text-foreground">{progress}% complete</span>
            <Link href={`/${owner}/${repo}/issues?state=open&milestone=${milestone.title}`} className="hover:text-primary">
              {milestone.openIssues} open
            </Link>
            <Link href={`/${owner}/${repo}/issues?state=closed&milestone=${milestone.title}`} className="hover:text-primary">
              {milestone.closedIssues} closed
            </Link>
          </div>
          <div className="flex items-center gap-3 text-muted-foreground">
            {due && (
              <span className={`flex items-center gap-1 ${due.overdue ? 'text-red-600 font-medium' : ''}`}>
                <Clock className="h-3.5 w-3.5" />
                {due.text}
              </span>
            )}
            {!milestone.dueDate && <span className="italic">No due date</span>}
            <span>Updated {relativeTime(milestone.updatedAt)}</span>
          </div>
        </div>
      </div>
    );
  };

  const openCreate = () => { resetForm(); setShowCreateDialog(true); };

  return (
    <RepoPage
      owner={owner}
      repo={repo}
      tab="milestones"
      icon={Target}
      title="Milestones"
      actions={<RepoPrimaryButton onClick={openCreate}>New milestone</RepoPrimaryButton>}
      toolbar={
        <>
          <RepoSearch value={search} onChange={setSearch} placeholder="Search milestones" />
          <div className="ml-auto flex items-center gap-2">
            <Select value={releaseFilter} onValueChange={setReleaseFilter}>
              <SelectTrigger className="h-8 w-[200px] text-[12.5px]" aria-label="Filter by release">
                <Package className="mr-1 h-3.5 w-3.5 text-muted-foreground" />
                <SelectValue placeholder="Filter by release" />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="all">All releases</SelectItem>
                <SelectItem value="unassigned">Unassigned</SelectItem>
                {activeReleases.map((r) => (
                  <SelectItem key={r.id} value={r.id}>{r.name}</SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
        </>
      }
      tabs={
        <>
          <RepoTab active={stateFilter === 'open'} onClick={() => setStateFilter('open')} icon={AlertCircle} label="Open" count={openCount} />
          <RepoTab active={stateFilter === 'closed'} onClick={() => setStateFilter('closed')} icon={CheckCircle} label="Closed" count={closedCount} />
        </>
      }
    >
      <p className="mb-3 text-[12.5px] text-muted-foreground">Track sprint progress rolling up into releases.</p>

      {/* Milestones grouped by release */}
      <div className="space-y-6">
        {groupedByRelease.map(({ release, milestones: relMilestones }) => {
          const totalOpen = relMilestones.reduce((s, m) => s + m.openIssues, 0);
          const totalClosed = relMilestones.reduce((s, m) => s + m.closedIssues, 0);
          const totalAll = totalOpen + totalClosed;
          const releaseProgress = totalAll > 0 ? Math.round((totalClosed / totalAll) * 100) : 0;
          const completedMilestones = relMilestones.filter((m) => m.state === 'closed').length;

          return (
            <div key={release.id}>
              {/* Release header */}
              <div className="mb-2 flex items-center justify-between px-1">
                <div className="flex items-center gap-2.5">
                  <Package className="h-4 w-4 text-muted-foreground" />
                  <Link
                    href={`/${owner}/${repo}/releases`}
                    className="text-[14px] font-semibold hover:text-primary transition-colors"
                  >
                    {release.name}
                  </Link>
                  {releaseStateBadge(release.state)}
                  <span className="text-[12.5px] text-muted-foreground">
                    {completedMilestones}/{relMilestones.length} milestones complete
                  </span>
                </div>
                <div className="flex items-center gap-3">
                  <div className="w-32">
                    <Progress value={releaseProgress} className="h-1.5" />
                  </div>
                  <span className="text-sm font-medium">{releaseProgress}%</span>
                </div>
              </div>

              {/* Milestones under this release */}
              <div className="space-y-2.5">
                {relMilestones.map(renderMilestoneCard)}
              </div>
            </div>
          );
        })}

        {/* Unassigned milestones */}
        {unassigned.length > 0 && (
          <div>
            <div className="mb-2 flex items-center gap-2.5 px-1">
              <Target className="h-4 w-4 text-muted-foreground" />
              <span className="text-[14px] font-semibold text-muted-foreground">Not assigned to a release</span>
              <Badge variant="secondary">{unassigned.length}</Badge>
            </div>
            <div className="space-y-2.5">
              {unassigned.map(renderMilestoneCard)}
            </div>
          </div>
        )}

        {filtered.length === 0 && (
          <RepoEmpty
            icon={Target}
            title="No milestones found"
            action={!search && stateFilter === 'open' && (
              <Button onClick={openCreate}>
                <Plus className="h-4 w-4 mr-2" />
                Create a milestone
              </Button>
            )}
          >
            {search ? 'No milestones match your search.' : stateFilter === 'open' ? 'No open milestones.' : 'No closed milestones.'}
          </RepoEmpty>
        )}
      </div>

      {/* Create / Edit Dialog */}
      <Dialog
        open={showCreateDialog || editingMilestone !== null}
        onOpenChange={(open) => {
          if (!open) { setShowCreateDialog(false); setEditingMilestone(null); resetForm(); }
        }}
      >
        <DialogContent>
          <DialogHeader>
            <DialogTitle>{editingMilestone ? 'Edit milestone' : 'Create a new milestone'}</DialogTitle>
            <DialogDescription>
              {editingMilestone ? 'Update milestone details.' : 'Milestones track sprint-level progress that rolls up into releases.'}
            </DialogDescription>
          </DialogHeader>

          <div className="space-y-4 py-2">
            <div className="space-y-1">
              <label className="text-sm font-medium">Title</label>
              <Input placeholder="e.g. Sprint 3, Auth Foundation" value={formTitle} onChange={(e) => setFormTitle(e.target.value)} />
            </div>

            <div className="space-y-1">
              <label className="text-sm font-medium">Release (optional)</label>
              <Select value={formReleaseId} onValueChange={setFormReleaseId}>
                <SelectTrigger>
                  <SelectValue placeholder="Assign to a release" />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="none">No release</SelectItem>
                  {activeReleases.filter((r) => r.state !== 'released').map((r) => (
                    <SelectItem key={r.id} value={r.id}>
                      <span className="flex items-center gap-2">
                        <Package className="h-3.5 w-3.5" />
                        {r.name}
                      </span>
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
              <p className="text-xs text-muted-foreground">
                Link this milestone to a release for rollup progress tracking.
              </p>
            </div>

            <div className="space-y-1">
              <label className="text-sm font-medium">Due date (optional)</label>
              <Input type="date" value={formDueDate} onChange={(e) => setFormDueDate(e.target.value)} />
            </div>

            <div className="space-y-1">
              <label className="text-sm font-medium">Description (optional)</label>
              <textarea
                className="flex min-h-[80px] w-full rounded-md border border-input bg-background px-3 py-2 text-sm ring-offset-background placeholder:text-muted-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2"
                placeholder="Describe the goals for this milestone..."
                value={formDescription}
                onChange={(e) => setFormDescription(e.target.value)}
              />
            </div>
          </div>

          <DialogFooter>
            <Button variant="outline" onClick={() => { setShowCreateDialog(false); setEditingMilestone(null); resetForm(); }}>
              Cancel
            </Button>
            <Button onClick={editingMilestone ? handleEdit : handleCreate} disabled={!formTitle.trim()}>
              {editingMilestone ? 'Save changes' : 'Create milestone'}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </RepoPage>
  );
}