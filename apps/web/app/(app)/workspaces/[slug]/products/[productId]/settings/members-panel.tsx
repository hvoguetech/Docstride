'use client';

// Product members — the pivot's per-product access control. A product admin grants EXISTING workspace
// members access to this product (by username or email) and sets their role; a plain member only sees
// the products they belong to. Workspace admins always have access and are shown read-only here.

import { useState } from 'react';
import { toast } from 'sonner';
import { apiFetch, useApi } from '@/lib/use-api';
import { Button } from '@/components/ui/button';
import { Loader2, Plus, X, Shield } from 'lucide-react';
import { Panel } from '../../product-shared';

interface Member { username: string; email?: string | null; role: string; is_workspace_admin: boolean }

function initials(s?: string | null) {
  if (!s) return '?';
  const p = s.replace(/[^a-zA-Z0-9]+/g, ' ').trim().split(' ').filter(Boolean);
  return ((p[0]?.[0] ?? '') + (p[1]?.[0] ?? '')).toUpperCase() || s.slice(0, 2).toUpperCase();
}
const roleLabel = (r: string) => (r === 'product_admin' ? 'Product admin' : 'Member');

export function MembersPanel({ slug, productId, canManage }: {
  slug: string; productId: string; canManage: boolean;
}) {
  const { data, loading, refetch } = useApi<Member[]>(`/workspaces/${slug}/products/${productId}/members`);
  const members = data ?? [];
  const [ident, setIdent] = useState('');
  const [role, setRole] = useState('member');
  const [adding, setAdding] = useState(false);
  const [busyUser, setBusyUser] = useState<string | null>(null);

  async function add() {
    const v = ident.trim();
    if (!v || adding) return;
    setAdding(true);
    try {
      await apiFetch(`/workspaces/${slug}/products/${productId}/members`, {
        method: 'POST', body: JSON.stringify({ username: v, role }),
      });
      toast.success('Added to this product');
      setIdent(''); setRole('member'); await refetch();
    } catch (e: any) { toast.error(e?.message || 'Could not add that person'); }
    finally { setAdding(false); }
  }
  async function changeRole(username: string, r: string) {
    setBusyUser(username);
    try {
      await apiFetch(`/workspaces/${slug}/products/${productId}/members/${username}`, {
        method: 'PATCH', body: JSON.stringify({ role: r }),
      });
      await refetch();
    } catch (e: any) { toast.error(e?.message || 'Could not change the role'); }
    finally { setBusyUser(null); }
  }
  async function remove(username: string) {
    if (!confirm(`Remove ${username} from this product?`)) return;
    setBusyUser(username);
    try {
      await apiFetch(`/workspaces/${slug}/products/${productId}/members/${username}`, { method: 'DELETE' });
      await refetch();
    } catch (e: any) { toast.error(e?.message || 'Could not remove that person'); }
    finally { setBusyUser(null); }
  }

  return (
    <Panel title="Members" meta={members.length ? `${members.length} ${members.length === 1 ? 'person' : 'people'}` : undefined}>
      {canManage && (
        <div className="flex flex-wrap items-center gap-2 border-b border-border px-4 py-3">
          <input
            value={ident}
            onChange={(e) => setIdent(e.target.value)}
            onKeyDown={(e) => { if (e.key === 'Enter') add(); }}
            placeholder="Add by username or email…"
            className="h-9 min-w-0 flex-1 rounded-md border bg-background px-2.5 text-sm"
          />
          <select value={role} onChange={(e) => setRole(e.target.value)} className="h-9 rounded-md border bg-background px-2 text-sm">
            <option value="member">Member</option>
            <option value="product_admin">Product admin</option>
          </select>
          <Button size="sm" onClick={add} disabled={adding || !ident.trim()} className="gap-1.5">
            {adding ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Plus className="h-3.5 w-3.5" />} Add
          </Button>
        </div>
      )}

      <div className="px-4 py-1.5">
        {loading ? (
          <div className="flex justify-center py-6"><Loader2 className="h-5 w-5 animate-spin text-muted-foreground" /></div>
        ) : members.length ? (
          <div className="divide-y divide-border">
            {members.map((m) => (
              <div key={m.username} className="flex items-center gap-3 py-2.5">
                <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-primary/10 text-[11px] font-semibold text-primary">{initials(m.username)}</span>
                <div className="min-w-0 flex-1">
                  <div className="truncate text-[13.5px] font-medium">{m.username}</div>
                  {m.email && <div className="truncate text-[11.5px] text-muted-foreground">{m.email}</div>}
                </div>
                {m.is_workspace_admin ? (
                  <span className="inline-flex items-center gap-1 rounded-full bg-muted px-2 py-0.5 text-[11px] text-muted-foreground"><Shield className="h-3 w-3" /> Workspace admin</span>
                ) : canManage ? (
                  <>
                    <select
                      value={m.role} disabled={busyUser === m.username}
                      onChange={(e) => changeRole(m.username, e.target.value)}
                      className="h-8 rounded-md border bg-background px-2 text-xs"
                    >
                      <option value="member">Member</option>
                      <option value="product_admin">Product admin</option>
                    </select>
                    <button
                      onClick={() => remove(m.username)} disabled={busyUser === m.username} title="Remove from product"
                      className="rounded p-1 text-muted-foreground transition-colors hover:bg-destructive/10 hover:text-destructive"
                    >
                      {busyUser === m.username ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <X className="h-3.5 w-3.5" />}
                    </button>
                  </>
                ) : (
                  <span className="rounded-full bg-muted px-2 py-0.5 text-[11px] text-muted-foreground">{roleLabel(m.role)}</span>
                )}
              </div>
            ))}
          </div>
        ) : (
          <p className="py-4 text-sm text-muted-foreground">No members yet.</p>
        )}
      </div>

      {canManage && (
        <p className="border-t border-border px-4 py-2.5 text-[11.5px] text-muted-foreground">
          You can only add people who are already in this workspace. Workspace admins always have access.
        </p>
      )}
    </Panel>
  );
}
