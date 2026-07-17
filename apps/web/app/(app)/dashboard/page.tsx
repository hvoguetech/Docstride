'use client';

import { useEffect, useState } from 'react';
import { tasksQuery } from '@/lib/tasks-api';
import { apiFetch } from '@/lib/use-api';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Badge } from '@/components/ui/badge';
import { Skeleton } from '@/components/ui/skeleton';
import {
  FileText,
  Package,
  Bot,
  CheckCircle,
  AlertCircle,
  Clock,
  Settings,
  ArrowRight,
  FolderPlus,
  FolderOpen,
  Lock,
  UserPlus,
} from 'lucide-react';
import Link from 'next/link';
import { HowItWorksFlow } from './how-it-works-flow';
import { SpecStudioChat } from './spec-studio-chat';
import { AddToProjectDialog } from '@/components/members/add-to-project-dialog';

interface DashboardData {
  stats: { total: number; open: number; in_progress: number; closed: number; blocked: number; epics: number; releases: number };
  recent_activity: any[];
  specs: any[];
  releases: any[];
}

interface Repo {
  id?: string;
  name: string;
  description?: string | null;
  visibility?: string;
  updated_at?: string;
  workspace_id?: string | null;
  owner?: { username: string } | null;
}

interface ReposResponse {
  repositories: Repo[];
  total: number;
}

export default function DashboardPage() {
  const [data, setData] = useState<DashboardData | null>(null);
  const [loading, setLoading] = useState(true);
  // The dashboard is scoped to the signed-in user's first repository (resolved at
  // runtime) — never a hardcoded alice/demo-project. null repo = user has no repos.
  const [repoRef, setRepoRef] = useState<{ owner: string; repo: string } | null>(null);
  const [repos, setRepos] = useState<Repo[]>([]);
  const [noRepos, setNoRepos] = useState(false);
  // workspace_id → slug, so a project row can open the workspace-scoped add-to-project flow.
  const [wsSlugById, setWsSlugById] = useState<Record<string, string>>({});
  const [addTo, setAddTo] = useState<{ slug: string; repository_id: string; name: string } | null>(null);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const reposRes = await apiFetch<ReposResponse>('/repos');
        const repos = reposRes.repositories || [];
        if (!cancelled) setRepos(repos);
        const first = repos.find((r) => r.owner?.username);
        if (!first) {
          if (!cancelled) { setNoRepos(true); setLoading(false); }
          return;
        }
        const owner = first.owner!.username;
        if (!cancelled) setRepoRef({ owner, repo: first.name });
        const dash = await tasksQuery<DashboardData>(owner, first.name, '/dashboard');
        if (!cancelled) setData(dash);
      } catch {
        // Repo has no Tasks/Dolt data yet, or the call failed — fall through to the
        // "could not load" state below (the repo links still work).
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => { cancelled = true; };
  }, []);

  // Map each workspace_id → slug so a project row can launch the workspace-scoped
  // "add user to project" flow (member grants are workspace-scoped). Defensive to the
  // list response shape (wrapped or bare array); silent on no-access.
  useEffect(() => {
    let cancelled = false;
    apiFetch<any>('/workspaces')
      .then((res) => {
        if (cancelled) return;
        const arr = Array.isArray(res) ? res : res?.workspaces ?? res?.items ?? [];
        const map: Record<string, string> = {};
        for (const w of arr) if (w?.id && w?.slug) map[w.id] = w.slug;
        setWsSlugById(map);
      })
      .catch(() => { /* no workspaces / not permitted — CTA simply won't show */ });
    return () => { cancelled = true; };
  }, []);

  const base = repoRef ? `/${repoRef.owner}/${repoRef.repo}` : '';
  const releases = Array.isArray(data?.releases) ? data!.releases : [];
  const activity = Array.isArray(data?.recent_activity) ? data!.recent_activity : [];

  return (
    <div className="container mx-auto px-4 py-8">
      <div className="mb-8">
        <h1 className="text-3xl font-bold tracking-tight">Dashboard</h1>
        <p className="text-muted-foreground">Spec-driven development — powered by Tasks</p>
      </div>

      <div className="grid gap-8 lg:grid-cols-[300px_1fr]">
        <aside className="lg:sticky lg:top-6 lg:self-start">
          <HowItWorksFlow base={base} />
        </aside>
        <div className="space-y-8 min-w-0">
      {!loading && <SpecStudioChat repos={repos} />}
      {loading ? (
        <>
          <Skeleton className="h-8 w-48" />
          <div className="grid gap-4 md:grid-cols-5">
            {Array.from({ length: 5 }).map((_, i) => (
              <Skeleton key={i} className="h-24" />
            ))}
          </div>
          <div className="grid gap-6 lg:grid-cols-2">
            {Array.from({ length: 2 }).map((_, i) => (
              <Skeleton key={i} className="h-64" />
            ))}
          </div>
        </>
      ) : noRepos ? (
        <div className="text-center py-16">
          <FolderPlus className="h-12 w-12 text-muted-foreground mx-auto mb-4" />
          <h3 className="text-lg font-semibold">No projects yet</h3>
          <p className="text-muted-foreground mt-1 max-w-sm mx-auto">
            Create your first project to start tracking specs, releases, and agent work.
          </p>
          <Button className="mt-4" asChild>
            <Link href="/repositories/new">Create Project</Link>
          </Button>
        </div>
      ) : data ? (
        <>
          {/* Stats from Tasks */}
          <div className="grid gap-4 md:grid-cols-5">
            <Card className="p-4">
              <div className="flex items-center gap-2 text-sm text-muted-foreground"><FileText className="h-4 w-4" /> Specs</div>
              <p className="text-2xl font-bold mt-1">{data.stats?.epics ?? 0}</p>
            </Card>
            <Card className="p-4">
              <div className="flex items-center gap-2 text-sm text-muted-foreground"><AlertCircle className="h-4 w-4" /> Open</div>
              <p className="text-2xl font-bold mt-1">{data.stats?.open ?? 0}</p>
            </Card>
            <Card className="p-4">
              <div className="flex items-center gap-2 text-sm text-muted-foreground"><Clock className="h-4 w-4" /> In Progress</div>
              <p className="text-2xl font-bold mt-1 text-blue-600">{data.stats?.in_progress ?? 0}</p>
            </Card>
            <Card className="p-4">
              <div className="flex items-center gap-2 text-sm text-muted-foreground"><CheckCircle className="h-4 w-4" /> Closed</div>
              <p className="text-2xl font-bold mt-1 text-green-600">{data.stats?.closed ?? 0}</p>
            </Card>
            <Card className="p-4">
              <div className="flex items-center gap-2 text-sm text-muted-foreground"><Package className="h-4 w-4" /> Releases</div>
              <p className="text-2xl font-bold mt-1">{data.stats?.releases ?? 0}</p>
            </Card>
          </div>

          <div className="grid gap-6 lg:grid-cols-2">
            {/* Projects */}
            <Card>
              <CardHeader>
                <div className="flex items-center justify-between">
                  <CardTitle className="flex items-center gap-2"><FolderOpen className="h-5 w-5" /> Projects</CardTitle>
                  <Button variant="outline" size="sm" asChild><Link href="/repositories">View All</Link></Button>
                </div>
              </CardHeader>
              <CardContent className="space-y-3">
                {repos.length > 0 ? repos.slice(0, 5).map((p) => {
                  const wsSlug = p.workspace_id ? wsSlugById[p.workspace_id] : undefined;
                  const label = p.owner?.username ? `${p.owner.username}/${p.name}` : p.name;
                  return (
                  <div
                    key={label}
                    className="flex items-center gap-2 p-3 border rounded-lg hover:bg-muted/30 transition-colors"
                  >
                    <Link
                      href={p.owner?.username ? `/${p.owner.username}/${p.name}` : '/repositories'}
                      className="flex items-center gap-3 min-w-0 flex-1"
                    >
                      <FolderOpen className="h-4 w-4 text-muted-foreground flex-shrink-0" />
                      <div className="min-w-0">
                        <p className="font-medium text-sm truncate">{label}</p>
                        {p.description && <p className="text-xs text-muted-foreground truncate">{p.description}</p>}
                      </div>
                    </Link>
                    {p.visibility === 'private' && <Lock className="h-3.5 w-3.5 text-muted-foreground flex-shrink-0" />}
                    {wsSlug && p.id && (
                      <Button
                        variant="ghost"
                        size="icon"
                        className="h-8 w-8 shrink-0 text-muted-foreground hover:text-foreground"
                        title="Add a user to this project"
                        onClick={() => setAddTo({ slug: wsSlug, repository_id: p.id!, name: label })}
                      >
                        <UserPlus className="h-4 w-4" />
                      </Button>
                    )}
                  </div>
                  );
                }) : (
                  <p className="text-sm text-muted-foreground py-4 text-center">No projects yet.</p>
                )}
              </CardContent>
            </Card>

            {/* Releases */}
            <Card>
              <CardHeader>
                <div className="flex items-center justify-between">
                  <CardTitle className="flex items-center gap-2"><Package className="h-5 w-5" /> Releases</CardTitle>
                  <Button variant="outline" size="sm" asChild><Link href={`${base}/releases`}>View All</Link></Button>
                </div>
              </CardHeader>
              <CardContent className="space-y-3">
                {releases.length > 0 ? releases.slice(0, 5).map((rel) => (
                  <Link key={rel.id} href={`${base}/releases/${rel.id}`} className="block p-3 border rounded-lg hover:bg-muted/50 transition-colors cursor-pointer">
                    <div className="flex items-center justify-between mb-1">
                      <span className="font-medium text-sm">{rel.title}</span>
                      <Badge variant={rel.status === 'closed' ? 'secondary' : 'default'} className="text-xs">{rel.status}</Badge>
                    </div>
                    {rel.due_at && <p className="text-xs text-muted-foreground">Due: {rel.due_at}</p>}
                    <p className="text-xs text-muted-foreground">{rel.tasks_done}/{rel.tasks_total} tasks · {rel.progress}%</p>
                  </Link>
                )) : (
                  <p className="text-sm text-muted-foreground py-4 text-center">No releases yet.</p>
                )}
              </CardContent>
            </Card>

            {/* Activity */}
            <Card>
              <CardHeader>
                <CardTitle className="flex items-center gap-2"><Bot className="h-5 w-5" /> Agent Activity</CardTitle>
                <CardDescription>From Tasks events table</CardDescription>
              </CardHeader>
              <CardContent className="space-y-2">
                {activity.length > 0 ? activity.slice(0, 8).map((e, i) => (
                  <div key={i} className="flex items-start gap-2 text-sm">
                    <div className="w-1.5 h-1.5 bg-primary rounded-full mt-2 flex-shrink-0" />
                    <span><strong>{e.actor || 'agent'}</strong> {e.event_type} {e.issue_title && `on ${e.issue_title}`}</span>
                  </div>
                )) : (
                  <p className="text-sm text-muted-foreground py-4 text-center">No activity yet.</p>
                )}
              </CardContent>
            </Card>

            {/* Quick Actions */}
            <Card>
              <CardHeader><CardTitle>Quick Actions</CardTitle></CardHeader>
              <CardContent className="space-y-3">
                <Button variant="outline" className="w-full justify-between" asChild>
                  <Link href={`${base}/docs`}><span className="flex items-center gap-2"><FileText className="h-4 w-4" /> Specs & Documents</span><ArrowRight className="h-4 w-4" /></Link>
                </Button>
                <Button variant="outline" className="w-full justify-between" asChild>
                  <Link href={`${base}/releases`}><span className="flex items-center gap-2"><Package className="h-4 w-4" /> Releases</span><ArrowRight className="h-4 w-4" /></Link>
                </Button>
                <Button variant="outline" className="w-full justify-between" asChild>
                  <Link href={`${base}/agent`}><span className="flex items-center gap-2"><Bot className="h-4 w-4" /> Agent Dashboard</span><ArrowRight className="h-4 w-4" /></Link>
                </Button>
                <Button variant="outline" className="w-full justify-between" asChild>
                  <Link href="/settings"><span className="flex items-center gap-2"><Settings className="h-4 w-4" /> Settings</span><ArrowRight className="h-4 w-4" /></Link>
                </Button>
              </CardContent>
            </Card>
          </div>
        </>
      ) : (
        <div className="text-center py-12">
          <Bot className="h-12 w-12 text-muted-foreground mx-auto mb-4" />
          <h3 className="text-lg font-semibold">Could not load Tasks data</h3>
          <p className="text-muted-foreground mt-1">
            {repoRef
              ? `Tasks isn't initialized for ${repoRef.owner}/${repoRef.repo} yet.`
              : 'Make sure the backend is running.'}
          </p>
          {repoRef && (
            <Button variant="outline" className="mt-4" asChild>
              <Link href={`${base}`}>Open {repoRef.repo}</Link>
            </Button>
          )}
        </div>
      )}

      <AddToProjectDialog
        slug={addTo?.slug ?? ''}
        open={!!addTo}
        fixedProject={addTo ? { repository_id: addTo.repository_id, name: addTo.name } : undefined}
        onClose={() => setAddTo(null)}
      />
        </div>
      </div>
    </div>
  );
}
