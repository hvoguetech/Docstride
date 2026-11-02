'use client';

import { Fragment, useState, useEffect } from 'react';
import { useParams } from 'next/navigation';
import { apiFetch, useApi } from '@/lib/use-api';
import { useCurrentUser } from '@/lib/use-current-user';
import { TeamsSection } from './teams-section';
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
import { InvitationsSection } from './invitations-section';
import { SettingsHeader } from '@/components/settings/settings-header';
import {
  Users,
  UserPlus,
  Trash2,
  Loader2,
  ShieldCheck,
  Pencil,
  Eye,
  Bot,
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
  const [showCreateAgent, setShowCreateAgent] = useState(false);
  // A freshly minted/rotated agent key to reveal once (never re-fetchable).
  const [revealKey, setRevealKey] = useState<{ username: string; api_key: string } | null>(null);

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
    const days = window.prompt('New key expires in how many days? (leave blank for never)', '90');
    if (days === null) return;
    const n = days.trim() ? Number(days.trim()) : null;
    if (n !== null && (!Number.isInteger(n) || n < 1 || n > 730)) {
      setActionError('Expiry must be a whole number of days between 1 and 730');
      return;
    }
    setBusyUser(username);
    setActionError(null);
    try {
      const res = await apiFetch<{ username: string; api_key: string }>(
        `/workspaces/${slug}/members/agents/${username}/rotate-key`,
        { method: 'POST', body: JSON.stringify(n ? { expires_in_days: n } : {}) },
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
  // People first, then agents under their own heading (agent-readiness M6).
  const ordered = [...list.filter((m) => m.user_type !== 'agent'), ...list.filter((m) => m.user_type === 'agent')];
  const firstAgent = ordered.find((m) => m.user_type === 'agent')?.username;
  const agentCount = list.filter((m) => m.user_type === 'agent').length;
  const myRole = list.find((m) => m.username === currentUser?.username)?.role;
  const canManage = myRole === 'owner' || myRole === 'admin';

  return (
    <div className="space-y-6">
      <SettingsHeader
        title="Team"
        description={<>Manage who can access <span className="font-medium">{slug}</span> and what they can do.</>}
      />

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

      {/* Members — add a member and the roster live in one container. */}
      <Card>
        <CardHeader>
          <div className="flex items-center justify-between">
            <CardTitle className="flex items-center gap-2 text-base">
              <Users className="h-4 w-4" /> Members
            </CardTitle>
            <Badge variant="secondary">{list.length}</Badge>
          </div>
          <CardDescription>Add an existing user by username or email and assign a role.</CardDescription>
        </CardHeader>
        <CardContent className="space-y-4">
          {/* Add a member */}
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
              {adding ? <Loader2 className="h-4 w-4 animate-spin" /> : <><UserPlus className="h-4 w-4 mr-1" /> Add</>}
            </Button>
          </div>
          {actionError && <p className="text-sm text-red-600">{actionError}</p>}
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
            <div className="divide-y divide-border border-t border-border">
              {ordered.map((m) => {
                const isSelf = currentUser?.username === m.username;
                const isAgent = m.user_type === 'agent';
                const assignable = ROLE_META[m.role] !== undefined;
                const busy = busyUser === m.username;
                return (
                  <Fragment key={m.username}>
                  {m.username === firstAgent && (
                    <div className="flex items-center gap-2 pt-5 pb-2 text-xs font-semibold uppercase tracking-wide text-muted-foreground">
                      <Bot className="h-3.5 w-3.5" /> Agents · {agentCount}
                      <span className="font-normal normal-case tracking-normal">— keys, expiry and last use; mint new ones in Agents &amp; skills</span>
                    </div>
                  )}
                  <div className="flex items-center gap-3 py-3">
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
                      {(() => {
                        const ks = keyStatus(m);
                        return ks ? (
                          <p className={`text-xs truncate ${ks.warn ? 'text-amber-700 dark:text-amber-400' : 'text-muted-foreground'}`}>{ks.text}</p>
                        ) : null;
                      })()}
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
                  </Fragment>
                );
              })}
            </div>
          )}
        </CardContent>
      </Card>

      {/* Agents — a separate card. Note this creates an agent *identity* (a workspace member with
          its own API key that appears in the roster above), which is distinct from the
          "Agents & skills" section that configures what agents do (roles / tools / skills). */}
      <Card>
        <CardContent className="flex flex-col gap-3 py-4 sm:flex-row sm:items-center sm:justify-between">
          <div>
            <div className="flex items-center gap-2 text-sm font-medium">
              <Bot className="h-4 w-4" /> Agents
            </div>
            <p className="mt-1 text-xs text-muted-foreground">
              Create a dedicated agent identity with its own API key — it joins this workspace as a member above.
            </p>
          </div>
          <Button variant="outline" className="shrink-0" onClick={() => setShowCreateAgent(true)}>
            <Bot className="h-4 w-4 mr-1" /> Create agent
          </Button>
        </CardContent>
      </Card>

      {/* Invite by email + Teams (workspace member groups, atlas #404) */}
      <InvitationsSection slug={slug} canManage={canManage} />
      <TeamsSection slug={slug} />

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

