'use client';
import { formatDate, formatDateTime } from '@/lib/format-date';

import { useState, useMemo, useEffect } from 'react';
import { useParams } from 'next/navigation';
import { apiFetch } from '@/lib/use-api';
import { Card, CardContent } from '@/components/ui/card';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Skeleton } from '@/components/ui/skeleton';
import { Avatar, AvatarFallback } from '@/components/ui/avatar';
import { Breadcrumb } from '@/components/navigation/breadcrumb';
import {
  DropdownMenu,
  DropdownMenuTrigger,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
} from '@/components/ui/dropdown-menu';
import {
  Search,
  Plus,
  MessageSquare,
  AlertCircle,
  CheckCircle,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  ArrowUpDown,
  Tag,
  User,
  Calendar,
  CircleDot,
  Flame,
  ArrowUp,
  ArrowDown,
  Minus,
} from 'lucide-react';
import Link from 'next/link';

// ---------- Mock Data ----------

const allLabels = [
  { name: 'bug', color: '#EF4444', description: 'Something is broken' },
  { name: 'enhancement', color: '#84CC16', description: 'New feature or request' },
  { name: 'documentation', color: '#8B5CF6', description: 'Improvements or additions to documentation' },
  { name: 'ui', color: '#3B82F6', description: 'User interface related' },
  { name: 'priority:high', color: '#DC2626', description: 'High priority issue' },
  { name: 'priority:critical', color: '#991B1B', description: 'Critical priority issue' },
  { name: 'help wanted', color: '#0EA5E9', description: 'Extra attention is needed' },
  { name: 'good first issue', color: '#10B981', description: 'Good for newcomers' },
];

const allAssignees = [
  { username: 'alice', avatarUrl: null },
  { username: 'bob', avatarUrl: null },
  { username: 'charlie', avatarUrl: null },
  { username: 'diana', avatarUrl: null },
];

const allMilestones = [
  { title: 'v1.2.1', dueOn: '2024-02-01' },
  { title: 'v2.0.0', dueOn: '2024-03-15' },
  { title: 'Future', dueOn: null },
];

type Priority = 'critical' | 'high' | 'normal' | 'low';

interface Issue {
  id: string;
  number: number;
  title: string;
  body: string;
  state: 'open' | 'closed';
  priority: Priority;
  author: { username: string; avatarUrl: string | null };
  assignees: { username: string; avatarUrl: string | null }[];
  labels: { name: string; color: string }[];
  milestone: { title: string; dueOn: string | null } | null;
  comments: number;
  createdAt: string;
  updatedAt: string;
}

const mockIssues: Issue[] = [
  {
    id: '1',
    number: 42,
    title: 'Add dark mode support across all components',
    body: 'Users have requested the ability to switch between light and dark themes...',
    state: 'open',
    priority: 'high',
    author: { username: 'alice', avatarUrl: null },
    assignees: [
      { username: 'bob', avatarUrl: null },
      { username: 'diana', avatarUrl: null },
    ],
    labels: [
      { name: 'enhancement', color: '#84CC16' },
      { name: 'ui', color: '#3B82F6' },
    ],
    milestone: { title: 'v2.0.0', dueOn: '2024-03-15' },
    comments: 8,
    createdAt: '2024-01-20T10:00:00Z',
    updatedAt: '2024-01-25T14:30:00Z',
  },
  {
    id: '2',
    number: 41,
    title: 'Fix memory leak in file upload component',
    body: 'There appears to be a memory leak when uploading large files...',
    state: 'open',
    priority: 'critical',
    author: { username: 'charlie', avatarUrl: null },
    assignees: [],
    labels: [
      { name: 'bug', color: '#EF4444' },
      { name: 'priority:critical', color: '#991B1B' },
    ],
    milestone: { title: 'v1.2.1', dueOn: '2024-02-01' },
    comments: 12,
    createdAt: '2024-01-19T15:20:00Z',
    updatedAt: '2024-01-26T09:15:00Z',
  },
  {
    id: '3',
    number: 40,
    title: 'Implement real-time notifications via WebSocket',
    body: 'We need real-time notification support...',
    state: 'open',
    priority: 'normal',
    author: { username: 'bob', avatarUrl: null },
    assignees: [{ username: 'alice', avatarUrl: null }],
    labels: [
      { name: 'enhancement', color: '#84CC16' },
    ],
    milestone: { title: 'v2.0.0', dueOn: '2024-03-15' },
    comments: 5,
    createdAt: '2024-01-18T09:00:00Z',
    updatedAt: '2024-01-22T11:00:00Z',
  },
  {
    id: '4',
    number: 39,
    title: 'Add keyboard shortcuts for common actions',
    body: 'Keyboard shortcuts would improve power user experience...',
    state: 'open',
    priority: 'low',
    author: { username: 'diana', avatarUrl: null },
    assignees: [],
    labels: [
      { name: 'enhancement', color: '#84CC16' },
      { name: 'good first issue', color: '#10B981' },
    ],
    milestone: null,
    comments: 2,
    createdAt: '2024-01-17T14:00:00Z',
    updatedAt: '2024-01-18T10:00:00Z',
  },
  {
    id: '5',
    number: 38,
    title: 'Update API documentation for v1.2 endpoints',
    body: 'Documentation is out of date for several endpoints...',
    state: 'open',
    priority: 'normal',
    author: { username: 'alice', avatarUrl: null },
    assignees: [{ username: 'charlie', avatarUrl: null }],
    labels: [
      { name: 'documentation', color: '#8B5CF6' },
      { name: 'help wanted', color: '#0EA5E9' },
    ],
    milestone: { title: 'v1.2.1', dueOn: '2024-02-01' },
    comments: 1,
    createdAt: '2024-01-16T11:00:00Z',
    updatedAt: '2024-01-20T16:00:00Z',
  },
  {
    id: '6',
    number: 37,
    title: 'Fix responsive layout on mobile devices',
    body: 'Several pages do not render correctly on mobile...',
    state: 'open',
    priority: 'high',
    author: { username: 'bob', avatarUrl: null },
    assignees: [{ username: 'diana', avatarUrl: null }],
    labels: [
      { name: 'bug', color: '#EF4444' },
      { name: 'ui', color: '#3B82F6' },
      { name: 'priority:high', color: '#DC2626' },
    ],
    milestone: { title: 'v1.2.1', dueOn: '2024-02-01' },
    comments: 4,
    createdAt: '2024-01-15T08:30:00Z',
    updatedAt: '2024-01-24T13:45:00Z',
  },
  {
    id: '7',
    number: 36,
    title: 'Add API rate limiting middleware',
    body: 'Need to implement rate limiting to prevent abuse...',
    state: 'closed',
    priority: 'high',
    author: { username: 'charlie', avatarUrl: null },
    assignees: [{ username: 'charlie', avatarUrl: null }],
    labels: [
      { name: 'enhancement', color: '#84CC16' },
    ],
    milestone: { title: 'v1.2.1', dueOn: '2024-02-01' },
    comments: 6,
    createdAt: '2024-01-10T10:00:00Z',
    updatedAt: '2024-01-20T17:00:00Z',
  },
  {
    id: '8',
    number: 35,
    title: 'Improve error handling in authentication flow',
    body: 'Current error messages are not user-friendly...',
    state: 'closed',
    priority: 'normal',
    author: { username: 'alice', avatarUrl: null },
    assignees: [{ username: 'bob', avatarUrl: null }],
    labels: [
      { name: 'bug', color: '#EF4444' },
    ],
    milestone: { title: 'v1.2.1', dueOn: '2024-02-01' },
    comments: 3,
    createdAt: '2024-01-08T12:00:00Z',
    updatedAt: '2024-01-18T09:00:00Z',
  },
  {
    id: '9',
    number: 34,
    title: 'Add comprehensive API documentation',
    body: 'We need full OpenAPI spec documentation...',
    state: 'closed',
    priority: 'normal',
    author: { username: 'alice', avatarUrl: null },
    assignees: [{ username: 'alice', avatarUrl: null }],
    labels: [
      { name: 'documentation', color: '#8B5CF6' },
    ],
    milestone: { title: 'v1.2.1', dueOn: '2024-02-01' },
    comments: 2,
    createdAt: '2024-01-05T11:00:00Z',
    updatedAt: '2024-01-15T16:45:00Z',
  },
  {
    id: '10',
    number: 33,
    title: 'Setup CI/CD pipeline with GitHub Actions',
    body: 'Automate testing and deployment...',
    state: 'closed',
    priority: 'high',
    author: { username: 'bob', avatarUrl: null },
    assignees: [{ username: 'bob', avatarUrl: null }],
    labels: [
      { name: 'enhancement', color: '#84CC16' },
    ],
    milestone: null,
    comments: 9,
    createdAt: '2024-01-02T09:00:00Z',
    updatedAt: '2024-01-12T14:00:00Z',
  },
];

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

type SortKey = 'newest' | 'oldest' | 'recently-updated' | 'most-commented';

const sortLabels: Record<SortKey, string> = {
  newest: 'Newest',
  oldest: 'Oldest',
  'recently-updated': 'Recently updated',
  'most-commented': 'Most commented',
};

const ITEMS_PER_PAGE = 5;

// ---------- Component ----------

export default function IssuesPage() {
  const params = useParams<{ owner: string; repo: string }>();
  const owner = params.owner;
  const repo = params.repo;

  const [stateFilter, setStateFilter] = useState<'open' | 'closed' | 'all'>('open');
  const [searchQuery, setSearchQuery] = useState('');
  const [labelFilter, setLabelFilter] = useState<string | null>(null);
  const [assigneeFilter, setAssigneeFilter] = useState<string | null>(null);
  const [milestoneFilter, setMilestoneFilter] = useState<string | null>(null);
  const [sortBy, setSortBy] = useState<SortKey>('newest');
  const [page, setPage] = useState(1);
  const [apiIssues, setApiIssues] = useState<Issue[] | null>(null);

  // Fetch real data from API, fallback to mock data
  useEffect(() => {
    apiFetch<{ issues: any[]; total: number }>(`/repos/${owner}/${repo}/issues?limit=100`)
      .then((data) => {
        const mapped: Issue[] = (data?.issues || []).map((iss: any) => ({
          id: iss.id,
          number: iss.number,
          title: iss.title,
          body: iss.body || '',
          state: iss.state as 'open' | 'closed',
          priority: iss.priority || 'normal',
          labels: (iss.labels || []).map((l: any) => ({ name: l.name, color: l.color, description: l.description || '' })),
          assignees: (iss.assignees || []).map((a: any) => ({ username: a.username, avatarUrl: a.avatar_url })),
          milestone: iss.milestone ? { title: iss.milestone.title, dueOn: iss.milestone.due_on ?? null } : null,
          comments: 0, // API doesn't return comment count yet
          author: iss.author
            ? { username: iss.author.username, avatarUrl: iss.author.avatar_url ?? null }
            : { username: 'unknown', avatarUrl: null },
          createdAt: iss.created_at,
          updatedAt: iss.updated_at,
        }));
        setApiIssues(mapped);
      })
      .catch(() => {
        // Fallback to mock data silently
      });
  }, [owner, repo]);

  const isLoading = apiIssues === null;  // fetch still in flight
  const issues = apiIssues ?? [];  // real data only; empty state handles none

  const openCount = issues.filter((i) => i.state === 'open').length;
  const closedCount = issues.filter((i) => i.state === 'closed').length;

  const filteredAndSorted = useMemo(() => {
    let result = [...issues];

    // State filter
    if (stateFilter !== 'all') {
      result = result.filter((i) => i.state === stateFilter);
    }

    // Search
    if (searchQuery.trim()) {
      const q = searchQuery.toLowerCase();
      result = result.filter(
        (i) =>
          i.title.toLowerCase().includes(q) ||
          i.body.toLowerCase().includes(q) ||
          `#${i.number}`.includes(q)
      );
    }

    // Label filter
    if (labelFilter) {
      result = result.filter((i) => i.labels.some((l) => l.name === labelFilter));
    }

    // Assignee filter
    if (assigneeFilter) {
      result = result.filter((i) =>
        i.assignees.some((a) => a.username === assigneeFilter)
      );
    }

    // Milestone filter
    if (milestoneFilter) {
      result = result.filter((i) => i.milestone?.title === milestoneFilter);
    }

    // Sort
    result.sort((a, b) => {
      switch (sortBy) {
        case 'newest':
          return new Date(b.createdAt).getTime() - new Date(a.createdAt).getTime();
        case 'oldest':
          return new Date(a.createdAt).getTime() - new Date(b.createdAt).getTime();
        case 'recently-updated':
          return new Date(b.updatedAt).getTime() - new Date(a.updatedAt).getTime();
        case 'most-commented':
          return b.comments - a.comments;
        default:
          return 0;
      }
    });

    return result;
  }, [issues, stateFilter, searchQuery, labelFilter, assigneeFilter, milestoneFilter, sortBy]);

  const totalPages = Math.max(1, Math.ceil(filteredAndSorted.length / ITEMS_PER_PAGE));
  const currentPage = Math.min(page, totalPages);
  const paginatedIssues = filteredAndSorted.slice(
    (currentPage - 1) * ITEMS_PER_PAGE,
    currentPage * ITEMS_PER_PAGE
  );

  // Reset page when filters change
  const handleFilterChange = (setter: (val: any) => void, val: any) => {
    setter(val);
    setPage(1);
  };

  const breadcrumbs = [
    { title: 'Repositories', href: '/repositories' },
    { title: owner, href: `/${owner}` },
    { title: repo, href: `/${owner}/${repo}` },
    { title: 'Issues', isCurrentPage: true },
  ];

  const hasActiveFilters = labelFilter || assigneeFilter || milestoneFilter || searchQuery.trim();

  return (
    <div className="space-y-6">
      <div className="container mx-auto px-4 py-4">
        <Breadcrumb items={breadcrumbs} />
      </div>

      <div className="container mx-auto px-4 py-6 space-y-4">
        {/* Header row */}
        <div className="flex items-center justify-between">
          <h1 className="text-2xl font-bold">Issues</h1>
          <Button asChild>
            <Link href={`/${owner}/${repo}/issues/new`}>
              <Plus className="h-4 w-4 mr-2" />
              New issue
            </Link>
          </Button>
        </div>

        {/* Loading State */}
        {isLoading && (
          <>
            {/* Toolbar skeleton */}
            <div className="flex flex-wrap items-center gap-2">
              <Skeleton className="h-9 w-28" />
              <Skeleton className="h-9 w-28" />
              <Skeleton className="h-9 w-28" />
              <Skeleton className="h-9 w-28" />
            </div>
            {/* Issue-row skeletons */}
            <div className="border rounded-lg divide-y overflow-hidden">
              {Array.from({ length: 8 }).map((_, i) => (
                <Skeleton key={i} className="h-14 w-full rounded-none" />
              ))}
            </div>
          </>
        )}

        {!isLoading && (<>
        {/* Filter bar */}
        <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
          {/* State tabs */}
          <div className="flex items-center gap-1 border rounded-lg p-1 bg-muted/40 self-start">
            <button
              onClick={() => handleFilterChange(setStateFilter, 'open')}
              className={`flex items-center gap-1.5 px-3 py-1.5 rounded-md text-sm font-medium transition-colors ${
                stateFilter === 'open'
                  ? 'bg-background text-foreground shadow-sm'
                  : 'text-muted-foreground hover:text-foreground'
              }`}
            >
              <AlertCircle className="h-4 w-4" />
              {openCount} Open
            </button>
            <button
              onClick={() => handleFilterChange(setStateFilter, 'closed')}
              className={`flex items-center gap-1.5 px-3 py-1.5 rounded-md text-sm font-medium transition-colors ${
                stateFilter === 'closed'
                  ? 'bg-background text-foreground shadow-sm'
                  : 'text-muted-foreground hover:text-foreground'
              }`}
            >
              <CheckCircle className="h-4 w-4" />
              {closedCount} Closed
            </button>
            <button
              onClick={() => handleFilterChange(setStateFilter, 'all')}
              className={`flex items-center gap-1.5 px-3 py-1.5 rounded-md text-sm font-medium transition-colors ${
                stateFilter === 'all'
                  ? 'bg-background text-foreground shadow-sm'
                  : 'text-muted-foreground hover:text-foreground'
              }`}
            >
              <CircleDot className="h-4 w-4" />
              All
            </button>
          </div>

          {/* Search */}
          <div className="relative flex-1 max-w-md">
            <Search className="absolute left-3 top-1/2 -translate-y-1/2 text-muted-foreground h-4 w-4" />
            <Input
              placeholder="Search issues..."
              className="pl-9"
              value={searchQuery}
              onChange={(e) => handleFilterChange(setSearchQuery, e.target.value)}
            />
          </div>
        </div>

        {/* Secondary filters */}
        <div className="flex flex-wrap items-center gap-2">
          {/* Label filter */}
          <DropdownMenu>
            <DropdownMenuTrigger className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-md border text-sm font-medium hover:bg-accent transition-colors">
              <Tag className="h-3.5 w-3.5" />
              {labelFilter || 'Label'}
              <ChevronDown className="h-3.5 w-3.5 opacity-50" />
            </DropdownMenuTrigger>
            <DropdownMenuContent align="start">
              <DropdownMenuItem
                className="cursor-pointer"
                onClick={() => handleFilterChange(setLabelFilter, null)}
              >
                All labels
              </DropdownMenuItem>
              <DropdownMenuSeparator />
              {allLabels.map((label) => (
                <DropdownMenuItem
                  key={label.name}
                  className="cursor-pointer"
                  onClick={() => handleFilterChange(setLabelFilter, label.name)}
                >
                  <div className="flex items-center gap-2">
                    <span
                      className="h-3 w-3 rounded-full inline-block"
                      style={{ backgroundColor: label.color }}
                    />
                    <span>{label.name}</span>
                  </div>
                </DropdownMenuItem>
              ))}
            </DropdownMenuContent>
          </DropdownMenu>

          {/* Assignee filter */}
          <DropdownMenu>
            <DropdownMenuTrigger className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-md border text-sm font-medium hover:bg-accent transition-colors">
              <User className="h-3.5 w-3.5" />
              {assigneeFilter || 'Assignee'}
              <ChevronDown className="h-3.5 w-3.5 opacity-50" />
            </DropdownMenuTrigger>
            <DropdownMenuContent align="start">
              <DropdownMenuItem
                className="cursor-pointer"
                onClick={() => handleFilterChange(setAssigneeFilter, null)}
              >
                All assignees
              </DropdownMenuItem>
              <DropdownMenuSeparator />
              {allAssignees.map((a) => (
                <DropdownMenuItem
                  key={a.username}
                  className="cursor-pointer"
                  onClick={() => handleFilterChange(setAssigneeFilter, a.username)}
                >
                  <div className="flex items-center gap-2">
                    <Avatar className="h-5 w-5">
                      <AvatarFallback className="text-[10px]">
                        {a.username.charAt(0).toUpperCase()}
                      </AvatarFallback>
                    </Avatar>
                    <span>{a.username}</span>
                  </div>
                </DropdownMenuItem>
              ))}
            </DropdownMenuContent>
          </DropdownMenu>

          {/* Milestone filter */}
          <DropdownMenu>
            <DropdownMenuTrigger className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-md border text-sm font-medium hover:bg-accent transition-colors">
              <Calendar className="h-3.5 w-3.5" />
              {milestoneFilter || 'Milestone'}
              <ChevronDown className="h-3.5 w-3.5 opacity-50" />
            </DropdownMenuTrigger>
            <DropdownMenuContent align="start">
              <DropdownMenuItem
                className="cursor-pointer"
                onClick={() => handleFilterChange(setMilestoneFilter, null)}
              >
                All milestones
              </DropdownMenuItem>
              <DropdownMenuSeparator />
              {allMilestones.map((m) => (
                <DropdownMenuItem
                  key={m.title}
                  className="cursor-pointer"
                  onClick={() => handleFilterChange(setMilestoneFilter, m.title)}
                >
                  {m.title}
                </DropdownMenuItem>
              ))}
            </DropdownMenuContent>
          </DropdownMenu>

          {/* Sort */}
          <DropdownMenu>
            <DropdownMenuTrigger className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-md border text-sm font-medium hover:bg-accent transition-colors ml-auto">
              <ArrowUpDown className="h-3.5 w-3.5" />
              Sort: {sortLabels[sortBy]}
              <ChevronDown className="h-3.5 w-3.5 opacity-50" />
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end">
              {(Object.keys(sortLabels) as SortKey[]).map((key) => (
                <DropdownMenuItem
                  key={key}
                  className={`cursor-pointer ${sortBy === key ? 'font-semibold' : ''}`}
                  onClick={() => setSortBy(key)}
                >
                  {sortLabels[key]}
                </DropdownMenuItem>
              ))}
            </DropdownMenuContent>
          </DropdownMenu>

          {/* Clear filters */}
          {hasActiveFilters && (
            <Button
              variant="ghost"
              size="sm"
              className="text-muted-foreground"
              onClick={() => {
                setSearchQuery('');
                setLabelFilter(null);
                setAssigneeFilter(null);
                setMilestoneFilter(null);
                setPage(1);
              }}
            >
              Clear filters
            </Button>
          )}
        </div>

        {/* Issues list */}
        <div className="border rounded-lg overflow-hidden">
          {/* List header */}
          <div className="flex items-center gap-4 px-4 py-3 bg-muted/50 border-b text-sm text-muted-foreground font-medium">
            <span>
              {filteredAndSorted.length} issue{filteredAndSorted.length !== 1 ? 's' : ''}
            </span>
          </div>

          {/* Issue rows */}
          {paginatedIssues.length > 0 ? (
            <div className="divide-y">
              {paginatedIssues.map((issue) => (
                <Link
                  key={issue.id}
                  href={`/${owner}/${repo}/issues/${issue.number}`}
                  className="flex items-start gap-3 px-4 py-3 hover:bg-muted/30 transition-colors cursor-pointer"
                >
                  {/* State icon */}
                  <div className="mt-1 flex-shrink-0">
                    {issue.state === 'open' ? (
                      <AlertCircle className="h-5 w-5 text-green-600" />
                    ) : (
                      <CheckCircle className="h-5 w-5 text-purple-600" />
                    )}
                  </div>

                  {/* Content */}
                  <div className="flex-1 min-w-0">
                    <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
                      <span
                        className="text-base font-semibold text-foreground hover:text-primary hover:underline leading-tight"
                      >
                        {issue.title}
                      </span>
                      {issue.labels.map((label) => (
                        <Badge
                          key={label.name}
                          variant="outline"
                          className="cursor-pointer text-[11px] px-2 py-0"
                          style={{
                            backgroundColor: `${label.color}18`,
                            borderColor: label.color,
                            color: label.color,
                          }}
                          onClick={(e) => { e.preventDefault(); handleFilterChange(setLabelFilter, label.name); }}
                        >
                          {label.name}
                        </Badge>
                      ))}
                    </div>

                    <div className="flex items-center gap-2 mt-1 text-xs text-muted-foreground">
                      <span>#{issue.number}</span>
                      <span>opened {relativeTime(issue.createdAt)}</span>
                      <span>by {issue.author.username}</span>
                      {issue.milestone && (
                        <>
                          <span className="hidden sm:inline">-</span>
                          <span className="hidden sm:inline">{issue.milestone.title}</span>
                        </>
                      )}
                    </div>
                  </div>

                  {/* Right-side indicators */}
                  <div className="flex items-center gap-4 flex-shrink-0 mt-0.5">
                    {/* Priority */}
                    <div title={`Priority: ${issue.priority}`}>
                      <PriorityIcon priority={issue.priority} />
                    </div>

                    {/* Assignees */}
                    {issue.assignees.length > 0 && (
                      <div className="flex -space-x-1.5">
                        {issue.assignees.slice(0, 3).map((a, idx) => (
                          <Avatar
                            key={idx}
                            className="h-6 w-6 border-2 border-background"
                            title={a.username}
                          >
                            <AvatarFallback className="text-[10px]">
                              {a.username.charAt(0).toUpperCase()}
                            </AvatarFallback>
                          </Avatar>
                        ))}
                        {issue.assignees.length > 3 && (
                          <span className="flex items-center justify-center h-6 w-6 rounded-full bg-muted border-2 border-background text-[10px] font-medium text-muted-foreground">
                            +{issue.assignees.length - 3}
                          </span>
                        )}
                      </div>
                    )}

                    {/* Comments */}
                    {issue.comments > 0 && (
                      <span
                        className="flex items-center gap-1 text-xs text-muted-foreground"
                      >
                        <MessageSquare className="h-4 w-4" />
                        <span>{issue.comments}</span>
                      </span>
                    )}
                  </div>
                </Link>
              ))}
            </div>
          ) : (
            <div className="py-16 text-center">
              <CircleDot className="h-12 w-12 text-muted-foreground mx-auto mb-4" />
              <h3 className="text-lg font-semibold mb-1">No issues found</h3>
              <p className="text-muted-foreground text-sm mb-4">
                {hasActiveFilters
                  ? 'Try adjusting your filters or search query.'
                  : stateFilter === 'open'
                  ? 'There are no open issues. Great job!'
                  : stateFilter === 'closed'
                  ? 'No closed issues yet.'
                  : 'No issues have been created yet.'}
              </p>
              {!hasActiveFilters && (
                <Button asChild>
                  <Link href={`/${owner}/${repo}/issues/new`}>
                    <Plus className="h-4 w-4 mr-2" />
                    Create an issue
                  </Link>
                </Button>
              )}
            </div>
          )}
        </div>

        {/* Pagination */}
        {totalPages > 1 && (
          <div className="flex items-center justify-between pt-2">
            <p className="text-sm text-muted-foreground">
              Showing {(currentPage - 1) * ITEMS_PER_PAGE + 1}-
              {Math.min(currentPage * ITEMS_PER_PAGE, filteredAndSorted.length)} of{' '}
              {filteredAndSorted.length}
            </p>
            <div className="flex items-center gap-1">
              <Button
                variant="outline"
                size="sm"
                disabled={currentPage <= 1}
                onClick={() => setPage((p) => Math.max(1, p - 1))}
              >
                <ChevronLeft className="h-4 w-4" />
                Previous
              </Button>
              {Array.from({ length: totalPages }, (_, i) => i + 1).map((p) => (
                <Button
                  key={p}
                  variant={p === currentPage ? 'default' : 'outline'}
                  size="sm"
                  className="w-9"
                  onClick={() => setPage(p)}
                >
                  {p}
                </Button>
              ))}
              <Button
                variant="outline"
                size="sm"
                disabled={currentPage >= totalPages}
                onClick={() => setPage((p) => Math.min(totalPages, p + 1))}
              >
                Next
                <ChevronRight className="h-4 w-4" />
              </Button>
            </div>
          </div>
        )}
        </>)}
      </div>
    </div>
  );
}
