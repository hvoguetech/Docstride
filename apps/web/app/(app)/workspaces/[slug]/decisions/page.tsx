'use client';

// Workspace-level Decisions — the product-workspace is the unit (decision-graph plan, Increment 2/B).
// Decisions are org objects that live at the workspace (company) level; a project/repo is an optional
// tag, not the scope. Each row opens its shared, URL-addressable page to decide + approve.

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
import { GitBranch, Loader2, Plus } from 'lucide-react';
import { toast } from 'sonner';
import { DecisionCard, type Decision } from '@/components/governance/decision-card';

const STATUSES = [
  { key: '', label: 'Any status' },
  { key: 'pending', label: 'Open' },
  { key: 'decided', label: 'Decided' },
];

export default function WorkspaceDecisionsPage() {
  const { slug } = useParams<{ slug: string }>();
  const router = useRouter();
  const [status, setStatus] = useState('');

  const { data: ws } = useQuery<{ id: string; name: string }>({
    queryKey: ['ws', slug],
    queryFn: () => apiFetch<{ id: string; name: string }>(`/workspaces/${slug}`),
  });
  const wsId = ws?.id;

  const statusQ = status ? `&status=${status}` : '';
  const { data, isLoading, isError, error } = useQuery<Decision[]>({
    queryKey: ['ws-decisions', wsId, status],
    enabled: !!wsId,
    queryFn: () => apiFetch<Decision[]>(`/decisions?workspace_id=${wsId}${statusQ}&limit=200`),
  });
  const decisions = data ?? [];
  const openCount = decisions.filter((d) => d.status === 'pending').length;

  const [open, setOpen] = useState(false);
  const [prompt, setPrompt] = useState('');
  const [header, setHeader] = useState('');
  const [optionsText, setOptionsText] = useState('');
  const [ownerName, setOwnerName] = useState('');
  const [creating, setCreating] = useState(false);

  async function create() {
    if (!prompt.trim() || !wsId) return;
    setCreating(true);
    try {
      const options = optionsText.split('\n').map((l) => l.trim()).filter(Boolean).map((label) => ({ label }));
      const created = await apiFetch<{ id: string }>('/decisions', {
        method: 'POST',
        body: JSON.stringify({
          prompt: prompt.trim(), header: header.trim() || null,
          options: options.length ? options : null,
          workspace_id: wsId, owner_username: ownerName.trim() || null,
        }),
      });
      setOpen(false); setPrompt(''); setHeader(''); setOptionsText(''); setOwnerName('');
      router.push(`/workspaces/${slug}/decisions/${created.id}`);
    } catch (e) {
      toast.error(e instanceof Error ? e.message : 'Failed to create decision');
    } finally {
      setCreating(false);
    }
  }

  return (
    <div className="mx-auto max-w-3xl space-y-5 p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h1 className="flex items-center gap-2 text-2xl font-bold"><GitBranch className="h-6 w-6" /> Decisions</h1>
          <p className="mt-1 text-sm text-muted-foreground">
            The choices that shape {ws?.name || 'this workspace'} — raised, decided, and approved as shared objects.
            {status !== 'decided' && openCount > 0 && (
              <span className="ml-1 font-medium text-amber-700 dark:text-amber-300">{openCount} open</span>
            )}
          </p>
        </div>
        <Button size="sm" onClick={() => setOpen(true)}><Plus className="mr-1.5 h-3.5 w-3.5" /> New decision</Button>
      </div>

      <div className="flex flex-wrap items-center gap-2">
        {STATUSES.map((s) => (
          <Button key={s.key} variant={status === s.key ? 'secondary' : 'outline'} size="sm" onClick={() => setStatus(s.key)}>
            {s.label}
          </Button>
        ))}
      </div>

      {isLoading && <div className="flex items-center gap-2 text-sm text-muted-foreground"><Loader2 className="h-4 w-4 animate-spin" /> Loading…</div>}
      {isError && <Card className="border-destructive/40"><CardContent className="py-4 text-sm text-destructive">{(error as Error)?.message || 'Failed to load decisions.'}</CardContent></Card>}
      {!isLoading && !isError && decisions.length === 0 && (
        <Card><CardContent className="py-10 text-center text-sm text-muted-foreground">
          No decisions yet. Raise one with “New decision”, or they appear as agents surface options and specs get clarified.
        </CardContent></Card>
      )}

      <div className="space-y-2">
        {decisions.map((d) => (
          <Link key={d.id} href={`/workspaces/${slug}/decisions/${d.id}`} className="block transition-opacity hover:opacity-90">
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
              <Textarea value={prompt} onChange={(e) => setPrompt(e.target.value)} rows={2} placeholder="e.g. Who can change the refund threshold?" />
            </div>
            <div className="space-y-1.5">
              <label className="text-sm font-medium">Short label <span className="text-muted-foreground">(optional)</span></label>
              <Input value={header} onChange={(e) => setHeader(e.target.value)} placeholder="Threshold owner" />
            </div>
            <div className="space-y-1.5">
              <label className="text-sm font-medium">Alternatives <span className="text-muted-foreground">(one per line, optional)</span></label>
              <Textarea value={optionsText} onChange={(e) => setOptionsText(e.target.value)} rows={3} placeholder={'Admins only\nFinance role\nWorkspace owner'} />
            </div>
            <div className="space-y-1.5">
              <label className="text-sm font-medium">Owner <span className="text-muted-foreground">(username, optional)</span></label>
              <Input value={ownerName} onChange={(e) => setOwnerName(e.target.value)} placeholder="raj" />
            </div>
          </div>
          <DialogFooter>
            <Button variant="ghost" onClick={() => setOpen(false)}>Cancel</Button>
            <Button disabled={creating || !prompt.trim()} onClick={create}>{creating ? <Loader2 className="h-4 w-4 animate-spin" /> : 'Create'}</Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}
