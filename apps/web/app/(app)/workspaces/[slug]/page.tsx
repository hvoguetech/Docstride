'use client';

import { useState, useEffect } from 'react';
import { useParams } from 'next/navigation';
import { apiFetch, useApi } from '@/lib/use-api';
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
  FileText,
  BookOpen,
  Users,
} from 'lucide-react';
import Link from 'next/link';
import { useCurrentUser } from '@/lib/use-current-user';
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogDescription,
} from '@/components/ui/dialog';

interface WorkspaceDashboard {
  workspace: { id: string; name: string; slug: string; description: string };
  stats: {
    repositories: number;
    total_issues: number;
    open_issues: number;
    projects: number;
    releases: number;
  };
  repositories: { id: string; name: string; description: string; owner?: string | null }[];
}

interface WorkspaceDoc {
  id: string;
  title: string;
  context_type?: string;
  context_status?: string;
  updated_at: string;
}

interface WorkspaceDocsResponse {
  documents: WorkspaceDoc[];
  total: number;
}

// Context taxonomy badge metadata (mirrors the repo docs page)
const CONTEXT_TYPE_META: Record<string, { label: string; className: string }> = {
  durable_knowledge: { label: 'Durable', className: 'bg-emerald-50 text-emerald-700 border-emerald-200 dark:bg-emerald-950 dark:text-emerald-300' },
  decision: { label: 'Decision', className: 'bg-violet-50 text-violet-700 border-violet-200 dark:bg-violet-950 dark:text-violet-300' },
  working_state: { label: 'Working', className: 'bg-amber-50 text-amber-700 border-amber-200 dark:bg-amber-950 dark:text-amber-300' },
  transcript: { label: 'Transcript', className: 'bg-slate-100 text-slate-600 border-slate-200 dark:bg-slate-800 dark:text-slate-300' },
};

export default function WorkspaceDashboardPage() {
  const params = useParams();
  const slug = params.slug as string;

  const [dashboard, setDashboard] = useState<WorkspaceDashboard | null>(null);
  const [loading, setLoading] = useState(true);
  const [notFound, setNotFound] = useState(false);
  const [knowledge, setKnowledge] = useState<WorkspaceDoc[]>([]);
  const [showAddProject, setShowAddProject] = useState(false);
  const [refreshKey, setRefreshKey] = useState(0);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setNotFound(false);
    // No mock fallback: a failed dashboard fetch (e.g. 403 because this workspace
    // belongs to another tenant, or 404) yields a not-found state — never the demo
    // "Acme Engineering" data, which previously leaked to any signed-in user.
    apiFetch<WorkspaceDashboard>(`/workspaces/${slug}/dashboard`)
      .then((data) => { if (!cancelled) setDashboard(data); })
      .catch(() => { if (!cancelled) setNotFound(true); })
      .finally(() => { if (!cancelled) setLoading(false); });
    apiFetch<WorkspaceDocsResponse>(`/workspaces/${slug}/documents`)
      .then((data) => { if (!cancelled) setKnowledge(data.documents || []); })
      .catch(() => { if (!cancelled) setKnowledge([]); });
    return () => { cancelled = true; };
  }, [slug, refreshKey]);

  // Real cross-repo data. Progress/repos aren't computed server-side yet, so default
  // them; cards show real names/states.
  const { data: wsReleases } = useApi<{ releases: any[] }>(`/workspaces/${slug}/releases`);
  const { data: wsProjects } = useApi<{ projects: any[] }>(`/workspaces/${slug}/projects`);
  const { data: wsMilestones } = useApi<{ milestones: any[] }>(`/workspaces/${slug}/milestones`);

  // Gates — every hook above runs unconditionally before these returns.
  if (loading) {
    return (
      <div className="container mx-auto px-4 py-16 flex justify-center">
        <Loader2 className="h-8 w-8 animate-spin text-muted-foreground" />
      </div>
    );
  }

  if (notFound || !dashboard) {
    return (
      <div className="container mx-auto px-4 py-16 flex flex-col items-center text-center">
        <Building2 className="h-10 w-10 mb-3 text-muted-foreground/40" />
        <h2 className="text-lg font-semibold mb-1">Workspace not found</h2>
        <p className="text-sm text-muted-foreground">
          It doesn&apos;t exist, or you don&apos;t have access to it.
        </p>
        <Button variant="outline" size="sm" className="mt-4" asChild>
          <Link href="/workspaces">Back to workspaces</Link>
        </Button>
      </div>
    );
  }

  const stats = dashboard.stats;
  const releases = (wsReleases?.releases ?? []).map((r: any) => ({
    id: r.id, name: r.name, state: r.state || 'planned', milestones: 0, progress: 0, repos: [] as string[],
  }));
  const projects = (wsProjects?.projects ?? []).map((p: any) => ({
    id: p.id, name: p.name, state: p.state || 'open', scope: 'workspace', progress: 0, repos: [] as string[],
  }));
  const milestones = (wsMilestones?.milestones ?? []).map((m: any) => ({
    id: m.id, title: m.title, release: '', progress: 0, openIssues: 0, closedIssues: 0, repos: [] as string[],
  }));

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
          <Button variant="outline" onClick={() => setShowAddProject(true)}>
            <Plus className="h-4 w-4 mr-1.5" /> Add project
          </Button>
          <Button variant="outline" asChild>
            <Link href={`/workspaces/${slug}/team`}>
              <Users className="h-4 w-4 mr-1.5" /> Team
            </Link>
          </Button>
          <Button variant="outline" asChild>
            <Link href="/settings">Settings</Link>
          </Button>
        </div>
      </div>

      <AddProjectDialog
        open={showAddProject}
        onClose={() => setShowAddProject(false)}
        workspaceId={dashboard.workspace.id}
        onAttached={() => setRefreshKey((k) => k + 1)}
      />

      {/* Cross-repo stats */}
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

      <div className="grid gap-6 lg:grid-cols-2">
        {/* Cross-repo Releases */}
        <Card>
          <CardHeader>
            <div className="flex items-center justify-between">
              <CardTitle className="flex items-center gap-2"><Package className="h-5 w-5" /> Releases</CardTitle>
              <Badge variant="secondary">{releases.length} total</Badge>
            </div>
            <CardDescription>Cross-repo release tracking with milestone rollup</CardDescription>
          </CardHeader>
          <CardContent className="space-y-3">
            {releases.length === 0 && (
              <p className="text-sm text-muted-foreground py-2">No releases in this workspace yet.</p>
            )}
            {releases.map((release) => (
              <div key={release.id} className="block p-3 border rounded-lg">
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
              </div>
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
            {projects.length === 0 && (
              <p className="text-sm text-muted-foreground py-2">No project boards in this workspace yet.</p>
            )}
            {projects.map((project) => (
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
            {milestones.length === 0 && (
              <p className="text-sm text-muted-foreground py-2">No active milestones in this workspace yet.</p>
            )}
            {milestones.map((ms) => (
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
            {dashboard.repositories.length === 0 && (
              <p className="text-sm text-muted-foreground py-2">No repositories linked to this workspace yet.</p>
            )}
            {dashboard.repositories.map((repo) => (
              <Link
                key={repo.id}
                href={`/${repo.owner || 'unknown'}/${repo.name}`}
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

      {/* Workspace Knowledge — docs shared across every repo in the workspace */}
      <Card>
        <CardHeader>
          <div className="flex items-center justify-between">
            <CardTitle className="flex items-center gap-2"><BookOpen className="h-5 w-5" /> Workspace Knowledge</CardTitle>
            <Badge variant="secondary">{knowledge.length} {knowledge.length === 1 ? 'doc' : 'docs'}</Badge>
          </div>
          <CardDescription>Durable knowledge and decisions shared across every repo in this workspace</CardDescription>
        </CardHeader>
        <CardContent>
          {knowledge.length === 0 ? (
            <div className="text-sm text-muted-foreground py-6 text-center">
              No workspace-scoped documents yet. Promote a repo doc to workspace scope (or create one with scope=workspace) to share it here.
            </div>
          ) : (
            <div className="divide-y">
              {knowledge.map((doc) => {
                const meta = doc.context_type ? CONTEXT_TYPE_META[doc.context_type] : undefined;
                const archived = doc.context_status && doc.context_status !== 'active';
                return (
                  <div key={doc.id} className="flex items-center px-1 py-3">
                    <div className="h-9 w-9 rounded-lg bg-blue-50 dark:bg-blue-950 flex items-center justify-center shrink-0 mr-3">
                      <FileText className="h-4 w-4 text-blue-500" />
                    </div>
                    <div className="flex-1 min-w-0">
                      <div className="flex items-center gap-2">
                        <span className="text-sm font-medium truncate">{doc.title}</span>
                        {meta && (
                          <Badge variant="outline" className={`text-[10px] px-1.5 shrink-0 ${meta.className}`}>{meta.label}</Badge>
                        )}
                        {archived && (
                          <Badge variant="outline" className="text-[10px] px-1.5 shrink-0 text-muted-foreground">{doc.context_status}</Badge>
                        )}
                      </div>
                    </div>
                    <span className="text-xs text-muted-foreground ml-4 shrink-0">
                      {new Date(doc.updated_at).toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric' })}
                    </span>
                  </div>
                );
              })}
            </div>
          )}
        </CardContent>
      </Card>
    </div>
  );
}


// Attach an existing project (repository) to this workspace, so it becomes available for
// per-member access grants on the Team page. Lists projects the current user OWNS that
// aren't already in this workspace — PATCH /repos/{owner}/{repo} is owner-only, and owned
// repos resolve under the user's own username namespace.
function AddProjectDialog({
  open,
  onClose,
  workspaceId,
  onAttached,
}: {
  open: boolean;
  onClose: () => void;
  workspaceId: string;
  onAttached: () => void;
}) {
  const { user } = useCurrentUser();
  const [repos, setRepos] = useState<any[]>([]);
  const [loading, setLoading] = useState(false);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!open || !user) return;
    let cancelled = false;
    setLoading(true);
    setError(null);
    apiFetch<{ repositories: any[] }>(`/repos?limit=200`)
      .then((d) => {
        if (cancelled) return;
        const mine = (d.repositories || []).filter(
          (r) => r.owner_id === user.id && r.workspace_id !== workspaceId,
        );
        setRepos(mine);
      })
      .catch((e: any) => { if (!cancelled) setError(e.message || 'Failed to load projects'); })
      .finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; };
  }, [open, user, workspaceId]);

  async function attach(r: any) {
    if (!user) return;
    setBusyId(r.id);
    setError(null);
    try {
      await apiFetch(`/repos/${user.username}/${r.name}`, {
        method: 'PATCH',
        body: JSON.stringify({ workspace_id: workspaceId }),
      });
      setRepos((prev) => prev.filter((x) => x.id !== r.id));
      onAttached();
    } catch (e: any) {
      setError(e.message || 'Failed to add project');
    } finally {
      setBusyId(null);
    }
  }

  return (
    <Dialog open={open} onOpenChange={(o) => { if (!o) onClose(); }}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Add a project to this workspace</DialogTitle>
          <DialogDescription>
            Projects you own that aren&apos;t in this workspace yet. Adding one makes it
            available to grant members access on the Team page.
          </DialogDescription>
        </DialogHeader>
        {loading ? (
          <div className="py-6 flex justify-center">
            <Loader2 className="h-5 w-5 animate-spin text-muted-foreground" />
          </div>
        ) : repos.length === 0 ? (
          <p className="text-sm text-muted-foreground py-4">
            No projects you own are available to add (they may already be in this workspace).
          </p>
        ) : (
          <div className="space-y-1 max-h-80 overflow-y-auto">
            {repos.map((r) => (
              <div
                key={r.id}
                className="flex items-center justify-between gap-2 rounded-md border px-3 py-2"
              >
                <span className="text-sm truncate flex items-center gap-1.5">
                  <FolderOpen className="h-3.5 w-3.5 text-muted-foreground flex-shrink-0" />
                  {r.name}
                </span>
                <Button
                  size="sm"
                  variant="outline"
                  disabled={busyId === r.id}
                  onClick={() => attach(r)}
                >
                  {busyId === r.id ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : 'Add'}
                </Button>
              </div>
            ))}
          </div>
        )}
        {error && <p className="text-xs text-red-600 mt-1">{error}</p>}
      </DialogContent>
    </Dialog>
  );
}
