'use client';

import { useState } from 'react';
import { useParams } from 'next/navigation';
import { useApi } from '@/lib/use-api';
import { Breadcrumb } from '@/components/navigation/breadcrumb';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Badge } from '@/components/ui/badge';
import { Input } from '@/components/ui/input';
import { GroupsTreeView, CreateGroupDialog } from './groups-tree-view';
import {
  Search,
  Target,
  GitBranch,
  Calendar,
  Layers,
  CheckCircle2,
  Circle,
  Loader2,
} from 'lucide-react';


// Mock groups data with nested structure (3+ levels deep) — used as fallback
const mockGroups: any[] = [
  {
    id: '1',
    name: 'Authentication Epic',
    description: 'Complete authentication and authorization system',
    kind: 'epic' as const,
    color: '#3B82F6',
    state: 'open' as const,
    position: 0,
    path: 'epic_auth',
    parentId: null,
    issueCount: 12,
    openIssueCount: 5,
    children: [
      {
        id: '2',
        name: 'OAuth Integration',
        description: 'Add OAuth providers (Google, GitHub, etc.)',
        kind: 'feature' as const,
        color: '#10B981',
        state: 'open' as const,
        position: 0,
        path: 'epic_auth / feature_oauth',
        parentId: '1',
        issueCount: 5,
        openIssueCount: 2,
        children: [
          {
            id: '3',
            name: 'Google OAuth',
            description: 'Implement Google OAuth sign-in flow',
            kind: 'feature' as const,
            color: '#6366F1',
            state: 'closed' as const,
            position: 0,
            path: 'epic_auth / feature_oauth / google',
            parentId: '2',
            issueCount: 2,
            openIssueCount: 0,
            children: [],
          },
          {
            id: '4',
            name: 'GitHub OAuth',
            description: 'Implement GitHub OAuth sign-in flow',
            kind: 'feature' as const,
            color: '#8B5CF6',
            state: 'open' as const,
            position: 1,
            path: 'epic_auth / feature_oauth / github',
            parentId: '2',
            issueCount: 3,
            openIssueCount: 2,
            children: [
              {
                id: '9',
                name: 'GitHub App Permissions',
                description: 'Configure fine-grained permissions for GitHub App',
                kind: 'feature' as const,
                color: '#EC4899',
                state: 'open' as const,
                position: 0,
                path: 'epic_auth / feature_oauth / github / permissions',
                parentId: '4',
                issueCount: 1,
                openIssueCount: 1,
                children: [],
              },
            ],
          },
        ],
      },
      {
        id: '5',
        name: 'Password Reset',
        description: 'Secure password reset via email verification',
        kind: 'feature' as const,
        color: '#EF4444',
        state: 'open' as const,
        position: 1,
        path: 'epic_auth / feature_reset',
        parentId: '1',
        issueCount: 3,
        openIssueCount: 1,
        children: [],
      },
      {
        id: '6',
        name: 'Two-Factor Authentication',
        description: 'TOTP-based 2FA for enhanced security',
        kind: 'feature' as const,
        color: '#F59E0B',
        state: 'open' as const,
        position: 2,
        path: 'epic_auth / feature_2fa',
        parentId: '1',
        issueCount: 4,
        openIssueCount: 2,
        children: [],
      },
    ],
  },
  {
    id: '10',
    name: 'UI/UX Improvements',
    description: 'Enhance user interface and overall experience',
    kind: 'epic' as const,
    color: '#F59E0B',
    state: 'open' as const,
    position: 1,
    path: 'epic_ui',
    parentId: null,
    issueCount: 18,
    openIssueCount: 12,
    children: [
      {
        id: '11',
        name: 'Dark Mode',
        description: 'Implement system-aware dark theme support',
        kind: 'feature' as const,
        color: '#8B5CF6',
        state: 'open' as const,
        position: 0,
        path: 'epic_ui / feature_dark',
        parentId: '10',
        issueCount: 6,
        openIssueCount: 4,
        children: [],
      },
      {
        id: '12',
        name: 'Mobile Responsive',
        description: 'Optimize all pages for mobile devices',
        kind: 'feature' as const,
        color: '#EC4899',
        state: 'open' as const,
        position: 1,
        path: 'epic_ui / feature_mobile',
        parentId: '10',
        issueCount: 8,
        openIssueCount: 6,
        children: [
          {
            id: '13',
            name: 'Responsive Navigation',
            description: 'Hamburger menu and collapsible sidebar for mobile',
            kind: 'feature' as const,
            color: '#14B8A6',
            state: 'open' as const,
            position: 0,
            path: 'epic_ui / feature_mobile / nav',
            parentId: '12',
            issueCount: 3,
            openIssueCount: 2,
            children: [],
          },
        ],
      },
      {
        id: '14',
        name: 'Accessibility',
        description: 'WCAG 2.1 AA compliance across the application',
        kind: 'feature' as const,
        color: '#06B6D4',
        state: 'open' as const,
        position: 2,
        path: 'epic_ui / feature_a11y',
        parentId: '10',
        issueCount: 4,
        openIssueCount: 2,
        children: [],
      },
    ],
  },
  {
    id: '15',
    name: 'Performance',
    description: 'Cross-cutting performance optimization theme',
    kind: 'theme' as const,
    color: '#64748B',
    state: 'open' as const,
    position: 2,
    path: 'theme_perf',
    parentId: null,
    issueCount: 7,
    openIssueCount: 5,
    children: [
      {
        id: '16',
        name: 'Database Query Optimization',
        description: 'Improve slow queries and add proper indexing',
        kind: 'feature' as const,
        color: '#F97316',
        state: 'open' as const,
        position: 0,
        path: 'theme_perf / feature_db',
        parentId: '15',
        issueCount: 4,
        openIssueCount: 3,
        children: [],
      },
      {
        id: '17',
        name: 'Frontend Bundle Size',
        description: 'Reduce JavaScript bundle and improve load times',
        kind: 'feature' as const,
        color: '#84CC16',
        state: 'open' as const,
        position: 1,
        path: 'theme_perf / feature_bundle',
        parentId: '15',
        issueCount: 3,
        openIssueCount: 2,
        children: [],
      },
    ],
  },
  {
    id: '18',
    name: 'Security Hardening',
    description: 'Security review and hardening across all services',
    kind: 'theme' as const,
    color: '#DC2626',
    state: 'closed' as const,
    position: 3,
    path: 'theme_security',
    parentId: null,
    issueCount: 5,
    openIssueCount: 0,
    children: [],
  },
];

// Map API tree node to the shape expected by the UI
function mapApiTreeNode(node: any): any {
  return {
    id: node.id,
    name: node.name,
    description: node.description || '',
    kind: node.kind || 'feature',
    color: node.color || '#3B82F6',
    state: node.state || 'open',
    position: node.position ?? 0,
    path: node.path || '',
    parentId: node.parent_id ?? node.parentId ?? null,
    issueCount: node.issue_count ?? node.issueCount ?? 0,
    openIssueCount: node.issue_count_open ?? node.open_issue_count ?? node.openIssueCount ?? 0,
    children: (node.children || []).map(mapApiTreeNode),
  };
}

export default function GroupsPage() {
  const params = useParams();
  const owner = params.owner as string;
  const repo = params.repo as string;

  const { data: apiTree, loading, error } = useApi<any[]>(`/repos/${owner}/${repo}/groups/tree`);
  const [searchQuery, setSearchQuery] = useState('');
  const [kindFilter, setKindFilter] = useState<string>('all');

  // Use API data when available, fallback to mock data
  const allGroups: any[] = Array.isArray(apiTree) ? apiTree.map(mapApiTreeNode) : [];  // real data only

  // Filter groups recursively
  function filterGroups(items: any[]): any[] {
    return items.reduce((acc: any[], g: any) => {
      const matchesSearch = !searchQuery || g.name.toLowerCase().includes(searchQuery.toLowerCase());
      const matchesKind = kindFilter === 'all' || g.kind === kindFilter;
      const filteredChildren = filterGroups(g.children || []);
      if (matchesSearch && matchesKind) {
        acc.push({ ...g, children: filteredChildren });
      } else if (filteredChildren.length > 0) {
        acc.push({ ...g, children: filteredChildren });
      }
      return acc;
    }, []);
  }

  const groups = filterGroups(allGroups);

  const breadcrumbs = [
    { title: 'Repositories', href: '/repositories' },
    { title: owner, href: `/${owner}` },
    { title: repo, href: `/${owner}/${repo}` },
    { title: 'Groups', isCurrentPage: true },
  ];

  // Compute stats recursively
  function countAll(items: typeof groups): { total: number; issues: number; open: number; closed: number } {
    let total = 0;
    let issues = 0;
    let open = 0;
    for (const g of items) {
      total += 1;
      issues += g.issueCount;
      open += g.openIssueCount;
      const childStats = countAll(g.children);
      total += childStats.total;
    }
    return { total, issues, open, closed: issues - open };
  }

  const stats = countAll(groups);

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
              <Target className="h-6 w-6" />
              <span>Groups</span>
            </h1>
            <p className="text-muted-foreground mt-1">
              Organize issues into a flexible hierarchy of epics, features, and themes
            </p>
          </div>
          <CreateGroupDialog owner={owner} repo={repo} groups={groups} />
        </div>

        {/* Loading State */}
        {loading && (
          <div className="flex items-center justify-center py-12">
            <Loader2 className="h-8 w-8 animate-spin text-muted-foreground" />
          </div>
        )}

        {/* Error State */}
        {error && (
          <div className="rounded-md bg-red-50 p-4">
            <p className="text-sm text-red-700">Failed to load groups from API: {error}</p>
            <p className="text-xs text-red-500 mt-1">Showing mock data as fallback</p>
          </div>
        )}

        {/* Stats */}
        {!loading && (
          <>
            <div className="grid gap-4 md:grid-cols-4">
              <Card>
                <CardContent className="p-6">
                  <div className="flex items-center space-x-2">
                    <Layers className="h-4 w-4 text-muted-foreground" />
                    <span className="text-sm font-medium">Total Groups</span>
                  </div>
                  <div className="text-2xl font-bold mt-2">{stats.total}</div>
                  <p className="text-xs text-muted-foreground mt-1">
                    {groups.length} top-level
                  </p>
                </CardContent>
              </Card>
              <Card>
                <CardContent className="p-6">
                  <div className="flex items-center space-x-2">
                    <GitBranch className="h-4 w-4 text-muted-foreground" />
                    <span className="text-sm font-medium">Total Issues</span>
                  </div>
                  <div className="text-2xl font-bold mt-2">{stats.issues}</div>
                  <p className="text-xs text-muted-foreground mt-1">
                    across all groups
                  </p>
                </CardContent>
              </Card>
              <Card>
                <CardContent className="p-6">
                  <div className="flex items-center space-x-2">
                    <Circle className="h-4 w-4 text-green-500" />
                    <span className="text-sm font-medium">Open Issues</span>
                  </div>
                  <div className="text-2xl font-bold mt-2 text-green-600">{stats.open}</div>
                  <p className="text-xs text-muted-foreground mt-1">
                    need attention
                  </p>
                </CardContent>
              </Card>
              <Card>
                <CardContent className="p-6">
                  <div className="flex items-center space-x-2">
                    <CheckCircle2 className="h-4 w-4 text-blue-500" />
                    <span className="text-sm font-medium">Progress</span>
                  </div>
                  <div className="text-2xl font-bold mt-2 text-blue-600">
                    {stats.issues > 0 ? Math.round((stats.closed / stats.issues) * 100) : 0}%
                  </div>
                  <p className="text-xs text-muted-foreground mt-1">
                    {stats.closed} of {stats.issues} closed
                  </p>
                </CardContent>
              </Card>
            </div>

            {/* Search and Filters */}
            <div className="flex items-center space-x-4">
              <div className="relative flex-1 max-w-sm">
                <Search className="absolute left-3 top-1/2 transform -translate-y-1/2 text-muted-foreground h-4 w-4" />
                <Input placeholder="Search groups..." className="pl-9" value={searchQuery} onChange={(e) => setSearchQuery(e.target.value)} />
              </div>
              <div className="flex items-center space-x-2">
                {[
                  { key: 'all', label: 'All' },
                  { key: 'epic', label: 'Epics' },
                  { key: 'feature', label: 'Features' },
                  { key: 'theme', label: 'Themes' },
                ].map((f) => (
                  <Badge
                    key={f.key}
                    variant={kindFilter === f.key ? 'secondary' : 'outline'}
                    className="cursor-pointer hover:bg-secondary/80 px-3 py-1"
                    onClick={() => setKindFilter(f.key)}
                  >
                    {f.label}
                  </Badge>
                ))}
              </div>
            </div>

            {/* Groups Tree */}
            <Card>
              <CardHeader>
                <div className="flex items-center justify-between">
                  <div>
                    <CardTitle className="text-lg">Group Hierarchy</CardTitle>
                    <CardDescription>
                      Expand groups to explore nested structure. Drag to reorder.
                    </CardDescription>
                  </div>
                </div>
              </CardHeader>
              <CardContent>
                <GroupsTreeView groups={groups} owner={owner} repo={repo} />
              </CardContent>
            </Card>

            {/* Empty State */}
            {groups.length === 0 && (
              <Card className="text-center py-12">
                <CardContent className="space-y-4">
                  <Target className="h-12 w-12 text-muted-foreground mx-auto" />
                  <div>
                    <h3 className="text-lg font-semibold">No groups yet</h3>
                    <p className="text-muted-foreground">
                      Create your first group to start organizing issues into epics, features, and themes
                    </p>
                  </div>
                  <CreateGroupDialog owner={owner} repo={repo} groups={groups} />
                </CardContent>
              </Card>
            )}
          </>
        )}
      </div>
    </div>
  );
}
