'use client';

/**
 * Approval workflows (atlas #679): define a document-approval pipeline as ordered STAGES, each gated
 * by a custom Command (webhook/prompt LLM) that returns {verdict, response, question}. On pass a run
 * advances; the final pass approves + locks the document; on fail the stage's responsible user is
 * asked to resolve. This panel is the owner's definition surface (create/edit/delete workflows).
 */

import { useCallback, useEffect, useState } from 'react';
import { apiFetch } from '@/lib/use-api';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { toast } from 'sonner';
import { Loader2, Plus, Trash2, GitBranch, ArrowDown } from 'lucide-react';

interface Command { slug: string; title: string; action_type: string; }
interface Stage { name: string; gate_command_slug: string | null; responsible_username: string | null; }
interface Workflow { id: string; name: string; description: string | null; enabled: boolean; stages: (Stage & { id: string; position: number })[]; }
interface Member { username: string; }

const emptyStage = (): Stage => ({ name: '', gate_command_slug: null, responsible_username: null });

export function ApprovalWorkflowsPanel({ slug }: { slug: string }) {
  const base = `/workspaces/${slug}/approvals`;
  const [workflows, setWorkflows] = useState<Workflow[]>([]);
  const [commands, setCommands] = useState<Command[]>([]);
  const [members, setMembers] = useState<Member[]>([]);
  const [loading, setLoading] = useState(true);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const [wfs, cmds, mem] = await Promise.all([
        apiFetch<Workflow[]>(`${base}/workflows`),
        apiFetch<Command[]>(`/workspaces/${slug}/commands/available`).catch(() => []),
        apiFetch<Member[]>(`/workspaces/${slug}/members`).catch(() => []),
      ]);
      setWorkflows(wfs ?? []); setCommands(cmds ?? []); setMembers(mem ?? []);
    } catch { /* owner-only; leave empty on 403 */ } finally { setLoading(false); }
  }, [base, slug]);
  useEffect(() => { load(); }, [load]);

  // Draft workflow (create form).
  const [showForm, setShowForm] = useState(false);
  const empty = { name: '', description: '', stages: [emptyStage()] };
  const [form, setForm] = useState<{ name: string; description: string; stages: Stage[] }>(empty);
  const [saving, setSaving] = useState(false);

  const setStage = (i: number, patch: Partial<Stage>) =>
    setForm((f) => ({ ...f, stages: f.stages.map((s, j) => (j === i ? { ...s, ...patch } : s)) }));
  const addStage = () => setForm((f) => ({ ...f, stages: [...f.stages, emptyStage()] }));
  const removeStage = (i: number) => setForm((f) => ({ ...f, stages: f.stages.filter((_, j) => j !== i) }));

  const create = async () => {
    if (!form.name.trim()) { toast.error('A workflow name is required'); return; }
    if (form.stages.some((s) => !s.name.trim())) { toast.error('Every stage needs a name'); return; }
    if (form.stages.some((s) => !s.gate_command_slug)) { toast.error('Every stage needs a gate command'); return; }
    setSaving(true);
    try {
      await apiFetch(`${base}/workflows`, { method: 'POST', body: JSON.stringify({
        name: form.name.trim(), description: form.description.trim() || null,
        stages: form.stages.map((s) => ({
          name: s.name.trim(), gate_command_slug: s.gate_command_slug,
          responsible_username: s.responsible_username || null,
        })),
      }) });
      toast.success('Workflow created'); setForm(empty); setShowForm(false); await load();
    } catch (e: any) { toast.error(e?.message || 'Could not create workflow'); } finally { setSaving(false); }
  };

  const remove = async (id: string) => {
    try { await apiFetch(`${base}/workflows/${id}`, { method: 'DELETE' }); await load(); }
    catch (e: any) { toast.error(e?.message || 'Could not delete workflow'); }
  };

  if (loading) return <div className="flex justify-center py-8"><Loader2 className="h-5 w-5 animate-spin text-muted-foreground" /></div>;

  const selectCls = 'h-8 rounded-md border border-input bg-background px-2 text-sm';

  return (
    <div className="space-y-6">
      <p className="text-sm text-muted-foreground">
        Define a <span className="font-medium text-foreground">document-approval workflow</span> as ordered
        stages. Each stage&apos;s <span className="font-medium text-foreground">gate</span> is a custom command
        (an AI prompt or a webhook to your own service) that returns pass/fail. On pass the document advances;
        the final pass <span className="font-medium text-foreground">approves &amp; locks</span> it. On fail, the
        stage&apos;s responsible person is asked to resolve it. Create gate commands in the{' '}
        <span className="font-medium text-foreground">Commands</span> tab.
      </p>

      {/* Existing workflows */}
      <div className="space-y-2">
        {workflows.length === 0 && !showForm && (
          <p className="text-xs text-muted-foreground">No workflows yet. Create one below.</p>
        )}
        {workflows.map((wf) => (
          <div key={wf.id} className="rounded-lg border p-3">
            <div className="flex items-center gap-2">
              <GitBranch className="h-3.5 w-3.5 text-muted-foreground" />
              <span className="text-sm font-semibold">{wf.name}</span>
              {!wf.enabled && <span className="text-[10px] text-amber-600">disabled</span>}
              <button type="button" onClick={() => remove(wf.id)} title="Delete workflow"
                className="ml-auto rounded p-1 text-muted-foreground hover:bg-destructive/10 hover:text-destructive">
                <Trash2 className="h-3.5 w-3.5" />
              </button>
            </div>
            {wf.description && <p className="mt-0.5 text-xs text-muted-foreground">{wf.description}</p>}
            <div className="mt-2 space-y-1">
              {wf.stages.map((s, i) => (
                <div key={s.id} className="flex items-center gap-2 text-xs">
                  <span className="flex h-5 w-5 items-center justify-center rounded-full bg-muted text-[10px] font-medium">{i + 1}</span>
                  <span className="font-medium">{s.name}</span>
                  <span className="text-muted-foreground">gate <code>/{s.gate_command_slug}</code></span>
                  {s.responsible_username && <span className="text-muted-foreground">· asks {s.responsible_username}</span>}
                </div>
              ))}
            </div>
          </div>
        ))}
      </div>

      {/* Create */}
      {!showForm ? (
        <Button size="sm" variant="outline" className="gap-1.5" onClick={() => setShowForm(true)}>
          <Plus className="h-3.5 w-3.5" /> New workflow
        </Button>
      ) : (
        <div className="space-y-3 rounded-lg border p-3">
          <div className="grid grid-cols-2 gap-2">
            <div><Label className="text-xs">Name</Label><Input value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} placeholder="Policy approval" /></div>
            <div><Label className="text-xs">Description</Label><Input value={form.description} onChange={(e) => setForm({ ...form, description: e.target.value })} placeholder="optional" /></div>
          </div>

          <div>
            <Label className="text-xs">Stages (evaluated in order)</Label>
            <div className="mt-1 space-y-2">
              {form.stages.map((s, i) => (
                <div key={i}>
                  {i > 0 && <div className="flex justify-center py-0.5"><ArrowDown className="h-3 w-3 text-muted-foreground" /></div>}
                  <div className="flex flex-wrap items-center gap-1.5 rounded-md border p-2">
                    <span className="flex h-5 w-5 items-center justify-center rounded-full bg-muted text-[10px] font-medium">{i + 1}</span>
                    <Input className="h-8 w-32" value={s.name} onChange={(e) => setStage(i, { name: e.target.value })} placeholder="Stage name" />
                    <select className={selectCls} value={s.gate_command_slug ?? ''} onChange={(e) => setStage(i, { gate_command_slug: e.target.value || null })}>
                      <option value="">Gate command…</option>
                      {commands.map((c) => <option key={c.slug} value={c.slug}>/{c.slug} ({c.action_type})</option>)}
                    </select>
                    <select className={selectCls} value={s.responsible_username ?? ''} onChange={(e) => setStage(i, { responsible_username: e.target.value || null })}>
                      <option value="">Asks on fail…</option>
                      {members.map((m) => <option key={m.username} value={m.username}>{m.username}</option>)}
                    </select>
                    {form.stages.length > 1 && (
                      <button type="button" onClick={() => removeStage(i)} className="ml-auto rounded p-1 text-muted-foreground hover:text-destructive">
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                    )}
                  </div>
                </div>
              ))}
            </div>
            <Button size="sm" variant="ghost" className="mt-1.5 gap-1 text-xs" onClick={addStage}>
              <Plus className="h-3 w-3" /> Add stage
            </Button>
          </div>

          <div className="flex justify-end gap-2">
            <Button size="sm" variant="ghost" onClick={() => { setShowForm(false); setForm(empty); }} disabled={saving}>Cancel</Button>
            <Button size="sm" onClick={create} disabled={saving} className="gap-1.5">
              {saving && <Loader2 className="h-3.5 w-3.5 animate-spin" />} Create workflow
            </Button>
          </div>
        </div>
      )}
    </div>
  );
}
