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

  async function handleAdd() {
    const username = newUsername.trim();
    if (!username) return;
    setAdding(true);
    setActionError(null);
    try {
      await apiFetch(`/workspaces/${slug}/members`, {
        method: 'POST',
        body: JSON.stringify({ username, role: newRole }),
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
    <div className="container mx-auto px-4 py-8 max-w-4xl space-y-6">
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

      {/* Role → permissions matrix */}
      <RolePermissionsMatrix slug={slug} />

      {/* Add member */}
      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2 text-base">
            <UserPlus className="h-4 w-4" /> Add a member
          </CardTitle>
          <CardDescription>Add an existing user by username and assign a role.</CardDescription>
        </CardHeader>
        <CardContent>
          <div className="flex flex-col sm:flex-row gap-2">
            <Input
              placeholder="username"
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

      <ProjectAccessDialog
        slug={slug}
        username={manageUser}
        onClose={() => setManageUser(null)}
      />
    </div>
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

function RolePermissionsMatrix({ slug }: { slug: string }) {
  const { data, loading, error } = useApi<RolesResponse>(`/workspaces/${slug}/roles`);

  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2 text-base">
          <ShieldCheck className="h-4 w-4" /> Role permissions
        </CardTitle>
        <CardDescription>
          What each role can do per resource — R(ead) · C(reate) · U(pdate) · D(elete).
          The key difference: customers can create &amp; edit but never delete.
        </CardDescription>
      </CardHeader>
      <CardContent>
        {loading ? (
          <div className="py-8 flex justify-center">
            <Loader2 className="h-6 w-6 animate-spin text-muted-foreground" />
          </div>
        ) : error || !data ? (
          <p className="text-sm text-red-600 py-2">{error || 'Failed to load role permissions'}</p>
        ) : (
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
                    {data.roles.map((r) => {
                      const allowed = new Set(r.permissions[res] || []);
                      return (
                        <td key={r.role} className="py-2 px-3">
                          <div className="flex gap-1">
                            {data.actions.map((act) => {
                              const on = allowed.has(act);
                              return (
                                <span
                                  key={act}
                                  title={`${act}${on ? '' : ' (not allowed)'}`}
                                  className={`inline-flex h-5 w-5 items-center justify-center rounded text-[10px] font-semibold ${
                                    on
                                      ? 'bg-emerald-100 text-emerald-700 dark:bg-emerald-950 dark:text-emerald-300'
                                      : 'bg-muted text-muted-foreground/40'
                                  }`}
                                >
                                  {ACTION_LABEL[act] ?? act[0].toUpperCase()}
                                </span>
                              );
                            })}
                          </div>
                        </td>
                      );
                    })}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </CardContent>
    </Card>
  );
}
