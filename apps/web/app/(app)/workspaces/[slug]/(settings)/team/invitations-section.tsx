'use client';

// Invite-by-email (atlas #271/#274). Owner/admin create a tokened invite, copy/share the one-time
// link, and revoke pending ones. The invitee redeems it at /invite/{token} → joins with the invited
// role (workspace membership ⇒ project access). Self-contained; used by the Team page.

import { useEffect, useState } from 'react';
import { apiFetch } from '@/lib/use-api';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Badge } from '@/components/ui/badge';
import { StatusPill } from '@/components/ui/status-pill';
import { Input } from '@/components/ui/input';
import {
  Select, SelectContent, SelectItem, SelectTrigger, SelectValue,
} from '@/components/ui/select';
import { Mail, Send, Loader2, Trash2, Copy, Check } from 'lucide-react';

interface Invitation {
  id: string;
  email: string;
  role: string;
  status: string;
  invite_url?: string | null;
  emailed?: boolean | null;
}

const ROLES = [
  { value: 'admin', label: 'Admin' },
  { value: 'user', label: 'User' },
  { value: 'customer', label: 'Customer' },
];

export function InvitationsSection({ slug, canManage }: { slug: string; canManage: boolean }) {
  const [invites, setInvites] = useState<Invitation[]>([]);
  const [loading, setLoading] = useState(true);
  const [email, setEmail] = useState('');
  const [role, setRole] = useState('user');
  const [sending, setSending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [lastLink, setLastLink] = useState<string | null>(null);
  const [lastEmailed, setLastEmailed] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);

  const load = () => {
    apiFetch<Invitation[]>(`/workspaces/${slug}/invitations`)
      .then((r) => setInvites(Array.isArray(r) ? r : []))
      .catch(() => setInvites([]))
      .finally(() => setLoading(false));
  };
  useEffect(() => { if (canManage) load(); else setLoading(false); }, [slug, canManage]); // eslint-disable-line react-hooks/exhaustive-deps

  async function send() {
    const value = email.trim();
    if (!value) return;
    setSending(true); setError(null); setLastLink(null); setLastEmailed(null); setCopied(false);
    try {
      const inv = await apiFetch<Invitation>(`/workspaces/${slug}/invitations`, {
        method: 'POST', body: JSON.stringify({ email: value, role }),
      });
      if (inv.invite_url) setLastLink(inv.invite_url);
      if (inv.emailed) setLastEmailed(value);
      setEmail('');
      load();
    } catch (e: any) { setError(e?.message || 'Failed to create invitation'); }
    finally { setSending(false); }
  }

  async function revoke(id: string) {
    setError(null);
    try {
      await apiFetch(`/workspaces/${slug}/invitations/${id}`, { method: 'DELETE' });
      load();
    } catch (e: any) { setError(e?.message || 'Failed to revoke invitation'); }
  }

  if (!canManage) return null;
  const pending = invites.filter((i) => i.status === 'pending');

  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2 text-base"><Mail className="h-4 w-4" /> Invitations</CardTitle>
        <CardDescription>Invite people by email — they join with the role you pick.</CardDescription>
      </CardHeader>
      <CardContent className="space-y-3">
        {error && <p className="text-sm text-red-600">{error}</p>}
        <div className="flex flex-wrap items-end gap-2">
          <Input className="min-w-[220px] flex-1" value={email} onChange={(e) => setEmail(e.target.value)} type="email"
            placeholder="teammate@acme.com" onKeyDown={(e) => { if (e.key === 'Enter') send(); }} />
          <Select value={role} onValueChange={setRole}>
            <SelectTrigger className="w-36"><SelectValue /></SelectTrigger>
            <SelectContent>{ROLES.map((r) => <SelectItem key={r.value} value={r.value}>{r.label}</SelectItem>)}</SelectContent>
          </Select>
          <Button onClick={send} disabled={sending || !email.trim()}>
            {sending ? <Loader2 className="h-4 w-4 animate-spin" /> : <><Send className="h-4 w-4 mr-1" /> Invite</>}
          </Button>
        </div>

        {lastEmailed && (
          <p className="flex items-center gap-1.5 text-xs text-emerald-600 dark:text-emerald-500">
            <Check className="h-3.5 w-3.5" /> Invite emailed to {lastEmailed}. You can also share the link below.
          </p>
        )}

        {lastLink && (
          <div className="flex items-center gap-2 rounded-md border border-primary/30 bg-primary/5 px-3 py-2 text-sm">
            <Mail className="h-4 w-4 shrink-0 text-primary" />
            <span className="min-w-0 flex-1 truncate font-mono text-xs">{lastLink}</span>
            <Button size="sm" variant="outline" className="h-7"
              onClick={() => { navigator.clipboard?.writeText(lastLink).then(() => { setCopied(true); setTimeout(() => setCopied(false), 1500); }); }}>
              {copied ? <><Check className="h-3.5 w-3.5 mr-1" /> Copied</> : <><Copy className="h-3.5 w-3.5 mr-1" /> Copy link</>}
            </Button>
          </div>
        )}

        {loading ? (
          <div className="flex justify-center py-4"><Loader2 className="h-4 w-4 animate-spin text-muted-foreground" /></div>
        ) : pending.length === 0 ? (
          <p className="py-1 text-xs text-muted-foreground">No pending invitations.</p>
        ) : (
          <div className="divide-y divide-border rounded-md border">
            {pending.map((inv) => (
              <div key={inv.id} className="flex flex-wrap items-center gap-3 px-3 py-2 text-sm">
                <Mail className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />
                <span className="min-w-0 flex-1 truncate">{inv.email}</span>
                <Badge variant="outline" className="text-xs capitalize">{inv.role}</Badge>
                <StatusPill status="pending" />
                <button type="button" onClick={() => revoke(inv.id)} title="Revoke invitation"
                  className="text-muted-foreground hover:text-red-600">
                  <Trash2 className="h-3.5 w-3.5" />
                </button>
              </div>
            ))}
          </div>
        )}
      </CardContent>
    </Card>
  );
}
