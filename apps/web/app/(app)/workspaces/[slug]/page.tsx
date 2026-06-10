'use client';

import { useState, useEffect } from 'react';
import { useParams } from 'next/navigation';
import { apiFetch } from '@/lib/use-api';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Badge } from '@/components/ui/badge';
import { Progress } from '@/components/ui/progress';
import {
  Building2,
  FolderOpen,
  GitBranch,
  Kanban,
  Package,
  Target,
  Calendar,
  Zap,
  Plus,
  ArrowRight,
  Loader2,
  Globe,
  Lock,
  Github,
  ExternalLink,
} from 'lucide-react';
import Link from 'next/link';

interface WorkspaceDashboard {
  workspace: { id: string; name: string; slug: string; description: string };
  stats: {
    repositories: number;
    total_issues: number;
    open_issues: number;
    projects: number;
    releases: number;
  };
  repositories: { id: string; name: string; description: string }[];
}

// Mock data
const mockDashboard: WorkspaceDashboard = {
  workspace: { id: 'ws-1', name: 'Acme Engineering', slug: 'acme-engineering', description: 'Main engineering workspace' },
  stats: { repositories: 3, total_issues: 28, open_issues: 18, projects: 4, releases: 6 },
  repositories: [
    { id: '1', name: 'demo-project', description: 'Full-featured demo project' },
    { id: '2', name: 'api-service', description: 'Backend API microservice' },
    { id: '3', name: 'mobile-app', description: 'React Native mobile app' },
  ],
};

const mockProjects = [
  { id: 'p1', name: 'Q1 Release Board', state: 'open', scope: 'cross-repo', repos: ['web', 'api'], progress: 67 },
  { id: 'p2', name: 'Bug Triage', state: 'open', scope: 'cross-repo', repos: ['web', 'api', 'mobile'], progress: 45 },
];

const mockReleases = [
  { id: 'r1', name: 'v2.0.0', state: 'in_progress', repos: ['web', 'api'], milestones: 4, progress: 62 },
  { id: 'r2', name: 'v2.1.0', state: 'planned', repos: ['web', 'api', 'mobile'], milestones: 2, progress: 15 },
  { id: 'r3', name: 'v1.5.0', state: 'released', repos: ['web'], milestones: 2, progress: 100 },
];

const mockMilestones = [
  { id: 'm1', title: 'Sprint 3 — UI Overhaul', release: 'v2.0.0', repos: ['web'], progress: 25, openIssues: 6, closedIssues: 2 },
  { id: 'm2', title: 'Sprint 4 — Performance', release: 'v2.0.0', repos: ['web', 'api'], progress: 20, openIssues: 4, closedIssues: 1 },
  { id: 'm3', title: 'API v2 Planning', release: 'v2.1.0', repos: ['api'], progress: 20, openIssues: 8, closedIssues: 2 },
];

export default function WorkspaceDashboardPage() {
  const params = useParams();
  const slug = params.slug as string;

  const [dashboard, setDashboard] = useState<WorkspaceDashboard>(mockDashboard);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    apiFetch<WorkspaceDashboard>(`/workspaces/${slug}/dashboard`)
      .then((data) => setDashboard(data))
      .catch(() => {}) // fallback to mock
      .finally(() => setLoading(false));
  }, [slug]);

  const stats = dashboard.stats;

  return (
    <div className="container mx-auto px-4 py-8 space-y-8">
      {/* Header */}
      <div className="flex items-center justify-between">
        <div>
          <div className="flex items-center gap-3">
            <Building2 className="h-7 w-7 text-primary" />
            <h1 className="text-3xl font-bold">{dashboard.workspace.name}</h1>
          </div>
          <p className="text-muted-foreground mt-1">{dashboard.workspace.description}</p>
        </div>
        <div className="flex items-center gap-2">
          <Button variant="outline" asChild>
            <Link href="/settings">Settings</Link>
          </Button>
        </div>
      </div>

      {/* Cross-repo stats */}
      {loading ? (
        <div className="flex justify-center py-8"><Loader2 className="h-6 w-6 animate-spin" /></div>
      ) : (
        <div className="grid gap-4 md:grid-cols-5">
          <Card className="p-4">
            <div className="flex items-center gap-2 text-sm text-muted-foreground"><FolderOpen className="h-4 w-4" /> Repositories</div>
            <p className="text-2xl font-bold mt-1">{stats.repositories}</p>
          </Card>
          <Card className="p-4">
            <div className="flex items-center gap-2 text-sm text-muted-foreground"><GitBranch className="h-4 w-4" /> Open Issues</div>
            <p className="text-2xl font-bold mt-1">{stats.open_issues}<span className="text-sm font-normal text-muted-foreground">/{stats.total_issues}</span></p>
          </Card>
          <Card className="p-4">
            <div className="flex items-center gap-2 text-sm text-muted-foreground"><Kanban className="h-4 w-4" /> Projects</div>
            <p className="text-2xl font-bold mt-1">{stats.projects}</p>
          </Card>
          <Card className="p-4">
            <div className="flex items-center gap-2 text-sm text-muted-foreground"><Package className="h-4 w-4" /> Releases</div>
            <p className="text-2xl font-bold mt-1">{stats.releases}</p>
          </Card>
          <Card className="p-4">
            <div className="flex items-center gap-2 text-sm text-muted-foreground"><Zap className="h-4 w-4" /> Automations</div>
            <p className="text-2xl font-bold mt-1">4</p>
          </Card>
        </div>
      )}

      <div className="grid gap-6 lg:grid-cols-2">
        {/* Cross-repo Releases */}
        <Card>
          <CardHeader>
            <div className="flex items-center justify-between">
              <CardTitle className="flex items-center gap-2"><Package className="h-5 w-5" /> Releases</CardTitle>
              <Badge variant="secondary">{mockReleases.length} total</Badge>
            </div>
            <CardDescription>Cross-repo release tracking with milestone rollup</CardDescription>
          </CardHeader>
          <CardContent className="space-y-3">
            {mockReleases.map((release) => (
              <Link key={release.id} href={`/alice/demo-project/releases`} className="block p-3 border rounded-lg hover:bg-muted/50 transition-colors cursor-pointer">
                <div className="flex items-center justify-between mb-2">
                  <div className="flex items-center gap-2">
                    <span className="font-semibold">{release.name}</span>
                    <Badge variant={release.state === 'released' ? 'default' : release.state === 'in_progress' ? 'secondary' : 'outline'} className="text-xs">
                      {release.state.replace('_', ' ')}
                    </Badge>
                  </div>
                  <span className="text-xs text-muted-foreground">{release.milestones} milestones</span>
                </div>
                <Progress value={release.progress} className="h-1.5 mb-1.5" />
                <div className="flex items-center justify-between text-xs text-muted-foreground">
                  <span>{release.progress}% complete</span>
                  <div className="flex items-center gap-1">
                    {release.repos.map((r: string) => (
                      <Badge key={r} variant="outline" className="text-[10px] px-1.5 py-0">{r}</Badge>
                    ))}
                  </div>
                </div>
              </Link>
            ))}
          </CardContent>
        </Card>

        {/* Cross-repo Projects */}
        <Card>
          <CardHeader>
            <div className="flex items-center justify-between">
              <CardTitle className="flex items-center gap-2"><Kanban className="h-5 w-5" /> Project Boards</CardTitle>
              <Button variant="outline" size="sm"><Plus className="h-3 w-3 mr-1" /> New Board</Button>
            </div>
            <CardDescription>Kanban boards spanning multiple repositories</CardDescription>
          </CardHeader>
          <CardContent className="space-y-3">
            {mockProjects.map((project) => (
              <Link
                key={project.id}
                href={`/projects/${project.id}`}
                className="block p-3 border rounded-lg hover:bg-muted/30 transition-colors"
              >
                <div className="flex items-center justify-between mb-2">
                  <span className="font-semibold">{project.name}</span>
                  <Badge variant="outline" className="text-xs">
                    <Globe className="h-3 w-3 mr-1" />
                    {project.scope}
                  </Badge>
                </div>
                <Progress value={project.progress} className="h-1.5 mb-1.5" />
                <div className="flex items-center justify-between text-xs text-muted-foreground">
                  <span>{project.progress}% complete</span>
                  <div className="flex items-center gap-1">
                    {project.repos.map((r) => (
                      <Badge key={r} variant="outline" className="text-[10px] px-1.5 py-0">{r}</Badge>
                    ))}
                  </div>
                </div>
              </Link>
            ))}
          </CardContent>
        </Card>

        {/* Active Milestones (cross-repo sprints) */}
        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2"><Target className="h-5 w-5" /> Active Milestones</CardTitle>
            <CardDescription>Sprint progress across repositories</CardDescription>
          </CardHeader>
          <CardContent className="space-y-3">
            {mockMilestones.map((ms) => (
              <div key={ms.id} className="p-3 border rounded-lg">
                <div className="flex items-center justify-between mb-1">
                  <span className="font-medium text-sm">{ms.title}</span>
                  <Badge variant="outline" className="text-xs"><Package className="h-3 w-3 mr-1" />{ms.release}</Badge>
                </div>
                <Progress value={ms.progress} className="h-1.5 mb-1.5" />
                <div className="flex items-center justify-between text-xs text-muted-foreground">
                  <span>{ms.openIssues} open · {ms.closedIssues} closed</span>
                  <div className="flex items-center gap-1">
                    {ms.repos.map((r) => (
                      <Badge key={r} variant="outline" className="text-[10px] px-1.5 py-0">{r}</Badge>
                    ))}
                  </div>
                </div>
              </div>
            ))}
          </CardContent>
        </Card>

        {/* Repositories in this workspace */}
        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2"><FolderOpen className="h-5 w-5" /> Repositories</CardTitle>
            <CardDescription>Code repos linked to this workspace</CardDescription>
          </CardHeader>
          <CardContent className="space-y-2">
            {dashboard.repositories.map((repo) => (
              <Link
                key={repo.id}
                href={`/alice/${repo.name}`}
                className="flex items-center justify-between p-3 border rounded-lg hover:bg-muted/30 transition-colors"
              >
                <div className="flex items-center gap-3">
                  <FolderOpen className="h-4 w-4 text-muted-foreground" />
                  <div>
                    <span className="font-medium">{repo.name}</span>
                    {repo.description && <p className="text-xs text-muted-foreground">{repo.description}</p>}
                  </div>
                </div>
                <ArrowRight className="h-4 w-4 text-muted-foreground" />
              </Link>
            ))}
          </CardContent>
        </Card>
      </div>
    </div>
  );
}