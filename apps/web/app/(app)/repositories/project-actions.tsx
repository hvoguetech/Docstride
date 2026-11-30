'use client';

/**
 * Rename / Delete for a project (repository) — the ⋯ menu on a Projects list row. Owner only: the
 * API refuses anyone else (403), and the list shows the menu only on your own projects.
 *
 * Rename changes the project's address (alice/old → alice/new), so old links stop working; the
 * dialog says so. Delete is permanent and takes everything in the project with it, so it asks you to
 * type the project's name first.
 */

import { useState } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { toast } from 'sonner';
import { MoreHorizontal, Pencil, Trash2, Loader2 } from 'lucide-react';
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
}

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
        <DropdownMenuContent align="end" className="w-44">
          <DropdownMenuItem className="cursor-pointer" onClick={openRename}>
            <Pencil className="mr-2 h-4 w-4" />
            Rename
          </DropdownMenuItem>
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
