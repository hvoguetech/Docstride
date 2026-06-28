'use client';

import { useState } from 'react';
import Link from 'next/link';
import { useParams } from 'next/navigation';
import { useQuery } from '@tanstack/react-query';
import { apiFetch } from '@/lib/use-api';
import { Card, CardContent } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { ArrowLeft, Loader2, UserPlus, X, Users } from 'lucide-react';

interface Member { customer_id: string; user_id: string; username?: string | null; email?: string | null; created_at: string; }

export default function CustomerMembersPage() {
  const { slug, customerId } = useParams<{ slug: string; customerId: string }>();
  const [userRef, setUserRef] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [provisioned, setProvisioned] = useState<{ email: string } | null>(null);

  const { data, isLoading, refetch } = useQuery<Member[]>({
    queryKey: ['support-members', slug, customerId],
    queryFn: () => apiFetch<Member[]>(`/workspaces/${slug}/support/customers/${customerId}/members`),
  });
  const members = data ?? [];

  async function add() {
    if (!userRef.trim()) return;
    setBusy(true); setError(null); setProvisioned(null);
    try {
      const res = await apiFetch<any>(`/workspaces/${slug}/support/customers/${customerId}/members`, {
        method: 'POST', body: JSON.stringify({ user: userRef.trim() }),
      });
      if (res?.created_user) setProvisioned({ email: res.email });
      setUserRef(''); refetch();
    } catch (e: any) { setError(e.message || 'Failed to add member'); }
    finally { setBusy(false); }
  }

  async function remove(userId: string) {
    try {
      await apiFetch(`/workspaces/${slug}/support/customers/${customerId}/members/${userId}`, { method: 'DELETE' });
      refetch();
    } catch (e: any) { setError(e.message || 'Failed to remove'); }
  }

  return (
    <div className="mx-auto max-w-2xl space-y-6 p-6">
      <div>
        <Link href={`/workspaces/${slug}/support`}>
          <Button variant="ghost" size="sm" className="-ml-2 gap-1.5"><ArrowLeft className="h-4 w-4" /> Back</Button>
        </Link>
        <h1 className="mt-2 flex items-center gap-2 text-2xl font-bold"><Users className="h-6 w-6" /> Client users</h1>
        <p className="mt-1 text-sm text-muted-foreground">
          Link login users to this account. They sign in with <strong>Google</strong> and see <strong>only this
          account's tickets</strong> (the portal).
        </p>
      </div>

      <Card>
        <CardContent className="flex flex-wrap items-end gap-3 pt-6">
          <div className="space-y-1.5">
            <label className="text-xs font-medium">Username or email</label>
            <Input value={userRef} onChange={(e) => setUserRef(e.target.value)} placeholder="jane@acme.com" className="h-9 w-64" />
          </div>
          <Button onClick={add} disabled={busy || !userRef.trim()} className="gap-1.5">
            {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : <UserPlus className="h-4 w-4" />} Add client user
          </Button>
        </CardContent>
      </Card>

      {provisioned && (
        <div className="rounded-lg border border-green-300 bg-green-50 px-4 py-3 text-sm dark:border-green-700 dark:bg-green-950">
          <div className="font-medium text-green-800 dark:text-green-200">Client login created</div>
          <div className="mt-1 text-green-700 dark:text-green-300">
            <span className="font-mono text-xs">{provisioned.email}</span> can now <strong>Sign in with Google</strong> using that email.
          </div>
        </div>
      )}
      {error && <div className="text-sm text-red-600">{error}</div>}
      {isLoading && (
        <div className="flex items-center justify-center py-10 text-muted-foreground"><Loader2 className="mr-2 h-5 w-5 animate-spin" /> Loading…</div>
      )}
      {!isLoading && members.length === 0 && <p className="py-10 text-center text-sm text-muted-foreground">No client users linked yet.</p>}

      <div className="space-y-2">
        {members.map((m) => (
          <Card key={m.user_id}>
            <CardContent className="flex items-center justify-between py-3">
              <div>
                <div className="font-medium">{m.username || m.email || m.user_id}</div>
                {m.email && m.username && <div className="text-xs text-muted-foreground">{m.email}</div>}
              </div>
              <Button variant="ghost" size="sm" className="text-muted-foreground hover:text-red-600" onClick={() => remove(m.user_id)}>
                <X className="h-4 w-4" />
              </Button>
            </CardContent>
          </Card>
        ))}
      </div>
    </div>
  );
}
