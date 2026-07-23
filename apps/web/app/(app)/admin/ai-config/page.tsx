'use client';

import { useState } from 'react';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { apiFetch } from '@/lib/use-api';
import { useCurrentUser } from '@/lib/use-current-user';
import { Card, CardContent } from '@/components/ui/card';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Checkbox } from '@/components/ui/checkbox';
import {
  Select, SelectContent, SelectItem, SelectTrigger, SelectValue,
} from '@/components/ui/select';
import {
  Dialog, DialogContent, DialogHeader, DialogTitle, DialogFooter,
} from '@/components/ui/dialog';
import { Sliders, Loader2, Ban, KeyRound, ShieldAlert } from 'lucide-react';
import { toast } from 'sonner';

interface Ws { id: string; name: string; slug: string }
interface StageStatus {
  stage: string; label: string; kind: string;
  provider: string | null; model: string | null; has_key: boolean; disabled: boolean;
}

const PROVIDERS = ['anthropic', 'openai', 'onyx'];

// Draft for the edit dialog / apply-all form.
interface Draft { provider: string; model: string; api_key: string; disabled: boolean }
const EMPTY: Draft = { provider: '', model: '', api_key: '', disabled: false };

export default function AdminAIConfigPage() {
  const { user, loading: userLoading } = useCurrentUser();
  const qc = useQueryClient();

  const [wsId, setWsId] = useState('');
  const [editing, setEditing] = useState<StageStatus | null>(null);
  const [draft, setDraft] = useState<Draft>(EMPTY);
  const [applyAllOpen, setApplyAllOpen] = useState(false);
  const [applyDraft, setApplyDraft] = useState<Draft>(EMPTY);

  const { data: workspaces } = useQuery<Ws[]>({
    queryKey: ['admin-ai-workspaces'],
    queryFn: () => apiFetch<Ws[]>('/admin/ai-stages/workspaces'),
    enabled: !!user?.isSuperadmin,
  });

  const stagesKey = ['admin-ai-stages', wsId] as const;
  const { data: stages, isLoading: stagesLoading } = useQuery<StageStatus[]>({
    queryKey: stagesKey,
    queryFn: () => apiFetch<StageStatus[]>(`/admin/ai-stages/workspaces/${wsId}/stages`),
    enabled: !!wsId,
  });

  const invalidate = () => qc.invalidateQueries({ queryKey: ['admin-ai-stages', wsId] });

  const saveStage = useMutation({
    mutationFn: (vars: { stage: string; body: Partial<Draft> }) =>
      apiFetch(`/admin/ai-stages/workspaces/${wsId}/stages/${vars.stage}`, {
        method: 'PUT', body: JSON.stringify(vars.body),
      }),
    onSuccess: () => { toast.success('Stage updated'); setEditing(null); invalidate(); },
    onError: (e: any) => toast.error(e.message || 'Update failed'),
  });

  const clearStage = useMutation({
    mutationFn: (stage: string) =>
      apiFetch(`/admin/ai-stages/workspaces/${wsId}/stages/${stage}`, { method: 'DELETE' }),
    onSuccess: () => { toast.success('Stage cleared'); setEditing(null); invalidate(); },
    onError: (e: any) => toast.error(e.message || 'Clear failed'),
  });

  const applyAll = useMutation({
    mutationFn: (body: Partial<Draft>) =>
      apiFetch(`/admin/ai-stages/workspaces/${wsId}/apply-all`, {
        method: 'PUT', body: JSON.stringify(body),
      }),
    onSuccess: () => { toast.success('Applied to all stages'); setApplyAllOpen(false); setApplyDraft(EMPTY); invalidate(); },
    onError: (e: any) => toast.error(e.message || 'Apply failed'),
  });

  function openEdit(s: StageStatus) {
    setEditing(s);
    setDraft({ provider: s.provider || '', model: s.model || '', api_key: '', disabled: s.disabled });
  }

  // Only send fields the admin touched; blank key = keep existing (empty string would clear).
  function editBody(): Partial<Draft> {
    const b: any = { provider: draft.provider || '', model: draft.model || '', disabled: draft.disabled };
    if (draft.api_key.trim()) b.api_key = draft.api_key.trim();
    return b;
  }

  if (userLoading) {
    return <div className="flex justify-center py-16 text-muted-foreground"><Loader2 className="h-5 w-5 animate-spin" /></div>;
  }
  if (!user?.isSuperadmin) {
    return (
      <div className="mx-auto max-w-md py-16 text-center">
        <ShieldAlert className="mx-auto mb-3 h-10 w-10 text-muted-foreground/50" />
        <h1 className="text-lg font-semibold">Platform admins only</h1>
        <p className="mt-1 text-sm text-muted-foreground">This dashboard is restricted to platform superadmins.</p>
      </div>
    );
  }

  return (
    <div className="container space-y-6 py-8">
      <div>
        <h1 className="flex items-center gap-2 text-2xl font-bold"><Sliders className="h-6 w-6" /> Platform AI</h1>
        <p className="mt-1 text-sm text-muted-foreground">
          Platform-admin control across <strong>all workspaces</strong>. Set the default provider, model, and key each
          workspace uses per AI stage, or hard-disable a stage (a cost cap owners can&apos;t override). Precedence:
          admin&nbsp;disable → owner override → admin default. A workspace owner tunes their own workspace under its
          &ldquo;AI&nbsp;Models&rdquo; tab.
        </p>
      </div>

      <div className="flex flex-wrap items-end gap-3">
        <div className="space-y-1">
          <Label className="text-xs">Workspace</Label>
          <Select value={wsId} onValueChange={setWsId}>
            <SelectTrigger className="h-9 w-72"><SelectValue placeholder="Select a workspace…" /></SelectTrigger>
            <SelectContent>
              {(workspaces ?? []).map((w) => (
                <SelectItem key={w.id} value={w.id}>{w.name} <span className="text-muted-foreground">({w.slug})</span></SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>
        {wsId && (
          <Button variant="outline" size="sm" onClick={() => { setApplyDraft(EMPTY); setApplyAllOpen(true); }}>
            Apply to all stages…
          </Button>
        )}
      </div>

      {wsId && stagesLoading && (
        <div className="flex justify-center py-12 text-muted-foreground"><Loader2 className="mr-2 h-5 w-5 animate-spin" /> Loading stages…</div>
      )}

      {wsId && !stagesLoading && (
        <div className="space-y-2">
          {(stages ?? []).map((s) => (
            <Card key={s.stage} className={s.disabled ? 'border-red-300 dark:border-red-800' : undefined}>
              <CardContent className="flex flex-wrap items-center gap-3 py-3">
                <div className="min-w-0 flex-1">
                  <div className="flex items-center gap-2">
                    <span className="font-medium">{s.label}</span>
                    <Badge variant="secondary" className="text-[10px]">{s.kind}</Badge>
                    {s.disabled && <Badge variant="outline" className="gap-1 border-red-400 text-[10px] text-red-600"><Ban className="h-3 w-3" /> disabled</Badge>}
                  </div>
                  <div className="mt-0.5 text-xs text-muted-foreground">
                    {s.provider || '—'} · {s.model || 'default model'} ·{' '}
                    {s.has_key
                      ? <span className="text-emerald-600"><KeyRound className="mr-0.5 inline h-3 w-3" />key set</span>
                      : <span>no key</span>}
                  </div>
                </div>
                <Button size="sm" variant="outline" onClick={() => openEdit(s)}>Edit</Button>
              </CardContent>
            </Card>
          ))}
        </div>
      )}

      {/* Per-stage edit dialog */}
      <Dialog open={!!editing} onOpenChange={(o) => !o && setEditing(null)}>
        <DialogContent>
          <DialogHeader><DialogTitle>{editing?.label}</DialogTitle></DialogHeader>
          <div className="space-y-3 py-1">
            <StageForm draft={draft} setDraft={setDraft} showDisable />
          </div>
          <DialogFooter className="justify-between sm:justify-between">
            <Button variant="ghost" className="text-red-600" disabled={clearStage.isPending}
                    onClick={() => editing && clearStage.mutate(editing.stage)}>Clear config</Button>
            <div className="flex gap-2">
              <Button variant="ghost" onClick={() => setEditing(null)}>Cancel</Button>
              <Button disabled={saveStage.isPending}
                      onClick={() => editing && saveStage.mutate({ stage: editing.stage, body: editBody() })}>
                {saveStage.isPending && <Loader2 className="mr-1 h-4 w-4 animate-spin" />} Save
              </Button>
            </div>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      {/* Apply-to-all dialog */}
      <Dialog open={applyAllOpen} onOpenChange={setApplyAllOpen}>
        <DialogContent>
          <DialogHeader><DialogTitle>Apply to all stages</DialogTitle></DialogHeader>
          <p className="text-sm text-muted-foreground">Sets these values on every AI stage for this workspace.</p>
          <div className="space-y-3 py-1"><StageForm draft={applyDraft} setDraft={setApplyDraft} showDisable /></div>
          <DialogFooter>
            <Button variant="ghost" onClick={() => setApplyAllOpen(false)}>Cancel</Button>
            <Button disabled={applyAll.isPending} onClick={() => applyAll.mutate({
              provider: applyDraft.provider || '', model: applyDraft.model || '',
              disabled: applyDraft.disabled,
              ...(applyDraft.api_key.trim() ? { api_key: applyDraft.api_key.trim() } : {}),
            })}>
              {applyAll.isPending && <Loader2 className="mr-1 h-4 w-4 animate-spin" />} Apply to all
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}

function StageForm({ draft, setDraft, showDisable }:
  { draft: Draft; setDraft: (d: Draft) => void; showDisable?: boolean }) {
  return (
    <>
      <div className="space-y-1">
        <Label className="text-xs">Provider</Label>
        <Select value={draft.provider} onValueChange={(v) => setDraft({ ...draft, provider: v })}>
          <SelectTrigger className="h-9"><SelectValue placeholder="Select provider…" /></SelectTrigger>
          <SelectContent>{PROVIDERS.map((p) => <SelectItem key={p} value={p}>{p}</SelectItem>)}</SelectContent>
        </Select>
      </div>
      <div className="space-y-1">
        <Label className="text-xs">Model</Label>
        <Input value={draft.model} onChange={(e) => setDraft({ ...draft, model: e.target.value })}
               placeholder="e.g. claude-sonnet-5 (blank = default)" />
      </div>
      <div className="space-y-1">
        <Label className="text-xs">API key</Label>
        <Input type="password" value={draft.api_key} onChange={(e) => setDraft({ ...draft, api_key: e.target.value })}
               placeholder="blank = keep existing" />
      </div>
      {showDisable && (
        <label className="flex items-center gap-2 text-sm">
          <Checkbox checked={draft.disabled} onCheckedChange={(v) => setDraft({ ...draft, disabled: !!v })} />
          Hard-disable this stage (owner cannot enable it)
        </label>
      )}
    </>
  );
}
