'use client';

/**
 * "Projects" top-nav landing / resolver. Projects is the product's name for repositories.
 * Clicking Projects should drop you straight into a project's work (its Issues), not a list:
 *   - if any project exists → redirect to the last-viewed one's Issues (or the first), and
 *   - if none exist → show a "No projects" empty state with a New Project CTA.
 * Individual boards still live at /projects/{id} (+ /gantt); the full list is at /repositories.
 */

import { useEffect } from 'react';
import { useRouter } from 'next/navigation';
import Link from 'next/link';
import { useApi } from '@/lib/use-api';
import { Button } from '@/components/ui/button';
import { LAST_PROJECT_KEY } from '@/components/navigation/project-switcher';
import { FolderOpen, Plus, Loader2, Sparkles } from 'lucide-react';

interface Repo {
  name: string;
  owner?: { username: string } | null;
}

export default function ProjectsResolver() {
  const router = useRouter();
  const { data, loading, error } = useApi<{ repositories: Repo[] }>('/repos');
  const repos = (data?.repositories ?? []).filter((r) => r.owner?.username);
  const hasProjects = repos.length > 0;

  useEffect(() => {
    if (loading || !hasProjects) return;
    // Prefer the last-viewed project (set by the Issues switcher) if it still exists.
    let target = repos[0];
    try {
      const last = window.localStorage.getItem(LAST_PROJECT_KEY);
      if (last) {
        const [lo, lr] = last.split('/');
        const found = repos.find((r) => r.owner!.username === lo && r.name === lr);
        if (found) target = found;
      }
    } catch { /* ignore */ }
    router.replace(`/${target.owner!.username}/${target.name}/issues`);
  }, [loading, hasProjects, repos, router]);

  // While loading, or once we know there are projects (about to redirect), show a spinner.
  if (loading || hasProjects) {
    return (
      <div className="flex h-[60vh] items-center justify-center text-muted-foreground">
        <Loader2 className="mr-2 h-5 w-5 animate-spin" /> Opening your project…
      </div>
    );
  }

  // No projects (or the list failed to load) → empty state + CTA.
  return (
    <div className="container mx-auto flex min-h-[60vh] max-w-lg flex-col items-center justify-center px-4 text-center">
      <div className="mb-4 flex h-14 w-14 items-center justify-center rounded-2xl bg-primary/10 text-primary">
        <FolderOpen className="h-7 w-7" />
      </div>
      <h1 className="text-xl font-semibold">No projects yet</h1>
      <p className="mt-1 text-sm text-muted-foreground">
        {error
          ? 'Could not load your projects. Create one to get started, or try again shortly.'
          : 'Create your first project to start tracking issues, specs, and builds.'}
      </p>
      <div className="mt-5 flex flex-wrap items-center justify-center gap-2">
        <Button asChild>
          <Link href="/repositories/new"><Plus className="mr-1.5 h-4 w-4" /> New project</Link>
        </Button>
        <Button asChild variant="outline">
          <Link href="/builder"><Sparkles className="mr-1.5 h-4 w-4" /> Start from a spec</Link>
        </Button>
      </div>
    </div>
  );
}
