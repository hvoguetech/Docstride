'use client';

import { useState } from 'react';
import Link from 'next/link';
import { useQuery } from '@tanstack/react-query';
import { apiFetch } from '@/lib/use-api';
import { Card, CardContent } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { LifeBuoy, Loader2, AlertTriangle, ChevronRight, Plus } from 'lucide-react';

interface Customer {
  id: string;
  name: string;
  external_ref?: string | null;
  created_at: string;
}

export default function SupportCustomersPage() {
  const [name, setName] = useState('');
  const [externalRef, setExternalRef] = useState('');
  const [creating, setCreating] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const { data, isLoading, isError, error: qErr, refetch } = useQuery<Customer[]>({
    queryKey: ['support-customers'],
    queryFn: () => apiFetch<Customer[]>('/support/customers'),
  });

  const customers = data ?? [];

  async function createCustomer() {
    if (!name.trim()) return;
    setCreating(true);
    setError(null);
    try {
      await apiFetch('/support/customers', {
        method: 'POST',
        body: JSON.stringify({ name: name.trim(), external_ref: externalRef.trim() || null }),
      });
      setName('');
      setExternalRef('');
      refetch();
    } catch (e: any) {
      setError(e.message || 'Failed to create customer');
    } finally {
      setCreating(false);
    }
  }

  return (
    <div className="mx-auto max-w-4xl space-y-6 p-6">
      <div>
        <h1 className="flex items-center gap-2 text-2xl font-bold">
          <LifeBuoy className="h-6 w-6" />
          Support — Customers
        </h1>
        <p className="mt-1 text-sm text-muted-foreground">
          Each customer onboards their own channel connectors (Slack, Gmail). Create a customer, then configure its connectors.
        </p>
      </div>

      <Card>
        <CardContent className="flex flex-wrap items-end gap-3 pt-6">
          <div className="space-y-1.5">
            <label className="text-xs font-medium">Customer name</label>
            <Input value={name} onChange={(e) => setName(e.target.value)}
                   placeholder="Acme Corp" className="h-9 w-56" />
          </div>
          <div className="space-y-1.5">
            <label className="text-xs font-medium">External ref (optional)</label>
            <Input value={externalRef} onChange={(e) => setExternalRef(e.target.value)}
                   placeholder="CRM id / domain" className="h-9 w-56" />
          </div>
          <Button onClick={createCustomer} disabled={creating || !name.trim()} className="gap-1.5">
            {creating ? <Loader2 className="h-4 w-4 animate-spin" /> : <Plus className="h-4 w-4" />}
            Add customer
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
      {isError && (
        <div className="text-sm text-red-700">{(qErr as Error)?.message || 'Failed to load'}</div>
      )}

      {!isLoading && customers.length === 0 && (
        <p className="py-12 text-center text-sm text-muted-foreground">
          No customers yet. Add one above to start onboarding connectors.
        </p>
      )}

      <div className="space-y-2">
        {customers.map((c) => (
          <Card key={c.id}>
            <CardContent className="flex items-center justify-between py-3">
              <div>
                <div className="font-semibold">{c.name}</div>
                {c.external_ref && (
                  <div className="text-xs text-muted-foreground">{c.external_ref}</div>
                )}
              </div>
              <div className="flex items-center gap-2">
                <Link href={`/support/${c.id}/connectors`}>
                  <Button variant="outline" size="sm">Connectors</Button>
                </Link>
                <Link href={`/support/${c.id}/tickets`}>
                  <Button variant="outline" size="sm" className="gap-1">
                    Tickets <ChevronRight className="h-4 w-4" />
                  </Button>
                </Link>
              </div>
            </CardContent>
          </Card>
        ))}
      </div>
    </div>
  );
}
