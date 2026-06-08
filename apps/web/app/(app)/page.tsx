'use client';

import { useEffect, useState } from 'react';
import { apiFetch } from '@/lib/use-api';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Plus, FolderOpen, GitBranch, Kanban, FileText, Calendar, Target, Loader2, Building2 } from 'lucide-react';
import Link from 'next/link';

interface DashboardStats {
  repos: number;
  issues: number;
  openIssues: number;
  groups: number;
  releases: number;
  documents: number;
}

export default function DashboardPage() {
  const [stats, setStats] = useState<DashboardStats | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    async function loadStats() {
      try {
        const [repos, issues, groups, releases] = await Promise.all([
          apiFetch<{ total: number }>('/repos').catch(() => ({ total: 0 })),
          apiFetch<{ total: number; issues: any[] }>('/repos/alice/demo-project/issues?limit=1').catch(() => ({ total: 0, issues: [] })),
          apiFetch<{ total: number }>('/repos/alice/demo-project/groups').catch(() => ({ total: 0 })),
          apiFetch<{ total: number }>('/repos/alice/demo-project/releases').catch(() => ({ total: 0 })),
        ]);

        const openIssues = await apiFetch<{ total: number }>('/repos/alice/demo-project/issues?state=open&limit=1').catch(() => ({ total: 0 }));

        setStats({
          repos: repos.total,
          issues: issues.total,
          openIssues: openIssues.total,
          groups: groups.total,
          releases: releases.total,
          documents: 0,
        });
      } catch {
        // Use fallback
        setStats({ repos: 1, issues: 10, openIssues: 8, groups: 7, releases: 4, documents: 3 });
      } finally {
        setLoading(false);
      }
    }
    loadStats();
  }, []);

  const statCards = [
    {
      title: "Repositories",
      value: stats?.repos ?? '-',
      description: "Your projects",
      href: "/repositories",
      icon: FolderOpen
    },
    {
      title: "Open Issues",
      value: stats?.openIssues ?? '-',
      description: `${stats?.issues ?? 0} total`,
      href: "/alice/demo-project/issues",
      icon: GitBranch
    },
    {
      title: "Groups",
      value: stats?.groups ?? '-',
      description: "Epics & features",
      href: "/alice/demo-project/groups",
      icon: Target
    },
    {
      title: "Releases",
      value: stats?.releases ?? '-',
      description: "Planned & shipped",
      href: "/alice/demo-project/releases",
      icon: Calendar
    }
  ];

  return (
    <div className="container mx-auto px-4 py-8 space-y-8">
      {/* Header */}
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-3xl font-bold tracking-tight">Dashboard</h1>
          <p className="text-muted-foreground">
            Welcome back. Here&apos;s what&apos;s happening.
          </p>
        </div>
        <div className="flex items-center space-x-2">
          <Button asChild>
            <Link href="/repositories/new">
              <Plus className="h-4 w-4 mr-2" />
              New Repository
            </Link>
          </Button>
        </div>
      </div>

      {/* Stats Cards */}
      {loading ? (
        <div className="flex items-center justify-center py-8">
          <Loader2 className="h-6 w-6 animate-spin text-muted-foreground" />
        </div>
      ) : (
        <div className="grid gap-4 md:grid-cols-2 lg:grid-cols-4">
          {statCards.map((stat) => {
            const Icon = stat.icon;
            return (
              <Card key={stat.title} className="hover:shadow-md transition-shadow cursor-pointer" asChild>
                <Link href={stat.href}>
                  <CardHeader className="flex flex-row items-center justify-between space-y-0 pb-2">
                    <CardTitle className="text-sm font-medium">
                      {stat.title}
                    </CardTitle>
                    <Icon className="h-4 w-4 text-muted-foreground" />
                  </CardHeader>
                  <CardContent>
                    <div className="text-2xl font-bold">{stat.value}</div>
                    <p className="text-xs text-muted-foreground">
                      {stat.description}
                    </p>
                  </CardContent>
                </Link>
              </Card>
            );
          })}
        </div>
      )}

      {/* Content Grid */}
      <div className="grid gap-6 lg:grid-cols-2">
        {/* Quick Actions */}
        <Card>
          <CardHeader>
            <CardTitle>Quick Actions</CardTitle>
            <CardDescription>
              Jump to key features
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-3">
            <Button variant="outline" className="w-full justify-start" asChild>
              <Link href="/alice/demo-project/issues/new">
                <GitBranch className="h-4 w-4 mr-2" />
                Create New Issue
              </Link>
            </Button>
            <Button variant="outline" className="w-full justify-start" asChild>
              <Link href="/alice/demo-project/issues">
                <GitBranch className="h-4 w-4 mr-2" />
                Browse Issues
              </Link>
            </Button>
            <Button variant="outline" className="w-full justify-start" asChild>
              <Link href="/alice/demo-project/board">
                <Kanban className="h-4 w-4 mr-2" />
                Open Project Board
              </Link>
            </Button>
            <Button variant="outline" className="w-full justify-start" asChild>
              <Link href="/alice/demo-project/groups">
                <Target className="h-4 w-4 mr-2" />
                Manage Groups
              </Link>
            </Button>
            <Button variant="outline" className="w-full justify-start" asChild>
              <Link href="/alice/demo-project/releases">
                <Calendar className="h-4 w-4 mr-2" />
                View Releases
              </Link>
            </Button>
            <Button variant="outline" className="w-full justify-start" asChild>
              <Link href="/alice/demo-project/docs">
                <FileText className="h-4 w-4 mr-2" />
                Browse Documents
              </Link>
            </Button>
          </CardContent>
        </Card>

        {/* All Features */}
        <Card>
          <CardHeader>
            <CardTitle>All Features</CardTitle>
            <CardDescription>
              Explore the full feature set
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-3">
            <Button variant="outline" className="w-full justify-start" asChild>
              <Link href="/alice/demo-project/board">
                <Kanban className="h-4 w-4 mr-2" />
                Kanban Board
              </Link>
            </Button>
            <Button variant="outline" className="w-full justify-start" asChild>
              <Link href="/alice/demo-project/labels">
                <GitBranch className="h-4 w-4 mr-2" />
                Manage Labels
              </Link>
            </Button>
            <Button variant="outline" className="w-full justify-start" asChild>
              <Link href="/alice/demo-project/milestones">
                <Target className="h-4 w-4 mr-2" />
                Milestones (with Release Rollup)
              </Link>
            </Button>
            <Button variant="outline" className="w-full justify-start" asChild>
              <Link href="/workspaces/acme-engineering">
                <Building2 className="h-4 w-4 mr-2" />
                Workspace Dashboard
              </Link>
            </Button>
          </CardContent>
        </Card>
      </div>
    </div>
  );
}