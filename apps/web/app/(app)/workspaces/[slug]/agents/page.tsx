'use client';

/**
 * Workspace "Agents" catalog — the UI for the Agent Registry (atlas #259 M1).
 * Lists built-in + custom agents, lets a workspace owner create a custom agent and edit any
 * agent's binding (its "role"): node-type, runtime, prompt, skills, model, tool policy, enabled.
 * Reads are open; create/update/delete are human + workspace-owner only (the API enforces this —
 * non-owners get a 403 toast). Editing a built-in materializes a workspace override on first save.
 */

import { useState } from 'react';
import { useParams } from 'next/navigation';
import { apiFetch } from '@/lib/use-api';
import { useApiQuery } from '@/lib/api-query';
import { useQueryClient } from '@tanstack/react-query';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Badge } from '@/components/ui/badge';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Textarea } from '@/components/ui/textarea';
import { Checkbox } from '@/components/ui/checkbox';
import {
  Dialog, DialogContent, DialogHeader, DialogTitle, DialogDescription, DialogFooter,
} from '@/components/ui/dialog';
import { Bot, Plus, Pencil, Trash2, Loader2, Power } from 'lucide-react';
import { toast } from 'sonner';

interface Agent {
  key: string;
  display_name: string;
  description: string;
  node_type: string;
  enabled: boolean;
  runtime: string;
  is_builtin: boolean;
  prompt_key: string | null;
  skill_slugs: string[];
  model: string | null;
  tool_policy: string[];
}

// Mirror the API enums (models/agent_definition.py) with friendly labels.
const NODE_TYPES: { v: string; label: string }[] = [
  { v: 'spec_writer', label: 'Spec Writer' },
  { v: 'reviewer', label: 'Reviewer' },
  { v: 'architecture_planner', label: 'Architecture Planner' },
  { v: 'test_case_planner', label: 'Test Case Planner' },
  { v: 'custom', label: 'Custom' },
];
const RUNTIMES: { v: string; label: string }[] = [
  { v: 'spec_agent', label: 'Spec Agent (in-process)' },
  { v: 'spec_planner', label: 'Spec Planner (streamed)' },
  { v: 'langgraph', label: 'LangGraph' },
];
const labelFor = (arr: { v: string; label: string }[], v: string) => arr.find((x) => x.v === v)?.label ?? v;

type Draft = {
  open: boolean;
  editingKey: string | null; // null → create
  isBuiltin: boolean;
  key: string;
  display_name: string;
  description: string;
  node_type: string;
  runtime: string;
  model: string;
  prompt_key: string;
  skill_slugs: string; // comma-separated in the form
  tool_policy: string; // comma-separated in the form
  enabled: boolean;
};
const EMPTY: Draft = {
  open: false, editingKey: null, isBuiltin: false, key: '', display_name: '', description: '',
  node_type: 'custom', runtime: 'spec_agent', model: '', prompt_key: '', skill_slugs: '', tool_policy: '', enabled: true,
};

const csvToList = (s: string) => s.split(',').map((x) => x.trim()).filter(Boolean);
const selectCls = 'h-9 w-full rounded-md border bg-background px-2 text-sm';

export default function AgentsPage() {
  const { slug } = useParams<{ slug: string }>();
  const qc = useQueryClient();
  const key = ['ws-agents', slug];
  const { data, isLoading } = useApiQuery<Agent[]>(key, `/workspaces/${slug}/agents`);
  const agents = data ?? [];
  const refresh = () => qc.invalidateQueries({ queryKey: key });

  const [draft, setDraft] = useState<Draft>(EMPTY);
  const [saving, setSaving] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);

  const openCreate = () => setDraft({ ...EMPTY, open: true });
  const openEdit = (a: Agent) =>
    setDraft({
      open: true, editingKey: a.key, isBuiltin: a.is_builtin, key: a.key,
      display_name: a.display_name, description: a.description, node_type: a.node_type,
      runtime: a.runtime, model: a.model ?? '', prompt_key: a.prompt_key ?? '',
      skill_slugs: (a.skill_slugs ?? []).join(', '), tool_policy: (a.tool_policy ?? []).join(', '),
      enabled: a.enabled,
    });

  const save = async () => {
    if (!draft.display_name.trim()) { toast.error('Display name is required'); return; }
    if (!draft.editingKey && !draft.key.trim()) { toast.error('A key is required'); return; }
    setSaving(true);
    try {
      const common = {
        display_name: draft.display_name.trim(),
        description: draft.description.trim(),
        node_type: draft.node_type,
        runtime: draft.runtime,
        prompt_key: draft.prompt_key.trim() || null,
        model: draft.model.trim() || null,
        skill_slugs: csvToList(draft.skill_slugs),
        tool_policy: csvToList(draft.tool_policy),
        enabled: draft.enabled,
      };
      if (draft.editingKey) {
        await apiFetch(`/workspaces/${slug}/agents/${draft.editingKey}`, {
          method: 'PATCH', body: JSON.stringify(common),
        });
        toast.success('Agent updated');
      } else {
        await apiFetch(`/workspaces/${slug}/agents`, {
          method: 'POST', body: JSON.stringify({ key: draft.key.trim(), ...common }),
        });
        toast.success('Agent created');
      }
      setDraft(EMPTY);
      refresh();
    } catch (e: any) {
      toast.error(e?.message || 'Failed to save agent');
    } finally {
      setSaving(false);
    }
  };

  const toggleEnabled = async (a: Agent) => {
    setBusy(a.key);
    try {
      await apiFetch(`/workspaces/${slug}/agents/${a.key}`, {
        method: 'PATCH', body: JSON.stringify({ enabled: !a.enabled }),
      });
      refresh();
    } catch (e: any) {
      toast.error(e?.message || 'Failed to update');
    } finally {
      setBusy(null);
    }
  };

  const remove = async (a: Agent) => {
    if (!window.confirm(`Delete the custom agent "${a.display_name}"? This can't be undone.`)) return;
    setBusy(a.key);
    try {
      await apiFetch(`/workspaces/${slug}/agents/${a.key}`, { method: 'DELETE' });
      toast.success('Agent deleted');
      refresh();
    } catch (e: any) {
      toast.error(e?.message || 'Failed to delete');
    } finally {
      setBusy(null);
    }
  };

  return (
    <div className="container mx-auto max-w-5xl px-4 py-8 space-y-6">
      <div className="flex items-start justify-between gap-4">
        <div>
          <h1 className="flex items-center gap-2 text-2xl font-bold">
            <Bot className="h-6 w-6 text-primary" /> Agents
          </h1>
          <p className="mt-1 text-sm text-muted-foreground">
            The workspace agent catalog. Built-ins can be customized; create custom agents and
            give each a role — its node-type, runtime, prompt, skills, model, and tool policy.
            Agents draft and propose only; the human review gates are never removable.
          </p>
        </div>
        <Button onClick={openCreate} className="shrink-0 gap-2">
          <Plus className="h-4 w-4" /> New agent
        </Button>
      </div>

      {isLoading ? (
        <div className="flex items-center gap-2 text-muted-foreground">
          <Loader2 className="h-4 w-4 animate-spin" /> Loading agents…
        </div>
      ) : agents.length === 0 ? (
        <Card>
          <CardContent className="py-12 text-center text-sm text-muted-foreground">
            No agents yet. Create one to get started.
          </CardContent>
        </Card>
      ) : (
        <div className="grid gap-3">
          {agents.map((a) => (
            <Card key={a.key} className={a.enabled ? '' : 'opacity-70'}>
              <CardHeader className="pb-3">
                <div className="flex flex-wrap items-center gap-2">
                  <CardTitle className="text-base">{a.display_name}</CardTitle>
                  <code className="rounded bg-muted px-1.5 py-0.5 text-[11px] text-muted-foreground">{a.key}</code>
                  <Badge variant={a.is_builtin ? 'secondary' : 'default'} className="text-[10px]">
                    {a.is_builtin ? 'Built-in' : 'Custom'}
                  </Badge>
                  <Badge variant="outline" className="text-[10px]">{labelFor(NODE_TYPES, a.node_type)}</Badge>
                  <Badge variant="outline" className="text-[10px]">{labelFor(RUNTIMES, a.runtime)}</Badge>
                  {!a.enabled && <Badge variant="outline" className="text-[10px] text-muted-foreground">Disabled</Badge>}
                  <div className="ml-auto flex items-center gap-1">
                    <Button
                      variant="ghost" size="sm" className="h-8 gap-1.5"
                      onClick={() => toggleEnabled(a)} disabled={busy === a.key}
                      title={a.enabled ? 'Disable' : 'Enable'}
                    >
                      {busy === a.key ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Power className="h-3.5 w-3.5" />}
                      {a.enabled ? 'Disable' : 'Enable'}
                    </Button>
                    <Button variant="ghost" size="sm" className="h-8 gap-1.5" onClick={() => openEdit(a)}>
                      <Pencil className="h-3.5 w-3.5" /> Edit
                    </Button>
                    {!a.is_builtin && (
                      <Button
                        variant="ghost" size="sm" className="h-8 gap-1.5 text-destructive hover:text-destructive"
                        onClick={() => remove(a)} disabled={busy === a.key}
                      >
                        <Trash2 className="h-3.5 w-3.5" /> Delete
                      </Button>
                    )}
                  </div>
                </div>
              </CardHeader>
              <CardContent className="space-y-3 pt-0 text-sm">
                {a.description && <p className="text-muted-foreground">{a.description}</p>}
                <div className="grid gap-2 sm:grid-cols-2">
                  <Meta label="Prompt" value={a.prompt_key || 'node default'} mono={!!a.prompt_key} />
                  <Meta label="Model" value={a.model || 'inherit workspace default'} mono={!!a.model} />
                </div>
                <ChipRow label="Skills" items={a.skill_slugs} empty="none" />
                <ChipRow label="Tools" items={a.tool_policy} empty="none" />
              </CardContent>
            </Card>
          ))}
        </div>
      )}

      {/* Create / edit dialog */}
      <Dialog open={draft.open} onOpenChange={(o) => !o && setDraft(EMPTY)}>
        <DialogContent className="max-h-[90vh] overflow-y-auto sm:max-w-lg">
          <DialogHeader>
            <DialogTitle>{draft.editingKey ? `Edit ${draft.display_name || draft.key}` : 'New agent'}</DialogTitle>
            <DialogDescription>
              {draft.isBuiltin
                ? 'Editing a built-in creates a workspace override — the original defaults are preserved in code.'
                : 'Define the agent and its role. Writes still go through the human-gated ros MCP at run time.'}
            </DialogDescription>
          </DialogHeader>

          <div className="space-y-4 py-1">
            {!draft.editingKey && (
              <Field label="Key" hint="Stable slug, e.g. release_notes_writer">
                <Input
                  value={draft.key}
                  onChange={(e) => setDraft((d) => ({ ...d, key: e.target.value }))}
                  placeholder="my-agent"
                />
              </Field>
            )}
            <Field label="Display name">
              <Input
                value={draft.display_name}
                onChange={(e) => setDraft((d) => ({ ...d, display_name: e.target.value }))}
                placeholder="Release Notes Writer"
              />
            </Field>
            <Field label="Description">
              <Textarea
                rows={2}
                value={draft.description}
                onChange={(e) => setDraft((d) => ({ ...d, description: e.target.value }))}
                placeholder="What this agent does…"
              />
            </Field>
            <div className="grid gap-4 sm:grid-cols-2">
              <Field label="Role (node type)">
                <select
                  className={selectCls}
                  value={draft.node_type}
                  onChange={(e) => setDraft((d) => ({ ...d, node_type: e.target.value }))}
                >
                  {NODE_TYPES.map((n) => <option key={n.v} value={n.v}>{n.label}</option>)}
                </select>
              </Field>
              <Field label="Runtime">
                <select
                  className={selectCls}
                  value={draft.runtime}
                  onChange={(e) => setDraft((d) => ({ ...d, runtime: e.target.value }))}
                >
                  {RUNTIMES.map((r) => <option key={r.v} value={r.v}>{r.label}</option>)}
                </select>
              </Field>
            </div>
            <div className="grid gap-4 sm:grid-cols-2">
              <Field label="Prompt key" hint="prompt_registry key; blank = node default">
                <Input
                  value={draft.prompt_key}
                  onChange={(e) => setDraft((d) => ({ ...d, prompt_key: e.target.value }))}
                  placeholder="spec.agent"
                />
              </Field>
              <Field label="Model" hint="blank = inherit workspace default">
                <Input
                  value={draft.model}
                  onChange={(e) => setDraft((d) => ({ ...d, model: e.target.value }))}
                  placeholder="claude-opus-4-8"
                />
              </Field>
            </div>
            <Field label="Skills" hint="comma-separated skill slugs">
              <Input
                value={draft.skill_slugs}
                onChange={(e) => setDraft((d) => ({ ...d, skill_slugs: e.target.value }))}
                placeholder="ros-workflow, spec-hygiene"
              />
            </Field>
            <Field label="Tool policy" hint="comma-separated ros MCP tool names (allow-list)">
              <Input
                value={draft.tool_policy}
                onChange={(e) => setDraft((d) => ({ ...d, tool_policy: e.target.value }))}
                placeholder="get_document, search_code, create_spec_section"
              />
            </Field>
            <label className="flex items-center gap-2 text-sm">
              <Checkbox
                checked={draft.enabled}
                onCheckedChange={(c) => setDraft((d) => ({ ...d, enabled: !!c }))}
              />
              Enabled
            </label>
          </div>

          <DialogFooter>
            <Button variant="ghost" onClick={() => setDraft(EMPTY)} disabled={saving}>Cancel</Button>
            <Button onClick={save} disabled={saving} className="gap-2">
              {saving && <Loader2 className="h-4 w-4 animate-spin" />}
              {draft.editingKey ? 'Save changes' : 'Create agent'}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}

function Field({ label, hint, children }: { label: string; hint?: string; children: React.ReactNode }) {
  return (
    <div className="space-y-1.5">
      <Label className="text-xs font-medium">{label}</Label>
      {children}
      {hint && <p className="text-[11px] text-muted-foreground">{hint}</p>}
    </div>
  );
}

function Meta({ label, value, mono }: { label: string; value: string; mono?: boolean }) {
  return (
    <div className="flex items-baseline gap-2">
      <span className="text-[11px] uppercase tracking-wide text-muted-foreground">{label}</span>
      <span className={mono ? 'font-mono text-xs' : 'text-xs text-muted-foreground'}>{value}</span>
    </div>
  );
}

function ChipRow({ label, items, empty }: { label: string; items: string[]; empty: string }) {
  return (
    <div className="flex flex-wrap items-center gap-1.5">
      <span className="text-[11px] uppercase tracking-wide text-muted-foreground">{label}</span>
      {items && items.length > 0 ? (
        items.map((it) => (
          <code key={it} className="rounded bg-muted px-1.5 py-0.5 text-[11px]">{it}</code>
        ))
      ) : (
        <span className="text-xs text-muted-foreground">{empty}</span>
      )}
    </div>
  );
}
