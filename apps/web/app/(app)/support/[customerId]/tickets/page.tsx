'use client';

import { useState } from 'react';
import Link from 'next/link';
import { useParams } from 'next/navigation';
import { useQuery } from '@tanstack/react-query';
import { apiFetch } from '@/lib/use-api';
import { Card, CardContent } from '@/components/ui/card';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { ArrowLeft, Loader2, CheckCircle2, ArrowUpRight } from 'lucide-react';

interface Ticket {
  id: string;
  channel: string;
  reporter_display?: string | null;
  reporter_external_id?: string | null;
  subject?: string | null;
  body_normalized: string;
  status: string;
  classification?: string | null;
  promoted_issue_id?: string | null;
  created_at: string;
}

const CHANNEL_COLOR: Record<string, string> = {
  slack: '#611f69', gmail: '#ea4335', teams: '#5059c9', manual: '#94A3B8',
};

export default function SupportTicketsPage() {
  const { customerId } = useParams<{ customerId: string }>();
  const [owner, setOwner] = useState('');
  const [repo, setRepo] = useState('');
  const [busyId, setBusyId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const { data, isLoading, refetch } = useQuery<Ticket[]>({
    queryKey: ['support-tickets', customerId],
    queryFn: () => apiFetch<Ticket[]>(`/support/tickets?customer_id=${customerId}`),
  });

  const tickets = data ?? [];

  async function promote(id: string) {
    if (!owner.trim() || !repo.trim()) {
      setError('Set a target owner/repo above before promoting.');
      return;
    }
    setBusyId(id);
    setError(null);
    try {
      await apiFetch(`/support/tickets/${id}/promote`, {
        method: 'POST', body: JSON.stringify({ owner: owner.trim(), repo: repo.trim() }),
      });
      refetch();
    } catch (e: any) {
      setError(e.message || 'Promote failed');
    } finally {
      setBusyId(null);
    }
  }

  return (
    <div className="mx-auto max-w-3xl space-y-6 p-6">
      <div>
        <Link href="/support">
          <Button variant="ghost" size="sm" className="-ml-2 gap-1.5">
            <ArrowLeft className="h-4 w-4" /> Back to customers
          </Button>
        </Link>
        <h1 className="mt-2 text-2xl font-bold">Support tickets</h1>
        <p className="mt-1 text-sm text-muted-foreground">
          Ingested from connectors. Promote a ticket into a tracked Issue (type=ticket) in a project.
        </p>
      </div>

      <Card>
        <CardContent className="flex flex-wrap items-end gap-3 pt-6">
          <div className="space-y-1">
            <label className="text-xs font-medium">Promote target — owner</label>
            <Input value={owner} onChange={(e) => setOwner(e.target.value)} placeholder="alice" className="h-9 w-40" />
          </div>
          <div className="space-y-1">
            <label className="text-xs font-medium">repo</label>
            <Input value={repo} onChange={(e) => setRepo(e.target.value)} placeholder="atlas" className="h-9 w-40" />
          </div>
          <span className="text-xs text-muted-foreground">Issues are created in this project.</span>
        </CardContent>
      </Card>

      {error && <div className="text-sm text-red-600">{error}</div>}

      {isLoading && (
        <div className="flex items-center justify-center py-12 text-muted-foreground">
          <Loader2 className="mr-2 h-5 w-5 animate-spin" /> Loading tickets…
        </div>
      )}

      {!isLoading && tickets.length === 0 && (
        <p className="py-12 text-center text-sm text-muted-foreground">
          No tickets yet. They appear here once a connector ingests an issue.
        </p>
      )}

      <div className="space-y-2">
        {tickets.map((t) => (
          <Card key={t.id}>
            <CardContent className="flex items-start justify-between gap-4 py-3">
              <div className="min-w-0 flex-1 space-y-1">
                <div className="flex flex-wrap items-center gap-2">
                  <Badge variant="outline" className="text-[10px] capitalize"
                         style={{ borderColor: CHANNEL_COLOR[t.channel], color: CHANNEL_COLOR[t.channel] }}>
                    {t.channel}
                  </Badge>
                  <span className="truncate font-medium">{t.subject || t.body_normalized.slice(0, 80)}</span>
                  {t.classification && (
                    <Badge variant="secondary" className="text-[10px]">{t.classification}</Badge>
                  )}
                </div>
                <div className="truncate text-xs text-muted-foreground">{t.body_normalized}</div>
                <div className="text-xs text-muted-foreground">
                  {t.reporter_display || t.reporter_external_id || 'unknown'} · {new Date(t.created_at).toLocaleString()}
                </div>
              </div>
              <div className="shrink-0">
                {t.promoted_issue_id ? (
                  <Badge variant="outline" className="gap-1 border-green-500 text-green-600">
                    <CheckCircle2 className="h-3.5 w-3.5" /> Promoted
                  </Badge>
                ) : (
                  <Button size="sm" variant="outline" className="gap-1.5"
                          disabled={busyId === t.id} onClick={() => promote(t.id)}>
                    {busyId === t.id ? <Loader2 className="h-4 w-4 animate-spin" /> : <ArrowUpRight className="h-4 w-4" />}
                    Promote
                  </Button>
                )}
              </div>
            </CardContent>
          </Card>
        ))}
      </div>
    </div>
  );
}
