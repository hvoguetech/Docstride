'use client';

import { useState } from 'react';
import { useParams, useRouter } from 'next/navigation';
import Link from 'next/link';
import { useQuery } from '@tanstack/react-query';
import { apiFetch } from '@/lib/use-api';
import { Card, CardContent } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Textarea } from '@/components/ui/textarea';
import { Dialog, DialogContent, DialogHeader, DialogTitle, DialogFooter } from '@/components/ui/dialog';
import { Loader2, Plus } from 'lucide-react';
import { toast } from 'sonner';
import { DecisionCard, type Decision } from './decision-card';

const SOURCES: Array<{ key: string; label: string }> = [
  { key: '', label: 'All' },
  { key: 'manual', label: 'Authored' },
  { key: 'askuserquestion', label: 'In-session' },
  { key: 'spec_mcq', label: 'Spec questions' },
  { key: 'proposal', label: 'Proposals' },
];
const STATUSES: Array<{ key: string; label: string }> = [
  { key: '', label: 'Any status' },
  { key: 'pending', label: 'Open' },
  { key: 'decided', label: 'Decided' },
];

/** The Decisions surface: every option an agent surfaced + the choice a human made, PLUS human-
 *  authored decisions-to-make. Each row links to its URL-addressable page where stakeholders decide
 *  and approve (decision-graph plan). */
export function DecisionsSection() {
  const { owner, repo } = useParams<{ owner: string; repo: string }>();
  const router = useRouter();
  const [source, setSource] = useState('');
  const [status, setStatus] = useState('');

  const { data: repoObj } = useQuery<{ id: string }>({
    queryKey: ['repo', owner, repo],
    queryFn: () => apiFetch<{ id: string }>(`/repos/${owner}/${repo}`),
  });
  const repositoryId = repoObj?.id;

  const srcQ = source ? `&source=${source}` : '';
  const statusQ = status ? `&status=${status}` : '';
  const { data, isLoading, isError, error } = useQuery<Decision[]>({
    queryKey: ['decisions', repositoryId, source, status],
    enabled: !!repositoryId,
    queryFn: () => apiFetch<Decision[]>(`/decisions?repository_id=${repositoryId}${srcQ}${statusQ}&limit=200`),
  });

  const decisions = data ?? [];
  const openCount = decisions.filter((d) => d.status === 'pending').length;

  // Create-a-decision dialog (source='manual').
  const [open, setOpen] = useState(false);
  const [prompt, setPrompt] = useState('');
  const [header, setHeader] = useState('');
  const [optionsText, setOptionsText] = useState('');
  const [ownerName, setOwnerName] = useState('');
  const [creating, setCreating] = useState(false);

  async function create() {
    if (!prompt.trim() || !repositoryId) return;
    setCreating(true);
    try {
      const options = optionsText.split('\n').map((l) => l.trim()).filter(Boolean).map((label) => ({ label }));
      const created = await apiFetch<{ id: string }>('/decisions', {
        method: 'POST',
        body: JSON.stringify({
          prompt: prompt.trim(), header: header.trim() || null,
          options: options.length ? options : null,
          repository_id: repositoryId, owner_username: ownerName.trim() || null,
        }),
      });
      setOpen(false); setPrompt(''); setHeader(''); setOptionsText(''); setOwnerName('');
      router.push(`/${owner}/${repo}/decisions/${created.id}`);
    } catch (e) {
      toast.error(e instanceof Error ? e.message : 'Failed to create decision');
    } finally {
      setCreating(false);
    }
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-sm text-muted-foreground">
          Every choice made here + decisions you raise for the team — each opens as a shared page to
          decide and approve.
          {status !== 'decided' && openCount > 0 && (
            <span className="ml-1 font-medium text-amber-700 dark:text-amber-300">{openCount} open</span>
          )}
        </p>
        <Button size="sm" onClick={() => setOpen(true)}><Plus className="mr-1.5 h-3.5 w-3.5" /> New decision</Button>
      </div>

      <div className="flex flex-wrap items-center gap-2">
        {STATUSES.map((s) => (
          <Button key={s.key} variant={status === s.key ? 'secondary' : 'outline'} size="sm" onClick={() => setStatus(s.key)}>
            {s.label}
          </Button>
        ))}
        <span className="mx-1 h-4 w-px bg-border" />
        {SOURCES.map((s) => (
          <Button key={s.key} variant={source === s.key ? 'secondary' : 'outline'} size="sm" onClick={() => setSource(s.key)}>
            {s.label}
          </Button>
        ))}
      </div>

      {isLoading && (
        <div className="flex items-center gap-2 text-sm text-muted-foreground">
          <Loader2 className="h-4 w-4 animate-spin" /> Loading decisions…
        </div>
      )}
      {isError && (
        <Card className="border-destructive/40">
          <CardContent className="py-4 text-sm text-destructive">
            {(error as Error)?.message || 'Failed to load decisions.'}
          </CardContent>
        </Card>
      )}
      {!isLoading && !isError && decisions.length === 0 && (
        <Card>
          <CardContent className="py-10 text-center text-sm text-muted-foreground">
            No decisions yet. Raise one with “New decision”, or they appear as agents ask questions,
            spec clarifications get answered, and proposals are decided.
          </CardContent>
        </Card>
      )}

      <div className="space-y-2">
        {decisions.map((d) => (
          <Link key={d.id} href={`/${owner}/${repo}/decisions/${d.id}`} className="block transition-opacity hover:opacity-90">
            <DecisionCard d={d} />
          </Link>
        ))}
      </div>

      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent>
          <DialogHeader><DialogTitle>New decision</DialogTitle></DialogHeader>
          <div className="space-y-3">
            <div className="space-y-1.5">
              <label className="text-sm font-medium">Decision to make</label>
              <Textarea value={prompt} onChange={(e) => setPrompt(e.target.value)} rows={2}
                        placeholder="e.g. Who can change the refund threshold?" />
            </div>
            <div className="space-y-1.5">
              <label className="text-sm font-medium">Short label <span className="text-muted-foreground">(optional)</span></label>
              <Input value={header} onChange={(e) => setHeader(e.target.value)} placeholder="Threshold owner" />
            </div>
            <div className="space-y-1.5">
              <label className="text-sm font-medium">Alternatives <span className="text-muted-foreground">(one per line, optional)</span></label>
              <Textarea value={optionsText} onChange={(e) => setOptionsText(e.target.value)} rows={3}
                        placeholder={'Admins only\nFinance role\nWorkspace owner'} />
            </div>
            <div className="space-y-1.5">
              <label className="text-sm font-medium">Owner <span className="text-muted-foreground">(username, optional)</span></label>
              <Input value={ownerName} onChange={(e) => setOwnerName(e.target.value)} placeholder="raj" />
            </div>
          </div>
          <DialogFooter>
            <Button variant="ghost" onClick={() => setOpen(false)}>Cancel</Button>
            <Button disabled={creating || !prompt.trim()} onClick={create}>
              {creating ? <Loader2 className="h-4 w-4 animate-spin" /> : 'Create'}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}
