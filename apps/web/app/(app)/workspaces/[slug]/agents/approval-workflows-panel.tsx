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
import { Loader2, Plus, Trash2, GitBranch, ArrowDown, Bot } from 'lucide-react';
import { Textarea } from '@/components/ui/textarea';

interface Command { slug: string; title: string; action_type: string; }
interface Stage { name: string; criteria: string | null; gate_command_slug: string | null; responsible_username: string | null; }
interface Workflow { id: string; name: string; description: string | null; enabled: boolean; driver: string; stages: (Stage & { id: string; position: number })[]; }
interface Member { username: string; }

type Driver = 'agent' | 'gates';
const emptyStage = (): Stage => ({ name: '', criteria: '', gate_command_slug: null, responsible_username: null });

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
  const empty = { name: '', description: '', driver: 'agent' as Driver, stages: [emptyStage()] };
  const [form, setForm] = useState<{ name: string; description: string; driver: Driver; stages: Stage[] }>(empty);
  const [saving, setSaving] = useState(false);

  const setStage = (i: number, patch: Partial<Stage>) =>
    setForm((f) => ({ ...f, stages: f.stages.map((s, j) => (j === i ? { ...s, ...patch } : s)) }));
  const addStage = () => setForm((f) => ({ ...f, stages: [...f.stages, emptyStage()] }));
  const removeStage = (i: number) => setForm((f) => ({ ...f, stages: f.stages.filter((_, j) => j !== i) }));

  const create = async () => {
    if (!form.name.trim()) { toast.error('A workflow name is required'); return; }
    if (form.stages.some((s) => !s.name.trim())) { toast.error('Every stage needs a name'); return; }
    if (form.driver === 'gates' && form.stages.some((s) => !s.gate_command_slug)) {
      toast.error('Every stage needs a gate command'); return;
    }
    if (form.driver === 'agent' && form.stages.some((s) => !(s.criteria || '').trim())) {
      toast.error('Every stage needs criteria for the agent to judge against'); return;
    }
    setSaving(true);
    try {
      await apiFetch(`${base}/workflows`, { method: 'POST', body: JSON.stringify({
        name: form.name.trim(), description: form.description.trim() || null, driver: form.driver,
        stages: form.stages.map((s) => ({
          name: s.name.trim(), criteria: (s.criteria || '').trim() || null,
          gate_command_slug: form.driver === 'gates' ? s.gate_command_slug : null,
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
        stages, each with a <span className="font-medium text-foreground">standard (criteria)</span> and a
        responsible person. An external <span className="font-medium text-foreground">approvals agent</span>{' '}
        (connected over MCP) reads each stage&apos;s criteria + the document and decides whether to advance or
        ask a question — you route the question round-trip (e.g. Slack) and the agent reports the answer back.
        The <span className="font-medium text-foreground">final approval stays human</span>: once the agent
        clears every stage, a person approves &amp; locks the doc. (Legacy: switch a workflow to
        &ldquo;Atlas gates&rdquo; to have Atlas call a command per stage instead.)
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
              <span className="inline-flex items-center gap-1 rounded bg-muted px-1.5 py-0.5 text-[10px] text-muted-foreground">
                {wf.driver === 'gates' ? 'Atlas gates' : <><Bot className="h-2.5 w-2.5" /> agent-driven</>}
              </span>
              {!wf.enabled && <span className="text-[10px] text-amber-600">disabled</span>}
              <button type="button" onClick={() => remove(wf.id)} title="Delete workflow"
                className="ml-auto rounded p-1 text-muted-foreground hover:bg-destructive/10 hover:text-destructive">
                <Trash2 className="h-3.5 w-3.5" />
              </button>
            </div>
            {wf.description && <p className="mt-0.5 text-xs text-muted-foreground">{wf.description}</p>}
            <div className="mt-2 space-y-1.5">
              {wf.stages.map((s, i) => (
                <div key={s.id} className="text-xs">
                  <div className="flex items-center gap-2">
                    <span className="flex h-5 w-5 items-center justify-center rounded-full bg-muted text-[10px] font-medium">{i + 1}</span>
                    <span className="font-medium">{s.name}</span>
                    {wf.driver === 'gates' && s.gate_command_slug && <span className="text-muted-foreground">gate <code>/{s.gate_command_slug}</code></span>}
                    {s.responsible_username && <span className="text-muted-foreground">· asks {s.responsible_username}</span>}
                  </div>
                  {wf.driver !== 'gates' && s.criteria && <p className="ml-7 text-[11px] text-muted-foreground">{s.criteria}</p>}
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
            <Label className="text-xs">Driven by</Label>
            <div className="mt-1 flex gap-1.5">
              {(['agent', 'gates'] as Driver[]).map((d) => (
                <button key={d} type="button" onClick={() => setForm({ ...form, driver: d })}
                  className={`flex-1 rounded-md border px-2 py-1.5 text-xs ${form.driver === d
                    ? 'border-primary bg-primary/5 font-medium text-foreground' : 'text-muted-foreground hover:bg-muted'}`}>
                  {d === 'agent' ? 'External agent (MCP)' : 'Atlas gates (legacy)'}
                </button>
              ))}
            </div>
          </div>

          <div>
            <Label className="text-xs">Stages (evaluated in order)</Label>
            <div className="mt-1 space-y-2">
              {form.stages.map((s, i) => (
                <div key={i}>
                  {i > 0 && <div className="flex justify-center py-0.5"><ArrowDown className="h-3 w-3 text-muted-foreground" /></div>}
                  <div className="space-y-1.5 rounded-md border p-2">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <span className="flex h-5 w-5 items-center justify-center rounded-full bg-muted text-[10px] font-medium">{i + 1}</span>
                      <Input className="h-8 w-40" value={s.name} onChange={(e) => setStage(i, { name: e.target.value })} placeholder="Stage name" />
                      {form.driver === 'gates' && (
                        <select className={selectCls} value={s.gate_command_slug ?? ''} onChange={(e) => setStage(i, { gate_command_slug: e.target.value || null })}>
                          <option value="">Gate command…</option>
                          {commands.map((c) => <option key={c.slug} value={c.slug}>/{c.slug} ({c.action_type})</option>)}
                        </select>
                      )}
                      <select className={selectCls} value={s.responsible_username ?? ''} onChange={(e) => setStage(i, { responsible_username: e.target.value || null })}>
                        <option value="">Responsible person…</option>
                        {members.map((m) => <option key={m.username} value={m.username}>{m.username}</option>)}
                      </select>
                      {form.stages.length > 1 && (
                        <button type="button" onClick={() => removeStage(i)} className="ml-auto rounded p-1 text-muted-foreground hover:text-destructive">
                          <Trash2 className="h-3.5 w-3.5" />
                        </button>
                      )}
                    </div>
                    {form.driver === 'agent' && (
                      <Textarea rows={2} value={s.criteria ?? ''} onChange={(e) => setStage(i, { criteria: e.target.value })}
                        placeholder="Criteria the agent judges against — e.g. 'Legal: a data-retention clause is present and matches policy v3.'" />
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
