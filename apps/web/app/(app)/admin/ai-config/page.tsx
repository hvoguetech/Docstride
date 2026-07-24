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
interface StageBrief {
  stage: string; label: string; kind: string; model: string | null;
  overridden: boolean; disabled: boolean;
}
interface ProviderStatus {
  provider: string; label: string; kinds: string[]; stage_count: number;
  stages: StageBrief[]; has_key: boolean; disabled: boolean;
}

interface Draft { api_key: string; disabled: boolean }
const EMPTY: Draft = { api_key: '', disabled: false };

interface StageDraft { model: string; disabled: boolean }

export default function AdminAIConfigPage() {
  const { user, loading: userLoading } = useCurrentUser();
  const qc = useQueryClient();

  const [wsId, setWsId] = useState('');
  const [editing, setEditing] = useState<ProviderStatus | null>(null);
  const [draft, setDraft] = useState<Draft>(EMPTY);
  const [stageEdit, setStageEdit] = useState<StageBrief | null>(null);
  const [stageDraft, setStageDraft] = useState<StageDraft>({ model: '', disabled: false });

  const { data: workspaces } = useQuery<Ws[]>({
    queryKey: ['admin-ai-workspaces'],
    queryFn: () => apiFetch<Ws[]>('/admin/ai-stages/workspaces'),
    enabled: !!user?.isSuperadmin,
  });

  const provKey = ['admin-ai-providers', wsId] as const;
  const { data: providers, isLoading } = useQuery<ProviderStatus[]>({
    queryKey: provKey,
    queryFn: () => apiFetch<ProviderStatus[]>(`/admin/ai-stages/workspaces/${wsId}/providers`),
    enabled: !!wsId,
  });

  const invalidate = () => qc.invalidateQueries({ queryKey: provKey });

  const save = useMutation({
    mutationFn: (vars: { provider: string; body: Partial<Draft> }) =>
      apiFetch(`/admin/ai-stages/workspaces/${wsId}/providers/${vars.provider}`, {
        method: 'PUT', body: JSON.stringify(vars.body),
      }),
    onSuccess: () => { toast.success('Provider updated'); setEditing(null); invalidate(); },
    onError: (e: any) => toast.error(e.message || 'Update failed'),
  });

  const clear = useMutation({
    mutationFn: (provider: string) =>
      apiFetch(`/admin/ai-stages/workspaces/${wsId}/providers/${provider}`, { method: 'DELETE' }),
    onSuccess: () => { toast.success('Provider cleared'); setEditing(null); invalidate(); },
    onError: (e: any) => toast.error(e.message || 'Clear failed'),
  });

  const saveStage = useMutation({
    mutationFn: (vars: { stage: string; body: Partial<StageDraft> }) =>
      apiFetch(`/admin/ai-stages/workspaces/${wsId}/stages/${vars.stage}`, {
        method: 'PUT', body: JSON.stringify(vars.body),
      }),
    onSuccess: () => { toast.success('Stage updated'); setStageEdit(null); invalidate(); },
    onError: (e: any) => toast.error(e.message || 'Update failed'),
  });

  const resetStage = useMutation({
    mutationFn: (stage: string) =>
      apiFetch(`/admin/ai-stages/workspaces/${wsId}/stages/${stage}`, { method: 'DELETE' }),
    onSuccess: () => { toast.success('Reset to provider default'); setStageEdit(null); invalidate(); },
    onError: (e: any) => toast.error(e.message || 'Reset failed'),
  });

  function openEdit(p: ProviderStatus) {
    setEditing(p);
    setDraft({ api_key: '', disabled: p.disabled });
  }

  function openStageEdit(s: StageBrief) {
    setStageEdit(s);
    setStageDraft({ model: s.overridden ? (s.model || '') : '', disabled: s.disabled });
  }

  // Blank key = keep existing; disabled always sent.
  function editBody(): Partial<Draft> {
    const b: any = { disabled: draft.disabled };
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
          Platform-admin control across <strong>all workspaces</strong>. Set the API key each workspace uses per
          provider (every AI stage on that provider inherits it), or hard-disable a provider (a cost cap owners
          can&apos;t override). Models use each stage&apos;s default. Precedence: admin&nbsp;disable → owner override →
          admin key. Owners bring their own key under their workspace&apos;s &ldquo;AI&nbsp;Models&rdquo; tab.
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
      </div>

      {wsId && isLoading && (
        <div className="flex justify-center py-12 text-muted-foreground"><Loader2 className="mr-2 h-5 w-5 animate-spin" /> Loading providers…</div>
      )}

      {wsId && !isLoading && (
        <div className="space-y-2">
          {(providers ?? []).map((p) => (
            <Card key={p.provider} className={p.disabled ? 'border-red-300 dark:border-red-800' : undefined}>
              <CardContent className="flex flex-wrap items-center gap-3 py-3">
                <div className="min-w-0 flex-1">
                  <div className="flex items-center gap-2">
                    <span className="font-medium">{p.label}</span>
                    {p.kinds.map((k) => <Badge key={k} variant="secondary" className="text-[10px]">{k}</Badge>)}
                    {p.disabled && <Badge variant="outline" className="gap-1 border-red-400 text-[10px] text-red-600"><Ban className="h-3 w-3" /> disabled</Badge>}
                    {p.has_key
                      ? <span className="text-xs text-emerald-600"><KeyRound className="mr-0.5 inline h-3 w-3" />key set</span>
                      : <span className="text-xs text-muted-foreground">no key</span>}
                  </div>
                  <details className="mt-1 text-xs text-muted-foreground">
                    <summary className="cursor-pointer select-none hover:text-foreground">
                      {p.stage_count} stage{p.stage_count === 1 ? '' : 's'} on this provider
                    </summary>
                    <ul className="mt-1 space-y-1 pl-4">
                      {(p.stages ?? []).map((s) => (
                        <li key={s.stage} className="flex flex-wrap items-center gap-1.5">
                          <span className="text-foreground/80">{s.label}</span>
                          <Badge variant="secondary" className="text-[9px]">{s.kind}</Badge>
                          <span className="text-[10px]">{s.model || 'default model'}</span>
                          {s.overridden && <Badge variant="outline" className="border-blue-400 text-[9px] text-blue-600">custom</Badge>}
                          {s.disabled && <Badge variant="outline" className="gap-0.5 border-red-400 text-[9px] text-red-600"><Ban className="h-2.5 w-2.5" />off</Badge>}
                          <button type="button" onClick={() => openStageEdit(s)}
                                  className="ml-auto text-[10px] text-muted-foreground underline-offset-2 hover:text-foreground hover:underline">edit</button>
                        </li>
                      ))}
                    </ul>
                  </details>
                </div>
                <Button size="sm" variant="outline" onClick={() => openEdit(p)}>Edit</Button>
              </CardContent>
            </Card>
          ))}
        </div>
      )}

      {/* Per-provider edit dialog */}
      <Dialog open={!!editing} onOpenChange={(o) => !o && setEditing(null)}>
        <DialogContent>
          <DialogHeader><DialogTitle>{editing?.label}</DialogTitle></DialogHeader>
          <div className="space-y-3 py-1">
            <div className="space-y-1">
              <Label className="text-xs">API key</Label>
              <Input type="password" value={draft.api_key} onChange={(e) => setDraft({ ...draft, api_key: e.target.value })}
                     placeholder="blank = keep existing" />
            </div>
            <label className="flex items-center gap-2 text-sm">
              <Checkbox checked={draft.disabled} onCheckedChange={(v) => setDraft({ ...draft, disabled: !!v })} />
              Hard-disable this provider (owner cannot enable it)
            </label>
          </div>
          <DialogFooter className="justify-between sm:justify-between">
            <Button variant="ghost" className="text-red-600" disabled={clear.isPending}
                    onClick={() => editing && clear.mutate(editing.provider)}>Clear key</Button>
            <div className="flex gap-2">
              <Button variant="ghost" onClick={() => setEditing(null)}>Cancel</Button>
              <Button disabled={save.isPending}
                      onClick={() => editing && save.mutate({ provider: editing.provider, body: editBody() })}>
                {save.isPending && <Loader2 className="mr-1 h-4 w-4 animate-spin" />} Save
              </Button>
            </div>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      {/* Per-stage model override dialog */}
      <Dialog open={!!stageEdit} onOpenChange={(o) => !o && setStageEdit(null)}>
        <DialogContent>
          <DialogHeader><DialogTitle>{stageEdit?.label}</DialogTitle></DialogHeader>
          <div className="space-y-3 py-1">
            <p className="text-xs text-muted-foreground">
              Pin the model this stage uses — the provider&apos;s key still applies, so no key needed here.
              Blank = the provider default.
            </p>
            <div className="space-y-1">
              <Label className="text-xs">Model</Label>
              <Input value={stageDraft.model} onChange={(e) => setStageDraft({ ...stageDraft, model: e.target.value })}
                     placeholder="e.g. claude-haiku-4-5 (blank = provider default)" />
            </div>
            <label className="flex items-center gap-2 text-sm">
              <Checkbox checked={stageDraft.disabled} onCheckedChange={(v) => setStageDraft({ ...stageDraft, disabled: !!v })} />
              Turn this stage off for this workspace
            </label>
          </div>
          <DialogFooter className="justify-between sm:justify-between">
            <Button variant="ghost" className="text-muted-foreground" disabled={resetStage.isPending}
                    onClick={() => stageEdit && resetStage.mutate(stageEdit.stage)}>Reset to default</Button>
            <div className="flex gap-2">
              <Button variant="ghost" onClick={() => setStageEdit(null)}>Cancel</Button>
              <Button disabled={saveStage.isPending}
                      onClick={() => stageEdit && saveStage.mutate({ stage: stageEdit.stage, body: { model: stageDraft.model, disabled: stageDraft.disabled } })}>
                {saveStage.isPending && <Loader2 className="mr-1 h-4 w-4 animate-spin" />} Save
              </Button>
            </div>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}
