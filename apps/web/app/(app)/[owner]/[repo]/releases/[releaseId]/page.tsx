'use client';
import { formatDate, formatDateTime } from '@/lib/format-date';

import { useState, useEffect, useCallback } from 'react';
import { useParams } from 'next/navigation';
import { apiFetch } from '@/lib/use-api';
import { Breadcrumb } from '@/components/navigation/breadcrumb';
import { AssetManager } from '@/components/artifacts/asset-manager';
import { Checkbox } from '@/components/ui/checkbox';
import { ReleaseCoverageCard } from '@/components/requirements-coverage-board';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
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
  Package,
  Calendar,
  CheckCircle,
  Circle,
  Clock,
  TrendingUp,
  Rocket,
  Edit,
  GitBranch,
  AlertTriangle,
  Tag,
  ArrowRight,
  MessageSquare,
  Flag,
  Loader2,
  FileText,
  Plus,
  X,
  Check,
  Copy,
  Download,
  Sparkles,
  Lock,
  Unlock,
} from 'lucide-react';
import Link from '@/components/app-link';
import { ReleaseAcChecklist } from './release-ac-checklist';
import { useIssueKey, issueHref } from '@/lib/issue-key';

// Map Dolt bead response to the shape the UI expects
function mapDoltBead(bead: any, dependencies: any[], activity: any[], releaseId: string): any {
  // Map bead status to release state
  const stateMap: Record<string, string> = {
    draft: 'planned',
    open: 'planned',
    active: 'in_progress',
    in_progress: 'in_progress',
    done: 'released',
    closed: 'released',
    cancelled: 'cancelled',
  };
  const state = stateMap[bead.status] || bead.status || 'planned';

  // Dependencies are child beads (work items in this release)
  const issues = (dependencies || []).map((dep: any, idx: number) => ({
    id: dep.id,
    number: idx + 1,
    title: dep.title || '',
    state: dep.status === 'done' || dep.status === 'closed' ? 'closed' : 'open',
    priority: dep.priority || 'medium',
    assignee: dep.assignee || null,
    labels: dep.labels || [],
    createdAt: dep.created_at || '',
    closedAt: dep.closed_at || null,
  }));

  const closedIssues = issues.filter((i: any) => i.state === 'closed').length;
  const openIssues = issues.filter((i: any) => i.state === 'open').length;

  // Map activity to timeline format
  const timeline = (activity || []).map((evt: any, idx: number) => ({
    id: evt.id || `t${idx}`,
    type: evt.event_type || evt.type || 'comment',
    description: evt.description || evt.message || '',
    actor: evt.actor || evt.user || 'system',
    timestamp: evt.created_at || evt.timestamp || '',
  }));

  return {
    id: bead.id || releaseId,
    name: bead.title || '',
    description: bead.description || '',
    state,
    targetDate: bead.due_at || '',
    releasedAt: state === 'released' ? bead.due_at : null,
    createdAt: bead.created_at || '',
    updatedAt: bead.updated_at || '',
    stats: {
      totalIssues: issues.length,
      completedIssues: closedIssues,
      openIssues,
      closedIssues,
    },
    assignees: [],
    issues,
    timeline,
  };
}

// Map a Postgres ReleaseResponse (+ its issues) into the detail UI shape.
function mapApiReleaseDetail(rel: any, issues: any[]): any {
  const mapped = (issues || []).map((i: any) => ({
    id: i.id,
    number: i.number,
    title: i.title,
    state: i.state,
    priority: i.priority || 'normal',
    assignee: (i.assignees && i.assignees[0]) ? i.assignees[0].username : null,
    labels: i.labels || [],
    milestoneId: i.milestone_id || null,
    createdAt: i.created_at || '',
    closedAt: i.closed_at || null,
  }));
  const closed = mapped.filter((i: any) => i.state === 'closed').length;
  const open = mapped.length - closed;
  return {
    id: rel.id,
    name: rel.name,
    description: rel.description || '',
    state: rel.state,
    targetDate: rel.target_date || '',
    releasedAt: rel.released_at || null,
    createdAt: rel.created_at || '',
    scopeLocked: !!rel.scope_locked,
    scopeLockedAt: rel.scope_locked_at || null,
    startedAt: rel.started_at || null,
    stats: { totalIssues: mapped.length, completedIssues: closed, openIssues: open, closedIssues: closed },
    assignees: [],
    issues: mapped,
    timeline: [],
  };
}

// Per-issue milestone picker shown on the release's issue rows — assign a release issue to one of
// the release's milestones. Self-hides when the release has no milestones yet.
function MilestoneAssign({ owner, repo, number, value, milestones, onDone }: {
  owner: string; repo: string; number: number; value: string | null; milestones: any[]; onDone: () => void;
}) {
  const [saving, setSaving] = useState(false);
  if (!milestones || milestones.length === 0) return null;
  const assign = async (v: string) => {
    setSaving(true);
    try {
      await apiFetch(`/repos/${owner}/${repo}/issues/${number}`, {
        method: 'PATCH',
        body: JSON.stringify({ milestone_id: v === 'none' ? null : v }),
      });
      onDone();
    } catch { /* keep UI; surfaced elsewhere */ } finally { setSaving(false); }
  };
  return (
    <Select value={value || 'none'} onValueChange={assign} disabled={saving}>
      <SelectTrigger className="h-6 w-[150px] text-xs" title="Assign to a milestone">
        <Flag className="h-3 w-3 mr-1 text-muted-foreground" />
        <SelectValue placeholder="Milestone" />
      </SelectTrigger>
      <SelectContent>
        <SelectItem value="none">No milestone</SelectItem>
        {milestones.map((m: any) => (
          <SelectItem key={m.id} value={m.id}>{m.title}</SelectItem>
        ))}
      </SelectContent>
    </Select>
  );
}

export default function ReleaseDetailPage() {
  const issueKeyOf = useIssueKey();
  const params = useParams();
  const owner = params.owner as string;
  const repo = params.repo as string;
  const releaseId = params.releaseId as string;

  const [doltData, setDoltData] = useState<any>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [scopeReport, setScopeReport] = useState<any>(null);

  // Linked documents for this release
  const [linkedDocs, setLinkedDocs] = useState<any[]>([]);

  const refetchDocs = useCallback(() => {
    apiFetch<any>(`/repos/${owner}/${repo}/releases/${releaseId}/documents`)
      .then((data) => setLinkedDocs(Array.isArray(data) ? data : data.documents || []))
      .catch((err) => {
        console.error('Failed to load linked documents:', err);
        setLinkedDocs([]);
      });
  }, [owner, repo, releaseId]);

  const refetch = useCallback(() => {
    setLoading(true);
    setError(null);
    apiFetch<any>(`/repos/${owner}/${repo}/releases/${releaseId}`)
      .then(async (rel) => {
        let issues: any[] = [];
        try {
          const il = await apiFetch<any>(`/repos/${owner}/${repo}/issues?release=${encodeURIComponent(rel.name)}&state=all&limit=200`);
          issues = il.issues || [];
        } catch { /* issues optional */ }
        setDoltData({ release: rel, issues });
        try {
          const sr = await apiFetch<any>(`/repos/${owner}/${repo}/releases/${releaseId}/scope-report`);
          setScopeReport(sr);
        } catch { setScopeReport(null); }
      })
      .catch((err) => setError(err.message))
      .finally(() => setLoading(false));
  }, [owner, repo, releaseId]);

  useEffect(() => { refetch(); }, [refetch]);
  useEffect(() => { refetchDocs(); }, [refetchDocs]);

  // The milestones that belong to THIS release — populate the per-issue milestone picker.
  const [releaseMilestones, setReleaseMilestones] = useState<any[]>([]);
  useEffect(() => {
    apiFetch<any[]>(`/repos/${owner}/${repo}/issues/milestones`)
      .then((data) => setReleaseMilestones((data || []).filter((m: any) => m.release_id === releaseId)))
      .catch(() => {});
  }, [owner, repo, releaseId]);

  // Filter the issue lists by milestone ('all' | 'none' | a milestone id).
  const [issueMilestoneFilter, setIssueMilestoneFilter] = useState<string>('all');

  // Bulk-assign several issues to one milestone at once.
  const [selectedNums, setSelectedNums] = useState<Set<number>>(new Set());
  const [bulkMilestone, setBulkMilestone] = useState<string>('');
  const [bulkSaving, setBulkSaving] = useState(false);
  const toggleSelected = (n: number) => setSelectedNums((prev) => {
    const next = new Set(prev);
    next.has(n) ? next.delete(n) : next.add(n);
    return next;
  });
  const bulkAssign = async () => {
    if (!bulkMilestone || selectedNums.size === 0) return;
    setBulkSaving(true);
    const mid = bulkMilestone === 'none' ? null : bulkMilestone;
    try {
      await Promise.all([...selectedNums].map((n) =>
        apiFetch(`/repos/${owner}/${repo}/issues/${n}`, {
          method: 'PATCH', body: JSON.stringify({ milestone_id: mid }),
        })));
      setSelectedNums(new Set());
      setBulkMilestone('');
      refetch();
    } catch { /* surfaced elsewhere */ } finally { setBulkSaving(false); }
  };

  // Edit dialog state
  const [showEditDialog, setShowEditDialog] = useState(false);
  // Link document dialog state
  const [showLinkDocDialog, setShowLinkDocDialog] = useState(false);
  const [availableDocs, setAvailableDocs] = useState<any[]>([]);
  const [loadingDocs, setLoadingDocs] = useState(false);
  const [linkingDocId, setLinkingDocId] = useState<string | null>(null);
  // Multi-select: pick several docs, attach them all, and create one issue for the bundle.
  const [selectedDocIds, setSelectedDocIds] = useState<Set<string>>(new Set());
  const [createIssueOnAttach, setCreateIssueOnAttach] = useState(true);
  const [attaching, setAttaching] = useState(false);
  // Add issue dialog state
  const [showAddIssueDialog, setShowAddIssueDialog] = useState(false);
  const [issueSearch, setIssueSearch] = useState('');
  const [availableIssues, setAvailableIssues] = useState<any[]>([]);
  const [addingIssueId, setAddingIssueId] = useState<string | null>(null);
  const [loadingIssues, setLoadingIssues] = useState(false);
  const [editName, setEditName] = useState('');
  const [editDescription, setEditDescription] = useState('');
  const [editState, setEditState] = useState('');
  const [editTargetDate, setEditTargetDate] = useState('');
  const [saving, setSaving] = useState(false);
  // Ship action state
  const [shipping, setShipping] = useState(false);
  const [shipError, setShipError] = useState<string | null>(null);
  // Scope lock/open action state
  const [scopeBusy, setScopeBusy] = useState(false);
  const [scopeError, setScopeError] = useState<string | null>(null);

  // Release notes + audit rollup
  const [showNotesDialog, setShowNotesDialog] = useState(false);
  const [notesMarkdown, setNotesMarkdown] = useState('');
  const [notesPolished, setNotesPolished] = useState<string | null>(null);
  const [notesRollup, setNotesRollup] = useState<any>(null);
  const [notesLoading, setNotesLoading] = useState(false);
  const [polishing, setPolishing] = useState(false);
  const [notesCopied, setNotesCopied] = useState(false);
  const [notesTab, setNotesTab] = useState<'notes' | 'audit'>('notes');

  const notesBase = `/repos/${owner}/${repo}/releases/${releaseId}`;

  const openNotesDialog = async () => {
    setShowNotesDialog(true);
    setNotesTab('notes');
    setNotesPolished(null);
    setNotesCopied(false);
    setNotesLoading(true);
    try {
      const [notes, rollup] = await Promise.all([
        apiFetch<{ markdown: string }>(`${notesBase}/release-notes`),
        apiFetch<any>(`${notesBase}/rollup`),
      ]);
      setNotesMarkdown(notes.markdown || '');
      setNotesRollup(rollup);
    } catch {
      setNotesMarkdown('Failed to load release notes.');
      setNotesRollup(null);
    } finally {
      setNotesLoading(false);
    }
  };

  const polishNotes = async () => {
    setPolishing(true);
    try {
      const res = await apiFetch<{ polished: string | null }>(`${notesBase}/release-notes?polish=true`);
      setNotesPolished(res.polished ?? null);
    } catch { /* leave deterministic */ }
    finally { setPolishing(false); }
  };

  const activeNotes = () => notesPolished ?? notesMarkdown;
  const copyNotes = () => {
    navigator.clipboard?.writeText(activeNotes()).then(() => {
      setNotesCopied(true);
      setTimeout(() => setNotesCopied(false), 1500);
    }, () => {});
  };
  const downloadNotes = () => {
    const blob = new Blob([activeNotes()], { type: 'text/markdown' });
    const url = URL.createObjectURL(blob);
    const a = window.document.createElement('a');
    a.href = url;
    a.download = `${release?.name || 'release'}-notes.md`.replace(/[^\w.-]+/g, '-');
    a.click();
    URL.revokeObjectURL(url);
  };
  // Remove-issue action state
  const [removingIssue, setRemovingIssue] = useState<number | null>(null);

  // Real Postgres release only - a missing release shows a not-found state below.
  const release = doltData?.release
    ? mapApiReleaseDetail(doltData.release, doltData.issues || [])
    : null;  // real Postgres release — not-found below if missing

  // Show loader while fetching
  if (loading) {
    return (
      <div className="flex items-center justify-center py-24">
        <Loader2 className="h-8 w-8 animate-spin text-muted-foreground" />
      </div>
    );
  }
  if (!release) {
    return (
      <div className="flex flex-col items-center justify-center py-24 text-center">
        <h2 className="text-lg font-semibold mb-1">Release not found</h2>
        <p className="text-sm text-muted-foreground">This release doesn&apos;t exist or was removed.</p>
      </div>
    );
  }

  const openLinkDocDialog = async () => {
    setShowLinkDocDialog(true);
    setLoadingDocs(true);
    setAvailableDocs([]);
    setSelectedDocIds(new Set());
    setCreateIssueOnAttach(true);
    try {
      const data = await apiFetch<any>(`/repos/${owner}/${repo}/documents`);
      setAvailableDocs(Array.isArray(data) ? data : data.documents || []);
    } catch (err) {
      console.error('Failed to load documents:', err);
      setAvailableDocs([]);
    } finally {
      setLoadingDocs(false);
    }
  };

  const toggleDocSelected = (docId: string) => {
    setSelectedDocIds((prev) => {
      const next = new Set(prev);
      if (next.has(docId)) next.delete(docId);
      else next.add(docId);
      return next;
    });
  };

  // Attach all selected docs at once. When createIssueOnAttach, the backend also creates
  // ONE issue representing the selection (linked to every doc); else they're linked as refs.
  const handleAttachDocs = async () => {
    if (selectedDocIds.size === 0 || attaching) return;
    setAttaching(true);
    try {
      await apiFetch(`/repos/${owner}/${repo}/releases/${releaseId}/attach-documents`, {
        method: 'POST',
        body: JSON.stringify({
          document_ids: Array.from(selectedDocIds),
          create_issue: createIssueOnAttach,
        }),
      });
      setShowLinkDocDialog(false);
      setSelectedDocIds(new Set());
      refetchDocs();
      if (createIssueOnAttach) refetch();   // a new issue was created → refresh the issues list
    } catch (err) {
      console.error('Failed to attach documents:', err);
    } finally {
      setAttaching(false);
    }
  };

  const handleUnlinkDoc = async (docId: string) => {
    try {
      await apiFetch(`/repos/${owner}/${repo}/releases/${releaseId}/documents/${docId}`, {
        method: 'DELETE',
      });
      refetchDocs();
    } catch (err) {
      console.error('Failed to unlink document:', err);
    }
  };

  const openAddIssueDialog = async () => {
    setShowAddIssueDialog(true);
    setIssueSearch('');
    setLoadingIssues(true);
    setAvailableIssues([]);
    try {
      const data = await apiFetch<{ issues: any[] }>(`/repos/${owner}/${repo}/issues?limit=100`);
      // Show issues not already in this release
      const filtered = (data.issues || []).filter((i: any) => !i.release_id || i.release_id !== releaseId);
      setAvailableIssues(filtered);
    } catch (err) {
      console.error('Failed to load issues:', err);
      setAvailableIssues([]);
    } finally {
      setLoadingIssues(false);
    }
  };

  const handleAddIssue = async (issueNumber: number) => {
    setAddingIssueId(String(issueNumber));
    try {
      await apiFetch(`/repos/${owner}/${repo}/issues/${issueNumber}`, {
        method: 'PATCH',
        body: JSON.stringify({ release_id: releaseId }),
      });
      // Remove from available list immediately
      setAvailableIssues((prev) => prev.filter((i) => i.number !== issueNumber));
      // Refresh release data
      refetch();
    } catch (err) {
      console.error('Failed to add issue to release:', err);
    } finally {
      setAddingIssueId(null);
    }
  };

  const handleRemoveIssue = async (issueNumber: number) => {
    setRemovingIssue(issueNumber);
    try {
      // Unlink the issue from the release by clearing its release_id.
      await apiFetch(`/repos/${owner}/${repo}/issues/${issueNumber}`, {
        method: 'PATCH',
        body: JSON.stringify({ release_id: null }),
      });
      // Refetch the release's issues so the list reflects the removal.
      refetch();
    } catch (err) {
      console.error('Failed to remove issue from release:', err);
    } finally {
      setRemovingIssue(null);
    }
  };

  const handleShip = async () => {
    setShipping(true);
    setShipError(null);
    try {
      const updated = await apiFetch<any>(`/repos/${owner}/${repo}/releases/${releaseId}/ship`, {
        method: 'POST',
        body: JSON.stringify({}),
      });
      // Reflect the returned (released) state.
      setDoltData((prev: any) => prev ? { ...prev, release: { ...prev.release, ...updated } } : prev);
      refetch();
    } catch (err: any) {
      setShipError(err.message || 'Failed to ship release');
    } finally {
      setShipping(false);
    }
  };

  const handleScopeAction = async (action: 'lock' | 'open') => {
    setScopeBusy(true);
    setScopeError(null);
    try {
      const updated = await apiFetch<any>(`/repos/${owner}/${repo}/releases/${releaseId}/${action}`, {
        method: 'POST',
        body: JSON.stringify({}),
      });
      setDoltData((prev: any) => prev ? { ...prev, release: { ...prev.release, ...updated } } : prev);
      refetch();
    } catch (err: any) {
      setScopeError(err.message || `Failed to ${action} release scope`);
    } finally {
      setScopeBusy(false);
    }
  };

  const openEditDialog = () => {
    setEditName(release.name);
    setEditDescription(release.description || '');
    setEditState(release.state);
    setEditTargetDate(release.targetDate ? release.targetDate.split('T')[0] : '');
    setShowEditDialog(true);
  };

  const handleSaveEdit = async () => {
    setSaving(true);
    try {
      await apiFetch(`/repos/${owner}/${repo}/releases/${releaseId}`, {
        method: 'PATCH',
        body: JSON.stringify({
          name: editName.trim(),
          description: editDescription.trim(),
          state: editState,
          target_date: editTargetDate || null,
        }),
      });
      setShowEditDialog(false);
      refetch();
    } catch (err) {
      console.error('Failed to update release:', err);
    } finally {
      setSaving(false);
    }
  };

  const progress =
    release.stats.totalIssues > 0
      ? Math.round((release.stats.completedIssues / release.stats.totalIssues) * 100)
      : 0;

  const isOverdue =
    release.targetDate && new Date(release.targetDate) < new Date() && release.state !== 'released';

  const matchesMilestone = (i: any) =>
    issueMilestoneFilter === 'all' ? true
      : issueMilestoneFilter === 'none' ? !i.milestoneId
      : i.milestoneId === issueMilestoneFilter;
  const openIssues = release.issues.filter((i: any) => i.state === 'open' && matchesMilestone(i));
  const closedIssues = release.issues.filter((i: any) => i.state === 'closed' && matchesMilestone(i));

  const breadcrumbs = [
    { title: 'Repositories', href: '/repositories' },
    { title: owner, href: `/${owner}` },
    { title: repo, href: `/${owner}/${repo}` },
    { title: 'Releases', href: `/${owner}/${repo}/releases` },
    { title: release.name, isCurrentPage: true },
  ];

  function getStateColor(state: string) {
    switch (state) {
      case 'planned':
        return 'bg-blue-100 text-blue-800 dark:bg-blue-900/30 dark:text-blue-300';
      case 'in_progress':
        return 'bg-yellow-100 text-yellow-800 dark:bg-yellow-900/30 dark:text-yellow-300';
      case 'released':
        return 'bg-green-100 text-green-800 dark:bg-green-900/30 dark:text-green-300';
      case 'cancelled':
        return 'bg-red-100 text-red-700 dark:bg-red-900/30 dark:text-red-300';
      default:
        return 'bg-gray-100 text-gray-800';
    }
  }

  function getStateIcon(state: string) {
    switch (state) {
      case 'planned':
        return <Clock className="h-4 w-4" />;
      case 'in_progress':
        return <TrendingUp className="h-4 w-4" />;
      case 'released':
        return <CheckCircle className="h-4 w-4" />;
      default:
        return <Package className="h-4 w-4" />;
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

  function getTimelineIcon(type: string) {
    switch (type) {
      case 'created':
        return <Package className="h-4 w-4 text-blue-500" />;
      case 'issues_added':
        return <GitBranch className="h-4 w-4 text-green-500" />;
      case 'state_change':
        return <ArrowRight className="h-4 w-4 text-yellow-500" />;
      case 'milestone':
        return <Flag className="h-4 w-4 text-purple-500" />;
      case 'comment':
        return <MessageSquare className="h-4 w-4 text-muted-foreground" />;
      default:
        return <Circle className="h-4 w-4 text-muted-foreground" />;
    }
  }

  return (
    <div className="space-y-6">
      <div className="container mx-auto px-4 py-4">
        <Breadcrumb items={breadcrumbs} />
      </div>

      {/* Error banner */}
      {error && (
        <div className="container mx-auto px-4">
          <div className="rounded-md bg-red-50 p-4">
            <p className="text-sm text-red-700">Failed to load release from API: {error}</p>
          </div>
        </div>
      )}

      {/* Ship error banner */}
      {shipError && (
        <div className="container mx-auto px-4">
          <div className="rounded-md bg-red-50 p-4">
            <p className="text-sm text-red-700">Failed to ship release: {shipError}</p>
          </div>
        </div>
      )}

      {/* Scope lock/open error banner */}
      {scopeError && (
        <div className="container mx-auto px-4">
          <div className="rounded-md bg-red-50 p-4">
            <p className="text-sm text-red-700">{scopeError}</p>
          </div>
        </div>
      )}

      <div className="container mx-auto px-4 py-6 space-y-6">
        {/* Header */}
        <div className="flex items-start justify-between">
          <div className="space-y-3">
            <div className="flex items-center space-x-3 flex-wrap gap-y-2">
              <Package className="h-6 w-6 text-muted-foreground" />
              <h1 className="t-h1">{release.name}</h1>
              <div
                className={`flex items-center space-x-1.5 px-2.5 py-1 rounded-full text-xs font-medium ${getStateColor(
                  release.state
                )}`}
              >
                {getStateIcon(release.state)}
                <span className="capitalize">{release.state.replace('_', ' ')}</span>
              </div>
              {isOverdue && (
                <Badge variant="destructive" className="text-xs">
                  <AlertTriangle className="h-3 w-3 mr-1" />
                  Overdue
                </Badge>
              )}
              {release.scopeLocked && (
                <Badge
                  variant="outline"
                  className="text-xs border-amber-300 text-amber-700 dark:border-amber-700 dark:text-amber-300"
                  title={release.scopeLockedAt ? `Scope locked ${formatDateTime(release.scopeLockedAt)}` : 'Scope locked'}
                >
                  <Lock className="h-3 w-3 mr-1" />
                  Scope locked
                </Badge>
              )}
            </div>

            <p className="text-muted-foreground max-w-2xl leading-relaxed">
              {release.description}
            </p>

            <div className="flex items-center space-x-6 text-sm text-muted-foreground">
              {release.targetDate && (
                <div className="flex items-center space-x-1.5">
                  <Calendar className="h-3.5 w-3.5" />
                  <span>
                    Target:{' '}
                    {formatDate(release.targetDate)}
                  </span>
                </div>
              )}
              {release.releasedAt && (
                <div className="flex items-center space-x-1.5">
                  <Tag className="h-3.5 w-3.5" />
                  <span>
                    Released:{' '}
                    {formatDate(release.releasedAt)}
                  </span>
                </div>
              )}
              {release.createdAt && (
                <div className="flex items-center space-x-1.5">
                  <Clock className="h-3.5 w-3.5" />
                  <span>
                    Created{' '}
                    {formatDate(release.createdAt)}
                  </span>
                </div>
              )}
            </div>

            {/* Assignees */}
            {release.assignees && release.assignees.length > 0 && (
              <div className="flex items-center space-x-2">
                <span className="text-sm text-muted-foreground">Team:</span>
                <div className="flex -space-x-1.5">
                  {release.assignees.map((assignee: any, index: number) => (
                    <Avatar key={index} className="h-7 w-7 border-2 border-background">
                      <AvatarFallback className="text-xs bg-muted">
                        {(assignee.username || assignee.name || '?').charAt(0).toUpperCase()}
                      </AvatarFallback>
                    </Avatar>
                  ))}
                </div>
                <span className="text-sm text-muted-foreground">
                  {release.assignees.map((a: any) => a.username || a.name || '').join(', ')}
                </span>
              </div>
            )}
          </div>

          <div className="flex items-center space-x-2 flex-shrink-0">
            <Button variant="outline" onClick={openNotesDialog}>
                <FileText className="h-4 w-4 mr-2" />
                Release notes
            </Button>
            <Button variant="outline" onClick={openEditDialog}>
                <Edit className="h-4 w-4 mr-2" />
                Edit Release
            </Button>
            {release.state !== 'released' && release.state !== 'cancelled' && (
              release.scopeLocked ? (
                <Button variant="outline" onClick={() => handleScopeAction('open')} disabled={scopeBusy}>
                  {scopeBusy ? <Loader2 className="h-4 w-4 mr-2 animate-spin" /> : <Unlock className="h-4 w-4 mr-2" />}
                  Open scope
                </Button>
              ) : (
                <Button variant="outline" onClick={() => handleScopeAction('lock')} disabled={scopeBusy}>
                  {scopeBusy ? <Loader2 className="h-4 w-4 mr-2 animate-spin" /> : <Lock className="h-4 w-4 mr-2" />}
                  Lock scope
                </Button>
              )
            )}
            {release.state === 'in_progress' && (
              <Button onClick={handleShip} disabled={shipping}>
                {shipping ? (
                  <Loader2 className="h-4 w-4 mr-2 animate-spin" />
                ) : (
                  <Rocket className="h-4 w-4 mr-2" />
                )}
                Ship Release
              </Button>
            )}
          </div>
        </div>

        {/* Large Progress Bar */}
        <Card>
          <CardContent className="p-6">
            <div className="space-y-4">
              <div className="flex items-center justify-between">
                <div>
                  <h3 className="text-lg font-semibold">Release Progress</h3>
                  <p className="text-sm text-muted-foreground">
                    {release.stats.completedIssues} of {release.stats.totalIssues} issues completed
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
                  <div className="text-lg font-bold text-green-600">{release.stats.openIssues}</div>
                  <div className="text-xs text-muted-foreground">Open</div>
                </div>
                <div className="text-center p-3 bg-muted/30 rounded-lg">
                  <div className="text-lg font-bold text-purple-600">
                    {release.stats.closedIssues}
                  </div>
                  <div className="text-xs text-muted-foreground">Closed</div>
                </div>
                <div className="text-center p-3 bg-muted/30 rounded-lg">
                  <div className="text-lg font-bold">{release.stats.totalIssues}</div>
                  <div className="text-xs text-muted-foreground">Total</div>
                </div>
              </div>
            </div>
          </CardContent>
        </Card>

        <div className="grid gap-6 lg:grid-cols-3">
          {/* Issues (takes 2 columns) */}
          <div className="lg:col-span-2 space-y-6">
            {/* Filter the issue lists by milestone */}
            {releaseMilestones.length > 0 && (
              <div className="flex items-center gap-2">
                <span className="text-sm text-muted-foreground">Milestone</span>
                <Select value={issueMilestoneFilter} onValueChange={setIssueMilestoneFilter}>
                  <SelectTrigger className="h-8 w-[200px] text-sm">
                    <Flag className="h-3.5 w-3.5 mr-1 text-muted-foreground" />
                    <SelectValue placeholder="All milestones" />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value="all">All milestones</SelectItem>
                    <SelectItem value="none">No milestone</SelectItem>
                    {releaseMilestones.map((m: any) => (
                      <SelectItem key={m.id} value={m.id}>{m.title}</SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </div>
            )}
            {/* Bulk-assign selected issues to a milestone */}
            {selectedNums.size > 0 && releaseMilestones.length > 0 && (
              <div className="flex flex-wrap items-center gap-3 rounded-lg border bg-muted/40 p-3">
                <span className="text-sm font-medium">{selectedNums.size} selected</span>
                <Select value={bulkMilestone} onValueChange={setBulkMilestone}>
                  <SelectTrigger className="h-8 w-[200px] text-sm">
                    <Flag className="h-3.5 w-3.5 mr-1 text-muted-foreground" />
                    <SelectValue placeholder="Choose a milestone" />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value="none">No milestone</SelectItem>
                    {releaseMilestones.map((m: any) => (
                      <SelectItem key={m.id} value={m.id}>{m.title}</SelectItem>
                    ))}
                  </SelectContent>
                </Select>
                <Button size="sm" disabled={!bulkMilestone || bulkSaving} onClick={bulkAssign}>
                  {bulkSaving ? <Loader2 className="h-4 w-4 animate-spin mr-1.5" /> : <Flag className="h-4 w-4 mr-1.5" />}
                  Add to milestone
                </Button>
                <Button size="sm" variant="ghost" onClick={() => setSelectedNums(new Set())}>Clear</Button>
              </div>
            )}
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
                    <Button
                      variant="outline"
                      size="sm"
                      onClick={openAddIssueDialog}
                      disabled={release.scopeLocked}
                      title={release.scopeLocked ? 'Scope is locked — open the scope to change issues' : undefined}
                    >
                      <Plus className="h-3 w-3 mr-1" />
                      Add Issue
                    </Button>
                  </div>
                </div>
              </CardHeader>
              <CardContent>
                <div className="space-y-1">
                  {openIssues.map((issue: any) => (
                    <div
                      key={issue.id}
                      className="group flex items-center justify-between p-3 rounded-lg hover:bg-muted/50 transition-colors"
                    >
                      <div className="flex items-center space-x-3 min-w-0">
                        <Checkbox className="flex-shrink-0" checked={selectedNums.has(issue.number)}
                          onCheckedChange={() => toggleSelected(issue.number)} />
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
                        {issue.labels.map((label: any) => (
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
                        <MilestoneAssign owner={owner} repo={repo} number={issue.number}
                          value={issue.milestoneId} milestones={releaseMilestones} onDone={refetch} />
                        <span
                          className={`text-xs font-medium ${getPriorityStyle(issue.priority)}`}
                        >
                          {issue.priority}
                        </span>
                        {issue.assignee && (
                          <Avatar className="h-5 w-5">
                            <AvatarFallback className="text-[9px]">
                              {(typeof issue.assignee === 'string' ? issue.assignee : '?').charAt(0).toUpperCase()}
                            </AvatarFallback>
                          </Avatar>
                        )}
                        <Button
                          variant="ghost"
                          size="sm"
                          className="h-6 w-6 p-0 text-muted-foreground hover:text-destructive opacity-0 group-hover:opacity-100"
                          title={release.scopeLocked ? 'Scope is locked — open the scope to remove issues' : 'Remove from release'}
                          disabled={removingIssue === issue.number || release.scopeLocked}
                          onClick={() => handleRemoveIssue(issue.number)}
                        >
                          {removingIssue === issue.number ? (
                            <Loader2 className="h-3.5 w-3.5 animate-spin" />
                          ) : (
                            <X className="h-3.5 w-3.5" />
                          )}
                        </Button>
                      </div>
                    </div>
                  ))}
                </div>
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
                <div className="space-y-1">
                  {closedIssues.map((issue: any) => (
                    <div
                      key={issue.id}
                      className="flex items-center justify-between p-3 rounded-lg hover:bg-muted/50 transition-colors opacity-70"
                    >
                      <div className="flex items-center space-x-3 min-w-0">
                        <Checkbox className="flex-shrink-0" checked={selectedNums.has(issue.number)}
                          onCheckedChange={() => toggleSelected(issue.number)} />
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
                        <MilestoneAssign owner={owner} repo={repo} number={issue.number}
                          value={issue.milestoneId} milestones={releaseMilestones} onDone={refetch} />
                        {issue.closedAt && (
                          <span className="text-xs text-muted-foreground">
                            {formatDate(issue.closedAt)}
                          </span>
                        )}
                        {issue.assignee && (
                          <Avatar className="h-5 w-5">
                            <AvatarFallback className="text-[9px]">
                              {(typeof issue.assignee === 'string' ? issue.assignee : '?').charAt(0).toUpperCase()}
                            </AvatarFallback>
                          </Avatar>
                        )}
                      </div>
                    </div>
                  ))}
                </div>
              </CardContent>
            </Card>
          </div>

          {/* Timeline (1 column) */}
          <div className="space-y-6">
            {release.timeline && release.timeline.length > 0 && (
              <Card>
                <CardHeader>
                  <CardTitle className="text-lg">Timeline</CardTitle>
                  <CardDescription>Release activity and events</CardDescription>
                </CardHeader>
                <CardContent>
                  <div className="relative">
                    {/* Timeline line */}
                    <div className="absolute left-[18px] top-0 bottom-0 w-px bg-border" />

                    <div className="space-y-6">
                      {release.timeline.map((event: any) => (
                        <div key={event.id} className="flex items-start space-x-3 relative">
                          <div className="flex-shrink-0 w-9 h-9 rounded-full bg-background border-2 border-border flex items-center justify-center z-10">
                            {getTimelineIcon(event.type)}
                          </div>
                          <div className="flex-1 min-w-0 pt-1">
                            <p className="text-sm">{event.description}</p>
                            <div className="flex items-center space-x-2 mt-1">
                              <span className="text-xs text-muted-foreground">
                                @{event.actor}
                              </span>
                              <span className="text-xs text-muted-foreground">
                                {formatDate(event.timestamp)}
                              </span>
                            </div>
                          </div>
                        </div>
                      ))}
                    </div>
                  </div>
                </CardContent>
              </Card>
            )}

            {/* AC exit-checklist — derived precisely from this release's issues */}
            <ReleaseAcChecklist owner={owner} repo={repo} releaseId={releaseId} />

            {/* Requirements coverage rollup (spec → test → merged) */}
            <Card>
              <CardHeader>
                <CardTitle className="text-lg">Requirements Coverage</CardTitle>
                <CardDescription>Acceptance criteria met with their implementing work merged, across this release&apos;s specs</CardDescription>
              </CardHeader>
              <CardContent>
                <ReleaseCoverageCard owner={owner} repo={repo} releaseId={releaseId} />
              </CardContent>
            </Card>

            {/* Scope report — baseline vs added-after-start + lock/open history */}
            <Card>
              <CardHeader>
                <CardTitle className="text-lg">Scope report</CardTitle>
                <CardDescription>In scope at start vs added after — plus the lock/open history</CardDescription>
              </CardHeader>
              <CardContent className="space-y-4">
                {!scopeReport ? (
                  <p className="text-sm text-muted-foreground py-1">No scope data yet.</p>
                ) : !scopeReport.started_at ? (
                  <p className="text-sm text-muted-foreground py-1">
                    Tracking starts when the release does — <strong>lock the scope</strong> (or ship) to begin
                    recording baseline vs added-after-start.
                  </p>
                ) : (
                  <>
                    <div className="grid grid-cols-2 gap-3">
                      <div className="text-center p-3 bg-muted/30 rounded-lg">
                        <div className="text-lg font-bold">{scopeReport.baseline_count}</div>
                        <div className="text-xs text-muted-foreground">Baseline (at start)</div>
                      </div>
                      <div className="text-center p-3 bg-muted/30 rounded-lg">
                        <div className="text-lg font-bold text-amber-600">{scopeReport.added_after_start_count}</div>
                        <div className="text-xs text-muted-foreground">Added after start</div>
                      </div>
                    </div>

                    {scopeReport.added_after_start?.length > 0 && (
                      <div className="space-y-1">
                        <p className="text-xs font-medium text-muted-foreground">Added after start</p>
                        {scopeReport.added_after_start.map((i: any) => (
                          <div key={i.number} className="flex items-center justify-between gap-2 text-sm">
                            <Link
                              href={issueHref(owner, repo, i.number, i.title)}
                              className="hover:underline truncate min-w-0"
                            >
                              <span className="text-xs text-muted-foreground mr-1">{issueKeyOf(i.number)}</span>
                              {i.title}
                            </Link>
                            {i.release_added_at && (
                              <span className="text-[11px] text-muted-foreground flex-shrink-0">
                                {formatDate(i.release_added_at)}
                              </span>
                            )}
                          </div>
                        ))}
                      </div>
                    )}

                    {scopeReport.events?.length > 0 && (
                      <div className="space-y-1 pt-1 border-t">
                        <p className="text-xs font-medium text-muted-foreground pt-2">Scope history</p>
                        {scopeReport.events.map((e: any) => (
                          <div key={e.id} className="flex items-center gap-1.5 text-xs text-muted-foreground">
                            {e.event_type === 'locked' ? (
                              <Lock className="h-3 w-3 flex-shrink-0" />
                            ) : e.event_type === 'opened' ? (
                              <Unlock className="h-3 w-3 flex-shrink-0" />
                            ) : (
                              <Flag className="h-3 w-3 flex-shrink-0" />
                            )}
                            <span className="capitalize">{e.event_type}</span>
                            <span>· {formatDateTime(e.created_at)}</span>
                            {e.note && <span className="italic truncate">— {e.note}</span>}
                          </div>
                        ))}
                      </div>
                    )}
                  </>
                )}
              </CardContent>
            </Card>

            {/* Linked Documents */}
            <Card>
              <CardHeader>
                <div className="flex items-center justify-between">
                  <CardTitle className="text-lg">Documents</CardTitle>
                  <Button variant="ghost" size="sm" asChild>
                    <a href={`/${owner}/${repo}/docs`}>View All</a>
                  </Button>
                </div>
              </CardHeader>
              <CardContent className="space-y-2">
                {linkedDocs.length === 0 && (
                  <p className="text-sm text-muted-foreground py-2">
                    No documents linked to this release yet.
                  </p>
                )}
                {linkedDocs.map((doc: any) => (
                  <div
                    key={doc.id}
                    className="flex items-center gap-2 p-2 rounded-md hover:bg-muted/50 transition-colors text-sm group"
                  >
                    <Link
                      href={`/${owner}/${repo}/docs/${doc.id}`}
                      className="flex items-center gap-2 min-w-0 flex-1"
                    >
                      <FileText className="h-4 w-4 text-muted-foreground flex-shrink-0" />
                      <span className="truncate">{doc.title}</span>
                    </Link>
                    <Button
                      variant="ghost"
                      size="sm"
                      className="h-6 px-2 text-xs text-muted-foreground opacity-0 group-hover:opacity-100 flex-shrink-0"
                      onClick={() => handleUnlinkDoc(doc.id)}
                    >
                      Unlink
                    </Button>
                  </div>
                ))}
                <Button variant="outline" size="sm" className="w-full mt-2" onClick={openLinkDocDialog}>
                  <Plus className="h-3 w-3 mr-1" />
                  Link Document
                </Button>
              </CardContent>
            </Card>

            {/* Artifacts */}
            <AssetManager owner={owner} repo={repo} ownerType="release" ownerRef={releaseId} />

            {/* Quick Stats */}
            <Card>
              <CardHeader>
                <CardTitle className="text-lg">Quick Stats</CardTitle>
              </CardHeader>
              <CardContent className="space-y-4">
                <div className="flex items-center justify-between text-sm">
                  <span className="text-muted-foreground">High priority open</span>
                  <Badge variant="destructive" className="text-xs">
                    {openIssues.filter((i: any) => i.priority === 'high').length}
                  </Badge>
                </div>
                <div className="flex items-center justify-between text-sm">
                  <span className="text-muted-foreground">Unassigned issues</span>
                  <Badge variant="outline" className="text-xs">
                    {openIssues.filter((i: any) => !i.assignee).length}
                  </Badge>
                </div>
                {release.targetDate && (
                  <div className="flex items-center justify-between text-sm">
                    <span className="text-muted-foreground">Days to target</span>
                    <Badge variant="secondary" className="text-xs">
                      {Math.max(
                        0,
                        Math.ceil(
                          (new Date(release.targetDate).getTime() - Date.now()) /
                            (1000 * 60 * 60 * 24)
                        )
                      )}{' '}
                      days
                    </Badge>
                  </div>
                )}
                {release.assignees && (
                  <div className="flex items-center justify-between text-sm">
                    <span className="text-muted-foreground">Contributors</span>
                    <Badge variant="secondary" className="text-xs">
                      {release.assignees.length}
                    </Badge>
                  </div>
                )}
              </CardContent>
            </Card>
          </div>
        </div>
      </div>

      {/* Add Issue to Release Dialog */}
      <Dialog open={showAddIssueDialog} onOpenChange={setShowAddIssueDialog}>
        <DialogContent className="max-w-lg max-h-[70vh] flex flex-col">
          <DialogHeader>
            <DialogTitle>Add Issues to Release</DialogTitle>
            <DialogDescription>
              Search and add issues to {release.name}
            </DialogDescription>
          </DialogHeader>
          <div className="py-2">
            <Input
              placeholder="Search issues by title or number..."
              value={issueSearch}
              onChange={(e) => setIssueSearch(e.target.value)}
            />
          </div>
          <div className="overflow-y-auto space-y-1" style={{ maxHeight: '50vh' }}>
            {loadingIssues && (
              <div className="py-8 text-center">
                <Loader2 className="h-6 w-6 animate-spin mx-auto text-muted-foreground" />
                <p className="text-sm text-muted-foreground mt-2">Loading issues...</p>
              </div>
            )}
            {!loadingIssues && availableIssues
              .filter((i) =>
                !issueSearch ||
                i.title?.toLowerCase().includes(issueSearch.toLowerCase()) ||
                String(i.number).includes(issueSearch)
              )
              .map((issue) => (
                <div
                  key={issue.id}
                  className="flex items-center justify-between p-2.5 rounded-lg hover:bg-muted/50 border"
                >
                  <div className="flex items-center gap-2 min-w-0 flex-1">
                    <Circle className="h-4 w-4 text-green-500 flex-shrink-0" />
                    <span className="text-xs text-muted-foreground flex-shrink-0">{issueKeyOf(issue.number)}</span>
                    <span className="text-sm font-medium truncate">{issue.title}</span>
                    {(issue.labels || []).slice(0, 2).map((l: any) => (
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
                    disabled={addingIssueId === String(issue.number)}
                    onClick={() => handleAddIssue(issue.number)}
                  >
                    {addingIssueId === String(issue.number) ? (
                      <Loader2 className="h-3 w-3 animate-spin" />
                    ) : (
                      <Plus className="h-3 w-3" />
                    )}
                  </Button>
                </div>
              ))}
            {!loadingIssues && availableIssues.length === 0 && (
              <div className="py-8 text-center text-sm text-muted-foreground">
                No unassigned issues found. All issues are already in a release.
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

      {/* Edit Release Dialog */}
      <Dialog open={showEditDialog} onOpenChange={setShowEditDialog}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Edit Release</DialogTitle>
            <DialogDescription>Update release details.</DialogDescription>
          </DialogHeader>
          <div className="space-y-4 py-2">
            <div className="space-y-1">
              <label className="text-sm font-medium">Name</label>
              <Input value={editName} onChange={(e) => setEditName(e.target.value)} />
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
              <label className="text-sm font-medium">State</label>
              <Select value={editState} onValueChange={setEditState}>
                <SelectTrigger>
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="planned">Planned</SelectItem>
                  <SelectItem value="in_progress">In Progress</SelectItem>
                  <SelectItem value="released">Released</SelectItem>
                  <SelectItem value="cancelled">Cancelled</SelectItem>
                </SelectContent>
              </Select>
            </div>
            <div className="space-y-1">
              <label className="text-sm font-medium">Target Date</label>
              <Input type="date" value={editTargetDate} onChange={(e) => setEditTargetDate(e.target.value)} />
            </div>
          </div>
          <DialogFooter>
            <Button variant="outline" onClick={() => setShowEditDialog(false)}>Cancel</Button>
            <Button onClick={handleSaveEdit} disabled={!editName.trim() || saving}>
              {saving ? <Loader2 className="h-4 w-4 mr-2 animate-spin" /> : null}
              Save Changes
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      {/* Link Document Dialog */}
      <Dialog open={showLinkDocDialog} onOpenChange={setShowLinkDocDialog}>
        <DialogContent className="max-w-lg max-h-[70vh] flex flex-col">
          <DialogHeader>
            <DialogTitle>Attach Documents to Release</DialogTitle>
            <DialogDescription>
              Select one or more documents to attach to {release.name}
            </DialogDescription>
          </DialogHeader>
          <div className="overflow-y-auto space-y-1" style={{ maxHeight: '50vh' }}>
            {loadingDocs && (
              <div className="py-8 text-center">
                <Loader2 className="h-6 w-6 animate-spin mx-auto text-muted-foreground" />
                <p className="text-sm text-muted-foreground mt-2">Loading documents...</p>
              </div>
            )}
            {!loadingDocs && availableDocs.map((doc: any) => {
              const selected = selectedDocIds.has(doc.id);
              return (
                <button
                  type="button"
                  key={doc.id}
                  onClick={() => toggleDocSelected(doc.id)}
                  className={`w-full flex items-center gap-2 p-2.5 rounded-lg border text-left transition-colors ${selected ? 'border-primary bg-primary/5' : 'hover:bg-muted/50'}`}
                >
                  <span className={`flex h-4 w-4 flex-shrink-0 items-center justify-center rounded border ${selected ? 'bg-primary border-primary text-primary-foreground' : 'border-muted-foreground/40'}`}>
                    {selected && <Check className="h-3 w-3" />}
                  </span>
                  <FileText className="h-4 w-4 text-muted-foreground flex-shrink-0" />
                  <span className="text-sm font-medium truncate">{doc.title || doc.name}</span>
                </button>
              );
            })}
            {!loadingDocs && availableDocs.length === 0 && (
              <div className="py-8 text-center text-sm text-muted-foreground">
                No documents found. Create a document first.
              </div>
            )}
          </div>
          <label className="flex items-center gap-2 px-1 pt-2 text-sm text-muted-foreground">
            <input
              type="checkbox"
              checked={createIssueOnAttach}
              onChange={(e) => setCreateIssueOnAttach(e.target.checked)}
            />
            Create one issue for the selection
          </label>
          <DialogFooter>
            <Button variant="outline" onClick={() => setShowLinkDocDialog(false)}>
              Cancel
            </Button>
            <Button onClick={handleAttachDocs} disabled={selectedDocIds.size === 0 || attaching}>
              {attaching ? <Loader2 className="h-4 w-4 mr-1.5 animate-spin" /> : null}
              Attach {selectedDocIds.size > 0 ? selectedDocIds.size : ''} document{selectedDocIds.size === 1 ? '' : 's'}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      {/* Release notes + audit rollup */}
      <Dialog open={showNotesDialog} onOpenChange={setShowNotesDialog}>
        <DialogContent className="max-w-2xl max-h-[85vh] flex flex-col">
          <DialogHeader>
            <DialogTitle>Release notes — {release?.name}</DialogTitle>
            <DialogDescription>
              Deterministic changelog + a full audit manifest of everything in this release.
            </DialogDescription>
          </DialogHeader>

          <div className="flex items-center gap-1 border-b">
            <button className={`px-3 py-1.5 text-sm border-b-2 -mb-px ${notesTab === 'notes' ? 'border-primary font-medium' : 'border-transparent text-muted-foreground'}`}
                    onClick={() => setNotesTab('notes')}>Notes</button>
            <button className={`px-3 py-1.5 text-sm border-b-2 -mb-px ${notesTab === 'audit' ? 'border-primary font-medium' : 'border-transparent text-muted-foreground'}`}
                    onClick={() => setNotesTab('audit')}>Audit ({notesRollup?.summary?.issues ?? 0})</button>
          </div>

          {notesLoading ? (
            <div className="py-10 text-center"><Loader2 className="h-6 w-6 animate-spin mx-auto text-muted-foreground" /></div>
          ) : notesTab === 'notes' ? (
            <>
              <div className="flex items-center justify-end gap-2">
                <Button variant="outline" size="sm" onClick={polishNotes} disabled={polishing}>
                  {polishing ? <Loader2 className="h-3.5 w-3.5 mr-1.5 animate-spin" /> : <Sparkles className="h-3.5 w-3.5 mr-1.5" />}
                  Polish with AI
                </Button>
                <Button variant="outline" size="sm" onClick={copyNotes}>
                  {notesCopied ? <Check className="h-3.5 w-3.5 mr-1.5" /> : <Copy className="h-3.5 w-3.5 mr-1.5" />}
                  {notesCopied ? 'Copied' : 'Copy'}
                </Button>
                <Button variant="outline" size="sm" onClick={downloadNotes}>
                  <Download className="h-3.5 w-3.5 mr-1.5" /> .md
                </Button>
              </div>
              {notesPolished && (
                <p className="text-[11px] text-muted-foreground">
                  Showing AI-polished prose. The deterministic version remains the audit source of truth.
                </p>
              )}
              <pre className="overflow-auto text-xs whitespace-pre-wrap rounded-md border bg-muted/30 p-3" style={{ maxHeight: '55vh' }}>
                {activeNotes()}
              </pre>
            </>
          ) : (
            <div className="overflow-y-auto space-y-2" style={{ maxHeight: '60vh' }}>
              {(notesRollup?.issues || []).map((iss: any) => (
                <div key={iss.number} className="rounded-md border p-2.5">
                  <div className="flex items-center gap-2 text-sm">
                    <Badge variant="secondary" className="text-[10px]">{iss.type}</Badge>
                    <span className="font-medium">{issueKeyOf(iss.number)} {iss.title}</span>
                    <span className="text-[11px] text-muted-foreground">· {iss.state}</span>
                  </div>
                  {(iss.prs?.length > 0 || iss.commits?.length > 0 || iss.docs?.length > 0) && (
                    <div className="mt-1.5 pl-1 space-y-0.5 text-xs text-muted-foreground">
                      {iss.prs.map((p: any) => (
                        <div key={`pr-${p.number}`}>PR #{p.number} — {p.title} <span className="opacity-70">({p.state}{p.ci_status ? `, CI ${p.ci_status}` : ''})</span></div>
                      ))}
                      {iss.commits.map((c: any) => (
                        <div key={`c-${c.sha}`}>commit {c.short_sha} — {c.message?.split('\n')[0]}</div>
                      ))}
                      {iss.docs.map((d: any) => (
                        <div key={`d-${d.id}`}>spec — {d.title}</div>
                      ))}
                    </div>
                  )}
                </div>
              ))}
              {(!notesRollup?.issues || notesRollup.issues.length === 0) && (
                <p className="py-8 text-center text-sm text-muted-foreground">No issues in this release yet.</p>
              )}
              {notesRollup?.summary && (
                <p className="text-[11px] text-muted-foreground pt-1">
                  {notesRollup.summary.issues} issues · {notesRollup.summary.pull_requests} PRs · {notesRollup.summary.commits} commits
                </p>
              )}
            </div>
          )}

          <DialogFooter>
            <Button variant="outline" onClick={() => setShowNotesDialog(false)}>Close</Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}
