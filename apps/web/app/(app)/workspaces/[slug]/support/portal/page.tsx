'use client';

import { useState } from 'react';
import { useParams } from 'next/navigation';
import { useQuery } from '@tanstack/react-query';
import { apiFetch } from '@/lib/use-api';
import { Card, CardContent } from '@/components/ui/card';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import {
  Dialog, DialogContent, DialogHeader, DialogTitle, DialogFooter, DialogTrigger,
} from '@/components/ui/dialog';
import { Input } from '@/components/ui/input';
import { Textarea } from '@/components/ui/textarea';
import { Label } from '@/components/ui/label';
import {
  Select, SelectContent, SelectItem, SelectTrigger, SelectValue,
} from '@/components/ui/select';
import { LifeBuoy, Loader2, AlertTriangle, Plus } from 'lucide-react';

interface Ticket {
  id: string; channel: string; subject?: string | null; body_normalized: string; status: string; created_at: string;
}

interface Customer { id: string; name: string }

const STATUS_COLOR: Record<string, string> = { open: '#3B82F6', pending: '#F59E0B', resolved: '#10B981', closed: '#94A3B8' };

// Client-facing "my tickets". The API scopes GET .../support/tickets to the
// logged-in client's account(s), so this shows only their own — no staff actions.
export default function SupportPortalPage() {
  const { slug } = useParams<{ slug: string }>();
  const { data, isLoading, isError, error, refetch } = useQuery<Ticket[]>({
    queryKey: ['support-portal-tickets', slug],
    queryFn: () => apiFetch<Ticket[]>(`/workspaces/${slug}/support/tickets?limit=200`),
  });
  const tickets = data ?? [];

  // The account(s) this client belongs to (scoped by the API). A selector only appears
  // when they belong to more than one; a single account is submitted implicitly.
  const { data: customers } = useQuery<Customer[]>({
    queryKey: ['support-portal-customers', slug],
    queryFn: () => apiFetch<Customer[]>(`/workspaces/${slug}/support/customers`),
  });
  const accounts = customers ?? [];

  const [open, setOpen] = useState(false);
  const [subject, setSubject] = useState('');
  const [body, setBody] = useState('');
  const [customerId, setCustomerId] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState<string | null>(null);

  const needsAccountPick = accounts.length > 1;

  async function submit() {
    if (!body.trim()) { setSubmitError('Please describe your issue.'); return; }
    if (needsAccountPick && !customerId) { setSubmitError('Choose which account this is for.'); return; }
    setSubmitting(true); setSubmitError(null);
    try {
      await apiFetch(`/workspaces/${slug}/support/tickets`, {
        method: 'POST',
        body: JSON.stringify({
          // Omit for a single-account client — the API infers it.
          customer_id: customerId || (accounts.length === 1 ? accounts[0].id : null),
          subject: subject.trim() || null,
          body: body.trim(),
        }),
      });
      setOpen(false); setSubject(''); setBody(''); setCustomerId('');
      refetch();
    } catch (e: any) { setSubmitError(e.message || 'Could not submit your ticket'); }
    finally { setSubmitting(false); }
  }

  const submitDialog = (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild>
        <Button size="sm" className="gap-1.5"><Plus className="h-4 w-4" /> Submit a ticket</Button>
      </DialogTrigger>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Submit a support ticket</DialogTitle>
        </DialogHeader>
        <p className="text-sm text-muted-foreground">Tell us what's going wrong and we'll pick it up.</p>
        <div className="space-y-3 py-2">
          {needsAccountPick && (
            <div className="space-y-1">
              <Label>Account</Label>
              <Select value={customerId} onValueChange={setCustomerId}>
                <SelectTrigger className="h-9"><SelectValue placeholder="Select your account…" /></SelectTrigger>
                <SelectContent>
                  {accounts.map((c) => <SelectItem key={c.id} value={c.id}>{c.name}</SelectItem>)}
                </SelectContent>
              </Select>
            </div>
          )}
          <div className="space-y-1">
            <Label htmlFor="portal-subject">Subject <span className="text-muted-foreground">(optional)</span></Label>
            <Input id="portal-subject" value={subject} onChange={(e) => setSubject(e.target.value)}
                   placeholder="Short summary" maxLength={500} />
          </div>
          <div className="space-y-1">
            <Label htmlFor="portal-body">Description</Label>
            <Textarea id="portal-body" value={body} onChange={(e) => setBody(e.target.value)}
                      placeholder="Describe the issue…" rows={5} />
          </div>
          {submitError && <p className="text-sm text-red-600">{submitError}</p>}
        </div>
        <DialogFooter>
          <Button variant="ghost" onClick={() => setOpen(false)} disabled={submitting}>Cancel</Button>
          <Button onClick={submit} disabled={submitting || !body.trim()} className="gap-1.5">
            {submitting && <Loader2 className="h-4 w-4 animate-spin" />} Submit
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );

  return (
    <div className="mx-auto max-w-3xl space-y-6 p-6">
      <div className="flex items-start justify-between gap-4">
        <div>
          <h1 className="flex items-center gap-2 text-2xl font-bold"><LifeBuoy className="h-6 w-6" /> My support tickets</h1>
          <p className="mt-1 text-sm text-muted-foreground">
            Issues you've reported and their status. Submit a ticket here, or via Slack, Teams, or email.
          </p>
        </div>
        {submitDialog}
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
        <p className="py-16 text-center text-sm text-muted-foreground">You have no tickets yet. Submit one above, or report an issue via your connected channel.</p>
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
