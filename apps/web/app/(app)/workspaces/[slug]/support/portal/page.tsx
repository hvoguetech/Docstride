'use client';

import { useParams } from 'next/navigation';
import { useQuery } from '@tanstack/react-query';
import { apiFetch } from '@/lib/use-api';
import { Card, CardContent } from '@/components/ui/card';
import { Badge } from '@/components/ui/badge';
import { LifeBuoy, Loader2, AlertTriangle } from 'lucide-react';

interface Ticket {
  id: string; channel: string; subject?: string | null; body_normalized: string; status: string; created_at: string;
}

const STATUS_COLOR: Record<string, string> = { open: '#3B82F6', pending: '#F59E0B', resolved: '#10B981', closed: '#94A3B8' };

// Client-facing "my tickets". The API scopes GET .../support/tickets to the
// logged-in client's account(s), so this shows only their own — no staff actions.
export default function SupportPortalPage() {
  const { slug } = useParams<{ slug: string }>();
  const { data, isLoading, isError, error } = useQuery<Ticket[]>({
    queryKey: ['support-portal-tickets', slug],
    queryFn: () => apiFetch<Ticket[]>(`/workspaces/${slug}/support/tickets?limit=200`),
  });
  const tickets = data ?? [];

  return (
    <div className="mx-auto max-w-3xl space-y-6 p-6">
      <div>
        <h1 className="flex items-center gap-2 text-2xl font-bold"><LifeBuoy className="h-6 w-6" /> My support tickets</h1>
        <p className="mt-1 text-sm text-muted-foreground">
          Issues you've reported and their status. File new issues from Slack, Teams, or email.
        </p>
      </div>

      {isLoading && (
        <div className="flex items-center justify-center py-16 text-muted-foreground"><Loader2 className="mr-2 h-5 w-5 animate-spin" /> Loading your tickets…</div>
      )}
      {isError && (
        <div className="flex items-center gap-2 rounded-lg border border-red-300 bg-red-50 px-4 py-3 text-sm text-red-800">
          <AlertTriangle className="h-4 w-4" /> {(error as Error)?.message || 'Failed to load'}
        </div>
      )}
      {!isLoading && !isError && tickets.length === 0 && (
        <p className="py-16 text-center text-sm text-muted-foreground">You have no tickets yet. Report an issue via your connected channel.</p>
      )}

      <div className="space-y-2">
        {tickets.map((t) => (
          <Card key={t.id}>
            <CardContent className="flex items-center justify-between gap-4 py-3">
              <div className="min-w-0 flex-1">
                <div className="truncate font-medium">{t.subject || t.body_normalized.slice(0, 80)}</div>
                <div className="text-xs text-muted-foreground">via {t.channel} · {new Date(t.created_at).toLocaleString()}</div>
              </div>
              <Badge variant="outline" className="capitalize"
                     style={{ borderColor: STATUS_COLOR[t.status] || '#94A3B8', color: STATUS_COLOR[t.status] || '#94A3B8' }}>
                {t.status}
              </Badge>
            </CardContent>
          </Card>
        ))}
      </div>
    </div>
  );
}
