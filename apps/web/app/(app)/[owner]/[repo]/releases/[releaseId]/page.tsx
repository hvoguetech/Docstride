'use client';
import { formatDate, formatDateTime } from '@/lib/format-date';

import { useState, useEffect, useCallback } from 'react';
import { useParams } from 'next/navigation';
import { doltQuery } from '@/lib/dolt';
import { apiFetch } from '@/lib/use-api';
import { Breadcrumb } from '@/components/navigation/breadcrumb';
import { AssetManager } from '@/components/artifacts/asset-manager';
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
} from 'lucide-react';
import Link from 'next/link';

// Mock release data — used as fallback
const mockReleaseData = {
  id: 'fallback',
  name: 'v2.0.0 - Major Overhaul',
  description:
    'Major release featuring the new authentication system with OAuth support, a completely redesigned dashboard with customizable widgets, and significant performance improvements including database query optimization and frontend bundle size reduction.',
  state: 'in_progress',
  targetDate: '2024-04-15',
  releasedAt: null,
  createdAt: '2024-01-01T00:00:00Z',
  updatedAt: '2024-03-10T16:45:00Z',
  stats: {
    totalIssues: 24,
    completedIssues: 16,
    openIssues: 8,
    closedIssues: 16,
  },
  assignees: [
    { username: 'alice', avatarUrl: null },
    { username: 'bob', avatarUrl: null },
    { username: 'charlie', avatarUrl: null },
  ],
  issues: [
    {
      id: 'ISS-201',
      number: 201,
      title: 'Implement token refresh mechanism for OAuth providers',
      state: 'open',
      priority: 'high',
      assignee: 'alice',
      labels: [{ name: 'backend', color: '#3B82F6' }],
      createdAt: '2024-01-15T10:00:00Z',
    },
    {
      id: 'ISS-202',
      number: 202,
      title: 'Add OAuth error handling and user-facing error messages',
      state: 'open',
      priority: 'medium',
      assignee: 'bob',
      labels: [
        { name: 'frontend', color: '#10B981' },
        { name: 'backend', color: '#3B82F6' },
      ],
      createdAt: '2024-01-18T09:00:00Z',
    },
    {
      id: 'ISS-203',
      number: 203,
      title: 'Dashboard widget drag-and-drop reordering',
      state: 'open',
      priority: 'medium',
      assignee: 'charlie',
      labels: [{ name: 'frontend', color: '#10B981' }],
      createdAt: '2024-02-01T11:00:00Z',
    },
    {
      id: 'ISS-204',
      number: 204,
      title: 'Optimize N+1 queries in issue listing endpoint',
      state: 'open',
      priority: 'high',
      assignee: 'alice',
      labels: [
        { name: 'performance', color: '#F59E0B' },
        { name: 'backend', color: '#3B82F6' },
      ],
      createdAt: '2024-02-05T14:00:00Z',
    },
    {
      id: 'ISS-205',
      number: 205,
      title: 'Add loading skeletons for dashboard widgets',
      state: 'open',
      priority: 'low',
      assignee: null,
      labels: [{ name: 'frontend', color: '#10B981' }],
      createdAt: '2024-02-10T10:00:00Z',
    },
    {
      id: 'ISS-206',
      number: 206,
      title: 'Write migration script for legacy user sessions',
      state: 'open',
      priority: 'high',
      assignee: 'bob',
      labels: [{ name: 'backend', color: '#3B82F6' }],
      createdAt: '2024-02-12T09:00:00Z',
    },
    {
      id: 'ISS-207',
      number: 207,
      title: 'Update API documentation for new auth endpoints',
      state: 'open',
      priority: 'low',
      assignee: null,
      labels: [{ name: 'docs', color: '#64748B' }],
      createdAt: '2024-02-15T11:00:00Z',
    },
    {
      id: 'ISS-208',
      number: 208,
      title: 'Add E2E tests for OAuth login flow',
      state: 'open',
      priority: 'medium',
      assignee: 'charlie',
      labels: [{ name: 'testing', color: '#8B5CF6' }],
      createdAt: '2024-02-18T10:00:00Z',
    },
    {
      id: 'ISS-110',
      number: 110,
      title: 'Set up OAuth2 provider abstraction layer',
      state: 'closed',
      priority: 'high',
      assignee: 'alice',
      labels: [{ name: 'backend', color: '#3B82F6' }],
      createdAt: '2024-01-05T10:00:00Z',
      closedAt: '2024-01-20T15:00:00Z',
    },
    {
      id: 'ISS-111',
      number: 111,
      title: 'Create OAuth callback handling middleware',
      state: 'closed',
      priority: 'high',
      assignee: 'bob',
      labels: [{ name: 'backend', color: '#3B82F6' }],
      createdAt: '2024-01-06T10:00:00Z',
      closedAt: '2024-01-25T11:00:00Z',
    },
    {
      id: 'ISS-112',
      number: 112,
      title: 'Design new dashboard layout wireframes',
      state: 'closed',
      priority: 'medium',
      assignee: 'charlie',
      labels: [
        { name: 'design', color: '#EC4899' },
        { name: 'frontend', color: '#10B981' },
      ],
      createdAt: '2024-01-07T10:00:00Z',
      closedAt: '2024-01-22T14:00:00Z',
    },
    {
      id: 'ISS-113',
      number: 113,
      title: 'Implement Google OAuth provider',
      state: 'closed',
      priority: 'high',
      assignee: 'alice',
      labels: [{ name: 'backend', color: '#3B82F6' }],
      createdAt: '2024-01-10T10:00:00Z',
      closedAt: '2024-02-01T09:00:00Z',
    },
    {
      id: 'ISS-114',
      number: 114,
      title: 'Implement GitHub OAuth provider',
      state: 'closed',
      priority: 'high',
      assignee: 'alice',
      labels: [{ name: 'backend', color: '#3B82F6' }],
      createdAt: '2024-01-12T10:00:00Z',
      closedAt: '2024-02-05T10:00:00Z',
    },
    {
      id: 'ISS-115',
      number: 115,
      title: 'Build dashboard widget framework',
      state: 'closed',
      priority: 'high',
      assignee: 'charlie',
      labels: [{ name: 'frontend', color: '#10B981' }],
      createdAt: '2024-01-15T10:00:00Z',
      closedAt: '2024-02-08T16:00:00Z',
    },
    {
      id: 'ISS-116',
      number: 116,
      title: 'Add database connection pooling',
      state: 'closed',
      priority: 'medium',
      assignee: 'bob',
      labels: [
        { name: 'performance', color: '#F59E0B' },
        { name: 'backend', color: '#3B82F6' },
      ],
      createdAt: '2024-01-18T10:00:00Z',
      closedAt: '2024-02-10T11:00:00Z',
    },
    {
      id: 'ISS-117',
      number: 117,
      title: 'Implement lazy-loading for route bundles',
      state: 'closed',
      priority: 'medium',
      assignee: 'charlie',
      labels: [
        { name: 'performance', color: '#F59E0B' },
        { name: 'frontend', color: '#10B981' },
      ],
      createdAt: '2024-01-20T10:00:00Z',
      closedAt: '2024-02-12T14:00:00Z',
    },
    {
      id: 'ISS-118',
      number: 118,
      title: 'Design consent screen UI for OAuth',
      state: 'closed',
      priority: 'medium',
      assignee: 'charlie',
      labels: [
        { name: 'design', color: '#EC4899' },
        { name: 'frontend', color: '#10B981' },
      ],
      createdAt: '2024-01-22T10:00:00Z',
      closedAt: '2024-02-15T10:00:00Z',
    },
    {
      id: 'ISS-119',
      number: 119,
      title: 'Set up session management with Redis',
      state: 'closed',
      priority: 'high',
      assignee: 'bob',
      labels: [{ name: 'backend', color: '#3B82F6' }],
      createdAt: '2024-01-25T10:00:00Z',
      closedAt: '2024-02-18T09:00:00Z',
    },
    {
      id: 'ISS-120',
      number: 120,
      title: 'Create user profile settings page',
      state: 'closed',
      priority: 'medium',
      assignee: 'charlie',
      labels: [{ name: 'frontend', color: '#10B981' }],
      createdAt: '2024-01-28T10:00:00Z',
      closedAt: '2024-02-20T11:00:00Z',
    },
    {
      id: 'ISS-121',
      number: 121,
      title: 'Implement rate limiting for auth endpoints',
      state: 'closed',
      priority: 'high',
      assignee: 'alice',
      labels: [
        { name: 'security', color: '#DC2626' },
        { name: 'backend', color: '#3B82F6' },
      ],
      createdAt: '2024-02-01T10:00:00Z',
      closedAt: '2024-02-25T14:00:00Z',
    },
    {
      id: 'ISS-122',
      number: 122,
      title: 'Add CSRF protection for OAuth callbacks',
      state: 'closed',
      priority: 'high',
      assignee: 'bob',
      labels: [
        { name: 'security', color: '#DC2626' },
        { name: 'backend', color: '#3B82F6' },
      ],
      createdAt: '2024-02-03T10:00:00Z',
      closedAt: '2024-02-28T10:00:00Z',
    },
    {
      id: 'ISS-123',
      number: 123,
      title: 'Create dashboard activity feed widget',
      state: 'closed',
      priority: 'medium',
      assignee: 'charlie',
      labels: [{ name: 'frontend', color: '#10B981' }],
      createdAt: '2024-02-05T10:00:00Z',
      closedAt: '2024-03-01T16:00:00Z',
    },
    {
      id: 'ISS-124',
      number: 124,
      title: 'Add index on issues.created_at for dashboard queries',
      state: 'closed',
      priority: 'medium',
      assignee: 'alice',
      labels: [
        { name: 'performance', color: '#F59E0B' },
        { name: 'backend', color: '#3B82F6' },
      ],
      createdAt: '2024-02-08T10:00:00Z',
      closedAt: '2024-03-05T11:00:00Z',
    },
  ],
  timeline: [
    {
      id: 't1',
      type: 'created',
      description: 'Release v2.0.0 was created',
      actor: 'alice',
      timestamp: '2024-01-01T10:00:00Z',
    },
    {
      id: 't2',
      type: 'issues_added',
      description: '12 issues were added to the release',
      actor: 'alice',
      timestamp: '2024-01-05T14:00:00Z',
    },
    {
      id: 't3',
      type: 'state_change',
      description: 'Release moved from Planned to In Progress',
      actor: 'alice',
      timestamp: '2024-01-15T09:00:00Z',
    },
    {
      id: 't4',
      type: 'issues_added',
      description: '8 more issues were added to the release',
      actor: 'bob',
      timestamp: '2024-02-01T11:00:00Z',
    },
    {
      id: 't5',
      type: 'milestone',
      description: 'OAuth integration milestone completed (6/6 issues closed)',
      actor: 'alice',
      timestamp: '2024-02-15T10:00:00Z',
    },
    {
      id: 't6',
      type: 'issues_added',
      description: '4 additional issues were added',
      actor: 'charlie',
      timestamp: '2024-02-18T10:00:00Z',
    },
    {
      id: 't7',
      type: 'comment',
      description: 'Target date review: on track for April 15 release',
      actor: 'alice',
      timestamp: '2024-03-10T16:45:00Z',
    },
  ],
};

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
    stats: { totalIssues: mapped.length, completedIssues: closed, openIssues: open, closedIssues: closed },
    assignees: [],
    issues: mapped,
    timeline: [],
  };
}

export default function ReleaseDetailPage() {
  const params = useParams();
  const owner = params.owner as string;
  const repo = params.repo as string;
  const releaseId = params.releaseId as string;

  const [doltData, setDoltData] = useState<any>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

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
      })
      .catch((err) => setError(err.message))
      .finally(() => setLoading(false));
  }, [owner, repo, releaseId]);

  useEffect(() => { refetch(); }, [refetch]);
  useEffect(() => { refetchDocs(); }, [refetchDocs]);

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

  // Use Dolt data when available, fallback to mock data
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

  const openIssues = release.issues.filter((i: any) => i.state === 'open');
  const closedIssues = release.issues.filter((i: any) => i.state === 'closed');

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

      {/* Error banner (still showing fallback data below) */}
      {error && (
        <div className="container mx-auto px-4">
          <div className="rounded-md bg-red-50 p-4">
            <p className="text-sm text-red-700">Failed to load release from API: {error}</p>
            <p className="text-xs text-red-500 mt-1">Showing mock data as fallback</p>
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

      <div className="container mx-auto px-4 py-6 space-y-6">
        {/* Header */}
        <div className="flex items-start justify-between">
          <div className="space-y-3">
            <div className="flex items-center space-x-3 flex-wrap gap-y-2">
              <Package className="h-6 w-6 text-muted-foreground" />
              <h1 className="text-2xl font-bold">{release.name}</h1>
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
                    <Button variant="outline" size="sm" onClick={openAddIssueDialog}>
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
                          title="Remove from release"
                          disabled={removingIssue === issue.number}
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
                        <CheckCircle className="h-4 w-4 text-purple-500 flex-shrink-0" />
                        <Link
                          href={`/${owner}/${repo}/issues/${issue.number}`}
                          className="font-medium hover:underline truncate text-sm line-through decoration-muted-foreground/40"
                        >
                          {issue.title}
                        </Link>
                        <span className="text-xs text-muted-foreground flex-shrink-0">
                          #{issue.number}
                        </span>
                      </div>
                      <div className="flex items-center space-x-3 flex-shrink-0">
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

            {/* Requirements coverage rollup (spec → test → merged) */}
            <Card>
              <CardHeader>
                <CardTitle className="text-lg">Requirements Coverage</CardTitle>
                <CardDescription>Clauses enforced by a passing, merged test across this release&apos;s specs</CardDescription>
              </CardHeader>
              <CardContent>
                <ReleaseCoverageCard owner={owner} repo={repo} releaseId={releaseId} />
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
                    <span className="text-xs text-muted-foreground flex-shrink-0">#{issue.number}</span>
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
                    <span className="font-medium">#{iss.number} {iss.title}</span>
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
