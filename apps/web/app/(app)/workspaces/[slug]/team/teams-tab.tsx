'use client';

/**
 * The Teams tab of Members & teams: every team in the workspace in one list (icon, name, description,
 * whether you're in it, its members and the access role it gives), a search, and a side panel to
 * configure a team — icon, name, description, access role and members. Teams are named groups of
 * workspace members (atlas #404) that documents can be shared with and that can confer a role.
 * Owners and Admins manage teams; everyone else sees them read-only (the API enforces it).
 */

import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { apiFetch } from '@/lib/use-api';
import { cn } from '@/lib/utils';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Textarea } from '@/components/ui/textarea';
import { Skeleton } from '@/components/ui/skeleton';
import {
  Dialog, DialogContent, DialogHeader, DialogTitle, DialogDescription,
} from '@/components/ui/dialog';
import {
  Sheet, SheetContent, SheetHeader, SheetTitle, SheetDescription,
} from '@/components/ui/sheet';
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover';
import {
  DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuSeparator, DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { RepoEmpty, RepoSearch } from '@/components/shell/repo-page';
import { TeamIcon, TeamIconPicker } from '@/components/teams/team-icon';
import { Plus, Users2, Loader2, Trash2, X, MoreHorizontal, Pencil, ShieldCheck, Check, UserPlus } from 'lucide-react';

export interface TeamMemberOut { user_id: string; username: string; email?: string | null; user_type?: string | null }
export interface Team {
  id: string; name: string; description?: string | null; icon?: string | null; color?: string | null;
  granted_role?: string | null; member_count: number; members: TeamMemberOut[];
}
interface WsMember { username: string; role: string; email?: string | null; user_type?: string | null }

// Roles a team can confer on its members for project access (mirrors _GRANTABLE_ROLES in teams.py).
const GRANT_ROLES = [
  { value: 'none', label: 'No access role' },
  { value: 'admin', label: 'Admin' },
  { value: 'user', label: 'User' },
  { value: 'customer', label: 'Customer' },
];
const roleLabel = (r?: string | null) => GRANT_ROLES.find((g) => g.value === r)?.label ?? null;

// A steady colour per person, as elsewhere (subscribers).
const TONES = ['bg-sky-600', 'bg-violet-600', 'bg-emerald-600', 'bg-rose-600', 'bg-amber-600', 'bg-teal-600', 'bg-indigo-600', 'bg-pink-600'];
const tone = (name: string) => TONES[[...name].reduce((a, c) => a + c.charCodeAt(0), 0) % TONES.length];
function Avatar({ name, className }: { name: string; className?: string }) {
  return (
    <span aria-hidden className={cn('grid h-6 w-6 shrink-0 place-items-center rounded-full text-[9.5px] font-semibold text-white ring-2 ring-card', tone(name), className)}>
      {name.slice(0, 2).toUpperCase()}
    </span>
  );
}
function AvatarStack({ members }: { members: TeamMemberOut[] }) {
  if (members.length === 0) return <span className="text-[12px] text-muted-foreground">No members</span>;
  const shown = members.slice(0, 6);
  return (
    <span className="flex items-center gap-2" title={members.map((m) => m.username).join(', ')}>
      <span className="flex -space-x-1.5">{shown.map((m) => <Avatar key={m.user_id} name={m.username} />)}</span>
      <span className="text-[12px] tabular-nums text-muted-foreground">{members.length}</span>
    </span>
  );
}

export function TeamsTab({
  slug, me, canManage, createOpen, setCreateOpen, onCount,
}: {
  slug: string; me: string | null; canManage: boolean;
  createOpen: boolean; setCreateOpen: (o: boolean) => void; onCount: (n: number) => void;
}) {
  const base = `/workspaces/${slug}/teams`;
  const [teams, setTeams] = useState<Team[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [query, setQuery] = useState('');
  const [openId, setOpenId] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    try { const t = await apiFetch<Team[]>(base); setTeams(t); onCount(t.length); setError(null); }
    catch (e: any) { setError(e?.message || 'Failed to load teams'); setTeams((t) => t ?? []); }
  }, [base, onCount]);
  useEffect(() => { void refresh(); }, [refresh]);

  const shown = useMemo(() => {
    const q = query.trim().toLowerCase();
    return (teams ?? []).filter((t) => !q || t.name.toLowerCase().includes(q) || (t.description || '').toLowerCase().includes(q)
      || t.members.some((m) => m.username.toLowerCase().includes(q)));
  }, [teams, query]);
  const open = teams?.find((t) => t.id === openId) ?? null;

  const remove = async (t: Team) => {
    if (!confirm(`Delete team "${t.name}"? Its members stay in the workspace; anything shared with the team is no longer shared with them.`)) return;
    try { await apiFetch(`${base}/${t.id}`, { method: 'DELETE' }); if (openId === t.id) setOpenId(null); await refresh(); }
    catch (e: any) { setError(e?.message || 'Failed to delete team'); }
  };

  return (
    <div className="flex-1 px-4 pb-6 pt-3">
      <div className="mb-3 flex items-center gap-2">
        <RepoSearch value={query} onChange={setQuery} placeholder="Find teams…" />
        {canManage && (
          <button type="button" onClick={() => setCreateOpen(true)}
            className="ml-auto inline-flex h-8 items-center gap-1.5 rounded-lg bg-primary px-3 text-[13px] font-semibold text-primary-foreground outline-none hover:bg-primary/90 focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2">
            <Plus aria-hidden className="h-4 w-4" /> New team
          </button>
        )}
      </div>
      {error && (
        <p role="alert" className="mb-3 rounded-md border border-red-200 bg-red-50 px-3 py-2 text-[12.5px] text-red-700 dark:border-red-900 dark:bg-red-950/30 dark:text-red-300">{error}</p>
      )}

      {teams === null ? (
        <div className="overflow-hidden rounded-xl border border-border">
          {Array.from({ length: 4 }).map((_, i) => <Skeleton key={i} className="h-[52px] w-full rounded-none border-t border-border/70 first:border-t-0" />)}
        </div>
      ) : shown.length === 0 ? (
        <RepoEmpty icon={Users2} title={teams.length === 0 ? 'No teams yet' : 'No teams found'}
          action={teams.length === 0 && canManage && <Button onClick={() => setCreateOpen(true)}>New team</Button>}>
          {teams.length === 0 ? 'Teams are groups of people you can share with at once and give a role.' : 'Try another search.'}
        </RepoEmpty>
      ) : (
        <div>
          <div className="flex items-center gap-4 px-3 pb-2 text-[10.5px] font-semibold uppercase tracking-wide text-muted-foreground">
            <span className="w-[30%] min-w-0">Name</span>
            <span className="hidden min-w-0 flex-1 md:block">Description</span>
            <span className="w-[84px] shrink-0">Membership</span>
            <span className="w-[150px] shrink-0">Members</span>
            <span className="hidden w-[96px] shrink-0 lg:block">Access role</span>
            <span aria-hidden className="w-7 shrink-0" />
          </div>
          <div className="overflow-hidden rounded-xl border border-border">
            {shown.map((t) => {
              const joined = !!me && t.members.some((m) => m.username === me);
              return (
                <div key={t.id} role="button" tabIndex={0} aria-label={`Open team ${t.name}`}
                  onClick={() => setOpenId(t.id)}
                  onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); setOpenId(t.id); } }}
                  className="group flex cursor-pointer items-center gap-4 border-t border-border/70 px-3 py-2.5 outline-none transition-colors first:border-t-0 hover:bg-primary/[0.04] focus-visible:bg-primary/[0.06]">
                  <span className="flex w-[30%] min-w-0 items-center gap-2.5">
                    <TeamIcon name={t.name} icon={t.icon} color={t.color} />
                    <span className="truncate text-[14px] font-semibold text-foreground">{t.name}</span>
                  </span>
                  <span className="hidden min-w-0 flex-1 truncate text-[13px] text-muted-foreground md:block">{t.description || ''}</span>
                  <span className="w-[84px] shrink-0">
                    {joined && (
                      <span className="inline-flex h-[20px] items-center gap-1 rounded-full border border-primary/30 bg-primary/10 px-2 text-[11px] font-semibold text-primary">
                        <Check aria-hidden className="h-3 w-3" /> Joined
                      </span>
                    )}
                  </span>
                  <span className="w-[150px] shrink-0"><AvatarStack members={t.members} /></span>
                  <span className="hidden w-[96px] shrink-0 text-[12.5px] text-foreground/80 lg:block">
                    {t.granted_role ? <span className="inline-flex items-center gap-1"><ShieldCheck aria-hidden className="h-3.5 w-3.5 text-muted-foreground" />{roleLabel(t.granted_role)}</span> : <span className="text-muted-foreground">—</span>}
                  </span>
                  <span className="w-7 shrink-0" onClick={(e) => e.stopPropagation()}>
                    {canManage && (
                      <DropdownMenu>
                        <DropdownMenuTrigger asChild>
                          <button type="button" aria-label={`Actions for ${t.name}`}
                            className="grid h-7 w-7 place-items-center rounded-md text-muted-foreground opacity-0 outline-none transition hover:bg-muted hover:text-foreground focus-visible:opacity-100 focus-visible:ring-2 focus-visible:ring-ring group-hover:opacity-100 data-[state=open]:opacity-100">
                            <MoreHorizontal className="h-4 w-4" />
                          </button>
                        </DropdownMenuTrigger>
                        <DropdownMenuContent align="end" className="w-44">
                          <DropdownMenuItem onSelect={() => setOpenId(t.id)}><Pencil className="mr-2 h-3.5 w-3.5" /> Configure team</DropdownMenuItem>
                          <DropdownMenuSeparator />
                          <DropdownMenuItem onSelect={() => void remove(t)} className="text-red-600 focus:text-red-600"><Trash2 className="mr-2 h-3.5 w-3.5" /> Delete team</DropdownMenuItem>
                        </DropdownMenuContent>
                      </DropdownMenu>
                    )}
                  </span>
                </div>
              );
            })}
          </div>
        </div>
      )}

      <CreateTeamDialog slug={slug} open={createOpen} onClose={() => setCreateOpen(false)}
        onCreated={async (t) => { setCreateOpen(false); await refresh(); setOpenId(t.id); }} />
      <TeamSheet slug={slug} team={open} canManage={canManage} onClose={() => setOpenId(null)}
        onChanged={refresh} onDelete={remove} />
    </div>
  );
}

/** Icon button + name field on one line (the icon opens the picker). */
function IconAndName({
  name, setName, icon, color, setLook, disabled, autoFocus, onEnter, onBlur,
}: {
  name: string; setName: (v: string) => void; icon: string | null; color: string | null;
  setLook: (l: { icon: string | null; color: string | null }) => void; disabled?: boolean; autoFocus?: boolean;
  onEnter?: () => void; onBlur?: () => void;
}) {
  return (
    <div className="flex">
      <Popover>
        <PopoverTrigger asChild disabled={disabled}>
          <button type="button" aria-label="Choose icon" title="Choose icon"
            className="grid h-9 w-10 shrink-0 place-items-center rounded-l-md border border-r-0 border-input bg-muted/40 outline-none hover:bg-muted focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-60">
            <TeamIcon name={name || 'Team'} icon={icon} color={color} size="sm" />
          </button>
        </PopoverTrigger>
        <PopoverContent align="start" className="w-auto p-3">
          <TeamIconPicker name={name} icon={icon} color={color} onChange={setLook} />
        </PopoverContent>
      </Popover>
      <Input value={name} onChange={(e) => setName(e.target.value)} placeholder="e.g. Engineering" disabled={disabled}
        autoFocus={autoFocus} aria-label="Team name" className="rounded-l-none" onBlur={onBlur}
        onKeyDown={(e) => { if (e.key === 'Enter' && onEnter) { e.preventDefault(); onEnter(); } }} />
    </div>
  );
}

function Row({ label, hint, children }: { label: string; hint?: string; children: React.ReactNode }) {
  return (
    <div className="flex flex-col gap-2 border-b border-border py-3.5 last:border-b-0 sm:flex-row sm:items-center sm:justify-between sm:gap-6">
      <div className="min-w-0">
        <div className="text-[13px] font-medium">{label}</div>
        {hint && <div className="text-[12px] text-muted-foreground">{hint}</div>}
      </div>
      <div className="w-full sm:w-[280px] sm:shrink-0">{children}</div>
    </div>
  );
}

function CreateTeamDialog({
  slug, open, onClose, onCreated,
}: { slug: string; open: boolean; onClose: () => void; onCreated: (t: Team) => void }) {
  const [name, setName] = useState('');
  const [look, setLook] = useState<{ icon: string | null; color: string | null }>({ icon: null, color: null });
  const [description, setDescription] = useState('');
  const [role, setRole] = useState('none');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    if (open) { setName(''); setLook({ icon: null, color: null }); setDescription(''); setRole('none'); setError(null); setBusy(false); }
  }, [open]);

  const submit = async () => {
    if (!name.trim() || busy) return;
    setBusy(true); setError(null);
    try {
      const t = await apiFetch<Team>(`/workspaces/${slug}/teams`, {
        method: 'POST',
        body: JSON.stringify({ name: name.trim(), description: description.trim() || null, icon: look.icon, color: look.color,
          granted_role: role === 'none' ? null : role }),
      });
      onCreated(t);
    } catch (e: any) { setError(e?.message || 'Failed to create team'); setBusy(false); }
  };

  return (
    <Dialog open={open} onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="max-w-xl">
        <DialogHeader>
          <DialogTitle>New team</DialogTitle>
          <DialogDescription>A group of people you can share documents with at once, and optionally give a role.</DialogDescription>
        </DialogHeader>
        <div>
          <Row label="Icon & Name">
            <IconAndName name={name} setName={setName} icon={look.icon} color={look.color} setLook={setLook} autoFocus onEnter={submit} />
          </Row>
          <Row label="Description" hint="Optional">
            <Textarea value={description} onChange={(e) => setDescription(e.target.value)} rows={2} placeholder="What this team works on" aria-label="Description" />
          </Row>
          <Row label="Access role" hint="Members get this role for the workspace's projects">
            <Select value={role} onValueChange={setRole}>
              <SelectTrigger aria-label="Access role"><SelectValue /></SelectTrigger>
              <SelectContent>{GRANT_ROLES.map((r) => <SelectItem key={r.value} value={r.value}>{r.label}</SelectItem>)}</SelectContent>
            </Select>
          </Row>
        </div>
        {error && <p className="text-sm text-red-600">{error}</p>}
        <div className="flex justify-end gap-2">
          <Button variant="ghost" onClick={onClose} disabled={busy}>Cancel</Button>
          <Button onClick={submit} disabled={busy || !name.trim()}>
            {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : 'Create team'}
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}

/** Configure a team: look, name, description, role (saved as you go) and members. */
function TeamSheet({
  slug, team, canManage, onClose, onChanged, onDelete,
}: {
  slug: string; team: Team | null; canManage: boolean; onClose: () => void;
  onChanged: () => Promise<void> | void; onDelete: (t: Team) => void;
}) {
  const base = team ? `/workspaces/${slug}/teams/${team.id}` : '';
  const [name, setName] = useState('');
  const [description, setDescription] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState<string | null>(null);
  const [wsMembers, setWsMembers] = useState<WsMember[] | null>(null);
  const [q, setQ] = useState('');
  const [pickerOpen, setPickerOpen] = useState(false);
  const lastId = useRef<string | null>(null);

  useEffect(() => {
    if (!team) { lastId.current = null; return; }
    // Re-seed the fields only when a different team opens (not on every refresh while typing).
    if (lastId.current !== team.id) {
      lastId.current = team.id;
      setName(team.name); setDescription(team.description || ''); setError(null); setQ('');
    }
  }, [team]);
  useEffect(() => {
    if (!team || wsMembers) return;
    apiFetch<WsMember[]>(`/workspaces/${slug}/members`).then(setWsMembers).catch(() => setWsMembers([]));
  }, [team, slug, wsMembers]);

  const patch = async (field: string, body: Record<string, unknown>) => {
    setSaving(field); setError(null);
    try { await apiFetch(base, { method: 'PATCH', body: JSON.stringify(body) }); await onChanged(); }
    catch (e: any) { setError(e?.message || 'Failed to save'); }
    finally { setSaving(null); }
  };
  const saveName = () => { if (team && name.trim() && name.trim() !== team.name) void patch('name', { name: name.trim() }); else if (team) setName(team.name); };
  const saveDescription = () => { if (team && description !== (team.description || '')) void patch('description', { description }); };

  const add = async (username: string) => {
    setSaving('members'); setError(null);
    try { await apiFetch(`${base}/members`, { method: 'POST', body: JSON.stringify({ username }) }); setQ(''); await onChanged(); }
    catch (e: any) { setError(e?.message || 'Failed to add member'); }
    finally { setSaving(null); }
  };
  const removeMember = async (userId: string) => {
    setSaving('members'); setError(null);
    try { await apiFetch(`${base}/members/${userId}`, { method: 'DELETE' }); await onChanged(); }
    catch (e: any) { setError(e?.message || 'Failed to remove member'); }
    finally { setSaving(null); }
  };

  const inTeam = new Set(team?.members.map((m) => m.username) ?? []);
  const candidates = (wsMembers ?? [])
    .filter((m) => !inTeam.has(m.username) && m.username.toLowerCase().includes(q.trim().toLowerCase()))
    .slice(0, 8);

  return (
    <Sheet open={!!team} onOpenChange={(o) => !o && onClose()}>
      <SheetContent side="right" className="w-full overflow-y-auto sm:max-w-[520px]">
        {team && (
          <>
            <SheetHeader className="pr-8">
              <SheetTitle className="flex items-center gap-2.5 text-[17px]">
                <TeamIcon name={team.name} icon={team.icon} color={team.color} size="lg" />
                <span className="truncate">{team.name}</span>
              </SheetTitle>
              <SheetDescription>
                {team.member_count} member{team.member_count === 1 ? '' : 's'}
                {!canManage && ' · Only Owners and Admins can change teams.'}
              </SheetDescription>
            </SheetHeader>

            <div className="mt-4">
              <Row label="Icon & Name">
                <IconAndName name={name} setName={setName} icon={team.icon ?? null} color={team.color ?? null} disabled={!canManage}
                  setLook={(l) => void patch('look', l)} onEnter={saveName} onBlur={saveName} />
              </Row>
              <Row label="Description">
                <Textarea value={description} onChange={(e) => setDescription(e.target.value)} onBlur={saveDescription} rows={2}
                  disabled={!canManage} placeholder="What this team works on" aria-label="Description" />
              </Row>
              <Row label="Access role" hint="Members get this role for the workspace's projects">
                <Select value={team.granted_role ?? 'none'} disabled={!canManage || saving === 'role'}
                  onValueChange={(v) => void patch('role', { granted_role: v === 'none' ? null : v })}>
                  <SelectTrigger aria-label="Access role"><SelectValue /></SelectTrigger>
                  <SelectContent>{GRANT_ROLES.map((r) => <SelectItem key={r.value} value={r.value}>{r.label}</SelectItem>)}</SelectContent>
                </Select>
              </Row>
            </div>

            <div className="mt-5">
              <div className="mb-2 flex items-center justify-between">
                <h3 className="text-[13px] font-semibold">Members <span className="font-normal text-muted-foreground">{team.member_count}</span></h3>
                {saving === 'members' && <Loader2 className="h-4 w-4 animate-spin text-muted-foreground" />}
              </div>
              {canManage && (
                <Popover open={pickerOpen && candidates.length > 0} onOpenChange={setPickerOpen}>
                  <PopoverTrigger asChild>
                    <div className="relative mb-2">
                      <UserPlus aria-hidden className="pointer-events-none absolute left-2.5 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" />
                      <Input value={q} onChange={(e) => { setQ(e.target.value); setPickerOpen(true); }} onFocus={() => setPickerOpen(true)}
                        placeholder="Add a workspace member…" aria-label="Add a member" className="pl-8"
                        onKeyDown={(e) => { if (e.key === 'Enter' && candidates[0]) { e.preventDefault(); void add(candidates[0].username); } }} />
                    </div>
                  </PopoverTrigger>
                  <PopoverContent align="start" className="w-[var(--radix-popover-trigger-width)] p-1" onOpenAutoFocus={(e) => e.preventDefault()}>
                    {candidates.map((m) => (
                      <button key={m.username} type="button" onClick={() => void add(m.username)}
                        className="flex w-full items-center gap-2 rounded px-2 py-1.5 text-left text-[13px] hover:bg-muted">
                        <Avatar name={m.username} className="h-5 w-5 ring-0" />
                        <span className="truncate font-medium">{m.username}</span>
                        {m.email && <span className="ml-auto truncate text-[11.5px] text-muted-foreground">{m.email}</span>}
                      </button>
                    ))}
                  </PopoverContent>
                </Popover>
              )}
              {team.members.length === 0 ? (
                <p className="rounded-md border border-dashed border-border px-3 py-4 text-center text-[12.5px] text-muted-foreground">No members yet.</p>
              ) : (
                <div className="overflow-hidden rounded-lg border border-border">
                  {team.members.map((m) => (
                    <div key={m.user_id} className="flex items-center gap-2.5 border-t border-border/70 px-3 py-2 first:border-t-0">
                      <Avatar name={m.username} className="ring-0" />
                      <div className="min-w-0 flex-1">
                        <div className="truncate text-[13px] font-medium">{m.username}</div>
                        {m.email && <div className="truncate text-[11.5px] text-muted-foreground">{m.email}</div>}
                      </div>
                      {canManage && (
                        <button type="button" onClick={() => void removeMember(m.user_id)} disabled={saving === 'members'}
                          aria-label={`Remove ${m.username} from ${team.name}`} title="Remove from team"
                          className="grid h-7 w-7 place-items-center rounded-md text-muted-foreground hover:bg-muted hover:text-red-600 disabled:opacity-50">
                          <X className="h-3.5 w-3.5" />
                        </button>
                      )}
                    </div>
                  ))}
                </div>
              )}
            </div>

            {error && <p className="mt-3 text-sm text-red-600">{error}</p>}
            {canManage && (
              <div className="mt-6 border-t border-border pt-4">
                <Button variant="ghost" size="sm" className="text-red-600 hover:bg-red-50 hover:text-red-700 dark:hover:bg-red-950/30" onClick={() => onDelete(team)}>
                  <Trash2 className="mr-1.5 h-4 w-4" /> Delete team
                </Button>
              </div>
            )}
          </>
        )}
      </SheetContent>
    </Sheet>
  );
}
