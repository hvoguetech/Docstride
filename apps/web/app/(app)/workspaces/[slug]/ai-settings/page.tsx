'use client';

import { useState } from 'react';
import { useParams } from 'next/navigation';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { apiFetch } from '@/lib/use-api';
import { Card, CardContent } from '@/components/ui/card';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import {
  Select, SelectContent, SelectItem, SelectTrigger, SelectValue,
} from '@/components/ui/select';
import {
  Dialog, DialogContent, DialogHeader, DialogTitle, DialogFooter,
} from '@/components/ui/dialog';
import { Sparkles, Loader2, Ban, KeyRound, AlertTriangle } from 'lucide-react';
import { toast } from 'sonner';

interface EffStage {
  stage: string; label: string; kind: string;
  available: boolean; source: string;            // owner | admin | disabled | none
  provider: string | null; model: string | null;
  has_owner_override: boolean; admin_disabled: boolean; reason: string | null;
}

const PROVIDERS = ['anthropic', 'openai', 'onyx'];

const SOURCE_BADGE: Record<string, { label: string; cls: string }> = {
  owner:    { label: 'your key',        cls: 'border-emerald-500 text-emerald-600' },
  admin:    { label: 'platform-managed', cls: 'border-blue-400 text-blue-600' },
  disabled: { label: 'disabled',        cls: 'border-red-400 text-red-600' },
  none:     { label: 'needs a key',     cls: 'border-amber-400 text-amber-600' },
};

interface Draft { provider: string; model: string; api_key: string }
const EMPTY: Draft = { provider: '', model: '', api_key: '' };

export default function WorkspaceAISettingsPage() {
  const { slug } = useParams<{ slug: string }>();
  const qc = useQueryClient();
  const [editing, setEditing] = useState<EffStage | null>(null);
  const [draft, setDraft] = useState<Draft>(EMPTY);

  const key = ['ws-ai-stages', slug] as const;
  const { data, isLoading, isError, error } = useQuery<EffStage[]>({
    queryKey: key,
    queryFn: () => apiFetch<EffStage[]>(`/workspaces/${slug}/ai-stages`),
  });
  const invalidate = () => qc.invalidateQueries({ queryKey: key });

  const save = useMutation({
    mutationFn: (vars: { stage: string; body: Partial<Draft> }) =>
      apiFetch(`/workspaces/${slug}/ai-stages/${vars.stage}`, { method: 'PUT', body: JSON.stringify(vars.body) }),
    onSuccess: () => { toast.success('Saved'); setEditing(null); invalidate(); },
    onError: (e: any) => toast.error(e.message || 'Save failed'),
  });
  const clear = useMutation({
    mutationFn: (stage: string) => apiFetch(`/workspaces/${slug}/ai-stages/${stage}`, { method: 'DELETE' }),
    onSuccess: () => { toast.success('Override cleared'); setEditing(null); invalidate(); },
    onError: (e: any) => toast.error(e.message || 'Clear failed'),
  });

  function openEdit(s: EffStage) {
    setEditing(s);
    setDraft({ provider: s.source === 'owner' ? (s.provider || '') : '', model: s.source === 'owner' ? (s.model || '') : '', api_key: '' });
  }
  function saveBody(): Partial<Draft> {
    const b: any = { provider: draft.provider || '', model: draft.model || '' };
    if (draft.api_key.trim()) b.api_key = draft.api_key.trim();
    return b;
  }

  if (isError) {
    const msg = (error as Error)?.message || '';
    const forbidden = /403|owner only/i.test(msg);
    return (
      <div className="mx-auto max-w-md py-16 text-center">
        <AlertTriangle className="mx-auto mb-3 h-10 w-10 text-muted-foreground/50" />
        <h1 className="text-lg font-semibold">{forbidden ? 'Workspace owner only' : 'Could not load AI settings'}</h1>
        <p className="mt-1 text-sm text-muted-foreground">{forbidden ? 'Only the workspace owner can manage AI settings.' : msg}</p>
      </div>
    );
  }

  return (
    <div className="mx-auto max-w-3xl space-y-6 p-6">
      <div>
        <h1 className="flex items-center gap-2 text-2xl font-bold"><Sparkles className="h-6 w-6" /> AI Models</h1>
        <p className="mt-1 text-sm text-muted-foreground">
          For <strong>this workspace only</strong>. Bring your own key + model per AI stage to override the platform
          default set by the admin. Precedence: admin&nbsp;disable → your override → admin default — you can&apos;t
          enable a stage the admin disabled. Platform-wide defaults live in the admin &ldquo;Platform&nbsp;AI&rdquo; console.
        </p>
      </div>

      {isLoading && (
        <div className="flex justify-center py-12 text-muted-foreground"><Loader2 className="mr-2 h-5 w-5 animate-spin" /> Loading…</div>
      )}

      <div className="space-y-2">
        {(data ?? []).map((s) => {
          const b = SOURCE_BADGE[s.source] ?? SOURCE_BADGE.none;
          return (
            <Card key={s.stage} className={s.admin_disabled ? 'border-red-200 dark:border-red-900' : undefined}>
              <CardContent className="flex flex-wrap items-center gap-3 py-3">
                <div className="min-w-0 flex-1">
                  <div className="flex items-center gap-2">
                    <span className="font-medium">{s.label}</span>
                    <Badge variant="secondary" className="text-[10px]">{s.kind}</Badge>
                    <Badge variant="outline" className={`gap-1 text-[10px] ${b.cls}`}>
                      {s.source === 'disabled' && <Ban className="h-3 w-3" />}
                      {s.source === 'owner' && <KeyRound className="h-3 w-3" />}
                      {b.label}
                    </Badge>
                  </div>
                  <div className="mt-0.5 text-xs text-muted-foreground">
                    {s.available ? `${s.provider || '—'} · ${s.model || 'default model'}` : (s.reason || 'not available')}
                  </div>
                </div>
                <Button size="sm" variant="outline" disabled={s.admin_disabled} onClick={() => openEdit(s)}
                        title={s.admin_disabled ? 'Disabled by the platform admin' : undefined}>
                  {s.has_owner_override ? 'Edit key' : 'Use my key'}
                </Button>
              </CardContent>
            </Card>
          );
        })}
      </div>

      <Dialog open={!!editing} onOpenChange={(o) => !o && setEditing(null)}>
        <DialogContent>
          <DialogHeader><DialogTitle>{editing?.label} — your key</DialogTitle></DialogHeader>
          <div className="space-y-3 py-1">
            <div className="space-y-1">
              <Label className="text-xs">Provider</Label>
              <Select value={draft.provider} onValueChange={(v) => setDraft({ ...draft, provider: v })}>
                <SelectTrigger className="h-9"><SelectValue placeholder="Select provider…" /></SelectTrigger>
                <SelectContent>{PROVIDERS.map((p) => <SelectItem key={p} value={p}>{p}</SelectItem>)}</SelectContent>
              </Select>
            </div>
            <div className="space-y-1">
              <Label className="text-xs">Model <span className="text-muted-foreground">(blank = default)</span></Label>
              <Input value={draft.model} onChange={(e) => setDraft({ ...draft, model: e.target.value })} placeholder="e.g. claude-sonnet-5" />
            </div>
            <div className="space-y-1">
              <Label className="text-xs">API key</Label>
              <Input type="password" value={draft.api_key} onChange={(e) => setDraft({ ...draft, api_key: e.target.value })}
                     placeholder={editing?.has_owner_override ? 'blank = keep existing' : 'your provider API key'} />
            </div>
          </div>
          <DialogFooter className="justify-between sm:justify-between">
            {editing?.has_owner_override
              ? <Button variant="ghost" className="text-red-600" disabled={clear.isPending}
                        onClick={() => editing && clear.mutate(editing.stage)}>Remove my key</Button>
              : <span />}
            <div className="flex gap-2">
              <Button variant="ghost" onClick={() => setEditing(null)}>Cancel</Button>
              <Button disabled={save.isPending} onClick={() => editing && save.mutate({ stage: editing.stage, body: saveBody() })}>
                {save.isPending && <Loader2 className="mr-1 h-4 w-4 animate-spin" />} Save
              </Button>
            </div>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}
