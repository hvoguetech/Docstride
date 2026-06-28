'use client';

import { useState, useEffect } from 'react';
import Link from 'next/link';
import { useParams, useRouter } from 'next/navigation';
import { useQuery } from '@tanstack/react-query';
import { apiFetch } from '@/lib/use-api';
import { Card, CardContent } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { LifeBuoy, Loader2, AlertTriangle, ChevronRight, Plus } from 'lucide-react';

interface Customer { id: string; name: string; external_ref?: string | null; created_at: string; }
interface Access { is_staff: boolean; is_client: boolean; customer_ids: string[]; }

export default function WorkspaceSupportPage() {
  const { slug } = useParams<{ slug: string }>();
  const router = useRouter();
  const [name, setName] = useState('');
  const [externalRef, setExternalRef] = useState('');
  const [creating, setCreating] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const { data: access } = useQuery<Access>({
    queryKey: ['support-access', slug],
    queryFn: () => apiFetch<Access>(`/workspaces/${slug}/support/access`),
  });

  // A client (not staff) gets the portal, not the console.
  useEffect(() => {
    if (access && !access.is_staff && access.is_client) {
      router.replace(`/workspaces/${slug}/support/portal`);
    }
  }, [access, slug, router]);

  const { data, isLoading, isError, error: qErr, refetch } = useQuery<Customer[]>({
    queryKey: ['support-customers', slug],
    queryFn: () => apiFetch<Customer[]>(`/workspaces/${slug}/support/customers`),
    enabled: !!access?.is_staff,
  });
  const customers = data ?? [];

  async function createCustomer() {
    if (!name.trim()) return;
    setCreating(true);
    setError(null);
    try {
      await apiFetch(`/workspaces/${slug}/support/customers`, {
        method: 'POST',
        body: JSON.stringify({ name: name.trim(), external_ref: externalRef.trim() || null }),
      });
      setName(''); setExternalRef(''); refetch();
    } catch (e: any) {
      setError(e.message || 'Failed to create customer');
    } finally {
      setCreating(false);
    }
  }

  if (access && !access.is_staff) {
    return <div className="p-6 text-sm text-muted-foreground">Redirecting to your portal…</div>;
  }

  return (
    <div className="mx-auto max-w-4xl space-y-6 p-6">
      <div>
        <h1 className="flex items-center gap-2 text-2xl font-bold">
          <LifeBuoy className="h-6 w-6" /> Support — Customers
        </h1>
        <p className="mt-1 text-sm text-muted-foreground">
          Client accounts in this workspace. Each onboards its own channel connectors and client users.
        </p>
      </div>

      <Card>
        <CardContent className="flex flex-wrap items-end gap-3 pt-6">
          <div className="space-y-1.5">
            <label className="text-xs font-medium">Customer name</label>
            <Input value={name} onChange={(e) => setName(e.target.value)} placeholder="Acme Corp" className="h-9 w-56" />
          </div>
          <div className="space-y-1.5">
            <label className="text-xs font-medium">External ref (optional)</label>
            <Input value={externalRef} onChange={(e) => setExternalRef(e.target.value)} placeholder="CRM id / domain" className="h-9 w-56" />
          </div>
          <Button onClick={createCustomer} disabled={creating || !name.trim()} className="gap-1.5">
            {creating ? <Loader2 className="h-4 w-4 animate-spin" /> : <Plus className="h-4 w-4" />} Add customer
          </Button>
        </CardContent>
      </Card>

      {error && (
        <div className="flex items-center gap-2 rounded-lg border border-red-300 bg-red-50 px-4 py-3 text-sm text-red-800">
          <AlertTriangle className="h-4 w-4" /> {error}
        </div>
      )}
      {isLoading && (
        <div className="flex items-center justify-center py-12 text-muted-foreground">
          <Loader2 className="mr-2 h-5 w-5 animate-spin" /> Loading customers…
        </div>
      )}
      {isError && <div className="text-sm text-red-700">{(qErr as Error)?.message || 'Failed to load'}</div>}
      {!isLoading && customers.length === 0 && (
        <p className="py-12 text-center text-sm text-muted-foreground">No customers yet. Add one above.</p>
      )}

      <div className="space-y-2">
        {customers.map((c) => (
          <Card key={c.id}>
            <CardContent className="flex items-center justify-between py-3">
              <div>
                <div className="font-semibold">{c.name}</div>
                {c.external_ref && <div className="text-xs text-muted-foreground">{c.external_ref}</div>}
              </div>
              <div className="flex items-center gap-2">
                <Link href={`/workspaces/${slug}/support/${c.id}/connectors`}>
                  <Button variant="outline" size="sm">Connectors</Button>
                </Link>
                <Link href={`/workspaces/${slug}/support/${c.id}/members`}>
                  <Button variant="outline" size="sm">Members</Button>
                </Link>
                <Link href={`/workspaces/${slug}/support/${c.id}/fields`}>
                  <Button variant="outline" size="sm">Fields</Button>
                </Link>
                <Link href={`/workspaces/${slug}/support/${c.id}/tickets`}>
                  <Button variant="outline" size="sm" className="gap-1">Tickets <ChevronRight className="h-4 w-4" /></Button>
                </Link>
              </div>
            </CardContent>
          </Card>
        ))}
      </div>
    </div>
  );
}
