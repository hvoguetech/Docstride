'use client';

// Teams — workspace-scoped member groups (atlas #404). Create named groups of people
// (Design, Backend, …) you can share docs/folders with as a unit. Distinct from issue
// Groups. Owner/admin only (the API gates mutations). Membership mirrors into OpenFGA.

import { useCallback, useEffect, useState } from 'react';
import { apiFetch } from '@/lib/use-api';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Badge } from '@/components/ui/badge';
import { Input } from '@/components/ui/input';
import {
  Dialog, DialogContent, DialogHeader, DialogTitle, DialogDescription,
} from '@/components/ui/dialog';
import {
  Select, SelectContent, SelectItem, SelectTrigger, SelectValue,
} from '@/components/ui/select';
import { Users2, Plus, Loader2, Trash2, X, UserPlus, ShieldCheck } from 'lucide-react';

interface TeamMemberOut { user_id: string; username: string; email?: string | null; user_type?: string | null; }
interface Team { id: string; name: string; description?: string | null; granted_role?: string | null; member_count: number; members: TeamMemberOut[]; }

// Roles a team can confer on its members for project access (mirrors _GRANTABLE_ROLES in teams.py).
const GRANT_ROLES = [
  { value: 'none', label: 'No access role' },
  { value: 'admin', label: 'Admin' },
  { value: 'user', label: 'User' },
  { value: 'customer', label: 'Customer' },
];

export function TeamsSection({ slug }: { slug: string }) {
  const [teams, setTeams] = useState<Team[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [name, setName] = useState('');
  const [creating, setCreating] = useState(false);
  const [manage, setManage] = useState<Team | null>(null);

  const base = `/workspaces/${slug}/teams`;
  const refresh = useCallback(async () => {
    setLoading(true);
    try { setTeams(await apiFetch<Team[]>(base)); setError(null); }
    catch (e: any) { setError(e?.message || 'Failed to load teams'); }
    finally { setLoading(false); }
  }, [base]);
  useEffect(() => { refresh(); }, [refresh]);

  const create = async () => {
    const n = name.trim();
    if (!n || creating) return;
    setCreating(true);
    setError(null);
    try {
      await apiFetch(base, { method: 'POST', body: JSON.stringify({ name: n }) });
      setName('');
      await refresh();
    } catch (e: any) {
      setError(e?.message || 'Failed to create team');
    } finally {
      setCreating(false);
    }
  };

  return (
    <Card>
      <CardHeader>
        <div className="flex items-center justify-between">
          <CardTitle className="flex items-center gap-2 text-base">
            <Users2 className="h-4 w-4" /> Teams
          </CardTitle>
          <Badge variant="secondary">{teams.length}</Badge>
        </div>
        <CardDescription>
          Named groups of members you can share documents &amp; folders with as a unit.
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-3">
        <div className="flex gap-2">
          <Input
            placeholder="New team name (e.g. Design)"
            value={name}
            onChange={(e) => setName(e.target.value)}
            onKeyDown={(e) => e.key === 'Enter' && create()}
          />
          <Button onClick={create} disabled={creating || !name.trim()}>
            {creating ? <Loader2 className="h-4 w-4 animate-spin" /> : <><Plus className="h-4 w-4 mr-1" /> Create</>}
          </Button>
        </div>
        {error && <p className="text-sm text-red-600">{error}</p>}

        {loading ? (
          <div className="py-6 flex justify-center">
            <Loader2 className="h-5 w-5 animate-spin text-muted-foreground" />
          </div>
        ) : teams.length === 0 ? (
          <p className="text-sm text-muted-foreground py-4 text-center">
            No teams yet. Create one to share with a group of people at once.
          </p>
        ) : (
          <div className="divide-y divide-border">
            {teams.map((t) => (
              <div key={t.id} className="flex items-center gap-3 py-2.5">
                <div className="flex-1 min-w-0">
                  <div className="flex items-center gap-1.5">
                    <span className="text-sm font-medium truncate">{t.name}</span>
                    {t.granted_role && (
                      <Badge variant="outline" className="gap-1 text-[10px] capitalize">
                        <ShieldCheck className="h-3 w-3" /> {t.granted_role}
                      </Badge>
                    )}
                  </div>
                  <div className="text-xs text-muted-foreground truncate">
                    {t.member_count} member{t.member_count === 1 ? '' : 's'}
                    {t.members.length > 0 && (
                      <> · {t.members.slice(0, 4).map((m) => m.username).join(', ')}{t.members.length > 4 ? '…' : ''}</>
                    )}
                  </div>
                </div>
                <Button variant="outline" size="sm" className="h-8 text-xs" onClick={() => setManage(t)}>
                  Manage
                </Button>
              </div>
            ))}
          </div>
        )}
      </CardContent>

      <TeamManageDialog slug={slug} team={manage} onClose={() => setManage(null)} onChanged={refresh} />
    </Card>
  );
}

function TeamManageDialog({
  slug, team, onClose, onChanged,
}: {
  slug: string;
  team: Team | null;
  onClose: () => void;
  onChanged: () => void;
}) {
  const [members, setMembers] = useState<TeamMemberOut[]>([]);
  const [ident, setIdent] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [grantRole, setGrantRole] = useState<string>('none');
  const [grantBusy, setGrantBusy] = useState(false);

  const base = team ? `/workspaces/${slug}/teams/${team.id}` : '';
  useEffect(() => {
    setMembers(team?.members ?? []); setError(null); setIdent('');
    setGrantRole(team?.granted_role ?? 'none');
  }, [team]);

  const changeGrant = async (value: string) => {
    if (!team) return;
    setGrantRole(value);
    setGrantBusy(true); setError(null);
    try {
      await apiFetch(base, { method: 'PATCH', body: JSON.stringify({ granted_role: value === 'none' ? null : value }) });
      onChanged();
    } catch (e: any) { setError(e?.message || 'Failed to update access role'); }
    finally { setGrantBusy(false); }
  };

  const add = async () => {
    const v = ident.trim();
    if (!v || busy || !team) return;
    setBusy(true);
    setError(null);
    try {
      const body = v.includes('@') ? { email: v } : { username: v };
      const res = await apiFetch<Team>(`${base}/members`, { method: 'POST', body: JSON.stringify(body) });
      setMembers(res.members);
      setIdent('');
      onChanged();
    } catch (e: any) {
      setError(e?.message || 'Failed to add member');
    } finally {
      setBusy(false);
    }
  };

  const remove = async (userId: string) => {
    if (!team) return;
    setBusy(true);
    setError(null);
    try {
      const res = await apiFetch<Team>(`${base}/members/${userId}`, { method: 'DELETE' });
      setMembers(res.members);
      onChanged();
    } catch (e: any) {
      setError(e?.message || 'Failed to remove member');
    } finally {
      setBusy(false);
    }
  };

  const del = async () => {
    if (!team || !confirm(`Delete team "${team.name}"? This removes it and its share grants.`)) return;
    setBusy(true);
    setError(null);
    try {
      await apiFetch(base, { method: 'DELETE' });
      onChanged();
      onClose();
    } catch (e: any) {
      setError(e?.message || 'Failed to delete team');
      setBusy(false);
    }
  };

  return (
    <Dialog open={!!team} onOpenChange={(o) => !o && onClose()}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Manage team — {team?.name}</DialogTitle>
          <DialogDescription>
            Add or remove members. They get access anywhere this team is shared.
          </DialogDescription>
        </DialogHeader>
        <div className="space-y-3">
          <div className="rounded-md border bg-muted/20 p-3">
            <div className="mb-1.5 flex items-center gap-1.5 text-xs font-medium text-muted-foreground">
              <ShieldCheck className="h-3.5 w-3.5" /> Access role
            </div>
            <div className="flex items-center gap-2">
              <Select value={grantRole} onValueChange={changeGrant} disabled={grantBusy}>
                <SelectTrigger className="h-8 w-44"><SelectValue /></SelectTrigger>
                <SelectContent>{GRANT_ROLES.map((r) => <SelectItem key={r.value} value={r.value}>{r.label}</SelectItem>)}</SelectContent>
              </Select>
              {grantBusy && <Loader2 className="h-4 w-4 animate-spin text-muted-foreground" />}
            </div>
            <p className="mt-1.5 text-[11px] text-muted-foreground">
              Members inherit this role for project access. &ldquo;No access role&rdquo; = the team is just a group for sharing.
            </p>
          </div>
          <div className="flex gap-2">
            <Input
              placeholder="username or email"
              value={ident}
              onChange={(e) => setIdent(e.target.value)}
              onKeyDown={(e) => e.key === 'Enter' && add()}
              autoFocus
            />
            <Button onClick={add} disabled={busy || !ident.trim()}>
              {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : <><UserPlus className="h-4 w-4 mr-1" /> Add</>}
            </Button>
          </div>
          {error && <p className="text-sm text-red-600">{error}</p>}
          <div className="space-y-1">
            {members.length === 0 ? (
              <p className="text-sm text-muted-foreground">No members yet.</p>
            ) : (
              members.map((m) => (
                <div key={m.user_id} className="flex items-center gap-2 rounded border px-2 py-1.5 text-sm">
                  <span className="min-w-0 flex-1 truncate">{m.username}</span>
                  {m.email && <span className="truncate text-xs text-muted-foreground">{m.email}</span>}
                  <button
                    type="button"
                    onClick={() => remove(m.user_id)}
                    disabled={busy}
                    className="text-muted-foreground hover:text-red-600 disabled:opacity-50"
                    title="Remove from team"
                  >
                    <X className="h-3.5 w-3.5" />
                  </button>
                </div>
              ))
            )}
          </div>
          <div className="flex items-center justify-between pt-2">
            <Button variant="ghost" size="sm" className="text-red-600 hover:text-red-700" onClick={del} disabled={busy}>
              <Trash2 className="h-4 w-4 mr-1" /> Delete team
            </Button>
            <Button variant="outline" size="sm" onClick={onClose}>Done</Button>
          </div>
        </div>
      </DialogContent>
    </Dialog>
  );
}
