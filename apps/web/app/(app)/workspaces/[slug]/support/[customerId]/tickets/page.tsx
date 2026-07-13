'use client';

import { useState } from 'react';
import Link from 'next/link';
import { useParams } from 'next/navigation';
import { useQuery } from '@tanstack/react-query';
import { apiFetch } from '@/lib/use-api';
import { Card, CardContent } from '@/components/ui/card';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import {
  Select, SelectContent, SelectItem, SelectTrigger, SelectValue,
} from '@/components/ui/select';
import {
  Dialog, DialogContent, DialogHeader, DialogTitle, DialogFooter, DialogTrigger,
} from '@/components/ui/dialog';
import { Input } from '@/components/ui/input';
import { Textarea } from '@/components/ui/textarea';
import { Label } from '@/components/ui/label';
import { ArrowLeft, Loader2, CheckCircle2, ArrowUpRight, Link2, BookUp, Plus } from 'lucide-react';

interface Triage {
  category?: string | null; priority?: string | null;
  routing_destination?: string | null; has_known_issue: boolean;
}

interface Ticket {
  id: string; channel: string; reporter_display?: string | null; reporter_external_id?: string | null;
  subject?: string | null; body_normalized: string; status: string; classification?: string | null;
  promoted_issue_id?: string | null; triage?: Triage | null; created_at: string;
  promoted_issue_number?: number | null; promoted_issue_owner?: string | null; promoted_issue_repo?: string | null;
}

interface Repo { name: string; owner: { username: string } }

const CHANNEL_COLOR: Record<string, string> = { slack: '#611f69', gmail: '#ea4335', teams: '#5059c9', manual: '#94A3B8' };
const PRIORITY_COLOR: Record<string, string> = { P0: '#DC2626', P1: '#EA580C', P2: '#CA8A04', P3: '#64748B' };

function TriageBadges({ t }: { t: Triage }) {
  return (
    <>
      {t.priority && (
        <Badge variant="outline" className="text-[10px] font-semibold"
               style={{ borderColor: PRIORITY_COLOR[t.priority] || '#64748B', color: PRIORITY_COLOR[t.priority] || '#64748B' }}>
          {t.priority}
        </Badge>
      )}
      {t.category && <Badge variant="secondary" className="text-[10px] capitalize">{t.category}</Badge>}
      {t.routing_destination && (
        <Badge variant="outline" className="gap-1 text-[10px]">
          <ArrowUpRight className="h-3 w-3" />{t.routing_destination.replace(/_/g, ' ')}
        </Badge>
      )}
      {t.has_known_issue && (
        <Badge variant="outline" className="gap-1 border-amber-500 text-[10px] text-amber-600">
          <Link2 className="h-3 w-3" /> known issue
        </Badge>
      )}
    </>
  );
}

export default function SupportTicketsPage() {
  const { slug, customerId } = useParams<{ slug: string; customerId: string }>();
  // Promote target as a single "owner/repo" key so it maps cleanly to a <Select>.
  const [target, setTarget] = useState('');
  const [busyId, setBusyId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  // "Log a ticket" (manual intake) dialog state.
  const [logOpen, setLogOpen] = useState(false);
  const [logSubject, setLogSubject] = useState('');
  const [logBody, setLogBody] = useState('');
  const [logging, setLogging] = useState(false);

  const { data, isLoading, refetch } = useQuery<Ticket[]>({
    queryKey: ['support-tickets', slug, customerId],
    queryFn: () => apiFetch<Ticket[]>(`/workspaces/${slug}/support/tickets?customer_id=${customerId}&limit=200`),
  });
  const tickets = data ?? [];

  // Projects the user can promote into (dropdown, so promotion can't 404 on a typo).
  const { data: reposData } = useQuery<{ repositories: Repo[] }>({
    queryKey: ['repos-for-promote'],
    queryFn: () => apiFetch<{ repositories: Repo[] }>(`/repos?limit=200`),
    retry: false,
  });
  const repos = reposData?.repositories ?? [];

  async function promote(id: string) {
    const [owner, repo] = target.split('/');
    if (!owner || !repo) { setError('Pick a target project above before promoting.'); return; }
    setBusyId(id); setError(null);
    try {
      await apiFetch(`/workspaces/${slug}/support/tickets/${id}/promote`, {
        method: 'POST', body: JSON.stringify({ owner, repo }),
      });
      refetch();
    } catch (e: any) { setError(e.message || 'Promote failed'); }
    finally { setBusyId(null); }
  }

  async function logTicket() {
    if (!logBody.trim()) { setError('Describe the issue before logging it.'); return; }
    setLogging(true); setError(null);
    try {
      await apiFetch(`/workspaces/${slug}/support/tickets`, {
        method: 'POST',
        body: JSON.stringify({
          customer_id: customerId,
          subject: logSubject.trim() || null,
          body: logBody.trim(),
        }),
      });
      setLogOpen(false); setLogSubject(''); setLogBody('');
      refetch();
    } catch (e: any) { setError(e.message || 'Could not log the ticket'); }
    finally { setLogging(false); }
  }

  async function ingest(id: string) {
    setBusyId(id); setError(null);
    try {
      const res = await apiFetch<{ enabled: boolean }>(`/workspaces/${slug}/support/tickets/${id}/ingest`, { method: 'POST' });
      if (!res?.enabled) setError('KnowledgeHub (Onyx) is not configured.');
    } catch (e: any) { setError(e.message || 'Ingest failed'); }
    finally { setBusyId(null); }
  }

  return (
    <div className="mx-auto max-w-3xl space-y-6 p-6">
      <div className="flex items-start justify-between gap-4">
        <div>
          <Link href={`/workspaces/${slug}/support`}>
            <Button variant="ghost" size="sm" className="-ml-2 gap-1.5"><ArrowLeft className="h-4 w-4" /> Back</Button>
          </Link>
          <h1 className="mt-2 text-2xl font-bold">Support tickets</h1>
          <p className="mt-1 text-sm text-muted-foreground">Promote a ticket into a tracked Issue (type=ticket) in a project.</p>
        </div>
        <Dialog open={logOpen} onOpenChange={setLogOpen}>
          <DialogTrigger asChild>
            <Button size="sm" className="gap-1.5"><Plus className="h-4 w-4" /> Log a ticket</Button>
          </DialogTrigger>
          <DialogContent>
            <DialogHeader>
              <DialogTitle>Log a ticket</DialogTitle>
            </DialogHeader>
            <p className="text-sm text-muted-foreground">
              Manually record a support request (e.g. reported by phone or in person) for this customer.
            </p>
            <div className="space-y-3 py-2">
              <div className="space-y-1">
                <Label htmlFor="log-subject">Subject <span className="text-muted-foreground">(optional)</span></Label>
                <Input id="log-subject" value={logSubject} onChange={(e) => setLogSubject(e.target.value)}
                       placeholder="Short summary" maxLength={500} />
              </div>
              <div className="space-y-1">
                <Label htmlFor="log-body">Description</Label>
                <Textarea id="log-body" value={logBody} onChange={(e) => setLogBody(e.target.value)}
                          placeholder="What did the customer report?" rows={5} />
              </div>
            </div>
            <DialogFooter>
              <Button variant="ghost" onClick={() => setLogOpen(false)} disabled={logging}>Cancel</Button>
              <Button onClick={logTicket} disabled={logging || !logBody.trim()} className="gap-1.5">
                {logging && <Loader2 className="h-4 w-4 animate-spin" />} Log ticket
              </Button>
            </DialogFooter>
          </DialogContent>
        </Dialog>
      </div>

      <Card>
        <CardContent className="flex flex-wrap items-end gap-3 pt-6">
          <div className="space-y-1">
            <label className="text-xs font-medium">Promote target — project</label>
            <Select value={target} onValueChange={setTarget}>
              <SelectTrigger className="h-9 w-64">
                <SelectValue placeholder="Select a project…" />
              </SelectTrigger>
              <SelectContent>
                {repos.map((r) => (
                  <SelectItem key={`${r.owner.username}/${r.name}`} value={`${r.owner.username}/${r.name}`}>
                    {r.owner.username}/{r.name}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
        </CardContent>
      </Card>

      {error && <div className="text-sm text-red-600">{error}</div>}
      {isLoading && (
        <div className="flex items-center justify-center py-12 text-muted-foreground"><Loader2 className="mr-2 h-5 w-5 animate-spin" /> Loading tickets…</div>
      )}
      {!isLoading && tickets.length === 0 && (
        <p className="py-12 text-center text-sm text-muted-foreground">No tickets yet.</p>
      )}

      <div className="space-y-2">
        {tickets.map((t) => (
          <Card key={t.id}>
            <CardContent className="flex items-start justify-between gap-4 py-3">
              <div className="min-w-0 flex-1 space-y-1">
                <div className="flex flex-wrap items-center gap-2">
                  <Badge variant="outline" className="text-[10px] capitalize"
                         style={{ borderColor: CHANNEL_COLOR[t.channel], color: CHANNEL_COLOR[t.channel] }}>{t.channel}</Badge>
                  <span className="truncate font-medium">{t.subject || t.body_normalized.slice(0, 80)}</span>
                  {t.classification && <Badge variant="secondary" className="text-[10px]">{t.classification}</Badge>}
                </div>
                {t.triage && (
                  <div className="flex flex-wrap items-center gap-1.5"><TriageBadges t={t.triage} /></div>
                )}
                <div className="truncate text-xs text-muted-foreground">{t.body_normalized}</div>
                <div className="text-xs text-muted-foreground">
                  {t.reporter_display || t.reporter_external_id || 'unknown'} · {new Date(t.created_at).toLocaleString()}
                </div>
              </div>
              <div className="flex shrink-0 flex-col items-end gap-1.5">
                {t.promoted_issue_id ? (
                  t.promoted_issue_owner && t.promoted_issue_repo && t.promoted_issue_number ? (
                    <Link href={`/${t.promoted_issue_owner}/${t.promoted_issue_repo}/issues/${t.promoted_issue_number}`}>
                      <Badge variant="outline" className="gap-1 border-green-500 text-green-600 hover:bg-green-50">
                        <CheckCircle2 className="h-3.5 w-3.5" /> Promoted · #{t.promoted_issue_number}
                      </Badge>
                    </Link>
                  ) : (
                    <Badge variant="outline" className="gap-1 border-green-500 text-green-600"><CheckCircle2 className="h-3.5 w-3.5" /> Promoted</Badge>
                  )
                ) : (
                  <Button size="sm" variant="outline" className="gap-1.5" disabled={busyId === t.id} onClick={() => promote(t.id)}>
                    {busyId === t.id ? <Loader2 className="h-4 w-4 animate-spin" /> : <ArrowUpRight className="h-4 w-4" />} Promote
                  </Button>
                )}
                <Button size="sm" variant="ghost" className="gap-1.5 text-muted-foreground" disabled={busyId === t.id} onClick={() => ingest(t.id)}>
                  <BookUp className="h-4 w-4" /> Ingest to KB
                </Button>
              </div>
            </CardContent>
          </Card>
        ))}
      </div>
    </div>
  );
}
