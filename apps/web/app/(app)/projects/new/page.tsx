'use client';

import { useEffect, useState, useTransition } from 'react';
import { useRouter } from 'next/navigation';
import { apiFetch } from '@/lib/use-api';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Breadcrumb } from '@/components/navigation/breadcrumb';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Textarea } from '@/components/ui/textarea';

interface ApiRepo {
  id: string;
  name: string;
  owner?: { username: string } | null;
}

interface ReposResponse {
  repositories: ApiRepo[];
  total: number;
}

interface CreatedProject {
  id: string;
  name: string;
}

export default function NewProjectPage() {
  const router = useRouter();

  const [title, setTitle] = useState('');
  const [description, setDescription] = useState('');
  // Projects are created under a repo (POST /repos/{owner}/{repo}/projects), but this
  // route has no owner/repo context, so we resolve the user's repos and let them pick.
  const [repos, setRepos] = useState<ApiRepo[]>([]);
  const [selectedRepoId, setSelectedRepoId] = useState<string>('');
  const [reposLoading, setReposLoading] = useState(true);
  const [error, setError] = useState<string>('');
  const [isPending, startTransition] = useTransition();

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const res = await apiFetch<ReposResponse>('/repos');
        if (cancelled) return;
        const list = res.repositories || [];
        setRepos(list);
        if (list.length > 0) setSelectedRepoId(list[0].id);
      } catch (err: any) {
        if (!cancelled) setError(err.message || 'Failed to load repositories');
      } finally {
        if (!cancelled) setReposLoading(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, []);

  const breadcrumbs = [
    { title: 'Projects', href: '/projects' },
    { title: 'New Project', isCurrentPage: true },
  ];

  function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setError('');

    if (!title.trim()) {
      setError('Project title is required');
      return;
    }

    const repo = repos.find((r) => r.id === selectedRepoId);
    const owner = repo?.owner?.username;
    if (!repo || !owner) {
      setError('Please select a repository for this project');
      return;
    }

    startTransition(async () => {
      try {
        // POST /repos/{owner}/{repo}/projects — the backend ProjectCreate schema
        // expects { name, description }.
        const created = await apiFetch<CreatedProject>(
          `/repos/${owner}/${repo.name}/projects`,
          {
            method: 'POST',
            body: JSON.stringify({
              name: title.trim(),
              description: description.trim() || null,
            }),
          }
        );
        // Carry repo context so the project page can fetch it without scanning.
        router.push(
          `/projects/${created.id}?owner=${encodeURIComponent(owner)}&repo=${encodeURIComponent(repo.name)}`
        );
      } catch (err: any) {
        setError(err.message || 'Failed to create project. Please try again.');
      }
    });
  }

  return (
    <div className="container mx-auto px-4 py-8 space-y-6">
      {/* Breadcrumb */}
      <Breadcrumb items={breadcrumbs} />

      {/* Header */}
      <div>
        <h1 className="text-3xl font-bold tracking-tight">Create a New Project</h1>
        <p className="text-muted-foreground">
          Projects help you organize your work with customizable Kanban boards.
        </p>
      </div>

      {/* Form */}
      <div className="max-w-2xl">
        <Card>
          <CardHeader>
            <CardTitle>Project Details</CardTitle>
            <CardDescription>
              Set up your new project with a name and description.
            </CardDescription>
          </CardHeader>
          <CardContent>
            <form onSubmit={handleSubmit} className="space-y-6">
              {/* Repository selector */}
              <div className="space-y-2">
                <Label htmlFor="repo">Repository *</Label>
                <select
                  id="repo"
                  value={selectedRepoId}
                  onChange={(e) => setSelectedRepoId(e.target.value)}
                  disabled={reposLoading || repos.length === 0}
                  className="flex h-10 w-full rounded-md border border-input bg-background px-3 py-2 text-sm ring-offset-background focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 disabled:cursor-not-allowed disabled:opacity-50"
                >
                  {reposLoading && <option value="">Loading repositories...</option>}
                  {!reposLoading && repos.length === 0 && (
                    <option value="">No repositories available</option>
                  )}
                  {repos.map((r) => (
                    <option key={r.id} value={r.id}>
                      {(r.owner?.username || 'unknown') + '/' + r.name}
                    </option>
                  ))}
                </select>
                <p className="text-sm text-muted-foreground">
                  The project board will live inside this repository.
                </p>
              </div>

              {/* Project Title */}
              <div className="space-y-2">
                <Label htmlFor="title">Project Title *</Label>
                <Input
                  id="title"
                  value={title}
                  onChange={(e) => setTitle(e.target.value)}
                  placeholder="My Awesome Project"
                  required
                />
                <p className="text-sm text-muted-foreground">
                  Choose a descriptive name for your project.
                </p>
              </div>

              {/* Description */}
              <div className="space-y-2">
                <Label htmlFor="description">Description (optional)</Label>
                <Textarea
                  id="description"
                  value={description}
                  onChange={(e) => setDescription(e.target.value)}
                  placeholder="What is this project about?"
                  rows={4}
                />
                <p className="text-sm text-muted-foreground">
                  Help others understand what this project is for.
                </p>
              </div>

              {/* Default Columns Info */}
              <div className="rounded-lg bg-muted/50 p-4">
                <h4 className="font-medium mb-2">Default Columns</h4>
                <p className="text-sm text-muted-foreground mb-3">
                  Your new project will be created with these default columns:
                </p>
                <div className="grid grid-cols-3 gap-2 text-sm">
                  <div className="bg-background rounded p-2 text-center border">📋 To Do</div>
                  <div className="bg-background rounded p-2 text-center border">🚧 In Progress</div>
                  <div className="bg-background rounded p-2 text-center border">✅ Done</div>
                </div>
                <p className="text-xs text-muted-foreground mt-2">
                  You can add, remove, or rename columns after creating the project.
                </p>
              </div>

              {/* Error Message */}
              {error && (
                <div className="rounded-md bg-red-50 p-4">
                  <div className="text-sm text-red-700">{error}</div>
                </div>
              )}

              {/* Actions */}
              <div className="flex items-center justify-end space-x-3 pt-6 border-t">
                <Button variant="outline" onClick={() => router.back()} type="button">
                  Cancel
                </Button>
                <Button type="submit" disabled={isPending || reposLoading || repos.length === 0}>
                  {isPending ? 'Creating...' : 'Create Project'}
                </Button>
              </div>
            </form>
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
