'use client';
import { formatDate, formatDateTime } from '@/lib/format-date';

import { useState, useEffect } from 'react';
import { useParams, useRouter } from 'next/navigation';
import { doltQuery } from '@/lib/dolt';
import { apiFetch } from '@/lib/use-api';

type ReleaseFilter = 'all' | 'planned' | 'in_progress' | 'released' | 'cancelled';
import { Breadcrumb } from '@/components/navigation/breadcrumb';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Badge } from '@/components/ui/badge';
import { Input } from '@/components/ui/input';
import { Textarea } from '@/components/ui/textarea';
import { Label } from '@/components/ui/label';
import { Progress } from '@/components/ui/progress';
import { Skeleton } from '@/components/ui/skeleton';
import { Avatar, AvatarFallback } from '@/components/ui/avatar';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
import {
  Search,
  Calendar,
  CheckCircle,
  Clock,
  AlertTriangle,
  AlertCircle,
  GitBranch,
  Package,
  TrendingUp,
  XCircle,
  Rocket,
  ArrowUpRight,
  Loader2,
  Plus,
} from 'lucide-react';
import Link from 'next/link';

// Mock releases data — used as fallback
const mockReleases = [
  {
    id: '1',
    name: 'v2.0.0 - Major Overhaul',
    description:
      'Major release featuring the new authentication system, redesigned dashboard, and performance improvements across the board.',
    state: 'in_progress',
    targetDate: '2024-04-15',
    releasedAt: null,
    createdAt: '2024-01-01T00:00:00Z',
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
    milestones: [
      { id: 'ms-1', title: 'Sprint 1 -- Auth Foundation', state: 'closed', openIssues: 0, closedIssues: 8, dueDate: '2024-01-31' },
      { id: 'ms-2', title: 'Sprint 2 -- OAuth & Security', state: 'open', openIssues: 3, closedIssues: 5, dueDate: '2024-02-14' },
      { id: 'ms-3', title: 'Sprint 3 -- UI Overhaul', state: 'open', openIssues: 6, closedIssues: 2, dueDate: '2024-02-28' },
      { id: 'ms-4', title: 'Sprint 4 -- Performance', state: 'open', openIssues: 4, closedIssues: 1, dueDate: '2024-03-15' },
    ],
  },
  {
    id: '2',
    name: 'v2.1.0 - API Enhancements',
    description:
      'Planned release adding GraphQL support, rate limiting improvements, and webhook event filtering capabilities.',
    state: 'planned',
    targetDate: '2024-06-01',
    releasedAt: null,
    createdAt: '2024-02-15T00:00:00Z',
    stats: {
      totalIssues: 12,
      completedIssues: 2,
      openIssues: 10,
      closedIssues: 2,
    },
    assignees: [
      { username: 'dave', avatarUrl: null },
      { username: 'alice', avatarUrl: null },
    ],
    milestones: [
      { id: 'ms-5', title: 'API v2 Planning', state: 'open', openIssues: 8, closedIssues: 2, dueDate: '2024-04-30' },
    ],
  },
  {
    id: '3',
    name: 'v1.5.0 - Search & Discovery',
    description:
      'Feature release with full-text search, project boards, advanced filtering, and improved navigation.',
    state: 'released',
    targetDate: '2024-01-30',
    releasedAt: '2024-01-29T15:30:00Z',
    createdAt: '2023-12-01T00:00:00Z',
    stats: {
      totalIssues: 18,
      completedIssues: 18,
      openIssues: 0,
      closedIssues: 18,
    },
    assignees: [
      { username: 'alice', avatarUrl: null },
      { username: 'bob', avatarUrl: null },
    ],
    milestones: [
      { id: 'ms-6', title: 'Search Infrastructure', state: 'closed', openIssues: 0, closedIssues: 10, dueDate: '2024-01-20' },
      { id: 'ms-7', title: 'UI Polish', state: 'closed', openIssues: 0, closedIssues: 8, dueDate: '2024-01-28' },
    ],
  },
  {
    id: '4',
    name: 'v1.4.0 - User Management',
    description:
      'Added team management, role-based access control, user invitations, and activity audit logs.',
    state: 'released',
    targetDate: '2023-12-15',
    releasedAt: '2023-12-14T10:00:00Z',
    createdAt: '2023-11-01T00:00:00Z',
    stats: {
      totalIssues: 15,
      completedIssues: 15,
      openIssues: 0,
      closedIssues: 15,
    },
    assignees: [{ username: 'alice', avatarUrl: null }],
    milestones: [],
  },
  {
    id: '5',
    name: 'v1.3.1 - Hotfix',
    description:
      'Cancelled hotfix release. The critical issue was resolved in v1.4.0 instead.',
    state: 'cancelled',
    targetDate: '2023-11-20',
    releasedAt: null,
    createdAt: '2023-11-15T00:00:00Z',
    stats: {
      totalIssues: 3,
      completedIssues: 1,
      openIssues: 2,
      closedIssues: 1,
    },
    assignees: [{ username: 'bob', avatarUrl: null }],
    milestones: [],
  },
];

interface DoltRelease {
  id: string;
  title: string;
  description: string | null;
  status: string;
  due_at: string | null;
  tasks_total: number;
  tasks_done: number;
  progress: number;
}

interface DoltReleasesResponse {
  releases: DoltRelease[];
  total: number;
}

// Map Dolt release bead to the shape the existing UI expects
function mapDoltRelease(r: DoltRelease): any {
  const totalIssues = r.tasks_total ?? 0;
  const closedIssues = r.tasks_done ?? 0;
  const openIssues = totalIssues - closedIssues;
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
  const state = stateMap[r.status] || r.status;
  return {
    id: r.id,
    name: r.title,
    description: r.description || '',
    state,
    targetDate: r.due_at || '',
    releasedAt: state === 'released' ? r.due_at : null,
    createdAt: '',
    stats: {
      totalIssues,
      completedIssues: closedIssues,
      openIssues,
      closedIssues,
    },
    assignees: [],
    milestones: [],
  };
}

// Map a Postgres ReleaseResponse into the UI shape (real releases store).
function mapApiRelease(r: any): any {
  const open = r.issue_count_open ?? 0;
  const closed = r.issue_count_closed ?? 0;
  return {
    id: r.id,
    name: r.name,
    description: r.description || '',
    state: r.state,
    targetDate: r.target_date || '',
    releasedAt: r.released_at || null,
    createdAt: r.created_at || '',
    stats: { totalIssues: open + closed, completedIssues: closed, openIssues: open, closedIssues: closed },
    assignees: [],
    milestones: r.milestones || [],
  };
}

export default function ReleasesPage() {
  const params = useParams();
  const router = useRouter();
  const owner = params.owner as string;
  const repo = params.repo as string;

  const [doltData, setDoltData] = useState<DoltReleasesResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [filter, setFilter] = useState<ReleaseFilter>('all');
  const [search, setSearch] = useState('');

  // Create release dialog state
  const [showCreateDialog, setShowCreateDialog] = useState(false);
  const [createName, setCreateName] = useState('');
  const [createDescription, setCreateDescription] = useState('');
  const [createTargetDate, setCreateTargetDate] = useState('');
  const [creating, setCreating] = useState(false);
  const [createError, setCreateError] = useState<string | null>(null);

  // Ship action state
  const [shippingId, setShippingId] = useState<string | null>(null);
  const [shipError, setShipError] = useState<string | null>(null);

  const loadReleases = () => {
    setLoading(true);
    setError(null);
    return apiFetch<{ releases: any[] }>(`/repos/${owner}/${repo}/releases`)
      .then((data) => { setDoltData(data as any); })
      .catch((err) => { setError(err.message); })
      .finally(() => { setLoading(false); });
  };

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError(null);
    apiFetch<{ releases: any[] }>(`/repos/${owner}/${repo}/releases`)
      .then((data) => { if (!cancelled) setDoltData(data as any); })
      .catch((err) => { if (!cancelled) setError(err.message); })
      .finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; };
  }, [owner, repo]);

  const handleCreateRelease = async () => {
    setCreating(true);
    setCreateError(null);
    try {
      const created = await apiFetch<any>(`/repos/${owner}/${repo}/releases`, {
        method: 'POST',
        body: JSON.stringify({
          name: createName.trim(),
          description: createDescription.trim() || null,
          target_date: createTargetDate ? new Date(createTargetDate).toISOString() : null,
        }),
      });
      setShowCreateDialog(false);
      setCreateName('');
      setCreateDescription('');
      setCreateTargetDate('');
      // Navigate to the newly created release detail page (real id).
      if (created?.id) {
        router.push(`/${owner}/${repo}/releases/${created.id}`);
      } else {
        await loadReleases();
      }
    } catch (err: any) {
      setCreateError(err.message || 'Failed to create release');
    } finally {
      setCreating(false);
    }
  };

  const handleShip = async (id: string) => {
    setShippingId(id);
    setShipError(null);
    try {
      await apiFetch<any>(`/repos/${owner}/${repo}/releases/${id}/ship`, {
        method: 'POST',
        body: JSON.stringify({}),
      });
      // Reflect the returned (released) state by refetching the list.
      await loadReleases();
    } catch (err: any) {
      setShipError(err.message || 'Failed to ship release');
    } finally {
      setShippingId(null);
    }
  };

  // Real Postgres releases (one store: list/detail/create/edit all use /releases).
  const allReleases = (doltData?.releases ?? []).map(mapApiRelease);

  // Apply filter and search
  const releases = allReleases.filter((r: any) => {
    if (filter !== 'all' && r.state !== filter) return false;
    if (search && !r.name.toLowerCase().includes(search.toLowerCase()) && !r.description?.toLowerCase().includes(search.toLowerCase())) return false;
    return true;
  });

  const breadcrumbs = [
    { title: 'Repositories', href: '/repositories' },
    { title: owner, href: `/${owner}` },
    { title: repo, href: `/${owner}/${repo}` },
    { title: 'Releases', isCurrentPage: true },
  ];

  const getStateIcon = (state: string) => {
    switch (state) {
      case 'planned':
        return <Clock className="h-4 w-4" />;
      case 'in_progress':
        return <TrendingUp className="h-4 w-4" />;
      case 'released':
        return <CheckCircle className="h-4 w-4" />;
      case 'cancelled':
        return <XCircle className="h-4 w-4" />;
      default:
        return <Package className="h-4 w-4" />;
    }
  };

  const getStateColor = (state: string) => {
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
        return 'bg-gray-100 text-gray-800 dark:bg-gray-800 dark:text-gray-300';
    }
  };

  const getStateLabel = (state: string) => {
    return state.replace('_', ' ');
  };

  const planned = allReleases.filter((r: any) => r.state === 'planned');
  const inProgress = allReleases.filter((r: any) => r.state === 'in_progress');
  const released = allReleases.filter((r: any) => r.state === 'released');
  const cancelled = allReleases.filter((r: any) => r.state === 'cancelled');
  const active = releases.filter((r: any) => r.state === 'planned' || r.state === 'in_progress');

  return (
    <div className="space-y-6">
      <div className="container mx-auto px-4 py-4">
        <Breadcrumb items={breadcrumbs} />
      </div>

      <div className="container mx-auto px-4 py-6 space-y-6">
        {/* Header */}
        <div className="flex items-center justify-between">
          <div>
            <h1 className="text-2xl font-bold flex items-center space-x-2">
              <Package className="h-6 w-6" />
              <span>Releases</span>
            </h1>
            <p className="text-muted-foreground mt-1">
              Plan and track releases with automatic progress calculation
            </p>
          </div>
          <Button onClick={() => { setCreateError(null); setShowCreateDialog(true); }}>
            <Plus className="h-4 w-4 mr-2" />
            Create Release
          </Button>
        </div>

        {/* Loading State */}
        {loading && (
          <div className="space-y-6">
            {/* Header skeleton */}
            <div className="flex items-center justify-between">
              <Skeleton className="h-8 w-40" />
              <Skeleton className="h-9 w-32" />
            </div>
            {/* Row skeletons */}
            <div className="space-y-2">
              {Array.from({ length: 5 }).map((_, i) => (
                <Skeleton key={i} className="h-16 w-full" />
              ))}
            </div>
          </div>
        )}

        {/* Error State */}
        {error && (
          <div className="rounded-md bg-red-50 p-4">
            <p className="text-sm text-red-700">Failed to load releases from API: {error}</p>
            <p className="text-xs text-red-500 mt-1">Showing mock data as fallback</p>
          </div>
        )}

        {/* Ship Error */}
        {shipError && (
          <div className="rounded-md bg-red-50 p-4">
            <p className="text-sm text-red-700">Failed to ship release: {shipError}</p>
          </div>
        )}

        {!loading && (
          <>
            {/* Stats */}
            <div className="grid gap-4 md:grid-cols-4">
              <Card>
                <CardContent className="p-6">
                  <div className="flex items-center space-x-2">
                    <Package className="h-4 w-4 text-muted-foreground" />
                    <span className="text-sm font-medium">Total Releases</span>
                  </div>
                  <div className="text-2xl font-bold mt-2">{releases.length}</div>
                  <p className="text-xs text-muted-foreground mt-1">{active.length} active</p>
                </CardContent>
              </Card>
              <Card>
                <CardContent className="p-6">
                  <div className="flex items-center space-x-2">
                    <TrendingUp className="h-4 w-4 text-yellow-500" />
                    <span className="text-sm font-medium">In Progress</span>
                  </div>
                  <div className="text-2xl font-bold mt-2 text-yellow-600">{inProgress.length}</div>
                  <p className="text-xs text-muted-foreground mt-1">actively shipping</p>
                </CardContent>
              </Card>
              <Card>
                <CardContent className="p-6">
                  <div className="flex items-center space-x-2">
                    <Clock className="h-4 w-4 text-blue-500" />
                    <span className="text-sm font-medium">Planned</span>
                  </div>
                  <div className="text-2xl font-bold mt-2 text-blue-600">{planned.length}</div>
                  <p className="text-xs text-muted-foreground mt-1">upcoming</p>
                </CardContent>
              </Card>
              <Card>
                <CardContent className="p-6">
                  <div className="flex items-center space-x-2">
                    <CheckCircle className="h-4 w-4 text-green-500" />
                    <span className="text-sm font-medium">Released</span>
                  </div>
                  <div className="text-2xl font-bold mt-2 text-green-600">{released.length}</div>
                  <p className="text-xs text-muted-foreground mt-1">shipped</p>
                </CardContent>
              </Card>
            </div>

            {/* Filter Tabs */}
            <div className="flex items-center space-x-4">
              <div className="relative flex-1 max-w-sm">
                <Search className="absolute left-3 top-1/2 transform -translate-y-1/2 text-muted-foreground h-4 w-4" />
                <Input placeholder="Search releases..." className="pl-9" value={search} onChange={(e) => setSearch(e.target.value)} />
              </div>
              <div className="flex items-center space-x-2">
                {([
                  { key: 'all' as ReleaseFilter, label: 'All', count: allReleases.length },
                  { key: 'planned' as ReleaseFilter, label: 'Planned', count: planned.length },
                  { key: 'in_progress' as ReleaseFilter, label: 'In Progress', count: inProgress.length },
                  { key: 'released' as ReleaseFilter, label: 'Released', count: released.length },
                  { key: 'cancelled' as ReleaseFilter, label: 'Cancelled', count: cancelled.length },
                ]).map((f) => (
                  <Badge
                    key={f.key}
                    variant={filter === f.key ? 'secondary' : 'outline'}
                    className="cursor-pointer hover:bg-secondary/80 px-3 py-1.5"
                    onClick={() => setFilter(f.key)}
                  >
                    {f.label} ({f.count})
                  </Badge>
                ))}
              </div>
            </div>

            {/* Active Releases (In Progress + Planned) */}
            {active.length > 0 && (
              <div className="space-y-4">
                <h2 className="text-lg font-semibold">Active Releases</h2>
                <div className="grid gap-4 lg:grid-cols-2">
                  {active.map((release: any) => {
                    const progress =
                      release.stats.totalIssues > 0
                        ? Math.round(
                            (release.stats.completedIssues / release.stats.totalIssues) * 100
                          )
                        : 0;

                    const isOverdue =
                      release.targetDate && new Date(release.targetDate) < new Date() && release.state !== 'released';

                    return (
                      <Card
                        key={release.id}
                        className="hover:shadow-md transition-shadow border-l-4"
                        style={{
                          borderLeftColor:
                            release.state === 'in_progress' ? '#EAB308' : '#3B82F6',
                        }}
                      >
                        <CardHeader className="pb-3">
                          <div className="flex items-start justify-between">
                            <div className="space-y-2 flex-1 min-w-0">
                              <div className="flex items-center space-x-2 flex-wrap gap-y-1">
                                <Link
                                  href={`/${owner}/${repo}/releases/${release.id}`}
                                  className="text-lg font-semibold hover:underline truncate"
                                >
                                  {release.name}
                                </Link>
                                <div
                                  className={`flex items-center space-x-1 px-2 py-0.5 rounded-full text-xs font-medium ${getStateColor(
                                    release.state
                                  )}`}
                                >
                                  {getStateIcon(release.state)}
                                  <span className="capitalize">{getStateLabel(release.state)}</span>
                                </div>
                                {isOverdue && (
                                  <Badge variant="destructive" className="text-xs">
                                    <AlertTriangle className="h-3 w-3 mr-1" />
                                    Overdue
                                  </Badge>
                                )}
                              </div>
                              <p className="text-sm text-muted-foreground line-clamp-2">
                                {release.description}
                              </p>
                            </div>
                            {release.state === 'in_progress' && (
                              <Button
                                size="sm"
                                className="ml-3 flex-shrink-0"
                                disabled={shippingId === release.id}
                                onClick={() => handleShip(release.id)}
                              >
                                {shippingId === release.id ? (
                                  <Loader2 className="h-3.5 w-3.5 mr-1.5 animate-spin" />
                                ) : (
                                  <Rocket className="h-3.5 w-3.5 mr-1.5" />
                                )}
                                Ship
                              </Button>
                            )}
                          </div>
                        </CardHeader>
                        <CardContent className="space-y-4">
                          {/* Progress */}
                          <div className="space-y-2">
                            <div className="flex items-center justify-between text-sm">
                              <span className="text-muted-foreground">Progress</span>
                              <span className="font-semibold">{progress}%</span>
                            </div>
                            <Progress value={progress} className="h-2" />
                            <div className="flex items-center justify-between text-xs text-muted-foreground">
                              <span>
                                {release.stats.completedIssues} of {release.stats.totalIssues} completed
                              </span>
                              <span>{release.stats.openIssues} remaining</span>
                            </div>
                          </div>

                          {/* Milestones Rollup */}
                          {release.milestones && release.milestones.length > 0 && (
                            <div className="space-y-2 pt-2 border-t">
                              <div className="flex items-center justify-between">
                                <span className="text-xs font-medium text-muted-foreground uppercase tracking-wider">
                                  Milestones ({release.milestones.filter((m: any) => m.state === 'closed').length}/{release.milestones.length})
                                </span>
                                <Link
                                  href={`/${owner}/${repo}/milestones`}
                                  className="text-xs text-primary hover:underline"
                                >
                                  View all
                                </Link>
                              </div>
                              <div className="space-y-1.5">
                                {release.milestones.map((ms: any) => {
                                  const msTotal = ms.openIssues + ms.closedIssues;
                                  const msProgress = msTotal > 0 ? Math.round((ms.closedIssues / msTotal) * 100) : 0;
                                  return (
                                    <div key={ms.id} className="flex items-center gap-2 text-xs">
                                      {ms.state === 'closed' ? (
                                        <CheckCircle className="h-3.5 w-3.5 text-green-500 flex-shrink-0" />
                                      ) : (
                                        <AlertCircle className="h-3.5 w-3.5 text-blue-500 flex-shrink-0" />
                                      )}
                                      <span className={`flex-1 truncate ${ms.state === 'closed' ? 'line-through text-muted-foreground' : ''}`}>
                                        {ms.title}
                                      </span>
                                      <div className="w-16 flex-shrink-0">
                                        <Progress value={msProgress} className="h-1" />
                                      </div>
                                      <span className="text-muted-foreground w-8 text-right flex-shrink-0">{msProgress}%</span>
                                    </div>
                                  );
                                })}
                              </div>
                            </div>
                          )}

                          {/* Details Row */}
                          <div className="flex items-center justify-between text-sm pt-1 border-t">
                            <div className="flex items-center space-x-4">
                              {release.targetDate && (
                                <div className="flex items-center space-x-1 text-muted-foreground">
                                  <Calendar className="h-3.5 w-3.5" />
                                  <span>
                                    Target{' '}
                                    {formatDate(release.targetDate)}
                                  </span>
                                </div>
                              )}
                              <div className="flex items-center space-x-1 text-muted-foreground">
                                <GitBranch className="h-3.5 w-3.5" />
                                <span>{release.stats.openIssues} open</span>
                              </div>
                            </div>
                            {release.assignees && release.assignees.length > 0 && (
                              <div className="flex -space-x-1.5">
                                {release.assignees.slice(0, 4).map((assignee: any, index: number) => (
                                  <Avatar
                                    key={index}
                                    className="h-6 w-6 border-2 border-background"
                                  >
                                    <AvatarFallback className="text-[10px] bg-muted">
                                      {(assignee.username || assignee.name || '?').charAt(0).toUpperCase()}
                                    </AvatarFallback>
                                  </Avatar>
                                ))}
                                {release.assignees.length > 4 && (
                                  <Avatar className="h-6 w-6 border-2 border-background">
                                    <AvatarFallback className="text-[10px] bg-muted">
                                      +{release.assignees.length - 4}
                                    </AvatarFallback>
                                  </Avatar>
                                )}
                              </div>
                            )}
                          </div>
                        </CardContent>
                      </Card>
                    );
                  })}
                </div>
              </div>
            )}

            {/* Released */}
            {released.length > 0 && (
              <div className="space-y-4">
                <h2 className="text-lg font-semibold flex items-center space-x-2">
                  <CheckCircle className="h-5 w-5 text-green-500" />
                  <span>Released</span>
                </h2>
                <div className="space-y-2">
                  {released.map((release: any) => (
                    <Card key={release.id} className="hover:shadow-sm transition-shadow">
                      <CardContent className="p-4">
                        <div className="flex items-center justify-between">
                          <div className="flex items-center space-x-4 min-w-0">
                            <CheckCircle className="h-5 w-5 text-green-500 flex-shrink-0" />
                            <div className="min-w-0">
                              <div className="flex items-center space-x-2">
                                <Link
                                  href={`/${owner}/${repo}/releases/${release.id}`}
                                  className="font-semibold hover:underline truncate"
                                >
                                  {release.name}
                                </Link>
                                <div
                                  className={`flex items-center space-x-1 px-2 py-0.5 rounded-full text-[10px] font-medium ${getStateColor(
                                    'released'
                                  )}`}
                                >
                                  <CheckCircle className="h-3 w-3" />
                                  <span>Released</span>
                                </div>
                              </div>
                              <p className="text-sm text-muted-foreground line-clamp-1 mt-0.5">
                                {release.description}
                              </p>
                            </div>
                          </div>
                          <div className="flex items-center space-x-6 text-sm text-muted-foreground flex-shrink-0">
                            <div className="flex items-center space-x-1">
                              <GitBranch className="h-3.5 w-3.5" />
                              <span>{release.stats.totalIssues} issues</span>
                            </div>
                            <span>
                              {release.releasedAt &&
                                formatDate(release.releasedAt)}
                            </span>
                            <Link href={`/${owner}/${repo}/releases/${release.id}`}>
                              <ArrowUpRight className="h-4 w-4 hover:text-foreground" />
                            </Link>
                          </div>
                        </div>
                      </CardContent>
                    </Card>
                  ))}
                </div>
              </div>
            )}

            {/* Cancelled */}
            {cancelled.length > 0 && (
              <div className="space-y-4">
                <h2 className="text-lg font-semibold flex items-center space-x-2 text-muted-foreground">
                  <XCircle className="h-5 w-5" />
                  <span>Cancelled</span>
                </h2>
                <div className="space-y-2">
                  {cancelled.map((release: any) => (
                    <Card key={release.id} className="opacity-60 hover:opacity-80 transition-opacity">
                      <CardContent className="p-4">
                        <div className="flex items-center justify-between">
                          <div className="flex items-center space-x-4 min-w-0">
                            <XCircle className="h-5 w-5 text-red-400 flex-shrink-0" />
                            <div className="min-w-0">
                              <div className="flex items-center space-x-2">
                                <Link
                                  href={`/${owner}/${repo}/releases/${release.id}`}
                                  className="font-semibold hover:underline truncate line-through decoration-muted-foreground/40"
                                >
                                  {release.name}
                                </Link>
                                <div
                                  className={`flex items-center space-x-1 px-2 py-0.5 rounded-full text-[10px] font-medium ${getStateColor(
                                    'cancelled'
                                  )}`}
                                >
                                  <XCircle className="h-3 w-3" />
                                  <span>Cancelled</span>
                                </div>
                              </div>
                              <p className="text-sm text-muted-foreground line-clamp-1 mt-0.5">
                                {release.description}
                              </p>
                            </div>
                          </div>
                          <div className="flex items-center space-x-4 text-sm text-muted-foreground flex-shrink-0">
                            <span>{release.stats.totalIssues} issues</span>
                            <Link href={`/${owner}/${repo}/releases/${release.id}`}>
                              <ArrowUpRight className="h-4 w-4 hover:text-foreground" />
                            </Link>
                          </div>
                        </div>
                      </CardContent>
                    </Card>
                  ))}
                </div>
              </div>
            )}

            {/* Empty State */}
            {releases.length === 0 && (
              <Card className="text-center py-12">
                <CardContent className="space-y-4">
                  <Package className="h-12 w-12 text-muted-foreground mx-auto" />
                  <div>
                    <h3 className="text-lg font-semibold">No releases planned</h3>
                    <p className="text-muted-foreground">
                      Create your first release to start planning and tracking deliverables
                    </p>
                  </div>
                  <Button onClick={() => { setCreateError(null); setShowCreateDialog(true); }}>
                    <Plus className="h-4 w-4 mr-2" />
                    Create Release
                  </Button>
                </CardContent>
              </Card>
            )}
          </>
        )}
      </div>

      {/* Create Release Dialog */}
      <Dialog open={showCreateDialog} onOpenChange={setShowCreateDialog}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Create New Release</DialogTitle>
            <DialogDescription>
              Plan a new release to track and ship a set of issues together.
            </DialogDescription>
          </DialogHeader>
          <div className="space-y-4 py-4">
            <div className="space-y-2">
              <Label htmlFor="release-name">Release Name</Label>
              <Input
                id="release-name"
                placeholder="e.g., v2.0.0"
                value={createName}
                onChange={(e) => setCreateName(e.target.value)}
              />
            </div>
            <div className="space-y-2">
              <Label htmlFor="release-desc">Description</Label>
              <Textarea
                id="release-desc"
                placeholder="Describe the goals and scope of this release..."
                value={createDescription}
                onChange={(e) => setCreateDescription(e.target.value)}
                rows={3}
              />
            </div>
            <div className="space-y-2">
              <Label htmlFor="release-date">Target Date</Label>
              <Input
                id="release-date"
                type="date"
                value={createTargetDate}
                onChange={(e) => setCreateTargetDate(e.target.value)}
              />
            </div>
            {createError && (
              <p className="text-sm text-red-600">{createError}</p>
            )}
          </div>
          <DialogFooter>
            <Button variant="outline" onClick={() => setShowCreateDialog(false)} disabled={creating}>
              Cancel
            </Button>
            <Button onClick={handleCreateRelease} disabled={!createName.trim() || creating}>
              {creating ? <Loader2 className="h-4 w-4 mr-2 animate-spin" /> : null}
              Create Release
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}
