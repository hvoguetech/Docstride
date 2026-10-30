'use client';

/**
 * Workspace "Agents" — two tabs over the Agent Registry (atlas #259 + roles follow-on):
 *  • Agents: built-in + custom agents. Each agent is assigned a ROLE that GOVERNS its capabilities
 *    (the ros tools it may call). A non-custom role's capabilities are inherited (read-only here,
 *    edited centrally on the Roles tab); the 'custom' role is freeform (set tools per agent).
 *  • Roles: the capability catalog. Define/edit roles (Developer, Program Manager, …) and the
 *    tools each may use; change a role once and every agent on it updates.
 *
 * Reads are open; create/update/delete are human + workspace-owner only (API-enforced; non-owners
 * get a 403 toast). Editing a built-in materializes a workspace override on first save.
 * Accountability: close / approve / waive / release are never capabilities and never appear here.
 */

import { useEffect, useMemo, useState } from 'react';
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
import { Tabs, TabsList, TabsTrigger, TabsContent } from '@/components/ui/tabs';
import {
  Dialog, DialogContent, DialogHeader, DialogTitle, DialogDescription, DialogFooter,
} from '@/components/ui/dialog';
import { Bot, Plus, Pencil, Trash2, Loader2, Power, X, ShieldCheck, Eye, Key, Copy, Check, Webhook, GitBranch } from 'lucide-react';
import { SettingsHeader } from '@/components/settings/settings-header';
import { CommandOverridesPanel } from './command-overrides-panel';
import { ApprovalWorkflowsPanel } from './approval-workflows-panel';
import { toast } from 'sonner';

interface Agent {
  key: string; display_name: string; description: string; node_type: string;
  enabled: boolean; runtime: string; is_builtin: boolean;
  role_key: string | null; prompt_key: string | null;
  skill_slugs: string[]; model: string | null; tool_policy: string[];
}
interface AgentRole {
  key: string; label: string; description: string;
  capabilities: string[]; is_builtin: boolean; pipeline: boolean;
}
interface SkillSummary { id: string; slug: string; name: string; is_active: boolean; }

const CUSTOM = 'custom';
// In-app runtimes are LEGACY — orchestration is moving to external crews (Commands + scoped keys).
// Left available for existing in-app pipeline agents; external crews ignore the runtime entirely.
const RUNTIMES: { v: string; label: string }[] = [
  { v: 'spec_agent', label: 'Spec Agent (in-app · legacy)' },
  { v: 'spec_planner', label: 'Spec Planner (in-app · legacy)' },
  { v: 'langgraph', label: 'LangGraph (in-app · legacy)' },
];
const labelFor = (arr: { v: string; label: string }[], v: string) => arr.find((x) => x.v === v)?.label ?? v;

// Grantable ros MCP capabilities, grouped — the allow-list roles/agents pick from. EXCLUDES
// human-only actions (close / approve / waive / release), which are never agent capabilities.
type PickerGroup = { group: string; tools: { v: string; label: string }[] };
const CAPABILITY_CATALOG: PickerGroup[] = [
  { group: 'Read & context', tools: [
    { v: 'get_document', label: 'Read documents' }, { v: 'get_issue', label: 'Read issues' },
    { v: 'get_issue_context', label: 'Issue working context' }, { v: 'get_issue_links', label: 'Read issue links' },
    { v: 'list_issues', label: 'List / search issues' }, { v: 'search_code', label: 'Search code' },
    { v: 'find_similar_issues', label: 'Find similar issues' }, { v: 'assemble_context', label: 'Assemble context' },
    { v: 'get_prior_directions', label: 'Read prior directions' }, { v: 'list_ready_work', label: 'List ready work' },
    { v: 'query_project_data', label: 'Query project data (SQL)' }, { v: 'graph_ask', label: 'Ask the knowledge graph' },
    { v: 'reindex_code', label: 'Reindex code' },
  ] },
  { group: 'Documents', tools: [
    { v: 'create_document', label: 'Create documents' }, { v: 'update_document', label: 'Revise documents' },
    { v: 'move_document', label: 'Move documents' }, { v: 'create_folder', label: 'Create folders' },
    { v: 'remove_document_reference', label: 'Remove document references' },
    { v: 'request_document_review', label: 'Request review' }, { v: 'submit_document_review', label: 'Submit a review (advisory)' },
    { v: 'link_document_to_issue', label: 'Link documents to issues' }, { v: 'set_primary_spec', label: 'Set primary spec' },
    { v: 'unlink_document_from_issue', label: 'Unlink documents from issues' },
    { v: 'publish_document_draft', label: 'Publish drafts' }, { v: 'discard_document_draft', label: 'Discard drafts' },
    { v: 'submit_spec_for_review', label: 'Submit spec for review (not approve)' },
    { v: 'resume_spec_editing', label: 'Reopen bounced spec' },
    { v: 'set_version_label', label: 'Move version labels (not protected)' }, { v: 'set_document_stage', label: 'Change stage within a phase' },
  ] },
  { group: 'Spec authoring (drafts)', tools: [
    { v: 'create_spec_section', label: 'Create spec sections' }, { v: 'update_section_status', label: 'Update section status' },
    { v: 'create_acceptance_criterion', label: 'Create acceptance criteria' },
    { v: 'update_acceptance_criterion', label: 'Update acceptance criteria (not waive)' },
    { v: 'delete_acceptance_criterion', label: 'Delete acceptance criteria' },
    { v: 'extract_spec_sections_from_body', label: 'Extract spec sections' }, { v: 'add_document_reference', label: 'Add document references' },
    { v: 'update_spec_section', label: 'Edit / reorder spec sections' }, { v: 'delete_spec_section', label: 'Delete spec sections' },
    { v: 'update_acceptance_criterion_text', label: 'Edit acceptance criteria wording' },
  ] },
  { group: 'Planning', tools: [
    { v: 'create_task', label: 'Create tasks' }, { v: 'add_dependency', label: 'Add dependencies' },
    { v: 'set_parent', label: 'Set parent' }, { v: 'link_issues', label: 'Link issues' },
    { v: 'create_release', label: 'Create releases' }, { v: 'attach_issue_to_release', label: 'Attach issue to release' },
    { v: 'create_proposal', label: 'Propose (governance)' }, { v: 'promote_direction', label: 'Promote direction' },
    { v: 'create_milestone', label: 'Create milestones' },
  ] },
  { group: 'Issue updates (non-terminal)', tools: [
    { v: 'claim_issue', label: 'Claim issue' }, { v: 'update_issue', label: 'Update issue fields (cannot close)' },
    { v: 'check_issue_transition', label: 'Preview a state change (gates)' },
    { v: 'mark_dev_done', label: 'Mark dev done' }, { v: 'report_blocker', label: 'Report blocker' },
    { v: 'link_commit', label: 'Link commit' }, { v: 'link_pull_request', label: 'Link pull request' },
    { v: 'save_carryover', label: 'Save carryover' },
  ] },
  { group: 'Notes & comments', tools: [
    { v: 'add_comment', label: 'Comment on issues' }, { v: 'create_note', label: 'Create notes' },
    { v: 'promote_note', label: 'Promote notes' }, { v: 'attach_artifact', label: 'Attach artifacts' },
  ] },
];
const TOOL_LABEL: Record<string, string> = Object.fromEntries(
  CAPABILITY_CATALOG.flatMap((g) => g.tools.map((t) => [t.v, t.label])),
);

export default function AgentsPage() {
  const { slug } = useParams<{ slug: string }>();
  const qc = useQueryClient();
  const agentsKey = ['ws-agents', slug];
  const rolesKey = ['ws-agent-roles', slug];
  const { data: agentsData, isLoading } = useApiQuery<Agent[]>(agentsKey, `/workspaces/${slug}/agents`);
  const { data: rolesData } = useApiQuery<AgentRole[]>(rolesKey, `/workspaces/${slug}/agent-roles`);
  const { data: skillsData } = useApiQuery<SkillSummary[]>(['ws-skills', slug], `/workspaces/${slug}/skills`);
  const agents = agentsData ?? [];
  const roles = rolesData ?? [];
  const skills = skillsData ?? [];
  const refreshAgents = () => qc.invalidateQueries({ queryKey: agentsKey });
  const refreshRoles = () => { qc.invalidateQueries({ queryKey: rolesKey }); qc.invalidateQueries({ queryKey: agentsKey }); };

  const roleByKey = useMemo(() => Object.fromEntries(roles.map((r) => [r.key, r])), [roles]);
  const skillGroups: PickerGroup[] = useMemo(
    () => [{ group: 'Workspace skills', tools: skills.map((s) => ({ v: s.slug, label: s.name })) }], [skills]);
  const skillLabel = useMemo(() => Object.fromEntries(skills.map((s) => [s.slug, s.name])), [skills]);

  // An agent's effective capabilities: inherited from a governed role, else its own tool_policy.
  const effectiveCaps = (a: Agent): string[] =>
    a.role_key && a.role_key !== CUSTOM ? (roleByKey[a.role_key]?.capabilities ?? []) : (a.tool_policy ?? []);

  return (
    <div>
      <SettingsHeader
        title="Agents"
        description={<>
          Create agents and give each a role. A role governs the agent&apos;s capabilities — the ros
          tools it may call. Closing, approving, and waiving are always human, so no agent can do
          them whatever role you assign.
        </>}
      />

      <Tabs defaultValue="agents" className="mt-6">
        <TabsList>
          <TabsTrigger value="agents" className="gap-1.5"><Bot className="h-3.5 w-3.5" /> Agents</TabsTrigger>
          <TabsTrigger value="roles" className="gap-1.5"><ShieldCheck className="h-3.5 w-3.5" /> Roles</TabsTrigger>
          <TabsTrigger value="commands" className="gap-1.5"><Webhook className="h-3.5 w-3.5" /> Commands</TabsTrigger>
          <TabsTrigger value="approvals" className="gap-1.5"><GitBranch className="h-3.5 w-3.5" /> Approvals</TabsTrigger>
        </TabsList>

        <TabsContent value="agents" className="mt-4">
          <AgentsTab
            slug={slug} agents={agents} isLoading={isLoading} roles={roles} roleByKey={roleByKey}
            skillGroups={skillGroups} skillLabel={skillLabel} effectiveCaps={effectiveCaps} refresh={refreshAgents}
          />
        </TabsContent>
        <TabsContent value="roles" className="mt-4">
          <RolesTab slug={slug} roles={roles} refresh={refreshRoles} />
        </TabsContent>

        <TabsContent value="commands" className="mt-4">
          <CommandOverridesPanel slug={slug} />
        </TabsContent>

        <TabsContent value="approvals" className="mt-4">
          <ApprovalWorkflowsPanel slug={slug} />
        </TabsContent>
      </Tabs>
    </div>
  );
}

// ─────────────────────────── Agents tab ───────────────────────────

type AgentDraft = {
  open: boolean; editingKey: string | null; isBuiltin: boolean;
  key: string; display_name: string; description: string;
  role_key: string; runtime: string; model: string; prompt_key: string;
  skill_slugs: string[]; tool_policy: string[]; enabled: boolean;
};
const EMPTY_AGENT: AgentDraft = {
  open: false, editingKey: null, isBuiltin: false, key: '', display_name: '', description: '',
  role_key: CUSTOM, runtime: 'spec_agent', model: '', prompt_key: '', skill_slugs: [], tool_policy: [], enabled: true,
};
const selectCls = 'h-9 w-full rounded-md border bg-background px-2 text-sm';

function AgentsTab({
  slug, agents, isLoading, roles, roleByKey, skillGroups, skillLabel, effectiveCaps, refresh,
}: {
  slug: string; agents: Agent[]; isLoading: boolean; roles: AgentRole[];
  roleByKey: Record<string, AgentRole>; skillGroups: PickerGroup[]; skillLabel: Record<string, string>;
  effectiveCaps: (a: Agent) => string[]; refresh: () => void;
}) {
  const [draft, setDraft] = useState<AgentDraft>(EMPTY_AGENT);
  const [saving, setSaving] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);
  const [preview, setPreview] = useState<Agent | null>(null);
  const [mintFor, setMintFor] = useState<Agent | null>(null);

  const openCreate = () => setDraft({ ...EMPTY_AGENT, open: true });
  const openEdit = (a: Agent) => setDraft({
    open: true, editingKey: a.key, isBuiltin: a.is_builtin, key: a.key,
    display_name: a.display_name, description: a.description, role_key: a.role_key ?? CUSTOM,
    runtime: a.runtime, model: a.model ?? '', prompt_key: a.prompt_key ?? '',
    skill_slugs: a.skill_slugs ?? [], tool_policy: a.tool_policy ?? [], enabled: a.enabled,
  });

  const save = async () => {
    if (!draft.display_name.trim()) { toast.error('Give the agent a name'); return; }
    setSaving(true);
    try {
      // node_type is omitted → server preserves it (edit) or defaults to 'custom' (create).
      const common = {
        display_name: draft.display_name.trim(), description: draft.description.trim(),
        role_key: draft.role_key, runtime: draft.runtime,
        prompt_key: draft.prompt_key.trim() || null, model: draft.model.trim() || null,
        skill_slugs: draft.skill_slugs, tool_policy: draft.tool_policy, enabled: draft.enabled,
      };
      if (draft.editingKey) {
        await apiFetch(`/workspaces/${slug}/agents/${draft.editingKey}`, { method: 'PATCH', body: JSON.stringify(common) });
        toast.success('Agent updated');
      } else {
        // Key is optional — the server derives a stable slug from the name when it's blank.
        await apiFetch(`/workspaces/${slug}/agents`, { method: 'POST', body: JSON.stringify({ key: draft.key.trim(), ...common }) });
        toast.success('Agent created');
      }
      setDraft(EMPTY_AGENT); refresh();
    } catch (e: any) { toast.error(e?.message || 'Failed to save agent'); } finally { setSaving(false); }
  };

  // Picking a role sets what the agent can do (its capabilities) + a sensible runtime, so the
  // simple create path is just Name + Role. A planner role runs on the planner engine; the rest
  // default to the conversational spec agent. Advanced can still override.
  const ROLE_RUNTIME: Record<string, string> = { architecture_planner: 'spec_planner' };
  const onRoleChange = (roleKey: string) =>
    setDraft((d) => ({ ...d, role_key: roleKey, runtime: ROLE_RUNTIME[roleKey] ?? 'spec_agent' }));

  const patch = async (a: Agent, body: object, ok: string) => {
    setBusy(a.key);
    try { await apiFetch(`/workspaces/${slug}/agents/${a.key}`, { method: 'PATCH', body: JSON.stringify(body) }); if (ok) toast.success(ok); refresh(); }
    catch (e: any) { toast.error(e?.message || 'Failed'); } finally { setBusy(null); }
  };
  const remove = async (a: Agent) => {
    if (!window.confirm(`Delete the custom agent "${a.display_name}"?`)) return;
    setBusy(a.key);
    try { await apiFetch(`/workspaces/${slug}/agents/${a.key}`, { method: 'DELETE' }); toast.success('Agent deleted'); refresh(); }
    catch (e: any) { toast.error(e?.message || 'Failed to delete'); } finally { setBusy(null); }
  };

  const draftRole = roleByKey[draft.role_key];
  const draftGoverned = draft.role_key !== CUSTOM;

  return (
    <>
      <div className="mb-3 flex items-start justify-between gap-4">
        <p className="max-w-2xl text-sm text-muted-foreground">
          Each agent is an identity with a <strong>role</strong> that governs which tools it may call.
          <strong> Mint a scoped key</strong> from an agent to connect an external crew — the key is confined
          to that agent&apos;s capabilities and workspace. Edit the capability sets on the Roles tab.
        </p>
        <Button onClick={openCreate} className="shrink-0 gap-2"><Plus className="h-4 w-4" /> New agent</Button>
      </div>

      {isLoading ? (
        <div className="flex items-center gap-2 text-muted-foreground"><Loader2 className="h-4 w-4 animate-spin" /> Loading agents…</div>
      ) : agents.length === 0 ? (
        <Card><CardContent className="py-12 text-center text-sm text-muted-foreground">No agents yet.</CardContent></Card>
      ) : (
        <div className="grid gap-3">
          {agents.map((a) => {
            const roleLabel = a.role_key ? (roleByKey[a.role_key]?.label ?? a.role_key) : 'Custom';
            return (
              <Card key={a.key} className={a.enabled ? '' : 'opacity-70'}>
                <CardHeader className="pb-3">
                  <div className="flex flex-wrap items-center gap-2">
                    <CardTitle className="text-base">{a.display_name}</CardTitle>
                    <code className="rounded bg-muted px-1.5 py-0.5 text-[11px] text-muted-foreground">{a.key}</code>
                    <Badge variant={a.is_builtin ? 'secondary' : 'default'} className="text-[10px]">{a.is_builtin ? 'Built-in' : 'Custom'}</Badge>
                    <Badge variant="outline" className="text-[10px]">Role: {roleLabel}</Badge>
                    {!a.enabled && <Badge variant="outline" className="text-[10px] text-muted-foreground">Disabled</Badge>}
                    <div className="ml-auto flex items-center gap-1">
                      <Button variant="ghost" size="sm" className="h-8 gap-1.5" onClick={() => patch(a, { enabled: !a.enabled }, a.enabled ? 'Disabled' : 'Enabled')} disabled={busy === a.key}>
                        {busy === a.key ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Power className="h-3.5 w-3.5" />}{a.enabled ? 'Disable' : 'Enable'}
                      </Button>
                      <Button variant="ghost" size="sm" className="h-8 gap-1.5" onClick={() => setPreview(a)}><Eye className="h-3.5 w-3.5" /> Preview</Button>
                      <Button variant="outline" size="sm" className="h-8 gap-1.5" onClick={() => setMintFor(a)} title="Mint a scoped API key bound to this agent — confines the key to the capabilities below"><Key className="h-3.5 w-3.5" /> Mint key</Button>
                      <Button variant="ghost" size="sm" className="h-8 gap-1.5" onClick={() => openEdit(a)}><Pencil className="h-3.5 w-3.5" /> Edit</Button>
                      {!a.is_builtin && <Button variant="ghost" size="sm" className="h-8 gap-1.5 text-destructive hover:text-destructive" onClick={() => remove(a)} disabled={busy === a.key}><Trash2 className="h-3.5 w-3.5" /> Delete</Button>}
                    </div>
                  </div>
                </CardHeader>
                <CardContent className="space-y-3 pt-0 text-sm">
                  {a.description && <p className="text-muted-foreground">{a.description}</p>}
                  {/* Lead with what actually governs a minted key: the enforced capability allow-list. */}
                  <ChipRow
                    label={a.role_key && a.role_key !== CUSTOM ? `Capabilities (from ${roleLabel})` : 'Capabilities'}
                    items={effectiveCaps(a).map((t) => TOOL_LABEL[t] ?? t)} empty="none"
                  />
                </CardContent>
              </Card>
            );
          })}
        </div>
      )}

      <Dialog open={draft.open} onOpenChange={(o) => !o && setDraft(EMPTY_AGENT)}>
        <DialogContent className="max-h-[90vh] overflow-y-auto sm:max-w-lg">
          <DialogHeader>
            <DialogTitle>{draft.editingKey ? `Edit ${draft.display_name || draft.key}` : 'New agent'}</DialogTitle>
            <DialogDescription>
              {draft.isBuiltin ? 'Editing a built-in creates a workspace override — code defaults are preserved.'
                : 'Name it and pick a role — that’s all you need. The role sets what it can do; everything else has a sensible default under Advanced.'}
            </DialogDescription>
          </DialogHeader>

          <div className="space-y-4 py-1">
            {/* ── The only two things you need: name + role ── */}
            <Field label="Name">
              <Input autoFocus value={draft.display_name} onChange={(e) => setDraft((d) => ({ ...d, display_name: e.target.value }))} placeholder="Release Notes Writer" />
            </Field>
            <Field label="Role" hint="Sets what this agent is allowed to do.">
              <select className={selectCls} value={draft.role_key} onChange={(e) => onRoleChange(e.target.value)}>
                {roles.map((r) => <option key={r.key} value={r.key}>{r.label}</option>)}
              </select>
            </Field>

            {/* What the role grants — a preview so "role" is concrete. Custom role = pick tools. */}
            {draftGoverned ? (
              <Field label="What it can do" hint={`From the ${draftRole?.label ?? draft.role_key} role — edit on the Roles tab.`}>
                <div className="flex flex-wrap gap-1.5 rounded-md border bg-muted/30 p-2">
                  {(draftRole?.capabilities ?? []).length > 0
                    ? (draftRole?.capabilities ?? []).map((t) => <code key={t} className="rounded bg-background px-1.5 py-0.5 text-[11px]">{TOOL_LABEL[t] ?? t}</code>)
                    : <span className="text-xs text-muted-foreground">This role grants no capabilities.</span>}
                </div>
              </Field>
            ) : (
              <Field label="What it can do" hint="Custom role — pick the tools this agent may use.">
                <MultiPicker selected={draft.tool_policy} onChange={(tp) => setDraft((d) => ({ ...d, tool_policy: tp }))} groups={CAPABILITY_CATALOG} triggerLabel="Add capability" />
              </Field>
            )}

            {/* Editable system prompt — for agents whose prompt resolves from a registry key. Saved as
                a workspace override; applies immediately (external crews resolve the same chain). */}
            {draft.editingKey && draft.prompt_key.trim() && (
              <Field label="System prompt" hint="The agent’s instructions — saved as a workspace override, applied immediately.">
                <AgentPromptEditor slug={slug} promptKey={draft.prompt_key.trim()} />
              </Field>
            )}

            {/* ── Everything else, sensible defaults, tucked away ── */}
            <details className="rounded-md border px-3 py-2">
              <summary className="cursor-pointer select-none text-sm font-medium text-muted-foreground">Advanced</summary>
              <div className="mt-3 space-y-4">
                <Field label="Description" hint="Optional — shown on the agent card.">
                  <Textarea rows={2} value={draft.description} onChange={(e) => setDraft((d) => ({ ...d, description: e.target.value }))} placeholder="What this agent does…" />
                </Field>
                {!draft.editingKey && (
                  <Field label="Key" hint="Stable slug — auto-derived from the name if left blank.">
                    <Input value={draft.key} onChange={(e) => setDraft((d) => ({ ...d, key: e.target.value }))} placeholder="(from name)" />
                  </Field>
                )}
                {/* In-app runtime config (runtime/model/prompt/skills) is deprecated — external crews
                    ignore it. Existing values on an edited agent are preserved (round-tripped), just
                    not editable here. See docs/external-pipelines-plan.md. */}
                <label className="flex items-center gap-2 text-sm">
                  <Checkbox checked={draft.enabled} onCheckedChange={(c) => setDraft((d) => ({ ...d, enabled: !!c }))} /> Enabled
                </label>
              </div>
            </details>
          </div>

          <DialogFooter>
            <Button variant="ghost" onClick={() => setDraft(EMPTY_AGENT)} disabled={saving}>Cancel</Button>
            <Button onClick={save} disabled={saving} className="gap-2">{saving && <Loader2 className="h-4 w-4 animate-spin" />}{draft.editingKey ? 'Save changes' : 'Create agent'}</Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      <PreviewDialog slug={slug} agent={preview} onClose={() => setPreview(null)} />
      <MintKeyDialog slug={slug} agent={mintFor} onClose={() => setMintFor(null)} />
    </>
  );
}

// Editable agent system prompt (atlas) — resolves the workspace-effective prompt for the agent's
// prompt_registry key, edits it, and publishes a workspace override on Apply (external crews resolve
// the same override chain, so it applies to them too).
function AgentPromptEditor({ slug, promptKey }: { slug: string; promptKey: string }) {
  const [text, setText] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [dirty, setDirty] = useState(false);
  const [err, setErr] = useState(false);

  useEffect(() => {
    let cancelled = false;
    setLoading(true); setDirty(false); setErr(false);
    apiFetch<{ system_text?: string | null }>(`/workspaces/${slug}/prompts/${encodeURIComponent(promptKey)}`)
      .then((r) => { if (!cancelled) setText(r?.system_text ?? ''); })
      .catch(() => { if (!cancelled) { setErr(true); setText(''); } })
      .finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; };
  }, [slug, promptKey]);

  const apply = async () => {
    setSaving(true);
    try {
      await apiFetch(`/workspaces/${slug}/prompts/${encodeURIComponent(promptKey)}`, {
        method: 'PUT', body: JSON.stringify({ system_text: text ?? '' }),
      });
      toast.success('Prompt saved for this workspace'); setDirty(false);
    } catch (e: any) { toast.error(e?.message || 'Could not save the prompt'); } finally { setSaving(false); }
  };

  if (loading) return <div className="flex items-center gap-2 text-xs text-muted-foreground"><Loader2 className="h-3.5 w-3.5 animate-spin" /> Loading prompt…</div>;
  if (err) return <p className="text-xs text-muted-foreground">This agent’s prompt isn’t editable here — the node supplies its own.</p>;
  return (
    <div className="space-y-2">
      <Textarea rows={8} value={text ?? ''} onChange={(e) => { setText(e.target.value); setDirty(true); }}
        placeholder="System prompt for this agent…" className="font-mono text-xs" />
      <div className="flex items-center justify-between gap-2">
        <span className="text-[11px] text-muted-foreground">Workspace override for <code>{promptKey}</code>.</span>
        <Button size="sm" onClick={apply} disabled={saving || !dirty} className="gap-1.5">
          {saving && <Loader2 className="h-3.5 w-3.5 animate-spin" />} Apply prompt
        </Button>
      </div>
    </div>
  );
}

// ─────────── Effective-config preview (atlas #376) ───────────

interface EffRepo { name: string; workspace_id?: string | null; owner?: { username: string } | null }
interface EffectiveConfig {
  prompt: { system?: string; preamble?: string; version?: number; scope?: string } | null;
  skills: { slug: string; name: string }[];
  model: string | null;
  tool_policy: string[];
}

function PreviewDialog({ slug, agent, onClose }: { slug: string; agent: Agent | null; onClose: () => void }) {
  const open = !!agent;
  const { data: wsResp } = useApiQuery<{ workspaces: { id: string; slug: string }[] }>(['workspaces'], '/workspaces');
  const wsId = wsResp?.workspaces?.find((w) => w.slug === slug)?.id;
  const { data: reposResp } = useApiQuery<{ repositories: EffRepo[] }>(['repos-all'], '/repos');
  const repos = useMemo(
    () => (reposResp?.repositories ?? []).filter((r) => r.owner?.username && (!wsId || r.workspace_id === wsId)),
    [reposResp, wsId],
  );

  const [repo, setRepo] = useState('');
  const [eff, setEff] = useState<EffectiveConfig | null>(null);
  const [loading, setLoading] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  useEffect(() => { if (open) { setRepo(repos[0] ? `${repos[0].owner!.username}/${repos[0].name}` : ''); setEff(null); setErr(null); } }, [open, repos]);

  useEffect(() => {
    if (!open || !agent || !repo) { setEff(null); return; }
    const [o, n] = repo.split('/');
    let cancelled = false;
    setLoading(true); setErr(null);
    apiFetch<EffectiveConfig>(`/repos/${o}/${n}/agents/${agent.key}/effective`)
      .then((r) => { if (!cancelled) setEff(r); })
      .catch((e: any) => { if (!cancelled) setErr(e?.message || 'Failed to resolve'); })
      .finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; };
  }, [open, agent, repo]);

  return (
    <Dialog open={open} onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="max-h-[90vh] overflow-y-auto sm:max-w-lg">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2"><Eye className="h-4 w-4" /> Effective config — {agent?.display_name}</DialogTitle>
          <DialogDescription>
            What the runtime actually uses for this agent at a chosen repo — the resolved prompt,
            capabilities, skills, and model (repo → workspace → default overrides applied).
          </DialogDescription>
        </DialogHeader>

        <div className="space-y-4 py-1 text-sm">
          <Field label="Repo scope" hint="Overrides resolve against this repo">
            {repos.length === 0 ? (
              <p className="text-xs text-muted-foreground">No projects in this workspace to resolve against.</p>
            ) : (
              <select className={selectCls} value={repo} onChange={(e) => setRepo(e.target.value)}>
                {repos.map((r) => {
                  const k = `${r.owner!.username}/${r.name}`;
                  return <option key={k} value={k}>{r.name}</option>;
                })}
              </select>
            )}
          </Field>

          {loading ? (
            <div className="flex items-center gap-2 text-muted-foreground"><Loader2 className="h-4 w-4 animate-spin" /> Resolving…</div>
          ) : err ? (
            <p className="text-sm text-destructive">{err}</p>
          ) : eff ? (
            <>
              <Meta label="Model" value={eff.model || 'inherit workspace default'} mono={!!eff.model} />
              <ChipRow label="Capabilities" items={(eff.tool_policy ?? []).map((t) => TOOL_LABEL[t] ?? t)} empty="none" />
              <ChipRow label="Skills" items={(eff.skills ?? []).map((s) => s.name || s.slug)} empty="none" />
              <div className="space-y-1.5">
                <div className="flex items-center gap-2">
                  <span className="text-[11px] uppercase tracking-wide text-muted-foreground">Prompt</span>
                  {eff.prompt?.scope && <Badge variant="outline" className="text-[10px]">{eff.prompt.scope}{eff.prompt.version ? ` v${eff.prompt.version}` : ''}</Badge>}
                </div>
                {eff.prompt?.system ? (
                  <pre className="max-h-64 overflow-y-auto whitespace-pre-wrap rounded-md border bg-muted/30 p-2 text-xs">{eff.prompt.system}</pre>
                ) : (
                  <p className="text-xs text-muted-foreground">No prompt registered for this agent (the node supplies its own).</p>
                )}
              </div>
            </>
          ) : null}
        </div>
      </DialogContent>
    </Dialog>
  );
}

// ─────────────────────────── Mint scoped key ───────────────────────────

function MintKeyDialog({ slug, agent, onClose }: { slug: string; agent: Agent | null; onClose: () => void }) {
  const open = agent !== null;
  const [minting, setMinting] = useState(false);
  const [result, setResult] = useState<{ username: string; api_key: string; allowed_tools: string[]; repository: string | null; expires_at?: string | null } | null>(null);
  const [copied, setCopied] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [scope, setScope] = useState('');   // '' = workspace-wide; else a repository_id
  const [expiry, setExpiry] = useState('90');   // days; '' = never expires
  const { data: projData } = useApiQuery<{ projects: { name: string; repository_id: string | null }[] }>(
    ['ws-projects', slug], `/workspaces/${slug}/projects`);
  const repos = (projData?.projects ?? []).filter((p) => p.repository_id);

  useEffect(() => { setResult(null); setCopied(false); setErr(null); setMinting(false); setScope(''); setExpiry('90'); }, [agent?.key]);

  const mint = async () => {
    if (!agent) return;
    setMinting(true); setErr(null);
    try {
      const body: Record<string, unknown> = {};
      if (scope) body.repository_id = scope;
      if (expiry) body.expires_in_days = Number(expiry);
      const r = await apiFetch<{ username: string; api_key: string; allowed_tools: string[]; repository: string | null; expires_at?: string | null }>(
        `/workspaces/${slug}/agents/${agent.key}/mint-key`,
        { method: 'POST', body: JSON.stringify(body) });
      setResult(r);
    } catch (e: any) {
      setErr(e?.message || 'Failed to mint key');
    } finally { setMinting(false); }
  };
  const copy = () => { if (result) navigator.clipboard.writeText(result.api_key).then(() => setCopied(true), () => {}); };

  return (
    <Dialog open={open} onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="sm:max-w-lg">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2"><Key className="h-4 w-4" /> Mint scoped key — {agent?.display_name}</DialogTitle>
          <DialogDescription>
            A <code className="text-xs">gpc_</code> key bound to this agent + workspace. Its ros-tool calls are
            confined to this agent&apos;s allow-list and this workspace. Manage/revoke it later on the Team → agents page.
          </DialogDescription>
        </DialogHeader>
        {result ? (
          <div className="space-y-3">
            <div className="rounded-md border border-amber-300 bg-amber-50 px-3 py-2 text-xs text-amber-800 dark:border-amber-700 dark:bg-amber-950 dark:text-amber-200">
              Copy this key now — you won&apos;t see it again.
            </div>
            <div className="flex items-center gap-2">
              <Input readOnly value={result.api_key} className="font-mono text-xs" onFocus={(e) => e.currentTarget.select()} />
              <Button variant="outline" size="sm" onClick={copy}>
                {copied ? <><Check className="h-4 w-4 mr-1" /> Copied</> : <><Copy className="h-4 w-4 mr-1" /> Copy</>}
              </Button>
            </div>
            <p className="text-xs text-muted-foreground">
              Agent user <code className="text-xs">{result.username}</code> · {result.allowed_tools.length} allowed tool{result.allowed_tools.length === 1 ? '' : 's'} · {result.repository ? <>repo <code className="text-xs">{result.repository}</code></> : 'workspace-wide'} · {result.expires_at ? `expires ${new Date(result.expires_at).toLocaleDateString()}` : 'never expires'}.
            </p>
          </div>
        ) : (
          <div className="space-y-3">
            {err && <p className="text-sm text-destructive">{err}</p>}
            <div className="space-y-1">
              <label className="text-sm font-medium">Scope</label>
              <select className="h-9 w-full rounded-md border bg-background px-2 text-sm"
                      value={scope} onChange={(e) => setScope(e.target.value)}>
                <option value="">Workspace-wide (all repos)</option>
                {repos.map((p) => <option key={p.repository_id!} value={p.repository_id!}>{p.name}</option>)}
              </select>
              <p className="text-xs text-muted-foreground">
                Confine the key to one repository, or leave it workspace-wide — it can only touch issues/docs in this scope.
              </p>
            </div>
            <div className="space-y-1">
              <label className="text-sm font-medium">Expires</label>
              <select className="h-9 w-full rounded-md border bg-background px-2 text-sm"
                      value={expiry} onChange={(e) => setExpiry(e.target.value)}>
                <option value="30">In 30 days</option>
                <option value="90">In 90 days</option>
                <option value="365">In 1 year</option>
                <option value="">Never</option>
              </select>
              <p className="text-xs text-muted-foreground">An expired key is refused — rotate it on the Team page before then.</p>
            </div>
            <p className="text-sm text-muted-foreground">
              Minting creates a dedicated agent user carrying this scoped key. You can mint more than one.
            </p>
          </div>
        )}
        <DialogFooter>
          {result ? (
            <Button onClick={onClose}>Done</Button>
          ) : (
            <>
              <Button variant="ghost" onClick={onClose} disabled={minting}>Cancel</Button>
              <Button onClick={mint} disabled={minting} className="gap-2">{minting && <Loader2 className="h-4 w-4 animate-spin" />} Mint key</Button>
            </>
          )}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

// ─────────────────────────── Roles tab ───────────────────────────

type RoleDraft = { open: boolean; editingKey: string | null; isBuiltin: boolean; key: string; label: string; description: string; capabilities: string[]; };
const EMPTY_ROLE: RoleDraft = { open: false, editingKey: null, isBuiltin: false, key: '', label: '', description: '', capabilities: [] };

function RolesTab({ slug, roles, refresh }: { slug: string; roles: AgentRole[]; refresh: () => void }) {
  const [draft, setDraft] = useState<RoleDraft>(EMPTY_ROLE);
  const [saving, setSaving] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);

  const openCreate = () => setDraft({ ...EMPTY_ROLE, open: true });
  const openEdit = (r: AgentRole) => setDraft({ open: true, editingKey: r.key, isBuiltin: r.is_builtin, key: r.key, label: r.label, description: r.description, capabilities: r.capabilities ?? [] });

  const save = async () => {
    if (!draft.label.trim()) { toast.error('Label is required'); return; }
    if (!draft.editingKey && !draft.key.trim()) { toast.error('A key is required'); return; }
    setSaving(true);
    try {
      const body = { label: draft.label.trim(), description: draft.description.trim(), capabilities: draft.capabilities };
      if (draft.editingKey) {
        await apiFetch(`/workspaces/${slug}/agent-roles/${draft.editingKey}`, { method: 'PATCH', body: JSON.stringify(body) });
        toast.success('Role updated');
      } else {
        await apiFetch(`/workspaces/${slug}/agent-roles`, { method: 'POST', body: JSON.stringify({ key: draft.key.trim(), ...body }) });
        toast.success('Role created');
      }
      setDraft(EMPTY_ROLE); refresh();
    } catch (e: any) { toast.error(e?.message || 'Failed to save role'); } finally { setSaving(false); }
  };
  const remove = async (r: AgentRole) => {
    if (!window.confirm(`Delete the "${r.label}" role? Agents on it fall back to their own tools.`)) return;
    setBusy(r.key);
    try { await apiFetch(`/workspaces/${slug}/agent-roles/${r.key}`, { method: 'DELETE' }); toast.success('Role deleted'); refresh(); }
    catch (e: any) { toast.error(e?.message || 'Failed to delete'); } finally { setBusy(null); }
  };

  return (
    <>
      <div className="mb-3 flex items-center justify-between gap-3">
        <p className="text-sm text-muted-foreground">
          Roles bundle capabilities. Assign a role to an agent and it inherits these tools — edit a
          role once and every agent on it updates. The <code className="text-[11px]">custom</code> role is freeform.
        </p>
        <Button onClick={openCreate} className="shrink-0 gap-2"><Plus className="h-4 w-4" /> New role</Button>
      </div>

      <div className="grid gap-3">
        {roles.map((r) => (
          <Card key={r.key}>
            <CardHeader className="pb-3">
              <div className="flex flex-wrap items-center gap-2">
                <CardTitle className="text-base">{r.label}</CardTitle>
                <code className="rounded bg-muted px-1.5 py-0.5 text-[11px] text-muted-foreground">{r.key}</code>
                <Badge variant={r.is_builtin ? 'secondary' : 'default'} className="text-[10px]">{r.is_builtin ? 'Built-in' : 'Custom'}</Badge>
                {r.pipeline && <Badge variant="outline" className="text-[10px]">Pipeline</Badge>}
                <div className="ml-auto flex items-center gap-1">
                  <Button variant="ghost" size="sm" className="h-8 gap-1.5" onClick={() => openEdit(r)}><Pencil className="h-3.5 w-3.5" /> Edit</Button>
                  {!r.is_builtin && r.key !== CUSTOM && <Button variant="ghost" size="sm" className="h-8 gap-1.5 text-destructive hover:text-destructive" onClick={() => remove(r)} disabled={busy === r.key}><Trash2 className="h-3.5 w-3.5" /> Delete</Button>}
                </div>
              </div>
            </CardHeader>
            <CardContent className="space-y-2 pt-0 text-sm">
              {r.description && <p className="text-muted-foreground">{r.description}</p>}
              <ChipRow label="Capabilities" items={(r.capabilities ?? []).map((t) => TOOL_LABEL[t] ?? t)} empty={r.key === CUSTOM ? 'freeform (set per agent)' : 'none'} />
            </CardContent>
          </Card>
        ))}
      </div>

      <Dialog open={draft.open} onOpenChange={(o) => !o && setDraft(EMPTY_ROLE)}>
        <DialogContent className="max-h-[90vh] overflow-y-auto sm:max-w-lg">
          <DialogHeader>
            <DialogTitle>{draft.editingKey ? `Edit ${draft.label || draft.key}` : 'New role'}</DialogTitle>
            <DialogDescription>
              {draft.isBuiltin ? 'Editing a built-in role creates a workspace override — code defaults are preserved.'
                : 'A role is a named set of ros capabilities. Human-only actions (close/approve/waive/release) can never be added.'}
            </DialogDescription>
          </DialogHeader>
          <div className="space-y-4 py-1">
            {!draft.editingKey && (
              <Field label="Key" hint="Stable slug, e.g. qa_agent"><Input value={draft.key} onChange={(e) => setDraft((d) => ({ ...d, key: e.target.value }))} placeholder="qa-agent" /></Field>
            )}
            <Field label="Label"><Input value={draft.label} onChange={(e) => setDraft((d) => ({ ...d, label: e.target.value }))} placeholder="QA Agent" /></Field>
            <Field label="Description"><Textarea rows={2} value={draft.description} onChange={(e) => setDraft((d) => ({ ...d, description: e.target.value }))} placeholder="What agents with this role are allowed to do…" /></Field>
            <Field label="Capabilities" hint="The ros tools this role may call.">
              <MultiPicker selected={draft.capabilities} onChange={(c) => setDraft((d) => ({ ...d, capabilities: c }))} groups={CAPABILITY_CATALOG} triggerLabel="Add capability" />
            </Field>
          </div>
          <DialogFooter>
            <Button variant="ghost" onClick={() => setDraft(EMPTY_ROLE)} disabled={saving}>Cancel</Button>
            <Button onClick={save} disabled={saving} className="gap-2">{saving && <Loader2 className="h-4 w-4 animate-spin" />}{draft.editingKey ? 'Save changes' : 'Create role'}</Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  );
}

// ─────────────────────────── shared bits ───────────────────────────

function MultiPicker({ selected, onChange, groups, triggerLabel, footer }: {
  selected: string[]; onChange: (next: string[]) => void; groups: PickerGroup[]; triggerLabel: string; footer?: React.ReactNode;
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
          <button type="button" onClick={() => toggle(v)} className="text-muted-foreground hover:text-foreground" aria-label={`Remove ${labelOf(v)}`}><X className="h-3 w-3" /></button>
        </span>
      ))}
      <Popover>
        <PopoverTrigger asChild>
          <Button type="button" variant="outline" size="sm" className="h-6 gap-1 px-2 text-[11px]"><Plus className="h-3 w-3" /> {triggerLabel}</Button>
        </PopoverTrigger>
        <PopoverContent align="start" className="max-h-80 w-72 overflow-y-auto p-0">
          {hasOptions ? groups.map((g) => (g.tools.length > 0 && (
            <div key={g.group} className="p-1">
              <div className="px-2 py-1 text-[10px] font-medium uppercase tracking-wide text-muted-foreground">{g.group}</div>
              {g.tools.map((t) => (
                <button key={t.v} type="button" onClick={() => toggle(t.v)} className="flex w-full items-center gap-2 rounded px-2 py-1 text-left text-sm hover:bg-accent">
                  <Checkbox checked={selected.includes(t.v)} className="pointer-events-none" tabIndex={-1} />
                  <span className="flex-1">{t.label}</span>
                  <code className="text-[10px] text-muted-foreground">{t.v}</code>
                </button>
              ))}
            </div>
          ))) : <div className="p-3 text-xs text-muted-foreground">Nothing to pick yet.</div>}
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
      {items && items.length > 0 ? items.map((it) => <code key={it} className="rounded bg-muted px-1.5 py-0.5 text-[11px]">{it}</code>) : <span className="text-xs text-muted-foreground">{empty}</span>}
    </div>
  );
}
