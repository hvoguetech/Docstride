'use client';

// Shared "add a user to a project" dialog, used from the workspace Team tab and the
// Dashboard's project list. Two modes:
//   • member-first (no fixedProject): pick a member, then a project they lack.
//   • project-fixed (fixedProject set): the project is chosen; just pick the member.
// Autosuggests over the workspace's members (passed in, or fetched from
// /workspaces/{slug}/members when omitted). Grants via the per-member projects endpoint
// — no new backend. Access grants are owner/admin-gated server-side; a caller without
// permission sees the API error surfaced inline.

import { useEffect, useState } from 'react';
import { apiFetch } from '@/lib/use-api';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select';
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogDescription,
} from '@/components/ui/dialog';
import { FolderPlus, Loader2, Bot, Users } from 'lucide-react';

export interface WsMember {
  username: string;
  role: string;
  email?: string | null;
  user_type?: string | null;
}

interface MemberProject {
  repository_id: string;
  name: string;
  owner?: string | null;
  assigned: boolean;
}

// Roles confined to assigned projects (mirrors CONFINED_ROLES in core/access.py).
const CONFINED_ROLES = new Set(['user', 'customer']);

function MemberAutosuggest({
  members,
  onSelect,
}: {
  members: WsMember[];
  onSelect: (username: string) => void;
}) {
  const [q, setQ] = useState('');
  const s = q.trim().toLowerCase();
  const matches = members
    .filter((m) => !s || m.username.toLowerCase().includes(s) || (m.email || '').toLowerCase().includes(s))
    .slice(0, 8);
  return (
    <div className="space-y-2">
      <Input
        autoFocus
        placeholder="Search workspace members…"
        value={q}
        onChange={(e) => setQ(e.target.value)}
      />
      {matches.length > 0 ? (
        <div className="max-h-56 divide-y divide-border overflow-auto rounded-md border border-border">
          {matches.map((m) => (
            <button
              type="button"
              key={m.username}
              onClick={() => onSelect(m.username)}
              className="flex w-full items-center gap-2 px-3 py-2 text-left text-sm hover:bg-muted"
            >
              <div className="flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-muted">
                {m.user_type === 'agent' ? <Bot className="h-3 w-3" /> : <Users className="h-3 w-3" />}
              </div>
              <span className="font-medium">{m.username}</span>
              {m.email && <span className="truncate text-xs text-muted-foreground">{m.email}</span>}
              <span className="ml-auto text-[10px] uppercase tracking-wide text-muted-foreground">
                {m.role}
              </span>
            </button>
          ))}
        </div>
      ) : (
        <p className="text-xs text-muted-foreground">
          {members.length === 0 ? 'No workspace members found.' : `No members match “${q}”.`}
        </p>
      )}
    </div>
  );
}

export function AddToProjectDialog({
  slug,
  open,
  onClose,
  onGranted,
  members: membersProp,
  fixedProject,
}: {
  slug: string;
  open: boolean;
  onClose: () => void;
  onGranted?: (username: string) => void;
  /** Provide the workspace members to autosuggest; if omitted they're fetched. */
  members?: WsMember[];
  /** Project-fixed mode: skip project selection and grant to this repo. */
  fixedProject?: { repository_id: string; name: string };
}) {
  const [members, setMembers] = useState<WsMember[]>(membersProp ?? []);
  const [selectedUser, setSelectedUser] = useState<string | null>(null);
  const [projects, setProjects] = useState<MemberProject[]>([]);
  const [loadingProjects, setLoadingProjects] = useState(false);
  const [repoId, setRepoId] = useState<string>('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Reset on open; fetch members when the caller didn't supply them.
  useEffect(() => {
    if (!open) return;
    setSelectedUser(null);
    setProjects([]);
    setRepoId('');
    setError(null);
    setBusy(false);
    if (membersProp) {
      setMembers(membersProp);
      return;
    }
    let cancelled = false;
    apiFetch<WsMember[]>(`/workspaces/${slug}/members`)
      .then((ms) => { if (!cancelled) setMembers(ms); })
      .catch(() => { if (!cancelled) setMembers([]); });
    return () => { cancelled = true; };
  }, [open, slug, membersProp]);

  // When a member is picked, load their projects — to choose one (member-first) or to
  // check whether they already have the fixed project.
  useEffect(() => {
    if (!selectedUser) {
      setProjects([]);
      return;
    }
    let cancelled = false;
    setLoadingProjects(true);
    setError(null);
    if (!fixedProject) setRepoId('');
    apiFetch<MemberProject[]>(`/workspaces/${slug}/members/${selectedUser}/projects`)
      .then((ps) => { if (!cancelled) setProjects(ps); })
      .catch((e: any) => { if (!cancelled) setError(e.message || 'Failed to load projects'); })
      .finally(() => { if (!cancelled) setLoadingProjects(false); });
    return () => { cancelled = true; };
  }, [selectedUser, slug, fixedProject]);

  const selectedMember = members.find((m) => m.username === selectedUser);
  const fullAccess = !!selectedMember && !CONFINED_ROLES.has(selectedMember.role);
  const unassigned = projects.filter((p) => !p.assigned);
  const fixedAlreadyAssigned =
    !!fixedProject &&
    projects.some((p) => p.repository_id === fixedProject.repository_id && p.assigned);

  const canGrant =
    !!selectedUser &&
    !fullAccess &&
    !loadingProjects &&
    (fixedProject ? !fixedAlreadyAssigned : !!repoId);

  async function grant() {
    const rid = fixedProject?.repository_id ?? repoId;
    if (!selectedUser || !rid) return;
    setBusy(true);
    setError(null);
    try {
      await apiFetch(`/workspaces/${slug}/members/${selectedUser}/projects`, {
        method: 'POST',
        body: JSON.stringify({ repository_id: rid }),
      });
      onGranted?.(selectedUser);
      onClose();
    } catch (e: any) {
      setError(e.message || 'Failed to grant access');
    } finally {
      setBusy(false);
    }
  }

  return (
    <Dialog open={open} onOpenChange={(o) => !o && onClose()}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2">
            <FolderPlus className="h-4 w-4" />
            {fixedProject ? `Add a user to ${fixedProject.name}` : 'Add user to a project'}
          </DialogTitle>
          <DialogDescription>
            {fixedProject
              ? 'Pick a workspace member to grant access to this project.'
              : 'Pick a workspace member, then a project to grant them access to.'}
          </DialogDescription>
        </DialogHeader>

        <div className="space-y-4">
          <div className="space-y-1.5">
            <label className="text-xs font-medium text-muted-foreground">Member</label>
            {!selectedUser ? (
              <MemberAutosuggest members={members} onSelect={setSelectedUser} />
            ) : (
              <div className="flex items-center justify-between rounded-md border px-3 py-2">
                <span className="text-sm font-medium">{selectedUser}</span>
                <Button
                  variant="ghost"
                  size="sm"
                  className="h-7 text-xs"
                  onClick={() => setSelectedUser(null)}
                >
                  Change
                </Button>
              </div>
            )}
          </div>

          {selectedUser && (
            <div className="space-y-1.5">
              {!fixedProject && (
                <label className="text-xs font-medium text-muted-foreground">Project</label>
              )}
              {loadingProjects ? (
                <div className="flex justify-center py-3">
                  <Loader2 className="h-5 w-5 animate-spin text-muted-foreground" />
                </div>
              ) : fullAccess ? (
                <p className="text-sm text-muted-foreground">
                  This member&apos;s role ({selectedMember?.role}) already grants access to all projects.
                </p>
              ) : fixedProject ? (
                fixedAlreadyAssigned ? (
                  <p className="text-sm text-muted-foreground">
                    Already has access to {fixedProject.name}.
                  </p>
                ) : (
                  <p className="text-sm text-muted-foreground">
                    Grant <span className="font-medium">{selectedUser}</span> access to{' '}
                    <span className="font-medium">{fixedProject.name}</span>.
                  </p>
                )
              ) : projects.length === 0 ? (
                <p className="text-sm text-muted-foreground">No projects in this workspace yet.</p>
              ) : unassigned.length === 0 ? (
                <p className="text-sm text-muted-foreground">Already has access to every project.</p>
              ) : (
                <Select value={repoId} onValueChange={setRepoId}>
                  <SelectTrigger>
                    <SelectValue placeholder="Choose a project" />
                  </SelectTrigger>
                  <SelectContent>
                    {unassigned.map((p) => (
                      <SelectItem key={p.repository_id} value={p.repository_id}>
                        {p.name}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              )}
            </div>
          )}

          {error && <p className="text-sm text-destructive">{error}</p>}

          <div className="flex justify-end gap-2">
            <Button variant="ghost" size="sm" onClick={onClose} disabled={busy}>
              Cancel
            </Button>
            <Button size="sm" onClick={grant} disabled={busy || !canGrant}>
              {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : 'Grant access'}
            </Button>
          </div>
        </div>
      </DialogContent>
    </Dialog>
  );
}

export default AddToProjectDialog;
