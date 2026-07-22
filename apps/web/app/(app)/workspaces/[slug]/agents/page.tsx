'use client';

/**
 * Workspace "Agents" catalog — the UI for the Agent Registry (atlas #259).
 * Lists built-in + custom agents, lets a workspace owner create a custom agent and edit any
 * agent's binding: role (node-type), runtime, prompt, skills, model, and CAPABILITIES (tool
 * policy). Capabilities govern what the agent may do — e.g. a drafting agent gets spec-authoring
 * tools, a planning agent gets planning tools — and each role carries sensible tool defaults.
 * Reads are open; create/update/delete are human + workspace-owner only (API-enforced; non-owners
 * get a 403 toast). Editing a built-in materializes a workspace override on first save.
 *
 * Accountability: whatever tools are granted, releasing/approving/closing/waiving are always
 * human — they are NOT agent capabilities and never appear here; run-time writes go through the
 * human-gated ros MCP regardless.
 */

import { useMemo, useState } from 'react';
import Link from 'next/link';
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
import { Popover, PopoverTrigger, PopoverContent } from '@/components/ui/popover';
import {
  Dialog, DialogContent, DialogHeader, DialogTitle, DialogDescription, DialogFooter,
} from '@/components/ui/dialog';
import { Bot, Plus, Pencil, Trash2, Loader2, Power, X, Wand2 } from 'lucide-react';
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
interface SkillSummary { id: string; slug: string; name: string; is_active: boolean; }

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

// Grantable ros MCP capabilities, grouped. This is the allow-list an agent's tool_policy is
// chosen from. It intentionally EXCLUDES human-only accountability actions (close / approve /
// waive / release / force-unlock) — those are never agent capabilities, whatever is granted.
type PickerGroup = { group: string; tools: { v: string; label: string }[] };
const CAPABILITY_CATALOG: PickerGroup[] = [
  { group: 'Read & context', tools: [
    { v: 'get_document', label: 'Read documents' },
    { v: 'get_issue', label: 'Read issues' },
    { v: 'get_issue_context', label: 'Issue working context' },
    { v: 'get_issue_links', label: 'Read issue links' },
    { v: 'list_issues', label: 'List / search issues' },
    { v: 'search_code', label: 'Search code' },
    { v: 'find_similar_issues', label: 'Find similar issues' },
    { v: 'assemble_context', label: 'Assemble context' },
    { v: 'get_prior_directions', label: 'Read prior directions' },
  ] },
  { group: 'Spec authoring (drafts)', tools: [
    { v: 'create_spec_section', label: 'Create spec sections' },
    { v: 'update_section_status', label: 'Update section status' },
    { v: 'create_acceptance_criterion', label: 'Create acceptance criteria' },
    { v: 'update_acceptance_criterion', label: 'Update acceptance criteria (not waive)' },
    { v: 'extract_spec_sections_from_body', label: 'Extract spec sections' },
    { v: 'add_document_reference', label: 'Add document references' },
  ] },
  { group: 'Planning', tools: [
    { v: 'create_task', label: 'Create tasks' },
    { v: 'add_dependency', label: 'Add dependencies' },
    { v: 'set_parent', label: 'Set parent' },
    { v: 'link_issues', label: 'Link issues' },
    { v: 'create_release', label: 'Create releases' },
    { v: 'attach_issue_to_release', label: 'Attach issue to release' },
  ] },
  { group: 'Issue updates (non-terminal)', tools: [
    { v: 'update_issue', label: 'Update issue fields (cannot close)' },
    { v: 'mark_dev_done', label: 'Mark dev done' },
    { v: 'report_blocker', label: 'Report blocker' },
    { v: 'link_commit', label: 'Link commit' },
    { v: 'link_pull_request', label: 'Link pull request' },
  ] },
  { group: 'Notes & comments', tools: [
    { v: 'add_comment', label: 'Comment on issues' },
    { v: 'create_note', label: 'Create notes' },
  ] },
];
const TOOL_LABEL: Record<string, string> = Object.fromEntries(
  CAPABILITY_CATALOG.flatMap((g) => g.tools.map((t) => [t.v, t.label])),
);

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
  skill_slugs: string[];
  tool_policy: string[];
  enabled: boolean;
};
const EMPTY: Draft = {
  open: false, editingKey: null, isBuiltin: false, key: '', display_name: '', description: '',
  node_type: 'custom', runtime: 'spec_agent', model: '', prompt_key: '', skill_slugs: [], tool_policy: [], enabled: true,
};

const selectCls = 'h-9 w-full rounded-md border bg-background px-2 text-sm';

export default function AgentsPage() {
  const { slug } = useParams<{ slug: string }>();
  const qc = useQueryClient();
  const key = ['ws-agents', slug];
  const { data, isLoading } = useApiQuery<Agent[]>(key, `/workspaces/${slug}/agents`);
  const agents = data ?? [];
  const { data: skillsData } = useApiQuery<SkillSummary[]>(['ws-skills', slug], `/workspaces/${slug}/skills`);
  const skills = skillsData ?? [];
  const refresh = () => qc.invalidateQueries({ queryKey: key });

  // Per-role default capability sets, taken from the seeded built-ins (authoritative).
  const roleDefaults = useMemo(() => {
    const m: Record<string, string[]> = {};
    for (const a of agents) if (a.is_builtin) m[a.node_type] = a.tool_policy ?? [];
    return m;
  }, [agents]);

  // Skill picker options (value = slug, label = name).
  const skillGroups: PickerGroup[] = useMemo(
    () => [{ group: 'Workspace skills', tools: skills.map((s) => ({ v: s.slug, label: s.name })) }],
    [skills],
  );
  const skillLabel = useMemo(() => Object.fromEntries(skills.map((s) => [s.slug, s.name])), [skills]);

  const [draft, setDraft] = useState<Draft>(EMPTY);
  const [saving, setSaving] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);

  const openCreate = () => setDraft({ ...EMPTY, open: true });
  const openEdit = (a: Agent) =>
    setDraft({
      open: true, editingKey: a.key, isBuiltin: a.is_builtin, key: a.key,
      display_name: a.display_name, description: a.description, node_type: a.node_type,
      runtime: a.runtime, model: a.model ?? '', prompt_key: a.prompt_key ?? '',
      skill_slugs: a.skill_slugs ?? [], tool_policy: a.tool_policy ?? [], enabled: a.enabled,
    });

  // Changing role pre-fills its default capabilities when none are set yet (never clobbers).
  const onRoleChange = (nt: string) =>
    setDraft((d) => ({
      ...d, node_type: nt,
      tool_policy: d.tool_policy.length ? d.tool_policy : [...(roleDefaults[nt] ?? [])],
    }));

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
        skill_slugs: draft.skill_slugs,
        tool_policy: draft.tool_policy,
        enabled: draft.enabled,
      };
      if (draft.editingKey) {
        await apiFetch(`/workspaces/${slug}/agents/${draft.editingKey}`, { method: 'PATCH', body: JSON.stringify(common) });
        toast.success('Agent updated');
      } else {
        await apiFetch(`/workspaces/${slug}/agents`, { method: 'POST', body: JSON.stringify({ key: draft.key.trim(), ...common }) });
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
      await apiFetch(`/workspaces/${slug}/agents/${a.key}`, { method: 'PATCH', body: JSON.stringify({ enabled: !a.enabled }) });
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

  const roleDefaultForDraft = roleDefaults[draft.node_type];

  return (
    <div className="container mx-auto max-w-5xl px-4 py-8 space-y-6">
      <div className="flex items-start justify-between gap-4">
        <div>
          <h1 className="flex items-center gap-2 text-2xl font-bold">
            <Bot className="h-6 w-6 text-primary" /> Agents
          </h1>
          <p className="mt-1 text-sm text-muted-foreground">
            The workspace agent catalog. Give each agent a role and control its capabilities — the
            ros tools it may call. Releasing, approving, closing, and waiving are always human, so
            no agent can do them whatever you grant. Built-ins can be customized; custom agents can
            be created and deleted.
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
        <Card><CardContent className="py-12 text-center text-sm text-muted-foreground">No agents yet. Create one to get started.</CardContent></Card>
      ) : (
        <div className="grid gap-3">
          {agents.map((a) => (
            <Card key={a.key} className={a.enabled ? '' : 'opacity-70'}>
              <CardHeader className="pb-3">
                <div className="flex flex-wrap items-center gap-2">
                  <CardTitle className="text-base">{a.display_name}</CardTitle>
                  <code className="rounded bg-muted px-1.5 py-0.5 text-[11px] text-muted-foreground">{a.key}</code>
                  <Badge variant={a.is_builtin ? 'secondary' : 'default'} className="text-[10px]">{a.is_builtin ? 'Built-in' : 'Custom'}</Badge>
                  <Badge variant="outline" className="text-[10px]">Role: {labelFor(NODE_TYPES, a.node_type)}</Badge>
                  <Badge variant="outline" className="text-[10px]">{labelFor(RUNTIMES, a.runtime)}</Badge>
                  {!a.enabled && <Badge variant="outline" className="text-[10px] text-muted-foreground">Disabled</Badge>}
                  <div className="ml-auto flex items-center gap-1">
                    <Button variant="ghost" size="sm" className="h-8 gap-1.5" onClick={() => toggleEnabled(a)} disabled={busy === a.key} title={a.enabled ? 'Disable' : 'Enable'}>
                      {busy === a.key ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Power className="h-3.5 w-3.5" />}
                      {a.enabled ? 'Disable' : 'Enable'}
                    </Button>
                    <Button variant="ghost" size="sm" className="h-8 gap-1.5" onClick={() => openEdit(a)}><Pencil className="h-3.5 w-3.5" /> Edit</Button>
                    {!a.is_builtin && (
                      <Button variant="ghost" size="sm" className="h-8 gap-1.5 text-destructive hover:text-destructive" onClick={() => remove(a)} disabled={busy === a.key}>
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
                <ChipRow label="Skills" items={(a.skill_slugs ?? []).map((s) => skillLabel[s] ?? s)} empty="none" />
                <ChipRow label="Capabilities" items={(a.tool_policy ?? []).map((t) => TOOL_LABEL[t] ?? t)} empty="none" />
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
                : 'Define the agent, its role, and the capabilities it may use. Writes still go through the human-gated ros MCP at run time.'}
            </DialogDescription>
          </DialogHeader>

          <div className="space-y-4 py-1">
            {!draft.editingKey && (
              <Field label="Key" hint="Stable slug, e.g. release_notes_writer">
                <Input value={draft.key} onChange={(e) => setDraft((d) => ({ ...d, key: e.target.value }))} placeholder="my-agent" />
              </Field>
            )}
            <Field label="Display name">
              <Input value={draft.display_name} onChange={(e) => setDraft((d) => ({ ...d, display_name: e.target.value }))} placeholder="Release Notes Writer" />
            </Field>
            <Field label="Description">
              <Textarea rows={2} value={draft.description} onChange={(e) => setDraft((d) => ({ ...d, description: e.target.value }))} placeholder="What this agent does…" />
            </Field>
            <div className="grid gap-4 sm:grid-cols-2">
              <Field label="Role" hint="The agent's job in the pipeline">
                <select className={selectCls} value={draft.node_type} onChange={(e) => onRoleChange(e.target.value)}>
                  {NODE_TYPES.map((n) => <option key={n.v} value={n.v}>{n.label}</option>)}
                </select>
              </Field>
              <Field label="Runtime">
                <select className={selectCls} value={draft.runtime} onChange={(e) => setDraft((d) => ({ ...d, runtime: e.target.value }))}>
                  {RUNTIMES.map((r) => <option key={r.v} value={r.v}>{r.label}</option>)}
                </select>
              </Field>
            </div>

            <Field label="Capabilities" hint="The ros tools this role may call. Close / approve / waive / release are human-only and never listed.">
              <MultiPicker
                selected={draft.tool_policy}
                onChange={(tp) => setDraft((d) => ({ ...d, tool_policy: tp }))}
                groups={CAPABILITY_CATALOG}
                triggerLabel="Add capability"
              />
              {roleDefaultForDraft && roleDefaultForDraft.length > 0 && (
                <Button
                  type="button" variant="ghost" size="sm" className="mt-1 h-7 gap-1.5 px-2 text-xs"
                  onClick={() => setDraft((d) => ({ ...d, tool_policy: [...roleDefaultForDraft] }))}
                >
                  <Wand2 className="h-3.5 w-3.5" /> Apply {labelFor(NODE_TYPES, draft.node_type)} defaults
                </Button>
              )}
            </Field>

            <Field label="Skills" hint="Skill bundles this agent loads at run time">
              <MultiPicker
                selected={draft.skill_slugs}
                onChange={(ss) => setDraft((d) => ({ ...d, skill_slugs: ss }))}
                groups={skillGroups}
                triggerLabel="Add skill"
                footer={
                  <Link href={`/workspaces/${slug}/skills`} className="text-primary hover:underline">
                    Create a new skill in the Skills tab →
                  </Link>
                }
              />
            </Field>

            <div className="grid gap-4 sm:grid-cols-2">
              <Field label="Prompt key" hint="prompt_registry key; blank = node default">
                <Input value={draft.prompt_key} onChange={(e) => setDraft((d) => ({ ...d, prompt_key: e.target.value }))} placeholder="spec.agent" />
              </Field>
              <Field label="Model" hint="blank = inherit workspace default">
                <Input value={draft.model} onChange={(e) => setDraft((d) => ({ ...d, model: e.target.value }))} placeholder="claude-opus-4-8" />
              </Field>
            </div>

            <label className="flex items-center gap-2 text-sm">
              <Checkbox checked={draft.enabled} onCheckedChange={(c) => setDraft((d) => ({ ...d, enabled: !!c }))} />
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

/** Chip list + a "+ Add" popover of grouped, checkable options. */
function MultiPicker({
  selected, onChange, groups, triggerLabel, footer,
}: {
  selected: string[];
  onChange: (next: string[]) => void;
  groups: PickerGroup[];
  triggerLabel: string;
  footer?: React.ReactNode;
}) {
  const toggle = (v: string) => onChange(selected.includes(v) ? selected.filter((x) => x !== v) : [...selected, v]);
  const labelOf = (v: string) => groups.flatMap((g) => g.tools).find((t) => t.v === v)?.label ?? v;
  const hasOptions = groups.some((g) => g.tools.length > 0);
  return (
    <div className="flex flex-wrap items-center gap-1.5">
      {selected.length === 0 && <span className="text-xs text-muted-foreground">None selected</span>}
      {selected.map((v) => (
        <span key={v} className="inline-flex items-center gap-1 rounded bg-muted px-1.5 py-0.5 text-[11px]">
          {labelOf(v)}
          <button type="button" onClick={() => toggle(v)} className="text-muted-foreground hover:text-foreground" aria-label={`Remove ${labelOf(v)}`}>
            <X className="h-3 w-3" />
          </button>
        </span>
      ))}
      <Popover>
        <PopoverTrigger asChild>
          <Button type="button" variant="outline" size="sm" className="h-6 gap-1 px-2 text-[11px]">
            <Plus className="h-3 w-3" /> {triggerLabel}
          </Button>
        </PopoverTrigger>
        <PopoverContent align="start" className="max-h-80 w-72 overflow-y-auto p-0">
          {hasOptions ? (
            groups.map((g) => (
              g.tools.length > 0 && (
                <div key={g.group} className="p-1">
                  <div className="px-2 py-1 text-[10px] font-medium uppercase tracking-wide text-muted-foreground">{g.group}</div>
                  {g.tools.map((t) => (
                    <button
                      key={t.v} type="button" onClick={() => toggle(t.v)}
                      className="flex w-full items-center gap-2 rounded px-2 py-1 text-left text-sm hover:bg-accent"
                    >
                      <Checkbox checked={selected.includes(t.v)} className="pointer-events-none" tabIndex={-1} />
                      <span className="flex-1">{t.label}</span>
                      <code className="text-[10px] text-muted-foreground">{t.v}</code>
                    </button>
                  ))}
                </div>
              )
            ))
          ) : (
            <div className="p-3 text-xs text-muted-foreground">Nothing to pick yet.</div>
          )}
          {footer && <div className="border-t p-2 text-[11px]">{footer}</div>}
        </PopoverContent>
      </Popover>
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
      {items && items.length > 0
        ? items.map((it) => <code key={it} className="rounded bg-muted px-1.5 py-0.5 text-[11px]">{it}</code>)
        : <span className="text-xs text-muted-foreground">{empty}</span>}
    </div>
  );
}
