'use client';

/**
 * Rename / Move to workspace / Delete for a project (repository) — the ⋯ menu on a Projects list row. Owner
 * only: the API refuses anyone else (403), and the list shows the menu only on your own projects.
 *
 * Move to workspace is offered for a personal project (no workspace): only its owner can open a personal
 * project, so teammates can't see it and its assignee / subscriber lists hold just the owner. Moving it puts
 * it in a workspace you can add projects to, where everyone in the workspace can open it.
 *
 * Rename changes the project's address (alice/old → alice/new), so old links stop working; the
 * dialog says so. Delete is permanent and takes everything in the project with it, so it asks you to
 * type the project's name first.
 */

import { useState } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { toast } from 'sonner';
import { Building2, MoreHorizontal, Pencil, Trash2, Loader2 } from 'lucide-react';
import { apiFetch } from '@/lib/use-api';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Textarea } from '@/components/ui/textarea';
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
import { LAST_PROJECT_KEY } from '@/components/navigation/project-switcher';

export interface ProjectRef {
  name: string;
  description: string | null;
  owner: string;
  /** null = a personal project (only its owner can open it). */
  workspaceId?: string | null;
}

type PlaceableWorkspace = { id: string; name: string; owner_id: string; can_add_projects?: boolean };

const NAME_RE = /^[a-zA-Z0-9_-]+$/;

/** Keep this browser's remembered project / open sidebar rows pointing at the right project. */
function updateRememberedProject(oldKey: string, newKey: string | null) {
  try {
    if (window.localStorage.getItem(LAST_PROJECT_KEY) === oldKey) {
      if (newKey) window.localStorage.setItem(LAST_PROJECT_KEY, newKey);
      else window.localStorage.removeItem(LAST_PROJECT_KEY);
    }
    const open: string[] = JSON.parse(window.localStorage.getItem('rail.expandedRepos') || '[]');
    if (open.includes(oldKey)) {
      window.localStorage.setItem('rail.expandedRepos', JSON.stringify(newKey ? open.map((k) => (k === oldKey ? newKey : k)) : open.filter((k) => k !== oldKey)));
    }
  } catch { /* storage off — nothing to update */ }
}

export function ProjectActions({ project, onChanged }: { project: ProjectRef; onChanged: () => void }) {
  const queryClient = useQueryClient();
  const [renameOpen, setRenameOpen] = useState(false);
  const [deleteOpen, setDeleteOpen] = useState(false);
  const [name, setName] = useState(project.name);
  const [description, setDescription] = useState(project.description ?? '');
  const [confirmText, setConfirmText] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [moveOpen, setMoveOpen] = useState(false);
  const [workspaces, setWorkspaces] = useState<PlaceableWorkspace[] | null>(null);
  const [target, setTarget] = useState<string>('');
  const personal = project.workspaceId === null;

  const key = `${project.owner}/${project.name}`;
  const trimmed = name.trim();
  const nameError = !trimmed
    ? 'Enter a name.'
    : !NAME_RE.test(trimmed)
    ? 'Use letters, numbers, hyphens and underscores only.'
    : trimmed.length > 100
    ? 'Use at most 100 characters.'
    : null;
  const unchanged = trimmed === project.name && description.trim() === (project.description ?? '').trim();

  const refreshLists = async () => {
    await queryClient.invalidateQueries({ queryKey: ['rail-repos'] });
    onChanged();
  };

  const openRename = () => {
    setName(project.name);
    setDescription(project.description ?? '');
    setError(null);
    setRenameOpen(true);
  };
  const openDelete = () => {
    setConfirmText('');
    setError(null);
    setDeleteOpen(true);
  };

  const openMove = () => {
    setError(null);
    setMoveOpen(true);
    setWorkspaces(null);
    apiFetch<{ workspaces: PlaceableWorkspace[] }>('/workspaces')
      .then((r) => {
        const list = (r?.workspaces ?? []).filter((w) => w.can_add_projects);
        setWorkspaces(list);
        setTarget(list[0]?.id ?? '');
      })
      .catch(() => setWorkspaces([]));
  };

  const move = async () => {
    if (!target) return;
    setBusy(true);
    setError(null);
    try {
      await apiFetch(`/repos/${project.owner}/${project.name}`, {
        method: 'PATCH',
        body: JSON.stringify({ workspace_id: target }),
      });
      await refreshLists();
      setMoveOpen(false);
      toast.success(`${project.name} is now in ${workspaces?.find((w) => w.id === target)?.name ?? 'the workspace'}`);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not move the project');
    } finally {
      setBusy(false);
    }
  };

  const rename = async () => {
    if (nameError || unchanged) return;
    setBusy(true);
    setError(null);
    try {
      await apiFetch(`/repos/${project.owner}/${project.name}`, {
        method: 'PATCH',
        body: JSON.stringify({ name: trimmed, description: description.trim() || null }),
      });
      if (trimmed !== project.name) updateRememberedProject(key, `${project.owner}/${trimmed}`);
      await refreshLists();
      setRenameOpen(false);
      toast.success(trimmed !== project.name ? `Renamed to ${trimmed}` : 'Project updated');
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not rename the project');
    } finally {
      setBusy(false);
    }
  };

  const remove = async () => {
    if (confirmText !== project.name) return;
    setBusy(true);
    setError(null);
    try {
      await apiFetch(`/repos/${project.owner}/${project.name}`, { method: 'DELETE' });
      updateRememberedProject(key, null);
      await refreshLists();
      setDeleteOpen(false);
      toast.success(`Deleted ${key}`);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not delete the project');
    } finally {
      setBusy(false);
    }
  };

  return (
    // Clicks here must not open the project (the whole row is a link).
    <div onClick={(e) => e.stopPropagation()} className="shrink-0">
      <DropdownMenu>
        <DropdownMenuTrigger
          aria-label={`Actions for ${key}`}
          className="grid h-7 w-7 place-items-center rounded-md text-muted-foreground outline-none transition-colors hover:bg-muted hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring data-[state=open]:bg-muted data-[state=open]:text-foreground"
        >
          <MoreHorizontal aria-hidden className="h-4 w-4" />
        </DropdownMenuTrigger>
        <DropdownMenuContent align="end" className="w-48">
          <DropdownMenuItem className="cursor-pointer" onClick={openRename}>
            <Pencil className="mr-2 h-4 w-4" />
            Rename
          </DropdownMenuItem>
          {personal && (
            <DropdownMenuItem className="cursor-pointer" onClick={openMove}>
              <Building2 className="mr-2 h-4 w-4" />
              Move to workspace
            </DropdownMenuItem>
          )}
          <DropdownMenuSeparator />
          <DropdownMenuItem className="cursor-pointer text-destructive focus:text-destructive" onClick={openDelete}>
            <Trash2 className="mr-2 h-4 w-4" />
            Delete
          </DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>

      {/* Rename */}
      <Dialog open={renameOpen} onOpenChange={(o) => { if (!busy) setRenameOpen(o); }}>
        <DialogContent className="sm:max-w-md">
          <DialogHeader>
            <DialogTitle>Rename project</DialogTitle>
            <DialogDescription>
              The project&apos;s address changes with its name, so links to <span className="font-mono">{key}</span> will
              stop working.
            </DialogDescription>
          </DialogHeader>
          <form
            className="space-y-4"
            onSubmit={(e) => { e.preventDefault(); rename(); }}
          >
            <div className="space-y-1.5">
              <Label htmlFor="project-name">Name</Label>
              <div className="flex items-center gap-1.5">
                <span className="shrink-0 text-sm text-muted-foreground">{project.owner}/</span>
                <Input id="project-name" value={name} onChange={(e) => setName(e.target.value)} autoFocus
                  aria-invalid={!!nameError} aria-describedby="project-name-help" />
              </div>
              <p id="project-name-help" className={nameError ? 'text-xs text-destructive' : 'text-xs text-muted-foreground'}>
                {nameError ?? 'Letters, numbers, hyphens and underscores.'}
              </p>
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="project-description">Description</Label>
              <Textarea id="project-description" rows={2} value={description} onChange={(e) => setDescription(e.target.value)} />
            </div>
            {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
            <DialogFooter>
              <Button type="button" variant="outline" onClick={() => setRenameOpen(false)} disabled={busy}>Cancel</Button>
              <Button type="submit" disabled={busy || !!nameError || unchanged}>
                {busy && <Loader2 className="mr-2 h-4 w-4 animate-spin" />}
                Save
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>

      {/* Move to workspace */}
      <Dialog open={moveOpen} onOpenChange={(o) => { if (!busy) setMoveOpen(o); }}>
        <DialogContent className="sm:max-w-md">
          <DialogHeader>
            <DialogTitle>Move {project.name} to a workspace</DialogTitle>
            <DialogDescription>
              It&apos;s a personal project, so only you can open it. In a workspace, everyone in the workspace can
              open it, assign its issues and subscribe to them. Its address ({key}) stays the same.
            </DialogDescription>
          </DialogHeader>
          <form className="space-y-4" onSubmit={(e) => { e.preventDefault(); move(); }}>
            {workspaces === null ? (
              <p className="flex items-center gap-2 text-sm text-muted-foreground">
                <Loader2 className="h-4 w-4 animate-spin" /> Loading your workspaces…
              </p>
            ) : workspaces.length === 0 ? (
              <p className="text-sm text-muted-foreground">
                You don&apos;t have a workspace you can add projects to. The workspace&apos;s owner or an admin can move
                it, or give you the Admin role.
              </p>
            ) : (
              <div className="space-y-1.5">
                <Label htmlFor="project-workspace">Workspace</Label>
                <select
                  id="project-workspace"
                  value={target}
                  onChange={(e) => setTarget(e.target.value)}
                  className="h-9 w-full rounded-md border border-input bg-background px-2.5 text-sm outline-none focus-visible:ring-2 focus-visible:ring-ring"
                >
                  {workspaces.map((w) => <option key={w.id} value={w.id}>{w.name}</option>)}
                </select>
              </div>
            )}
            {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
            <DialogFooter>
              <Button type="button" variant="outline" onClick={() => setMoveOpen(false)} disabled={busy}>Cancel</Button>
              <Button type="submit" disabled={busy || !target}>
                {busy && <Loader2 className="mr-2 h-4 w-4 animate-spin" />}
                Move project
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>

      {/* Delete */}
      <Dialog open={deleteOpen} onOpenChange={(o) => { if (!busy) setDeleteOpen(o); }}>
        <DialogContent className="sm:max-w-md">
          <DialogHeader>
            <DialogTitle>Delete {key}?</DialogTitle>
            <DialogDescription>
              This permanently deletes the project and everything in it — issues, documents, notes, boards,
              releases, milestones and automations. It can&apos;t be undone.
            </DialogDescription>
          </DialogHeader>
          <form className="space-y-3" onSubmit={(e) => { e.preventDefault(); remove(); }}>
            <div className="space-y-1.5">
              <Label htmlFor="project-confirm">
                Type <span className="font-mono font-semibold">{project.name}</span> to confirm
              </Label>
              <Input id="project-confirm" value={confirmText} onChange={(e) => setConfirmText(e.target.value)}
                autoComplete="off" autoFocus />
            </div>
            {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
            <DialogFooter>
              <Button type="button" variant="outline" onClick={() => setDeleteOpen(false)} disabled={busy}>Cancel</Button>
              <Button type="submit" variant="destructive" disabled={busy || confirmText !== project.name}>
                {busy && <Loader2 className="mr-2 h-4 w-4 animate-spin" />}
                Delete project
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>
    </div>
  );
}
