'use client';

import { useState, useTransition, useEffect } from 'react';
import { useRouter } from 'next/navigation';
import { apiFetch } from '@/lib/use-api';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { RadioGroup, RadioGroupItem } from '@/components/ui/radio-group';
import { Textarea } from '@/components/ui/textarea';
import { Globe, Lock, Github, Search, Loader2, Check, X } from 'lucide-react';

interface User {
  id: string;
  username: string;
  email: string;
}

// A repo the workspace's GitHub App (or OAuth user) can see — GET /workspaces/{slug}/github/repos.
interface GhRepo {
  id: number;
  full_name: string;
  owner: string;
  name: string;
  private: boolean;
  description?: string | null;
  language?: string | null;
  html_url?: string | null;
}

interface CreateRepositoryFormProps {
  user: User;
}

// GitHub repo names can contain chars our project names can't (dots, slashes) — normalize to the
// allowed set so an imported repo prefills a valid project name.
function sanitizeName(s: string): string {
  return s.replace(/[^a-zA-Z0-9_-]+/g, '-').replace(/^-+|-+$/g, '') || 'project';
}

export function CreateRepositoryForm({ user }: CreateRepositoryFormProps) {
  const [name, setName] = useState('');
  const [description, setDescription] = useState('');
  const [visibility, setVisibility] = useState('private');
  const [error, setError] = useState<string>('');
  const [isPending, startTransition] = useTransition();
  const router = useRouter();

  // Import from GitHub (leverages the workspace's existing GitHub App integration).
  const [wsSlug, setWsSlug] = useState<string | null>(null);
  const [wsId, setWsId] = useState<string | null>(null);
  const [ghRepos, setGhRepos] = useState<GhRepo[]>([]);
  const [ghLoading, setGhLoading] = useState(true);
  const [ghSearch, setGhSearch] = useState('');
  const [selected, setSelected] = useState<GhRepo | null>(null);

  // Resolve the user's workspace, then list the repos its GitHub App can see. Best-effort: no
  // workspace / no integration → the import section simply doesn't render.
  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const res = await apiFetch<{ workspaces: { id: string; slug: string; owner_id: string }[] }>('/workspaces');
        const arr = Array.isArray(res?.workspaces) ? res.workspaces : [];
        const ws = arr.find((w) => w.owner_id === user.id) || arr[0];
        if (!ws || cancelled) { setGhLoading(false); return; }
        setWsSlug(ws.slug); setWsId(ws.id);
        const repos = await apiFetch<GhRepo[]>(
          `/workspaces/${encodeURIComponent(ws.slug)}/github/repos`).catch(() => [] as GhRepo[]);
        if (!cancelled) setGhRepos(Array.isArray(repos) ? repos : []);
      } catch { /* no workspace / not permitted → hide the section */ }
      finally { if (!cancelled) setGhLoading(false); }
    })();
    return () => { cancelled = true; };
  }, [user.id]);

  const pick = (r: GhRepo) => {
    setSelected(r);
    setName(sanitizeName(r.name));
    setDescription(r.description || '');
    setVisibility(r.private ? 'private' : 'public');
    setError('');
  };

  const filtered = ghSearch.trim()
    ? ghRepos.filter((r) => r.full_name.toLowerCase().includes(ghSearch.trim().toLowerCase()))
    : ghRepos;

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setError('');

    if (!name.trim()) {
      setError('Project name is required');
      return;
    }
    const nameRegex = /^[a-zA-Z0-9_-]+$/;
    if (!nameRegex.test(name)) {
      setError('Project name can only contain letters, numbers, underscores, and hyphens');
      return;
    }

    startTransition(async () => {
      try {
        const body: Record<string, unknown> = { name, description, visibility };
        if (selected) {
          // Import: link the GitHub repo + place the project in the workspace whose App sees it.
          body.github_owner = selected.owner;
          body.github_repo = selected.name;
          if (selected.html_url) body.github_url = selected.html_url;
          if (wsId) body.workspace_id = wsId;
        }
        const result = await apiFetch<any>('/repos', { method: 'POST', body: JSON.stringify(body) });
        router.push(`/${user.username}/${result.name}`);
      } catch (err: any) {
        setError(err?.message || 'Failed to create project. Please try again.');
      }
    });
  }

  return (
    <form onSubmit={handleSubmit} className="space-y-6">
      {/* Import from GitHub — shown only when the workspace's GitHub App exposes repos. */}
      {(ghLoading || ghRepos.length > 0) && (
        <div className="space-y-2 rounded-lg border p-3">
          <div className="flex items-center gap-1.5 text-sm font-medium">
            <Github className="h-4 w-4" /> Import from GitHub
            <span className="text-xs font-normal text-muted-foreground">connected via your workspace</span>
          </div>
          {ghLoading ? (
            <div className="flex items-center gap-2 py-1 text-sm text-muted-foreground">
              <Loader2 className="h-4 w-4 animate-spin" /> Loading your repositories…
            </div>
          ) : selected ? (
            <div className="flex items-center justify-between rounded-md border bg-muted/30 px-2 py-1.5 text-sm">
              <span className="flex min-w-0 items-center gap-1.5">
                <Check className="h-4 w-4 shrink-0 text-emerald-500" />
                <span className="truncate">{selected.full_name}</span>
                {selected.private && <Lock className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />}
              </span>
              <Button type="button" variant="ghost" size="sm" className="h-7" onClick={() => setSelected(null)}>
                <X className="h-4 w-4" />
              </Button>
            </div>
          ) : (
            <>
              <div className="relative">
                <Search className="absolute left-2 top-2.5 h-4 w-4 text-muted-foreground" />
                <Input
                  value={ghSearch}
                  onChange={(e) => setGhSearch(e.target.value)}
                  placeholder="Search your GitHub repositories…"
                  className="pl-8"
                />
              </div>
              <div className="max-h-56 divide-y divide-border overflow-auto rounded-md border border-border">
                {filtered.length === 0 ? (
                  <div className="px-2 py-3 text-sm text-muted-foreground">No repositories match.</div>
                ) : filtered.slice(0, 100).map((r) => (
                  <button
                    key={r.id}
                    type="button"
                    onClick={() => pick(r)}
                    className="flex w-full items-center gap-2 px-2 py-1.5 text-left text-sm transition-colors hover:bg-muted/60"
                  >
                    <Github className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />
                    <span className="min-w-0 flex-1 truncate">{r.full_name}</span>
                    {r.language && <span className="shrink-0 text-[11px] text-muted-foreground">{r.language}</span>}
                    {r.private
                      ? <Lock className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />
                      : <Globe className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />}
                  </button>
                ))}
              </div>
              <p className="text-xs text-muted-foreground">
                Pick a repo to import it as a project — or fill in the fields below to start blank.
              </p>
            </>
          )}
        </div>
      )}

      {/* Owner and Name */}
      <div className="space-y-2">
        <Label htmlFor="repository-name">Project Name</Label>
        <div className="flex items-center space-x-2">
          <span className="text-muted-foreground">{user.username} /</span>
          <Input
            id="repository-name"
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder="my-awesome-project"
            pattern={"^[a-zA-Z0-9_\\-]+$"}
            required
            className="flex-1"
          />
        </div>
        <p className="text-sm text-muted-foreground">
          Great project names are short and memorable.
        </p>
      </div>

      {/* Description */}
      <div className="space-y-2">
        <Label htmlFor="description">Description (optional)</Label>
        <Textarea
          id="description"
          value={description}
          onChange={(e) => setDescription(e.target.value)}
          placeholder="A short description of your project"
          rows={3}
        />
      </div>

      {/* Visibility */}
      <div className="space-y-3">
        <Label>Visibility</Label>
        <RadioGroup value={visibility} onValueChange={setVisibility} className="space-y-3">
          <div className="flex items-center space-x-3 border rounded-lg p-3">
            <RadioGroupItem value="public" id="public" />
            <Globe className="h-4 w-4 text-muted-foreground" />
            <div className="flex-1">
              <Label htmlFor="public" className="font-medium">Public</Label>
              <p className="text-sm text-muted-foreground">
                Anyone on the internet can see this project
              </p>
            </div>
          </div>
          <div className="flex items-center space-x-3 border rounded-lg p-3">
            <RadioGroupItem value="private" id="private" />
            <Lock className="h-4 w-4 text-muted-foreground" />
            <div className="flex-1">
              <Label htmlFor="private" className="font-medium">Private</Label>
              <p className="text-sm text-muted-foreground">
                You choose who can see and contribute to this project
              </p>
            </div>
          </div>
        </RadioGroup>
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
        <Button type="submit" disabled={isPending}>
          {isPending ? 'Creating...' : selected ? 'Import Project' : 'Create Project'}
        </Button>
      </div>
    </form>
  );
}
