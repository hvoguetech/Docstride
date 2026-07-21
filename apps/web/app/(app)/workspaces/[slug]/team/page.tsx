'use client';

import { useState, useEffect } from 'react';
import { useParams } from 'next/navigation';
import Link from 'next/link';
import { apiFetch, useApi } from '@/lib/use-api';
import { useCurrentUser } from '@/lib/use-current-user';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Badge } from '@/components/ui/badge';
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
import { Checkbox } from '@/components/ui/checkbox';
import {
  Users,
  UserPlus,
  Trash2,
  Loader2,
  ShieldCheck,
  Pencil,
  Eye,
  ArrowLeft,
  Bot,
  FolderOpen,
  FolderPlus,
  KeyRound,
  Copy,
  Check,
  AlertCircle,
} from 'lucide-react';

interface Member {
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

interface RolesResponse {
  roles: { role: string; permissions: Record<string, string[]> }[];
  resources: string[];
  actions: string[];
  invariants?: Record<string, Record<string, string[]>>;
  is_owner?: boolean;
}

// Short labels for the action columns in the permissions matrix.
const ACTION_LABEL: Record<string, string> = {
  read: 'R',
  create: 'C',
  update: 'U',
  delete: 'D',
};

// Team-assignable roles. Mirrors VALID_ROLES in apps/api/app/api/members.py.
const ROLES = [
  {
    value: 'admin',
    label: 'Admin',
    description: 'Full management — content, members & workspace settings.',
    icon: ShieldCheck,
    className: 'bg-violet-50 text-violet-700 border-violet-200 dark:bg-violet-950 dark:text-violet-300',
  },
  {
    value: 'user',
    label: 'User',
    description: 'Create, edit and delete content.',
    icon: Pencil,
    className: 'bg-blue-50 text-blue-700 border-blue-200 dark:bg-blue-950 dark:text-blue-300',
  },
  {
    value: 'customer',
    label: 'Customer',
    description: 'Create and edit content, but cannot delete anything.',
    icon: Eye,
    className: 'bg-amber-50 text-amber-700 border-amber-200 dark:bg-amber-950 dark:text-amber-300',
  },
] as const;

const ROLE_META: Record<string, (typeof ROLES)[number]> = Object.fromEntries(
  ROLES.map((r) => [r.value, r]),
);

function RoleBadge({ role }: { role: string }) {
  const meta = ROLE_META[role];
  if (!meta) {
    // Structural roles (owner / agent) that aren't team-assignable still render.
    return (
      <Badge variant="outline" className="text-xs capitalize">
        {role}
      </Badge>
    );
  }
  const Icon = meta.icon;
  return (
    <Badge variant="outline" className={`text-xs ${meta.className}`}>
      <Icon className="h-3 w-3 mr-1" />
      {meta.label}
    </Badge>
  );
}

export default function TeamPage() {
  const params = useParams();
  const slug = params.slug as string;
  const { user: currentUser } = useCurrentUser();

  const { data: members, loading, error, refetch } = useApi<Member[]>(`/workspaces/${slug}/members`);

  const [newUsername, setNewUsername] = useState('');
  const [newRole, setNewRole] = useState<string>('user');
  const [adding, setAdding] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);
  const [busyUser, setBusyUser] = useState<string | null>(null);
  const [manageUser, setManageUser] = useState<string | null>(null);
  const [showCreateAgent, setShowCreateAgent] = useState(false);
  const [showAddToProject, setShowAddToProject] = useState(false);
  // A freshly minted/rotated agent key to reveal once (never re-fetchable).
  const [revealKey, setRevealKey] = useState<{ username: string; api_key: string } | null>(null);
  // Per-member granted project names (confined members only; full-access roles see all).
  const [memberProjects, setMemberProjects] = useState<Record<string, string[]>>({});

  // Load each confined member's granted projects so the list shows what they already
  // have access to. Full-access roles (owner/admin/agent) implicitly see every project.
  useEffect(() => {
    if (!members || members.length === 0) return;
    let cancelled = false;
    const confined = members.filter((m) => CONFINED_ROLES.has(m.role));
    Promise.all(
      confined.map((m) =>
        apiFetch<MemberProject[]>(`/workspaces/${slug}/members/${m.username}/projects`)
          .then((ps) => [m.username, ps.filter((p) => p.assigned).map((p) => p.name)] as const)
          .catch(() => [m.username, [] as string[]] as const),
      ),
    ).then((entries) => { if (!cancelled) setMemberProjects(Object.fromEntries(entries)); });
    return () => { cancelled = true; };
  }, [members, slug]);

  async function refreshMemberProjects(username: string) {
    try {
      const ps = await apiFetch<MemberProject[]>(`/workspaces/${slug}/members/${username}/projects`);
      setMemberProjects((prev) => ({
        ...prev,
        [username]: ps.filter((p) => p.assigned).map((p) => p.name),
      }));
    } catch {
      /* leave prior value */
    }
  }

  async function handleAdd() {
    const value = newUsername.trim();
    if (!value) return;
    setAdding(true);
    setActionError(null);
    try {
      // One box accepts a username OR an email; send whichever it looks like.
      const identifier = value.includes('@') ? { email: value } : { username: value };
      await apiFetch(`/workspaces/${slug}/members`, {
        method: 'POST',
        body: JSON.stringify({ ...identifier, role: newRole }),
      });
      setNewUsername('');
      setNewRole('user');
      await refetch();
    } catch (e: any) {
      setActionError(e.message || 'Failed to add member');
    } finally {
      setAdding(false);
    }
  }

  async function handleRoleChange(username: string, role: string) {
    setBusyUser(username);
    setActionError(null);
    try {
      await apiFetch(`/workspaces/${slug}/members/${username}`, {
        method: 'PATCH',
        body: JSON.stringify({ role }),
      });
      await refetch();
    } catch (e: any) {
      setActionError(e.message || 'Failed to update role');
    } finally {
      setBusyUser(null);
    }
  }

  async function handleRotateKey(username: string) {
    if (!confirm(`Rotate the API key for ${username}? Its current key stops working immediately.`)) return;
    setBusyUser(username);
    setActionError(null);
    try {
      const res = await apiFetch<{ username: string; api_key: string }>(
        `/workspaces/${slug}/members/agents/${username}/rotate-key`,
        { method: 'POST' },
      );
      setRevealKey({ username: res.username, api_key: res.api_key });
    } catch (e: any) {
      setActionError(e.message || 'Failed to rotate key');
    } finally {
      setBusyUser(null);
    }
  }

  async function handleRemove(username: string) {
    if (!confirm(`Remove ${username} from this team?`)) return;
    setBusyUser(username);
    setActionError(null);
    try {
      await apiFetch(`/workspaces/${slug}/members/${username}`, { method: 'DELETE' });
      await refetch();
    } catch (e: any) {
      setActionError(e.message || 'Failed to remove member');
    } finally {
      setBusyUser(null);
    }
  }

  const list = members ?? [];

  return (
    <div className="container mx-auto px-4 py-8 max-w-6xl space-y-6">
      {/* Header */}
      <div>
        <Button variant="ghost" size="sm" className="mb-2 -ml-2" asChild>
          <Link href={`/workspaces/${slug}`}>
            <ArrowLeft className="h-4 w-4 mr-1" /> Back to workspace
          </Link>
        </Button>
        <div className="flex items-center gap-3">
          <Users className="h-7 w-7 text-primary" />
          <div>
            <h1 className="text-2xl font-bold">Team</h1>
            <p className="text-sm text-muted-foreground">
              Manage who can access <span className="font-medium">{slug}</span> and what they can do.
            </p>
          </div>
        </div>
      </div>

      {/* Role legend */}
      <div className="grid gap-3 sm:grid-cols-3">
        {ROLES.map((r) => {
          const Icon = r.icon;
          return (
            <Card key={r.value} className="p-3">
              <div className="flex items-center gap-2 font-medium text-sm">
                <Icon className="h-4 w-4" />
                {r.label}
              </div>
              <p className="text-xs text-muted-foreground mt-1">{r.description}</p>
            </Card>
          );
        })}
      </div>

      {/* Actions sidebar + members list, side by side to use the width */}
      <div className="grid gap-6 lg:grid-cols-3">
        <div className="space-y-6 lg:col-span-1">
      {/* Add member */}
      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2 text-base">
            <UserPlus className="h-4 w-4" /> Add a member
          </CardTitle>
          <CardDescription>Add an existing user by username or email and assign a role.</CardDescription>
        </CardHeader>
        <CardContent>
          <div className="flex flex-col sm:flex-row gap-2">
            <Input
              placeholder="username or email"
              value={newUsername}
              onChange={(e) => setNewUsername(e.target.value)}
              onKeyDown={(e) => e.key === 'Enter' && handleAdd()}
              className="sm:flex-1"
            />
            <Select value={newRole} onValueChange={setNewRole}>
              <SelectTrigger className="sm:w-40">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                {ROLES.map((r) => (
                  <SelectItem key={r.value} value={r.value}>
                    {r.label}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
            <Button onClick={handleAdd} disabled={adding || !newUsername.trim()}>
              {adding ? <Loader2 className="h-4 w-4 animate-spin" /> : 'Add'}
            </Button>
          </div>
          {actionError && <p className="text-sm text-red-600 mt-3">{actionError}</p>}
        </CardContent>
      </Card>

      {/* Project access + agents */}
      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2 text-base">
            <FolderOpen className="h-4 w-4" /> Project access
          </CardTitle>
          <CardDescription>Grant a member access to a specific project, or add an agent.</CardDescription>
        </CardHeader>
        <CardContent className="space-y-2">
          <Button className="w-full" onClick={() => setShowAddToProject(true)}>
            <FolderPlus className="h-4 w-4 mr-1" /> Add user to a project
          </Button>
          <Button variant="outline" className="w-full" onClick={() => setShowCreateAgent(true)}>
            <Bot className="h-4 w-4 mr-1" /> Create agent
          </Button>
        </CardContent>
      </Card>
        </div>

        {/* Members — main column */}
        <div className="lg:col-span-2">
      {/* Members list */}
      <Card>
        <CardHeader>
          <div className="flex items-center justify-between">
            <CardTitle className="flex items-center gap-2 text-base">
              <Users className="h-4 w-4" /> Members
            </CardTitle>
            <Badge variant="secondary">{list.length}</Badge>
          </div>
        </CardHeader>
        <CardContent>
          {loading ? (
            <div className="py-10 flex justify-center">
              <Loader2 className="h-6 w-6 animate-spin text-muted-foreground" />
            </div>
          ) : error ? (
            <p className="text-sm text-red-600 py-4">{error}</p>
          ) : list.length === 0 ? (
            <p className="text-sm text-muted-foreground py-6 text-center">
              No members yet. Add someone above to get started.
            </p>
          ) : (
            <div className="divide-y">
              {list.map((m) => {
                const isSelf = currentUser?.username === m.username;
                const isAgent = m.user_type === 'agent';
                const assignable = ROLE_META[m.role] !== undefined;
                const busy = busyUser === m.username;
                return (
                  <div key={m.username} className="flex items-center gap-3 py-3">
                    <div className="h-9 w-9 rounded-full bg-muted flex items-center justify-center shrink-0">
                      {isAgent ? <Bot className="h-4 w-4" /> : <Users className="h-4 w-4" />}
                    </div>
                    <div className="flex-1 min-w-0">
                      <div className="flex items-center gap-2">
                        <span className="text-sm font-medium truncate">{m.username}</span>
                        {isSelf && <Badge variant="outline" className="text-[10px] px-1.5">you</Badge>}
                      </div>
                      {m.email && (
                        <p className="text-xs text-muted-foreground truncate">{m.email}</p>
                      )}
                      {/* Projects this member already has access to */}
                      {!CONFINED_ROLES.has(m.role) ? (
                        <Badge variant="outline" className="text-[10px] px-1.5 mt-1">
                          All projects
                        </Badge>
                      ) : (
                        <div className="flex flex-wrap items-center gap-1 mt-1">
                          {(memberProjects[m.username] ?? []).length === 0 ? (
                            <span className="text-[11px] text-muted-foreground">
                              No project access yet
                            </span>
                          ) : (
                            (memberProjects[m.username] ?? []).map((n) => (
                              <Badge key={n} variant="secondary" className="text-[10px] px-1.5">
                                {n}
                              </Badge>
                            ))
                          )}
                        </div>
                      )}
                    </div>

                    {busy ? (
                      <Loader2 className="h-4 w-4 animate-spin text-muted-foreground" />
                    ) : assignable ? (
                      <Select value={m.role} onValueChange={(v) => handleRoleChange(m.username, v)}>
                        <SelectTrigger className="w-36 h-8 text-xs">
                          <SelectValue />
                        </SelectTrigger>
                        <SelectContent>
                          {ROLES.map((r) => (
                            <SelectItem key={r.value} value={r.value}>
                              {r.label}
                            </SelectItem>
                          ))}
                        </SelectContent>
                      </Select>
                    ) : (
                      <RoleBadge role={m.role} />
                    )}

                    {CONFINED_ROLES.has(m.role) && (
                      <Button
                        variant="outline"
                        size="sm"
                        className="h-8 text-xs"
                        onClick={() => setManageUser(m.username)}
                        title="Manage which projects this member can access"
                      >
                        <FolderOpen className="h-3.5 w-3.5 mr-1" /> Projects
                      </Button>
                    )}

                    {isAgent && (
                      <Button
                        variant="ghost"
                        size="icon"
                        className="h-8 w-8 text-muted-foreground hover:text-foreground"
                        disabled={busy}
                        onClick={() => handleRotateKey(m.username)}
                        title="Rotate this agent's API key"
                      >
                        <KeyRound className="h-4 w-4" />
                      </Button>
                    )}

                    <Button
                      variant="ghost"
                      size="icon"
                      className="h-8 w-8 text-muted-foreground hover:text-red-600"
                      disabled={busy}
                      onClick={() => handleRemove(m.username)}
                      title="Remove member"
                    >
                      <Trash2 className="h-4 w-4" />
                    </Button>
                  </div>
                );
              })}
            </div>
          )}
        </CardContent>
      </Card>
        </div>
      </div>

      {/* Role → permissions matrix (full width) */}
      <RolePermissionsMatrix slug={slug} />

      <AddToProjectDialog
        slug={slug}
        members={list}
        open={showAddToProject}
        onClose={() => setShowAddToProject(false)}
        onGranted={(u) => refreshMemberProjects(u)}
      />

      <ProjectAccessDialog
        slug={slug}
        username={manageUser}
        onClose={() => {
          const u = manageUser;
          setManageUser(null);
          if (u) refreshMemberProjects(u);
        }}
      />

      <CreateAgentDialog
        slug={slug}
        open={showCreateAgent}
        onClose={() => setShowCreateAgent(false)}
        onCreated={() => refetch()}
      />

      <KeyRevealDialog
        title={revealKey ? `New key — ${revealKey.username}` : ''}
        value={revealKey?.api_key ?? null}
        onClose={() => setRevealKey(null)}
      />
    </div>
  );
}

// One-time reveal of a secret key with copy-to-clipboard. The full key is only ever
// available at creation/rotation — afterwards the API returns just a masked hint.
function ApiKeyReveal({ value }: { value: string }) {
  const [copied, setCopied] = useState(false);
  return (
    <div className="space-y-2">
      <div className="flex items-center gap-2 rounded-md border border-amber-300 bg-amber-50 px-3 py-2 text-xs text-amber-800 dark:border-amber-800 dark:bg-amber-950 dark:text-amber-200">
        <AlertCircle className="h-4 w-4 shrink-0" />
        Copy this key now — you won&apos;t be able to see it again.
      </div>
      <div className="flex items-center gap-2">
        <Input
          readOnly
          value={value}
          className="font-mono text-xs"
          onFocus={(e) => e.currentTarget.select()}
        />
        <Button
          variant="outline"
          size="sm"
          onClick={() => {
            navigator.clipboard.writeText(value);
            setCopied(true);
          }}
        >
          {copied ? <><Check className="h-4 w-4 mr-1" /> Copied</> : <><Copy className="h-4 w-4 mr-1" /> Copy</>}
        </Button>
      </div>
      <p className="text-xs text-muted-foreground">
        Use it as <code className="font-mono">CLAUDE_TRACE_TOKEN</code> (telemetry hooks) or{' '}
        <code className="font-mono">GPM_API_KEY</code> (MCP server).
      </p>
    </div>
  );
}

function KeyRevealDialog({
  title,
  value,
  onClose,
}: {
  title: string;
  value: string | null;
  onClose: () => void;
}) {
  return (
    <Dialog open={!!value} onOpenChange={(o) => !o && onClose()}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{title}</DialogTitle>
          <DialogDescription>The previous key (if any) no longer works.</DialogDescription>
        </DialogHeader>
        {value && <ApiKeyReveal value={value} />}
      </DialogContent>
    </Dialog>
  );
}

function CreateAgentDialog({
  slug,
  open,
  onClose,
  onCreated,
}: {
  slug: string;
  open: boolean;
  onClose: () => void;
  onCreated: () => void;
}) {
  const [name, setName] = useState('');
  const [model, setModel] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [created, setCreated] = useState<{ username: string; api_key: string } | null>(null);

  // Reset all state each time the dialog is (re)opened.
  useEffect(() => {
    if (open) {
      setName('');
      setModel('');
      setError(null);
      setCreated(null);
      setBusy(false);
    }
  }, [open]);

  async function submit() {
    const trimmed = name.trim();
    if (!trimmed) return;
    setBusy(true);
    setError(null);
    try {
      const res = await apiFetch<{ username: string; email: string; api_key: string }>(
        `/workspaces/${slug}/members/agents`,
        {
          method: 'POST',
          body: JSON.stringify({ name: trimmed, model: model.trim() || undefined }),
        },
      );
      setCreated({ username: res.username, api_key: res.api_key });
      onCreated();
    } catch (e: any) {
      setError(e.message || 'Failed to create agent');
    } finally {
      setBusy(false);
    }
  }

  return (
    <Dialog open={open} onOpenChange={(o) => !o && onClose()}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2">
            <Bot className="h-4 w-4" /> Create agent
          </DialogTitle>
          <DialogDescription>
            Creates a dedicated agent identity in this workspace and mints its API key.
            Its runs are attributed to the agent and appear in Fleet.
          </DialogDescription>
        </DialogHeader>

        {created ? (
          <div className="space-y-3">
            <p className="text-sm">
              Agent <span className="font-medium">{created.username}</span> created.
            </p>
            <ApiKeyReveal value={created.api_key} />
            <div className="flex justify-end">
              <Button size="sm" onClick={onClose}>Done</Button>
            </div>
          </div>
        ) : (
          <div className="space-y-3">
            <div className="space-y-1.5">
              <label className="text-xs font-medium text-muted-foreground">Name</label>
              <Input
                placeholder="e.g. Claude Telemetry"
                value={name}
                onChange={(e) => setName(e.target.value)}
                onKeyDown={(e) => e.key === 'Enter' && submit()}
              />
            </div>
            <div className="space-y-1.5">
              <label className="text-xs font-medium text-muted-foreground">
                Model <span className="font-normal">(optional)</span>
              </label>
              <Input
                placeholder="e.g. claude-opus-4-8"
                value={model}
                onChange={(e) => setModel(e.target.value)}
                onKeyDown={(e) => e.key === 'Enter' && submit()}
              />
            </div>
            {error && <p className="text-sm text-red-600">{error}</p>}
            <div className="flex justify-end gap-2">
              <Button variant="ghost" size="sm" onClick={onClose} disabled={busy}>
                Cancel
              </Button>
              <Button size="sm" onClick={submit} disabled={busy || !name.trim()}>
                {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : 'Create'}
              </Button>
            </div>
          </div>
        )}
      </DialogContent>
    </Dialog>
  );
}

function ProjectAccessDialog({
  slug,
  username,
  onClose,
}: {
  slug: string;
  username: string | null;
  onClose: () => void;
}) {
  const [projects, setProjects] = useState<MemberProject[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);

  // (Re)load the project list whenever the dialog opens for a member.
  useEffect(() => {
    if (!username) {
      setProjects([]);
      setError(null);
      return;
    }
    let cancelled = false;
    setLoading(true);
    setError(null);
    apiFetch<MemberProject[]>(`/workspaces/${slug}/members/${username}/projects`)
      .then((data) => { if (!cancelled) setProjects(data); })
      .catch((e: any) => { if (!cancelled) setError(e.message || 'Failed to load projects'); })
      .finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; };
  }, [slug, username]);

  async function toggle(p: MemberProject) {
    if (!username) return;
    setBusyId(p.repository_id);
    setError(null);
    try {
      if (p.assigned) {
        await apiFetch(`/workspaces/${slug}/members/${username}/projects/${p.repository_id}`, {
          method: 'DELETE',
        });
      } else {
        await apiFetch(`/workspaces/${slug}/members/${username}/projects`, {
          method: 'POST',
          body: JSON.stringify({ repository_id: p.repository_id }),
        });
      }
      setProjects((prev) =>
        prev.map((x) =>
          x.repository_id === p.repository_id ? { ...x, assigned: !x.assigned } : x,
        ),
      );
    } catch (e: any) {
      setError(e.message || 'Failed to update access');
    } finally {
      setBusyId(null);
    }
  }

  return (
    <Dialog open={!!username} onOpenChange={(o) => !o && onClose()}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Project access — {username}</DialogTitle>
          <DialogDescription>
            Choose which projects this member can access. They can only open projects
            checked here (plus any they create themselves).
          </DialogDescription>
        </DialogHeader>

        {loading ? (
          <div className="py-8 flex justify-center">
            <Loader2 className="h-6 w-6 animate-spin text-muted-foreground" />
          </div>
        ) : error ? (
          <p className="text-sm text-red-600 py-2">{error}</p>
        ) : projects.length === 0 ? (
          <p className="text-sm text-muted-foreground py-6 text-center">
            No projects in this workspace yet.
          </p>
        ) : (
          <div className="max-h-80 overflow-y-auto divide-y">
            {projects.map((p) => (
              <label
                key={p.repository_id}
                className="flex items-center gap-3 py-2.5 cursor-pointer"
              >
                <Checkbox
                  checked={p.assigned}
                  disabled={busyId === p.repository_id}
                  onCheckedChange={() => toggle(p)}
                />
                <FolderOpen className="h-4 w-4 text-muted-foreground shrink-0" />
                <div className="flex-1 min-w-0">
                  <span className="text-sm font-medium truncate">{p.name}</span>
                  {p.owner && (
                    <span className="text-xs text-muted-foreground ml-2">{p.owner}</span>
                  )}
                </div>
                {busyId === p.repository_id && (
                  <Loader2 className="h-4 w-4 animate-spin text-muted-foreground" />
                )}
              </label>
            ))}
          </div>
        )}
      </DialogContent>
    </Dialog>
  );
}

// Type-ahead over existing workspace members (the "autosuggest users already part of
// the workspace" for the add-to-project flow). Renders a filtered, clickable list
// inline (robust inside a dialog — no floating popover positioning).
function MemberAutosuggest({
  members,
  onSelect,
}: {
  members: Member[];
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
        <div className="max-h-56 divide-y overflow-auto rounded-md border">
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
              <span className="ml-auto"><RoleBadge role={m.role} /></span>
            </button>
          ))}
        </div>
      ) : (
        <p className="text-xs text-muted-foreground">No workspace members match “{q}”.</p>
      )}
    </div>
  );
}

// Project-first-ish CTA: pick a workspace member (autosuggested), then a project they
// don't yet have, and grant access. Reuses the per-member projects endpoint (which
// returns every workspace project with an `assigned` flag) so no new backend is needed.
function AddToProjectDialog({
  slug,
  members,
  open,
  onClose,
  onGranted,
}: {
  slug: string;
  members: Member[];
  open: boolean;
  onClose: () => void;
  onGranted: (username: string) => void;
}) {
  const [selectedUser, setSelectedUser] = useState<string | null>(null);
  const [projects, setProjects] = useState<MemberProject[]>([]);
  const [loadingProjects, setLoadingProjects] = useState(false);
  const [repoId, setRepoId] = useState<string>('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (open) {
      setSelectedUser(null);
      setProjects([]);
      setRepoId('');
      setError(null);
      setBusy(false);
    }
  }, [open]);

  useEffect(() => {
    if (!selectedUser) {
      setProjects([]);
      return;
    }
    let cancelled = false;
    setLoadingProjects(true);
    setError(null);
    setRepoId('');
    apiFetch<MemberProject[]>(`/workspaces/${slug}/members/${selectedUser}/projects`)
      .then((ps) => { if (!cancelled) setProjects(ps); })
      .catch((e: any) => { if (!cancelled) setError(e.message || 'Failed to load projects'); })
      .finally(() => { if (!cancelled) setLoadingProjects(false); });
    return () => { cancelled = true; };
  }, [selectedUser, slug]);

  const selectedMember = members.find((m) => m.username === selectedUser);
  const fullAccess = !!selectedMember && !CONFINED_ROLES.has(selectedMember.role);
  const unassigned = projects.filter((p) => !p.assigned);

  async function grant() {
    if (!selectedUser || !repoId) return;
    setBusy(true);
    setError(null);
    try {
      await apiFetch(`/workspaces/${slug}/members/${selectedUser}/projects`, {
        method: 'POST',
        body: JSON.stringify({ repository_id: repoId }),
      });
      onGranted(selectedUser);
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
            <FolderPlus className="h-4 w-4" /> Add user to a project
          </DialogTitle>
          <DialogDescription>
            Pick a workspace member, then a project to grant them access to.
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
                <Button variant="ghost" size="sm" className="h-7 text-xs" onClick={() => setSelectedUser(null)}>
                  Change
                </Button>
              </div>
            )}
          </div>

          {selectedUser && (
            <div className="space-y-1.5">
              <label className="text-xs font-medium text-muted-foreground">Project</label>
              {loadingProjects ? (
                <div className="flex justify-center py-3">
                  <Loader2 className="h-5 w-5 animate-spin text-muted-foreground" />
                </div>
              ) : fullAccess ? (
                <p className="text-sm text-muted-foreground">
                  This member&apos;s role ({selectedMember?.role}) already grants access to all projects.
                </p>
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

          {error && <p className="text-sm text-red-600">{error}</p>}

          <div className="flex justify-end gap-2">
            <Button variant="ghost" size="sm" onClick={onClose} disabled={busy}>
              Cancel
            </Button>
            <Button size="sm" onClick={grant} disabled={busy || !selectedUser || !repoId}>
              {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : 'Grant access'}
            </Button>
          </div>
        </div>
      </DialogContent>
    </Dialog>
  );
}

// permissions shape kept in local edit state: {role: {resource: Set(actions)}}
type PermState = Record<string, Record<string, Set<string>>>;

function toPermState(roles: RolesResponse['roles']): PermState {
  const s: PermState = {};
  for (const r of roles) {
    s[r.role] = {};
    for (const [res, acts] of Object.entries(r.permissions)) {
      s[r.role][res] = new Set(acts);
    }
  }
  return s;
}

function RolePermissionsMatrix({ slug }: { slug: string }) {
  const { data, loading, error, refetch } = useApi<RolesResponse>(`/workspaces/${slug}/roles`);

  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState<PermState>({});
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);

  const isOwner = !!data?.is_owner;
  const invariants = data?.invariants || {};

  function isLocked(role: string, res: string, act: string): boolean {
    return (invariants[role]?.[res] || []).includes(act);
  }

  function startEdit() {
    if (!data) return;
    setDraft(toPermState(data.roles));
    setSaveError(null);
    setEditing(true);
  }

  function toggle(role: string, res: string, act: string) {
    if (isLocked(role, res, act)) return; // invariant cells can't be turned off
    setDraft((prev) => {
      const next: PermState = { ...prev, [role]: { ...prev[role] } };
      const set = new Set(next[role][res]);
      set.has(act) ? set.delete(act) : set.add(act);
      next[role][res] = set;
      return next;
    });
  }

  async function save() {
    setSaving(true);
    setSaveError(null);
    try {
      const roles: Record<string, Record<string, string[]>> = {};
      for (const [role, byRes] of Object.entries(draft)) {
        roles[role] = {};
        for (const [res, acts] of Object.entries(byRes)) {
          roles[role][res] = Array.from(acts);
        }
      }
      await apiFetch(`/workspaces/${slug}/roles`, { method: 'PUT', body: JSON.stringify({ roles }) });
      setEditing(false);
      await refetch();
    } catch (e: any) {
      setSaveError(e.message || 'Failed to save permissions');
    } finally {
      setSaving(false);
    }
  }

  // The matrix we render from: live data when viewing, draft when editing.
  const viewState: PermState | null = data ? (editing ? draft : toPermState(data.roles)) : null;

  return (
    <Card>
      <CardHeader>
        <div className="flex items-start justify-between gap-4">
          <div>
            <CardTitle className="flex items-center gap-2 text-base">
              <ShieldCheck className="h-4 w-4" /> Role permissions
            </CardTitle>
            <CardDescription>
              What each role can do per resource — R(ead) · C(reate) · U(pdate) · D(elete).
              {isOwner && ' As the owner, you can tailor these for this workspace.'}
            </CardDescription>
          </div>
          {isOwner && !loading && data && (
            editing ? (
              <div className="flex items-center gap-2 shrink-0">
                <Button variant="ghost" size="sm" onClick={() => setEditing(false)} disabled={saving}>
                  Cancel
                </Button>
                <Button size="sm" onClick={save} disabled={saving}>
                  {saving ? <Loader2 className="h-4 w-4 animate-spin" /> : 'Save'}
                </Button>
              </div>
            ) : (
              <Button variant="outline" size="sm" className="shrink-0" onClick={startEdit}>
                <Pencil className="h-3.5 w-3.5 mr-1" /> Edit
              </Button>
            )
          )}
        </div>
      </CardHeader>
      <CardContent>
        {loading ? (
          <div className="py-8 flex justify-center">
            <Loader2 className="h-6 w-6 animate-spin text-muted-foreground" />
          </div>
        ) : error || !data || !viewState ? (
          <p className="text-sm text-red-600 py-2">{error || 'Failed to load role permissions'}</p>
        ) : (
          <>
            {saveError && <p className="text-sm text-red-600 mb-3">{saveError}</p>}
            <div className="overflow-x-auto">
              <table className="w-full text-sm border-collapse">
                <thead>
                  <tr className="border-b">
                    <th className="text-left font-medium py-2 pr-4">Resource</th>
                    {data.roles.map((r) => (
                      <th key={r.role} className="text-left font-medium py-2 px-3 capitalize">
                        {r.role}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {data.resources.map((res) => (
                    <tr key={res} className="border-b last:border-0">
                      <td className="py-2 pr-4 font-medium capitalize text-muted-foreground">{res}</td>
                      {data.roles.map((r) => (
                        <td key={r.role} className="py-2 px-3">
                          <div className="flex gap-1">
                            {data.actions.map((act) => {
                              const on = viewState[r.role]?.[res]?.has(act) ?? false;
                              const locked = isLocked(r.role, res, act);
                              const base =
                                'inline-flex h-5 w-5 items-center justify-center rounded text-[10px] font-semibold';
                              const tone = on
                                ? 'bg-emerald-100 text-emerald-700 dark:bg-emerald-950 dark:text-emerald-300'
                                : 'bg-muted text-muted-foreground/40';
                              const label = ACTION_LABEL[act] ?? act[0].toUpperCase();

                              if (editing) {
                                return (
                                  <button
                                    key={act}
                                    type="button"
                                    onClick={() => toggle(r.role, res, act)}
                                    disabled={locked}
                                    title={
                                      locked
                                        ? `${act} (required — can't be removed)`
                                        : `Click to ${on ? 'disable' : 'enable'} ${act}`
                                    }
                                    className={`${base} ${tone} ${
                                      locked ? 'ring-1 ring-inset ring-emerald-400 cursor-not-allowed' : 'cursor-pointer hover:opacity-80'
                                    }`}
                                  >
                                    {label}
                                  </button>
                                );
                              }
                              return (
                                <span
                                  key={act}
                                  title={`${act}${on ? '' : ' (not allowed)'}`}
                                  className={`${base} ${tone}`}
                                >
                                  {label}
                                </span>
                              );
                            })}
                          </div>
                        </td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {editing && (
              <p className="text-xs text-muted-foreground mt-3">
                Cells with a green outline are required for the workspace to stay manageable and can&apos;t be removed.
                Changes apply only to <span className="font-medium">{slug}</span>.
              </p>
            )}
          </>
        )}
      </CardContent>
    </Card>
  );
}
