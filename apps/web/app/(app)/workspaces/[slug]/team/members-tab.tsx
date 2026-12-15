'use client';

import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { apiFetch, useApi } from '@/lib/use-api';
import { useCurrentUser } from '@/lib/use-current-user';
import { cn } from '@/lib/utils';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogDescription,
} from '@/components/ui/dialog';
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover';
import {
  DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuSeparator, DropdownMenuSub,
  DropdownMenuSubContent, DropdownMenuSubTrigger, DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu';
import { RepoSearch } from '@/components/shell/repo-page';
import { TeamIcon } from '@/components/teams/team-icon';
import {
  UserPlus, Trash2, Loader2, Bot, KeyRound, Copy, Check, AlertCircle, Info, MoreHorizontal, Users2, Mail, ChevronDown, X,
} from 'lucide-react';

interface Member {
  username: string;
  role: string;
  email?: string | null;
  user_type?: string | null;
  key_expires_at?: string | null;
  key_last_used_at?: string | null;
  key_unscoped?: boolean | null;
}

// "Expires in 12 days" / "Expired" / "Last used 3h ago" for an agent's key (agent-readiness M3).
function keyStatus(m: Member): { text: string; warn: boolean } | null {
  if (m.user_type !== 'agent') return null;
  const parts: string[] = [];
  let warn = false;
  if (m.key_expires_at) {
    const days = Math.ceil((new Date(m.key_expires_at).getTime() - Date.now()) / 86_400_000);
    if (days <= 0) { parts.push('Key expired'); warn = true; }
    else { parts.push(`Key expires in ${days} day${days === 1 ? '' : 's'}`); warn = days <= 7; }
  }
  if (m.key_last_used_at) parts.push(`last used ${new Date(m.key_last_used_at).toLocaleString()}`);
  else if (m.key_expires_at !== undefined) parts.push('never used');
  if (m.key_unscoped) { parts.push('unscoped key (full workspace access) — mint a scoped key'); warn = true; }
  return parts.length ? { text: parts.join(' · '), warn } : null;
}

// What each role may do — shown on the Role column's ⓘ, in the role dropdown and in Invite.
const ROLE_INFO: { value: string; label: string; description: string }[] = [
  { value: 'owner', label: 'Owner', description: 'Everything an Admin can do, plus deleting the workspace. One per workspace.' },
  { value: 'admin', label: 'Admin', description: 'Manage members, teams, roles and workspace settings; create, edit and delete all content.' },
  { value: 'user', label: 'User', description: "Create, edit and delete content in projects they can open. Can't change members or settings." },
  { value: 'customer', label: 'Customer', description: "Create and edit content, but can't delete anything or change settings." },
  { value: 'agent', label: 'Agent', description: 'An API identity for automation; acts through its own key.' },
];
const roleLabel = (r: string) => r === 'member' ? 'Member' : ROLE_INFO.find((x) => x.value === r)?.label ?? r.charAt(0).toUpperCase() + r.slice(1);

// Role filter chips; owners count with admins.
type Filter = 'all' | 'admins' | 'users' | 'customers' | 'agents';
const FILTERS: { key: Filter; label: string; match: (m: Member) => boolean }[] = [
  { key: 'all', label: 'All', match: () => true },
  { key: 'admins', label: 'Admins', match: (m) => m.user_type !== 'agent' && (m.role === 'owner' || m.role === 'admin') },
  { key: 'users', label: 'Users', match: (m) => m.user_type !== 'agent' && (m.role === 'user' || m.role === 'member') },
  { key: 'customers', label: 'Customers', match: (m) => m.user_type !== 'agent' && m.role === 'customer' },
  { key: 'agents', label: 'Agents', match: (m) => m.user_type === 'agent' },
];

const TONES = ['bg-sky-600', 'bg-violet-600', 'bg-emerald-600', 'bg-rose-600', 'bg-amber-600', 'bg-teal-600', 'bg-indigo-600', 'bg-pink-600'];
const tone = (name: string) => TONES[[...name].reduce((a, c) => a + c.charCodeAt(0), 0) % TONES.length];
function PersonAvatar({ m }: { m: Member }) {
  if (m.user_type === 'agent') {
    return <span aria-hidden className="grid h-7 w-7 shrink-0 place-items-center rounded-full bg-muted text-muted-foreground"><Bot className="h-3.5 w-3.5" /></span>;
  }
  return (
    <span aria-hidden className={cn('grid h-7 w-7 shrink-0 place-items-center rounded-full text-[10px] font-semibold text-white', tone(m.username))}>
      {m.username.slice(0, 2).toUpperCase()}
    </span>
  );
}

interface TeamLite { id: string; name: string; icon?: string | null; color?: string | null; members: { user_id: string; username: string }[] }
interface Invitation { id: string; email: string; role: string; status: string; created_at?: string | null; invite_url?: string | null; emailed?: boolean | null }

function sentAgo(iso?: string | null): string {
  if (!iso) return '';
  const d = Math.floor((Date.now() - new Date(iso).getTime()) / 86_400_000);
  return d <= 0 ? 'Sent today' : d === 1 ? 'Sent yesterday' : `Sent ${d} days ago`;
}

const GRID = 'grid grid-cols-[minmax(0,2.3fr)_minmax(0,1.7fr)_150px_32px] items-center gap-4 px-3.5';

/** The Members tab of Members & teams: search, role filters, Invite, and one compact row per member
 *  (teams, role, actions). Agents are listed with their key status; invitations fold into one row.
 *  Owners and Admins manage; the API enforces it. */
export function MembersTab({ slug, refreshKey }: { slug: string; refreshKey?: unknown }) {
  const { user: currentUser } = useCurrentUser();
  const { data: members, loading, error, refetch } = useApi<Member[]>(`/workspaces/${slug}/members`);
  // The page creates agents (icon on the tabs bar); reload the roster when it says so.
  useEffect(() => { if (refreshKey) void refetch(); }, [refreshKey]); // eslint-disable-line react-hooks/exhaustive-deps

  const [teams, setTeams] = useState<TeamLite[]>([]);
  const loadTeams = useCallback(() => {
    apiFetch<TeamLite[]>(`/workspaces/${slug}/teams`).then((t) => setTeams(Array.isArray(t) ? t : [])).catch(() => setTeams([]));
  }, [slug]);
  useEffect(() => { loadTeams(); }, [loadTeams]);

  const list = members ?? [];
  const myRole = list.find((m) => m.username === currentUser?.username)?.role;
  const canManage = myRole === 'owner' || myRole === 'admin';

  const [invites, setInvites] = useState<Invitation[]>([]);
  const loadInvites = useCallback(() => {
    apiFetch<Invitation[]>(`/workspaces/${slug}/invitations`).then((r) => setInvites(Array.isArray(r) ? r : [])).catch(() => setInvites([]));
  }, [slug]);
  useEffect(() => { if (canManage) loadInvites(); }, [canManage, loadInvites]);
  const pending = invites.filter((i) => i.status === 'pending');
  const [showInvites, setShowInvites] = useState(false);

  const [query, setQuery] = useState('');
  const [filter, setFilter] = useState<Filter>('all');
  const [actionError, setActionError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [busyUser, setBusyUser] = useState<string | null>(null);
  // A freshly minted/rotated agent key to reveal once (never re-fetchable).
  const [revealKey, setRevealKey] = useState<{ username: string; api_key: string } | null>(null);

  const teamsOf = (username: string) => teams.filter((t) => t.members.some((x) => x.username === username));

  async function run(username: string | null, fn: () => Promise<unknown>, failMsg: string) {
    setBusyUser(username); setActionError(null);
    try { await fn(); } catch (e: any) { setActionError(e?.message || failMsg); } finally { setBusyUser(null); }
  }
  const changeRole = (username: string, role: string) => run(username, async () => {
    await apiFetch(`/workspaces/${slug}/members/${username}`, { method: 'PATCH', body: JSON.stringify({ role }) });
    await refetch();
  }, 'Failed to update role');
  const removeMember = (username: string) => {
    if (!confirm(`Remove ${username} from this workspace?`)) return;
    void run(username, async () => {
      await apiFetch(`/workspaces/${slug}/members/${username}`, { method: 'DELETE' });
      await refetch(); loadTeams();
    }, 'Failed to remove member');
  };
  const toggleTeam = (m: Member, t: TeamLite) => run(m.username, async () => {
    const inTeam = t.members.find((x) => x.username === m.username);
    if (inTeam) await apiFetch(`/workspaces/${slug}/teams/${t.id}/members/${inTeam.user_id}`, { method: 'DELETE' });
    else await apiFetch(`/workspaces/${slug}/teams/${t.id}/members`, { method: 'POST', body: JSON.stringify({ username: m.username }) });
    loadTeams();
  }, 'Failed to change teams');
  async function rotateKey(username: string) {
    if (!confirm(`Rotate the API key for ${username}? Its current key stops working immediately.`)) return;
    const days = window.prompt('New key expires in how many days? (leave blank for never)', '90');
    if (days === null) return;
    const n = days.trim() ? Number(days.trim()) : null;
    if (n !== null && (!Number.isInteger(n) || n < 1 || n > 730)) { setActionError('Expiry must be a whole number of days between 1 and 730'); return; }
    await run(username, async () => {
      const res = await apiFetch<{ username: string; api_key: string }>(
        `/workspaces/${slug}/members/agents/${username}/rotate-key`,
        { method: 'POST', body: JSON.stringify(n ? { expires_in_days: n } : {}) },
      );
      setRevealKey({ username: res.username, api_key: res.api_key });
      await refetch();
    }, 'Failed to rotate key');
  }
  const resend = (inv: Invitation) => run(null, async () => {
    // Re-inviting replaces the pending invite with a fresh link (and emails it again).
    await apiFetch(`/workspaces/${slug}/invitations`, { method: 'POST', body: JSON.stringify({ email: inv.email, role: inv.role }) });
    setNotice(`Invite sent again to ${inv.email}`); loadInvites();
  }, 'Failed to resend invite');
  const revoke = (inv: Invitation) => run(null, async () => {
    await apiFetch(`/workspaces/${slug}/invitations/${inv.id}`, { method: 'DELETE' });
    loadInvites();
  }, 'Failed to revoke invite');

  // People first, then agents.
  // A steady order (the API's order shifts after a role change): owner first, then people A–Z, then agents A–Z.
  const ordered = useMemo(() => {
    const byName = (a: Member, b: Member) => a.username.localeCompare(b.username);
    const people = list.filter((m) => m.user_type !== 'agent').sort((a, b) => Number(b.role === 'owner') - Number(a.role === 'owner') || byName(a, b));
    return [...people, ...list.filter((m) => m.user_type === 'agent').sort(byName)];
  }, [list]);
  const q = query.trim().toLowerCase();
  const active = FILTERS.find((f) => f.key === filter)!;
  const shown = ordered.filter((m) => active.match(m) && (!q || m.username.toLowerCase().includes(q) || (m.email || '').toLowerCase().includes(q)));

  return (
    <div>
      {/* Toolbar: search, role filters, Invite */}
      <div className="mb-3 flex flex-wrap items-center gap-2">
        <RepoSearch value={query} onChange={setQuery} placeholder="Search members…" />
        {/* Role filters in one inset well: the chosen filter is the raised white thumb. */}
        <div role="group" aria-label="Filter by role" className="inset-well inline-flex h-8 items-center gap-0.5 rounded-[10px] p-0.5">
          {FILTERS.map((f) => {
            const n = ordered.filter(f.match).length;
            if (f.key !== 'all' && n === 0) return null;
            const on = filter === f.key;
            return (
              <button key={f.key} type="button" aria-pressed={on} onClick={() => setFilter(f.key)}
                className={cn('inline-flex h-[26px] items-center gap-1.5 rounded-[7px] px-2.5 text-[12.5px] font-medium outline-none transition-colors focus-visible:ring-2 focus-visible:ring-ring',
                  on ? 'inset-well-thumb' : 'text-foreground/70 hover:bg-card/50 hover:text-foreground')}>
                {f.label}<span className="tabular-nums text-muted-foreground">{n}</span>
              </button>
            );
          })}
        </div>
        {canManage && (
          <div className="ml-auto">
            <InvitePopover slug={slug} onDone={(msg) => { setNotice(msg); void refetch(); loadInvites(); }} />
          </div>
        )}
      </div>

      {notice && (
        <p role="status" className="mb-2 flex items-center gap-1.5 text-[12.5px] text-emerald-700 dark:text-emerald-400">
          <Check className="h-3.5 w-3.5" /> {notice}
          <button type="button" onClick={() => setNotice(null)} aria-label="Dismiss" className="ml-1 text-muted-foreground hover:text-foreground"><X className="h-3 w-3" /></button>
        </p>
      )}
      {actionError && <p role="alert" className="mb-2 text-[12.5px] text-red-600">{actionError}</p>}

      {loading ? (
        <div className="flex justify-center py-10"><Loader2 className="h-6 w-6 animate-spin text-muted-foreground" /></div>
      ) : error ? (
        <p className="py-4 text-sm text-red-600">{error}</p>
      ) : (
        <div>
          <div className={cn(GRID, 'pb-2 text-[10.5px] font-semibold uppercase tracking-wide text-muted-foreground')}>
            <span>Name</span>
            <span>Teams</span>
            <span className="flex items-center gap-1">
              Role
              <RoleGuideButton slug={slug} />
            </span>
            <span />
          </div>

          <div className="overflow-hidden rounded-xl border border-border bg-card">
            {shown.length === 0 && (
              <p className="px-4 py-6 text-center text-[13px] text-muted-foreground">No members match.</p>
            )}
            {shown.map((m) => {
              const isSelf = currentUser?.username === m.username;
              const isAgent = m.user_type === 'agent';
              const ks = keyStatus(m);
              const mine = teamsOf(m.username);
              // Older "member" roles can be moved to one of the three as well.
              const assignable = ['admin', 'user', 'customer', 'member'].includes(m.role);
              const busy = busyUser === m.username;
              return (
                <div key={m.username} className={cn(GRID, 'border-t border-border/70 py-2.5 first:border-t-0')}>
                  <span className="flex min-w-0 items-center gap-2.5">
                    <PersonAvatar m={m} />
                    <span className="min-w-0">
                      <span className="flex items-center gap-1.5">
                        <span className="truncate text-[13.5px] font-semibold">{m.username}</span>
                        {isSelf && <span className="rounded border border-border px-1 text-[10.5px] text-muted-foreground">you</span>}
                        {isAgent && <span className="rounded border border-border px-1 text-[10.5px] text-muted-foreground">agent</span>}
                      </span>
                      {ks ? (
                        <span className={cn('block truncate text-[12px]', ks.warn ? 'text-amber-700 dark:text-amber-400' : 'text-muted-foreground')}>{ks.text}</span>
                      ) : m.email ? (
                        <span className="block truncate text-[12px] text-muted-foreground">{m.email}</span>
                      ) : null}
                    </span>
                  </span>
                  <span className="flex min-w-0 flex-wrap gap-1">
                    {mine.length === 0 ? <span className="text-muted-foreground">—</span> : mine.map((t) => (
                      <span key={t.id} className="inline-flex h-5 max-w-full items-center gap-1 truncate rounded-full bg-muted px-2 text-[11.5px] text-foreground/85">
                        <TeamIcon name={t.name} icon={t.icon} color={t.color} size="sm" className="-ml-1 h-4 w-4" />{t.name}
                      </span>
                    ))}
                  </span>
                  <span>
                    {busy ? <Loader2 className="h-4 w-4 animate-spin text-muted-foreground" /> : canManage && assignable && !isAgent ? (
                      <RoleSelect value={m.role} onChange={(r) => void changeRole(m.username, r)} label={`Role for ${m.username}`} />
                    ) : (
                      <span className="inline-flex h-7 items-center rounded-md border border-border px-2 text-[12.5px]">{isAgent ? 'Agent' : roleLabel(m.role)}</span>
                    )}
                  </span>
                  <span>
                    <DropdownMenu>
                      <DropdownMenuTrigger asChild>
                        <button type="button" aria-label={`Actions for ${m.username}`}
                          className="grid h-7 w-7 place-items-center rounded-md text-muted-foreground outline-none hover:bg-muted hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring">
                          <MoreHorizontal className="h-4 w-4" />
                        </button>
                      </DropdownMenuTrigger>
                      <DropdownMenuContent align="end" className="w-52">
                        {canManage && teams.length > 0 && (
                          <DropdownMenuSub>
                            <DropdownMenuSubTrigger><Users2 className="mr-2 h-3.5 w-3.5" /> Teams</DropdownMenuSubTrigger>
                            <DropdownMenuSubContent className="w-52">
                              {teams.map((t) => {
                                const on = t.members.some((x) => x.username === m.username);
                                return (
                                  <DropdownMenuItem key={t.id} onSelect={(e) => { e.preventDefault(); void toggleTeam(m, t); }}>
                                    <span className="mr-2 grid w-3.5 place-items-center">{on && <Check className="h-3.5 w-3.5 text-primary" />}</span>
                                    <TeamIcon name={t.name} icon={t.icon} color={t.color} size="sm" className="mr-1.5" />
                                    <span className="truncate">{t.name}</span>
                                  </DropdownMenuItem>
                                );
                              })}
                            </DropdownMenuSubContent>
                          </DropdownMenuSub>
                        )}
                        {m.email && !isAgent && (
                          <DropdownMenuItem onSelect={() => { void navigator.clipboard?.writeText(m.email!); setNotice(`Copied ${m.email}`); }}>
                            <Copy className="mr-2 h-3.5 w-3.5" /> Copy email
                          </DropdownMenuItem>
                        )}
                        {canManage && isAgent && (
                          <DropdownMenuItem onSelect={() => void rotateKey(m.username)}><KeyRound className="mr-2 h-3.5 w-3.5" /> Rotate key</DropdownMenuItem>
                        )}
                        {canManage && m.role !== 'owner' && (
                          <>
                            <DropdownMenuSeparator />
                            <DropdownMenuItem onSelect={() => removeMember(m.username)} className="text-red-600 focus:text-red-600">
                              <Trash2 className="mr-2 h-3.5 w-3.5" /> Remove from workspace
                            </DropdownMenuItem>
                          </>
                        )}
                        {!canManage && !(m.email && !isAgent) && (
                          <DropdownMenuItem disabled>No actions</DropdownMenuItem>
                        )}
                      </DropdownMenuContent>
                    </DropdownMenu>
                  </span>
                </div>
              );
            })}

            {/* Pending invitations, folded into one row. */}
            {canManage && pending.length > 0 && (
              <>
                <button type="button" onClick={() => setShowInvites((v) => !v)} aria-expanded={showInvites}
                  className={cn(GRID, 'w-full border-t border-border/70 py-2.5 text-left text-[13px] text-muted-foreground outline-none hover:bg-muted/40 focus-visible:bg-muted/50')}>
                  <span className="flex items-center gap-2.5">
                    <span className="grid h-7 w-7 place-items-center rounded-full border border-dashed border-border"><Mail className="h-3.5 w-3.5" /></span>
                    {pending.length} pending invite{pending.length === 1 ? '' : 's'}
                  </span>
                  <span /><span />
                  <ChevronDown className={cn('h-4 w-4 transition-transform', showInvites && 'rotate-180')} />
                </button>
                {showInvites && pending.map((inv) => (
                  <div key={inv.id} className={cn(GRID, 'border-t border-border/70 bg-muted/25 py-2')}>
                    <span className="truncate pl-[38px] text-[13px]">{inv.email}</span>
                    <span className="text-[12px] text-muted-foreground">{sentAgo(inv.created_at)}</span>
                    <span className="flex items-center gap-3">
                      <span className="inline-flex h-7 items-center rounded-md border border-border px-2 text-[12.5px]">{roleLabel(inv.role)}</span>
                      <button type="button" onClick={() => void resend(inv)} className="text-[12.5px] font-medium text-primary hover:underline">Resend</button>
                    </span>
                    <button type="button" onClick={() => void revoke(inv)} aria-label={`Revoke invite for ${inv.email}`} title="Revoke invite"
                      className="grid h-7 w-7 place-items-center rounded-md text-muted-foreground hover:bg-muted hover:text-red-600"><X className="h-3.5 w-3.5" /></button>
                  </div>
                ))}
              </>
            )}
          </div>
        </div>
      )}

      <KeyRevealDialog
        title={revealKey ? `New key — ${revealKey.username}` : ''}
        value={revealKey?.api_key ?? null}
        onClose={() => setRevealKey(null)}
      />
    </div>
  );
}

/** The Role column's ⓘ: opens the role guide on hover or click (a popover, so its link is clickable). */
function RoleGuideButton({ slug }: { slug: string }) {
  const [open, setOpen] = useState(false);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const show = () => { if (timer.current) clearTimeout(timer.current); setOpen(true); };
  const hide = () => { if (timer.current) clearTimeout(timer.current); timer.current = setTimeout(() => setOpen(false), 150); };
  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <button type="button" aria-label="What each role can do" onMouseEnter={show} onMouseLeave={hide}
          className="rounded-full text-muted-foreground outline-none hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring">
          <Info className="h-3.5 w-3.5" />
        </button>
      </PopoverTrigger>
      <PopoverContent side="bottom" align="start" className="w-[340px] p-0 normal-case tracking-normal"
        onMouseEnter={show} onMouseLeave={hide} onOpenAutoFocus={(e) => e.preventDefault()}>
        <RoleGuide slug={slug} />
      </PopoverContent>
    </Popover>
  );
}

/** The role guide (Role column ⓘ): one line per role and a link to the full permissions. */
function RoleGuide({ slug }: { slug: string }) {
  return (
    <div className="overflow-hidden rounded-md text-left">
      <div className="bg-muted/60 px-3 py-2 text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">What each role can do</div>
      {ROLE_INFO.map((r) => (
        <div key={r.value} className="border-t border-border px-3 py-2">
          <div className="text-[12.5px] font-semibold text-foreground">{r.label}</div>
          <div className="text-[11.5px] leading-snug text-muted-foreground">{r.description}</div>
        </div>
      ))}
      <a href={`/workspaces/${slug}/roles`} className="block border-t border-border px-3 py-2 text-[12px] font-semibold text-primary hover:underline">
        See all permissions in Settings › Roles →
      </a>
    </div>
  );
}

/** Role picker with each role's one-line description. */
function RoleSelect({ value, onChange, label }: { value: string; onChange: (r: string) => void; label: string }) {
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <button type="button" aria-label={label}
          className="inline-flex h-7 items-center gap-1 rounded-md border border-border bg-card px-2 text-[12.5px] outline-none hover:bg-muted focus-visible:ring-2 focus-visible:ring-ring">
          {roleLabel(value)} <ChevronDown className="h-3.5 w-3.5 text-muted-foreground" />
        </button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="start" className="w-[290px]">
        {ROLE_INFO.filter((r) => ['admin', 'user', 'customer'].includes(r.value)).map((r) => (
          <DropdownMenuItem key={r.value} onSelect={() => { if (r.value !== value) onChange(r.value); }} className="items-start gap-2 py-2">
            <span className="mt-0.5 grid w-3.5 shrink-0 place-items-center">{r.value === value && <Check className="h-3.5 w-3.5 text-primary" />}</span>
            <span>
              <span className="block text-[13px] font-semibold">{r.label}</span>
              <span className="block text-[11.5px] leading-snug text-muted-foreground">{r.description}</span>
            </span>
          </DropdownMenuItem>
        ))}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}

/** Invite: one box for an email or username. An existing account is added straight away; an email
 *  with no account gets an invitation (emailed when email is set up, and a link to share). */
function InvitePopover({ slug, onDone }: { slug: string; onDone: (msg: string) => void }) {
  const [open, setOpen] = useState(false);
  const [value, setValue] = useState('');
  const [role, setRole] = useState('user');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [link, setLink] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);
  useEffect(() => { if (open) { setValue(''); setRole('user'); setError(null); setLink(null); setCopied(false); } }, [open]);

  async function submit() {
    const v = value.trim();
    if (!v || busy) return;
    setBusy(true); setError(null); setLink(null);
    try {
      const ident = v.includes('@') ? { email: v } : { username: v };
      try {
        await apiFetch(`/workspaces/${slug}/members`, { method: 'POST', body: JSON.stringify({ ...ident, role }) });
        onDone(`${v} added as ${roleLabel(role)}`); setOpen(false); return;
      } catch (e: any) {
        // No account yet → invite by email; anything else is a real error.
        const noAccount = /no account|not found/i.test(e?.message || '');
        if (!(noAccount && v.includes('@'))) throw e;
      }
      const inv = await apiFetch<Invitation>(`/workspaces/${slug}/invitations`, { method: 'POST', body: JSON.stringify({ email: v, role }) });
      onDone(inv.emailed ? `Invite emailed to ${v}` : `Invite created for ${v}`);
      if (inv.invite_url) setLink(inv.invite_url); else setOpen(false);
      setValue('');
    } catch (e: any) { setError(e?.message || 'Failed to invite'); }
    finally { setBusy(false); }
  }

  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <button type="button" className="inline-flex h-8 items-center gap-1.5 rounded-lg bg-primary px-3 text-[13px] font-semibold text-primary-foreground outline-none hover:bg-primary/90 focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2">
          <UserPlus className="h-4 w-4" /> Invite
        </button>
      </PopoverTrigger>
      <PopoverContent align="end" className="w-[340px] p-3.5">
        <div className="mb-2 text-[13.5px] font-semibold">Invite to this workspace</div>
        <Input value={value} onChange={(e) => setValue(e.target.value)} autoFocus aria-label="Email or username"
          placeholder="name@company.com or username" onKeyDown={(e) => { if (e.key === 'Enter') { e.preventDefault(); void submit(); } }} />
        <div role="radiogroup" aria-label="Role" className="mt-2.5 overflow-hidden rounded-lg border border-border">
          {ROLE_INFO.filter((r) => ['admin', 'user', 'customer'].includes(r.value)).map((r) => (
            <button key={r.value} type="button" role="radio" aria-checked={role === r.value} onClick={() => setRole(r.value)}
              className={cn('flex w-full gap-2.5 border-t border-border px-3 py-2 text-left outline-none first:border-t-0 focus-visible:bg-muted', role === r.value ? 'bg-primary/[0.07]' : 'hover:bg-muted/50')}>
              <span className={cn('mt-0.5 h-3.5 w-3.5 shrink-0 rounded-full border', role === r.value ? 'border-[4px] border-primary' : 'border-border')} />
              <span>
                <span className="block text-[13px] font-semibold">{r.label}</span>
                <span className="block text-[11.5px] leading-snug text-muted-foreground">{r.description}</span>
              </span>
            </button>
          ))}
        </div>
        {error && <p className="mt-2 text-[12px] text-red-600">{error}</p>}
        {link && (
          <div className="mt-2 flex items-center gap-2 rounded-md border border-primary/30 bg-primary/5 px-2 py-1.5">
            <span className="min-w-0 flex-1 truncate font-mono text-[11px]">{link}</span>
            <button type="button" onClick={() => { void navigator.clipboard?.writeText(link).then(() => setCopied(true)); }}
              className="shrink-0 text-[12px] font-medium text-primary hover:underline">{copied ? 'Copied' : 'Copy link'}</button>
          </div>
        )}
        <div className="mt-3 flex justify-end">
          <Button size="sm" onClick={() => void submit()} disabled={busy || !value.trim()}>
            {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : 'Send invite'}
          </Button>
        </div>
      </PopoverContent>
    </Popover>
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

export function CreateAgentDialog({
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
            Create a dedicated agent identity with its own API key — it joins this workspace as a member.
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

