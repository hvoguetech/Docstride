'use client';

// Workspace Access hub (atlas) — one place to see & edit who can reach what across the workspace:
// each person's role, their project access (members reach ALL projects via membership; a `customer`
// support client is confined to assigned projects), plus teams. Membership ⇒ project access, so the
// only per-project management here is for confined customers. Reads/writes the existing
// /workspaces/{slug}/members[...] + /teams endpoints; the backend enforces owner/admin gating.

import { useEffect, useState } from 'react';
import { useParams } from 'next/navigation';
import Link from 'next/link';
import { apiFetch, useApi } from '@/lib/use-api';
import { useCurrentUser } from '@/lib/use-current-user';
import { TeamsSection } from '../team/teams-section';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Badge } from '@/components/ui/badge';
import { Input } from '@/components/ui/input';
import { Checkbox } from '@/components/ui/checkbox';
import {
  Select, SelectContent, SelectItem, SelectTrigger, SelectValue,
} from '@/components/ui/select';
import {
  ShieldCheck, Pencil, Eye, Users, ArrowLeft, Loader2, Trash2, UserPlus,
  FolderOpen, Bot, ChevronDown, ChevronRight, KeyRound,
} from 'lucide-react';

interface Member { username: string; role: string; email?: string | null; user_type?: string | null; }
interface MemberProject { repository_id: string; name: string; owner?: string | null; assigned: boolean; }

// Roles that reach every project in the workspace (mirrors PROJECT_ACCESS_ROLES in core/access.py).
const PROJECT_ACCESS_ROLES = new Set(['owner', 'admin', 'agent', 'user']);

// Team-assignable roles (mirrors VALID_ROLES in apps/api/app/api/members.py + the Team page).
const ROLES = [
  { value: 'admin', label: 'Admin', icon: ShieldCheck, className: 'bg-violet-50 text-violet-700 border-violet-200 dark:bg-violet-950 dark:text-violet-300' },
  { value: 'user', label: 'User', icon: Pencil, className: 'bg-blue-50 text-blue-700 border-blue-200 dark:bg-blue-950 dark:text-blue-300' },
  { value: 'customer', label: 'Customer', icon: Eye, className: 'bg-amber-50 text-amber-700 border-amber-200 dark:bg-amber-950 dark:text-amber-300' },
] as const;
const ROLE_META: Record<string, (typeof ROLES)[number]> = Object.fromEntries(ROLES.map((r) => [r.value, r]));

function RoleBadge({ role }: { role: string }) {
  const meta = ROLE_META[role];
  if (!meta) return <Badge variant="outline" className="text-xs capitalize">{role}</Badge>;
  const Icon = meta.icon;
  return <Badge variant="outline" className={`text-xs ${meta.className}`}><Icon className="mr-1 h-3 w-3" />{meta.label}</Badge>;
}

export default function AccessPage() {
  const params = useParams();
  const slug = params.slug as string;
  const { user: currentUser } = useCurrentUser();
  const { data: members, loading, error, refetch } = useApi<Member[]>(`/workspaces/${slug}/members`);

  const list = members ?? [];
  const myRole = list.find((m) => m.username === currentUser?.username)?.role;
  const canManage = myRole === 'owner' || myRole === 'admin';

  const [busyUser, setBusyUser] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  // The customer whose per-project access is expanded for editing (null = none).
  const [expanded, setExpanded] = useState<string | null>(null);
  const [projects, setProjects] = useState<Record<string, MemberProject[]>>({});
  const [busyRepo, setBusyRepo] = useState<string | null>(null);
  const [newUser, setNewUser] = useState('');
  const [newRole, setNewRole] = useState('user');
  const [adding, setAdding] = useState(false);

  // Load assigned-project sets for confined (customer) members so the summary shows n / total.
  useEffect(() => {
    const confined = list.filter((m) => m.role === 'customer');
    if (confined.length === 0) return;
    let cancelled = false;
    Promise.all(
      confined.map((m) =>
        apiFetch<MemberProject[]>(`/workspaces/${slug}/members/${m.username}/projects`)
          .then((ps) => [m.username, ps] as const)
          .catch(() => [m.username, [] as MemberProject[]] as const),
      ),
    ).then((entries) => { if (!cancelled) setProjects((p) => ({ ...p, ...Object.fromEntries(entries) })); });
    return () => { cancelled = true; };
  }, [members, slug]);   // eslint-disable-line react-hooks/exhaustive-deps

  async function changeRole(username: string, role: string) {
    setBusyUser(username); setActionError(null);
    try {
      await apiFetch(`/workspaces/${slug}/members/${username}`, { method: 'PATCH', body: JSON.stringify({ role }) });
      await refetch();
    } catch (e: any) { setActionError(e?.message || 'Failed to update role'); }
    finally { setBusyUser(null); }
  }

  async function removeMember(username: string) {
    if (!confirm(`Remove ${username} from this workspace?`)) return;
    setBusyUser(username); setActionError(null);
    try {
      await apiFetch(`/workspaces/${slug}/members/${username}`, { method: 'DELETE' });
      await refetch();
    } catch (e: any) { setActionError(e?.message || 'Failed to remove member'); }
    finally { setBusyUser(null); }
  }

  async function addMember() {
    const value = newUser.trim();
    if (!value) return;
    setAdding(true); setActionError(null);
    try {
      const identifier = value.includes('@') ? { email: value } : { username: value };
      await apiFetch(`/workspaces/${slug}/members`, { method: 'POST', body: JSON.stringify({ ...identifier, role: newRole }) });
      setNewUser(''); setNewRole('user');
      await refetch();
    } catch (e: any) { setActionError(e?.message || 'Failed to add member'); }
    finally { setAdding(false); }
  }

  async function toggleProject(username: string, p: MemberProject) {
    setBusyRepo(p.repository_id); setActionError(null);
    try {
      if (p.assigned) {
        await apiFetch(`/workspaces/${slug}/members/${username}/projects/${p.repository_id}`, { method: 'DELETE' });
      } else {
        await apiFetch(`/workspaces/${slug}/members/${username}/projects`, { method: 'POST', body: JSON.stringify({ repository_id: p.repository_id }) });
      }
      setProjects((prev) => ({
        ...prev,
        [username]: (prev[username] || []).map((x) => (x.repository_id === p.repository_id ? { ...x, assigned: !x.assigned } : x)),
      }));
    } catch (e: any) { setActionError(e?.message || 'Failed to update project access'); }
    finally { setBusyRepo(null); }
  }

  async function expand(username: string) {
    if (expanded === username) { setExpanded(null); return; }
    setExpanded(username);
    if (!projects[username]) {
      try {
        const ps = await apiFetch<MemberProject[]>(`/workspaces/${slug}/members/${username}/projects`);
        setProjects((prev) => ({ ...prev, [username]: ps }));
      } catch { /* leave empty */ }
    }
  }

  const projectAccessLabel = (m: Member) => {
    if (PROJECT_ACCESS_ROLES.has(m.role)) return 'All projects';
    const ps = projects[m.username];
    if (!ps) return '…';
    const n = ps.filter((p) => p.assigned).length;
    return `${n} of ${ps.length} project${ps.length === 1 ? '' : 's'}`;
  };

  return (
    <div className="container mx-auto max-w-6xl space-y-6 px-4 py-8">
      <div>
        <Button variant="ghost" size="sm" className="-ml-2 mb-2" asChild>
          <Link href={`/workspaces/${slug}`}><ArrowLeft className="mr-1 h-4 w-4" /> Back to workspace</Link>
        </Button>
        <div className="flex items-center gap-3">
          <Users className="h-7 w-7 text-primary" />
          <div>
            <h1 className="text-2xl font-bold">Access</h1>
            <p className="text-sm text-muted-foreground">
              Who can reach what across <span className="font-medium">{slug}</span>. Members reach every project;
              customers are limited to assigned projects.
            </p>
          </div>
        </div>
      </div>

      {actionError && (
        <div className="rounded-md border border-destructive/40 bg-destructive/10 px-3 py-2 text-sm text-destructive">{actionError}</div>
      )}

      <Card>
        <CardHeader>
          <CardTitle className="text-lg">People</CardTitle>
          <CardDescription>Role and project access for everyone in this workspace.</CardDescription>
        </CardHeader>
        <CardContent className="space-y-3">
          {canManage && (
            <div className="flex flex-wrap items-end gap-2 rounded-md border bg-muted/20 p-3">
              <div className="flex-1 min-w-[200px]">
                <label className="mb-1 block text-xs font-medium text-muted-foreground">Add by username or email</label>
                <Input value={newUser} onChange={(e) => setNewUser(e.target.value)} placeholder="alice or alice@acme.com"
                  onKeyDown={(e) => { if (e.key === 'Enter') addMember(); }} />
              </div>
              <Select value={newRole} onValueChange={setNewRole}>
                <SelectTrigger className="w-36"><SelectValue /></SelectTrigger>
                <SelectContent>{ROLES.map((r) => <SelectItem key={r.value} value={r.value}>{r.label}</SelectItem>)}</SelectContent>
              </Select>
              <Button onClick={addMember} disabled={adding || !newUser.trim()} className="gap-1.5">
                {adding ? <Loader2 className="h-4 w-4 animate-spin" /> : <UserPlus className="h-4 w-4" />} Add
              </Button>
            </div>
          )}

          {loading ? (
            <div className="flex justify-center py-8"><Loader2 className="h-5 w-5 animate-spin text-muted-foreground" /></div>
          ) : error ? (
            <p className="py-6 text-center text-sm text-destructive">Couldn&apos;t load members.</p>
          ) : list.length === 0 ? (
            <p className="py-6 text-center text-sm text-muted-foreground">No members yet.</p>
          ) : (
            <div className="divide-y rounded-md border">
              {list.map((m) => {
                const isOwner = m.role === 'owner';
                const isSelf = m.username === currentUser?.username;
                const isAgent = m.user_type === 'agent';
                const isCustomer = m.role === 'customer';
                const editable = canManage && !isOwner && !isSelf && ROLE_META[m.role] !== undefined;
                return (
                  <div key={m.username}>
                    <div className="flex flex-wrap items-center gap-3 px-3 py-2.5">
                      <div className="flex min-w-[180px] flex-1 items-center gap-2">
                        {isAgent ? <Bot className="h-4 w-4 shrink-0 text-muted-foreground" /> : <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-muted text-[10px] font-semibold uppercase">{m.username.slice(0, 2)}</span>}
                        <div className="min-w-0">
                          <div className="truncate text-sm font-medium">@{m.username}{isSelf && <span className="ml-1 text-xs text-muted-foreground">(you)</span>}</div>
                          {m.email && <div className="truncate text-xs text-muted-foreground">{m.email}</div>}
                        </div>
                      </div>

                      <div className="w-40">
                        {editable ? (
                          <Select value={m.role} onValueChange={(r) => changeRole(m.username, r)} disabled={busyUser === m.username}>
                            <SelectTrigger className="h-8"><SelectValue /></SelectTrigger>
                            <SelectContent>{ROLES.map((r) => <SelectItem key={r.value} value={r.value}>{r.label}</SelectItem>)}</SelectContent>
                          </Select>
                        ) : (
                          <RoleBadge role={m.role} />
                        )}
                      </div>

                      <div className="flex w-48 items-center gap-1.5 text-sm text-muted-foreground">
                        <FolderOpen className="h-3.5 w-3.5 shrink-0" />
                        {isCustomer ? (
                          <button type="button" onClick={() => expand(m.username)} className="inline-flex items-center gap-1 hover:text-foreground">
                            {expanded === m.username ? <ChevronDown className="h-3.5 w-3.5" /> : <ChevronRight className="h-3.5 w-3.5" />}
                            {projectAccessLabel(m)}
                          </button>
                        ) : (
                          <span>{projectAccessLabel(m)}</span>
                        )}
                      </div>

                      <div className="ml-auto flex items-center gap-1">
                        {busyUser === m.username && <Loader2 className="h-4 w-4 animate-spin text-muted-foreground" />}
                        {canManage && !isOwner && !isSelf && (
                          <Button variant="ghost" size="icon" className="h-8 w-8 text-muted-foreground hover:text-destructive"
                            onClick={() => removeMember(m.username)} disabled={busyUser === m.username} title={`Remove ${m.username}`}>
                            <Trash2 className="h-4 w-4" />
                          </Button>
                        )}
                      </div>
                    </div>

                    {/* Customer per-project access editor */}
                    {isCustomer && expanded === m.username && (
                      <div className="border-t bg-muted/20 px-3 py-2">
                        {!projects[m.username] ? (
                          <div className="flex justify-center py-3"><Loader2 className="h-4 w-4 animate-spin text-muted-foreground" /></div>
                        ) : projects[m.username].length === 0 ? (
                          <p className="py-2 text-xs text-muted-foreground">No projects in this workspace yet.</p>
                        ) : (
                          <ul className="space-y-1">
                            {projects[m.username].map((p) => (
                              <li key={p.repository_id} className="flex items-center gap-2 text-sm">
                                <Checkbox checked={p.assigned} disabled={!canManage || busyRepo === p.repository_id}
                                  onCheckedChange={() => toggleProject(m.username, p)} />
                                <span className="truncate">{p.owner ? `${p.owner}/` : ''}{p.name}</span>
                                {busyRepo === p.repository_id && <Loader2 className="h-3.5 w-3.5 animate-spin text-muted-foreground" />}
                              </li>
                            ))}
                          </ul>
                        )}
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          )}

          <p className="flex items-center gap-1.5 text-xs text-muted-foreground">
            <KeyRound className="h-3.5 w-3.5" />
            Manage agents & API keys on the <Link href={`/workspaces/${slug}/team`} className="text-primary hover:underline">Team</Link> page ·
            role permissions on <Link href={`/workspaces/${slug}/roles`} className="text-primary hover:underline">Roles</Link>.
          </p>
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle className="text-lg">Teams</CardTitle>
          <CardDescription>Grant a group of people access as a unit.</CardDescription>
        </CardHeader>
        <CardContent>
          <TeamsSection slug={slug} />
        </CardContent>
      </Card>
    </div>
  );
}
