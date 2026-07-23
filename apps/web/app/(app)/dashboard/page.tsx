'use client';

import { useEffect, useState } from 'react';
import { tasksQuery } from '@/lib/tasks-api';
import { apiFetch } from '@/lib/use-api';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import { Skeleton } from '@/components/ui/skeleton';
import {
  FileText,
  Package,
  Bot,
  CheckCircle,
  AlertCircle,
  Clock,
  FolderPlus,
  Sparkles,
  ArrowRight,
} from 'lucide-react';
import Link from 'next/link';
import { HowItWorksFlow } from './how-it-works-flow';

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
  const [noRepos, setNoRepos] = useState(false);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const reposRes = await apiFetch<ReposResponse>('/repos');
        const repos = reposRes.repositories || [];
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

  const base = repoRef ? `/${repoRef.owner}/${repoRef.repo}` : '';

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
      {!loading && (
        <Card className="flex flex-col gap-4 border-primary/20 bg-primary/5 p-5 sm:flex-row sm:items-center sm:justify-between">
          <div className="min-w-0">
            <div className="flex items-center gap-2 text-base font-semibold">
              <Sparkles className="h-4 w-4 text-primary" /> Start building
            </div>
            <p className="mt-1 text-sm text-muted-foreground">
              Turn an idea into a spec, plan, and live preview — in one conversational workspace.
            </p>
          </div>
          <Button asChild className="shrink-0 gap-1.5">
            <Link href="/builder">Open Builder <ArrowRight className="h-4 w-4" /></Link>
          </Button>
        </Card>
      )}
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
        </div>
      </div>
    </div>
  );
}
