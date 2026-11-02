'use client';

/**
 * Command overrides (atlas): configure which agent runs a built-in command — including EXTERNAL
 * agents. A capability (/refine, /aireview, /plan) is bound to a Command, which delivers to a minted
 * scoped agent's endpoint. Each capability publishes an output CONTRACT the agent must return; we
 * validate it server-side (fail-closed), so a bound agent that returns the wrong shape errors rather
 * than corrupting the spec. This panel surfaces the contracts + the create/bind controls.
 */

import { useCallback, useEffect, useState } from 'react';
import { apiFetch, API_URL } from '@/lib/use-api';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Textarea } from '@/components/ui/textarea';
import { Label } from '@/components/ui/label';
import { toast } from 'sonner';
import { Loader2, Plus, Trash2, Webhook, Link2, Copy, RefreshCw, Clock } from 'lucide-react';

interface CapabilitiesResp {
  overridable: string[];
  contract_version: number;
  capabilities: Record<string, { description: string; required: Record<string, string>; optional: Record<string, string> }>;
}
interface Command {
  id: string; slug: string; title: string; description?: string | null;
  agent_username?: string | null; enabled: boolean;
  delivery_mode: string; action_type: string; show_in_builder?: boolean;
  // Inbound signed-URL trigger. trigger_url is a RELATIVE path; prepend API_URL for a pasteable URL.
  trigger_url?: string | null; has_trigger?: boolean;
}

type ActionType = 'webhook' | 'prompt' | 'queue';
const ACTION_LABEL: Record<ActionType, string> = { webhook: 'Webhook', prompt: 'AI prompt', queue: 'Crew queue' };
interface Binding { id: string; capability: string; command_slug: string; repository_id?: string | null; enabled: boolean; }

// The command a capability maps to, in composer terms.
const CAP_LABEL: Record<string, string> = { refine: '/refine', review: '/aireview', plan: '/plan', preview: '/preview' };

export function CommandOverridesPanel({ slug }: { slug: string }) {
  const base = `/workspaces/${slug}/commands`;
  const [caps, setCaps] = useState<CapabilitiesResp | null>(null);
  const [commands, setCommands] = useState<Command[]>([]);
  const [bindings, setBindings] = useState<Binding[]>([]);
  const [loading, setLoading] = useState(true);
  const [forbidden, setForbidden] = useState(false);   // 403 → the caller isn't the workspace owner

  const load = useCallback(async () => {
    setLoading(true); setForbidden(false);
    try {
      const [c, cmds, bs] = await Promise.all([
        apiFetch<CapabilitiesResp>(`${base}/capabilities`),
        apiFetch<Command[]>(base),
        apiFetch<Binding[]>(`${base}/bindings`),
      ]);
      setCaps(c); setCommands(cmds ?? []); setBindings(bs ?? []);
    } catch (e) {
      // Managing commands is owner-only (API-enforced) → a non-owner gets 403; show a note, not a blank.
      if ((e as { status?: number })?.status === 403) setForbidden(true);
    } finally { setLoading(false); }
  }, [base]);
  useEffect(() => { load(); }, [load]);

  // Only webhook commands can back a synchronous built-in capability (a prompt/queue command can't).
  const pushCommands = commands.filter((c) => c.action_type === 'webhook' && c.enabled);
  const bindingFor = (cap: string) => bindings.find((b) => b.capability === cap && !b.repository_id) || null;

  const setBinding = async (cap: string, commandSlug: string) => {
    try {
      if (!commandSlug) {
        const b = bindingFor(cap);
        if (b) await apiFetch(`${base}/bindings/${b.id}`, { method: 'DELETE' });
      } else {
        await apiFetch(`${base}/bindings`, { method: 'POST', body: JSON.stringify({ capability: cap, command_slug: commandSlug }) });
      }
      await load();
    } catch (e: any) { toast.error(e?.message || 'Could not update binding'); }
  };

  // Create a custom command — an action of one of three kinds (webhook / AI prompt / crew queue).
  const [showForm, setShowForm] = useState(false);
  const empty = { slug: '', title: '', description: '', action_type: 'prompt' as ActionType,
                  endpoint_url: '', signing_secret: '', prompt_template: '', agent_username: '',
                  show_in_builder: true };
  const [form, setForm] = useState(empty);
  const [creating, setCreating] = useState(false);
  const createCommand = async () => {
    if (!form.slug.trim()) { toast.error('A slug is required'); return; }
    if (form.action_type === 'webhook' && !form.endpoint_url.trim()) {
      toast.error('A webhook command needs an endpoint URL'); return;
    }
    if (form.action_type === 'prompt' && !form.prompt_template.trim()) {
      toast.error('A prompt command needs a prompt template'); return;
    }
    if (form.action_type === 'queue' && !form.agent_username.trim()) {
      toast.error('A crew-queue command needs a minted agent username'); return;
    }
    setCreating(true);
    try {
      await apiFetch(base, { method: 'POST', body: JSON.stringify({
        slug: form.slug.trim(), title: form.title.trim() || form.slug.trim(),
        description: form.description.trim() || null, action_type: form.action_type,
        show_in_builder: form.show_in_builder,
        endpoint_url: form.action_type === 'webhook' ? form.endpoint_url.trim() : null,
        signing_secret: form.action_type === 'webhook' ? (form.signing_secret.trim() || null) : null,
        prompt_template: form.action_type === 'prompt' ? form.prompt_template.trim() : null,
        agent_username: form.action_type === 'queue' ? form.agent_username.trim() : null,
      }) });
      toast.success('Command created'); setForm(empty); setShowForm(false); await load();
    } catch (e: any) { toast.error(e?.message || 'Could not create command'); } finally { setCreating(false); }
  };

  const deleteCommand = async (id: string) => {
    try { await apiFetch(`${base}/${id}`, { method: 'DELETE' }); await load(); }
    catch (e: any) { toast.error(e?.message || 'Could not delete command'); }
  };

  // Inbound URL trigger: mint/rotate the signed URL, disable it, or copy it.
  const mintTrigger = async (cmdSlug: string, rotate = false) => {
    try {
      await apiFetch(`${base}/${cmdSlug}/trigger-url`, { method: 'POST' });
      toast.success(rotate ? 'Trigger URL rotated — the old URL no longer works' : 'Trigger URL ready');
      await load();
    } catch (e: any) { toast.error(e?.message || 'Could not create trigger URL'); }
  };
  const disableTrigger = async (cmdSlug: string) => {
    try {
      await apiFetch(`${base}/${cmdSlug}/trigger-url`, { method: 'DELETE' });
      toast.success('Trigger URL disabled'); await load();
    } catch (e: any) { toast.error(e?.message || 'Could not disable trigger URL'); }
  };
  const copyUrl = async (path: string) => {
    try { await navigator.clipboard.writeText(`${API_URL}${path}`); toast.success('Copied'); }
    catch { toast.error('Could not copy'); }
  };

  if (loading) return <div className="flex justify-center py-8"><Loader2 className="h-5 w-5 animate-spin text-muted-foreground" /></div>;

  // Managing commands is owner-only — show non-owners a clear note instead of a blank panel.
  if (forbidden) return (
    <div className="rounded-lg border bg-muted/30 p-6 text-center">
      <p className="text-sm font-medium text-foreground">Commands are managed by the workspace owner</p>
      <p className="mx-auto mt-1 max-w-md text-xs text-muted-foreground">
        Only the workspace owner can register commands or bind a built-in capability to one. You can
        still run available commands from the Builder&apos;s slash-menu.
      </p>
    </div>
  );

  return (
    <div className="space-y-6">
      <p className="text-sm text-muted-foreground">
        Define <span className="font-medium text-foreground">custom commands</span> your team runs from the Builder
        slash-menu (or a signed URL). A command&apos;s action is an <span className="font-medium text-foreground">AI
        prompt</span>, a <span className="font-medium text-foreground">webhook</span> to an external agent, or a{' '}
        <span className="font-medium text-foreground">crew queue</span>. You can also bind a built-in capability
        (/refine, /aireview, /plan, /preview) to a webhook command below — its response must match the
        capability&apos;s output contract or the command fails, so a spec is never corrupted.
      </p>

      {/* Capabilities + their binding + contract */}
      <div className="space-y-3">
        {(caps?.overridable ?? []).map((cap) => {
          const b = bindingFor(cap);
          const c = caps?.capabilities?.[cap];
          return (
            <div key={cap} className="rounded-lg border p-3">
              <div className="flex flex-wrap items-center gap-2">
                <code className="rounded bg-muted px-1.5 py-0.5 text-sm font-semibold">{CAP_LABEL[cap] ?? cap}</code>
                <span className="text-xs text-muted-foreground">{c?.description}</span>
                <div className="ml-auto flex items-center gap-2">
                  <Label className="text-xs text-muted-foreground">Runs on</Label>
                  <select
                    value={b?.command_slug ?? ''}
                    onChange={(e) => setBinding(cap, e.target.value)}
                    className="h-8 rounded-md border border-input bg-background px-2 text-sm"
                  >
                    <option value="">Built-in agent</option>
                    {pushCommands.map((cmd) => <option key={cmd.id} value={cmd.slug}>{cmd.slug} (external)</option>)}
                  </select>
                </div>
              </div>
              {/* The output contract the agent MUST return for this capability. */}
              <div className="mt-2 rounded-md bg-muted/50 p-2 text-xs">
                <div className="mb-1 font-medium text-muted-foreground">Agent must return (contract v{caps?.contract_version}):</div>
                <ul className="space-y-0.5">
                  {Object.entries(c?.required ?? {}).map(([k, v]) => (
                    <li key={k}><code className="text-foreground">{k}</code> <span className="text-muted-foreground">— required — {v}</span></li>
                  ))}
                  {Object.entries(c?.optional ?? {}).map(([k, v]) => (
                    <li key={k}><code className="text-foreground">{k}</code> <span className="text-muted-foreground">— optional — {v}</span></li>
                  ))}
                </ul>
              </div>
            </div>
          );
        })}
      </div>

      {/* Registered commands */}
      <div>
        <div className="mb-2 flex items-center justify-between">
          <h3 className="text-sm font-semibold">Custom commands</h3>
          <Button size="sm" variant="outline" className="gap-1.5" onClick={() => setShowForm((v) => !v)}>
            <Plus className="h-3.5 w-3.5" /> New command
          </Button>
        </div>
        {commands.length === 0 && !showForm && (
          <p className="text-xs text-muted-foreground">None yet. Create a command — it appears in the Builder slash-menu.</p>
        )}
        <div className="space-y-2">
          {commands.map((cmd) => (
            <div key={cmd.id} className="rounded-md border px-2.5 py-2 text-sm">
              <div className="flex items-center gap-2">
                <Webhook className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />
                <code className="font-medium">{cmd.slug}</code>
                <span className="rounded bg-muted px-1.5 py-0.5 text-[10px] uppercase tracking-wide text-muted-foreground">
                  {ACTION_LABEL[cmd.action_type as ActionType] ?? cmd.action_type}
                </span>
                {!cmd.enabled && <span className="text-[10px] text-amber-600">disabled</span>}
                {cmd.show_in_builder === false && <span className="text-[10px] text-muted-foreground">hidden</span>}
                {cmd.agent_username && <span className="text-xs text-muted-foreground">· agent {cmd.agent_username}</span>}
                <button type="button" onClick={() => deleteCommand(cmd.id)} title="Delete command"
                  className="ml-auto rounded p-1 text-muted-foreground hover:bg-destructive/10 hover:text-destructive">
                  <Trash2 className="h-3.5 w-3.5" />
                </button>
              </div>

              {/* Inbound URL trigger — a signed URL an external system calls (GET/POST) to fire this command. */}
              <div className="mt-2 rounded-md bg-muted/40 p-2">
                <div className="mb-1.5 flex items-center gap-1.5 text-xs font-medium text-muted-foreground">
                  <Link2 className="h-3 w-3" /> URL trigger
                </div>
                {cmd.has_trigger && cmd.trigger_url ? (
                  <div className="space-y-1.5">
                    <div className="flex items-center gap-1.5">
                      <input
                        readOnly
                        value={`${API_URL}${cmd.trigger_url}`}
                        onFocus={(e) => e.currentTarget.select()}
                        className="h-7 w-full flex-1 truncate rounded border border-input bg-background px-2 font-mono text-[11px]"
                      />
                      <Button size="sm" variant="outline" className="h-7 shrink-0 gap-1 px-2" onClick={() => copyUrl(cmd.trigger_url!)}>
                        <Copy className="h-3 w-3" /> Copy
                      </Button>
                    </div>
                    <div className="flex items-center gap-3 text-[11px]">
                      <button type="button" onClick={() => mintTrigger(cmd.slug, true)}
                        className="inline-flex items-center gap-1 text-muted-foreground hover:text-foreground">
                        <RefreshCw className="h-3 w-3" /> Rotate
                      </button>
                      <button type="button" onClick={() => disableTrigger(cmd.slug)}
                        className="text-muted-foreground hover:text-destructive">Disable</button>
                    </div>
                    <p className="text-[11px] text-muted-foreground">
                      Call this signed URL (GET or POST) to fire the command. The signature proves the URL is
                      genuine and bound to this command; rotating invalidates the old URL.
                    </p>
                  </div>
                ) : (
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-[11px] text-muted-foreground">
                      No inbound URL. Generate a signed URL to trigger this command from an external system.
                    </span>
                    <Button size="sm" variant="outline" className="h-7 shrink-0 gap-1 px-2" onClick={() => mintTrigger(cmd.slug)}>
                      <Link2 className="h-3 w-3" /> Create trigger URL
                    </Button>
                  </div>
                )}
              </div>
              <CommandSchedules base={base} cmdSlug={cmd.slug} />
            </div>
          ))}
        </div>

        {showForm && (
          <div className="mt-3 space-y-2 rounded-lg border p-3">
            <div className="grid grid-cols-2 gap-2">
              <div><Label className="text-xs">Slug</Label><Input value={form.slug} onChange={(e) => setForm({ ...form, slug: e.target.value })} placeholder="summarize" /></div>
              <div><Label className="text-xs">Title</Label><Input value={form.title} onChange={(e) => setForm({ ...form, title: e.target.value })} placeholder="Summarize spec" /></div>
            </div>
            <div><Label className="text-xs">Description (shown in the slash-menu)</Label><Input value={form.description} onChange={(e) => setForm({ ...form, description: e.target.value })} placeholder="What this command does" /></div>
            <div>
              <Label className="text-xs">Action</Label>
              <div className="mt-1 flex gap-1.5">
                {(['prompt', 'webhook', 'queue'] as ActionType[]).map((a) => (
                  <button key={a} type="button" onClick={() => setForm({ ...form, action_type: a })}
                    className={`flex-1 rounded-md border px-2 py-1.5 text-xs ${form.action_type === a
                      ? 'border-primary bg-primary/5 font-medium text-foreground'
                      : 'text-muted-foreground hover:bg-muted'}`}>
                    {ACTION_LABEL[a]}
                  </button>
                ))}
              </div>
            </div>
            {form.action_type === 'prompt' && (
              <div>
                <Label className="text-xs">Prompt template</Label>
                <Textarea value={form.prompt_template} onChange={(e) => setForm({ ...form, prompt_template: e.target.value })} rows={4}
                  placeholder="You are a product analyst. Summarize the spec the user provides." />
                <p className="mt-1 text-[11px] text-muted-foreground">Runs through this workspace&apos;s configured model; the text after the slash command is the input.</p>
              </div>
            )}
            {form.action_type === 'webhook' && (
              <>
                <div><Label className="text-xs">Endpoint URL</Label><Input value={form.endpoint_url} onChange={(e) => setForm({ ...form, endpoint_url: e.target.value })} placeholder="https://your-crew.example.com/run" /></div>
                <div><Label className="text-xs">Signing secret (optional)</Label><Input type="password" value={form.signing_secret} onChange={(e) => setForm({ ...form, signing_secret: e.target.value })} placeholder="verifies our X-Signature HMAC" /></div>
              </>
            )}
            {form.action_type === 'queue' && (
              <div><Label className="text-xs">Agent username</Label><Input value={form.agent_username} onChange={(e) => setForm({ ...form, agent_username: e.target.value })} placeholder="a minted scoped agent (Agents tab)" /></div>
            )}
            <label className="flex items-center gap-2 text-xs text-muted-foreground">
              <input type="checkbox" checked={form.show_in_builder} onChange={(e) => setForm({ ...form, show_in_builder: e.target.checked })} />
              Show in the Builder slash-menu
            </label>
            <div className="flex justify-end gap-2">
              <Button size="sm" variant="ghost" onClick={() => { setShowForm(false); setForm(empty); }} disabled={creating}>Cancel</Button>
              <Button size="sm" onClick={createCommand} disabled={creating} className="gap-1.5">
                {creating && <Loader2 className="h-3.5 w-3.5 animate-spin" />} Create
              </Button>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}


// ── Schedules: run a command (and its agent) on a cron, UTC (agent-readiness M4) ──

interface Schedule { id: string; cron: string; payload: Record<string, unknown> | null; enabled: boolean; last_run_at: string | null }

const CRON_PRESETS: { label: string; cron: string }[] = [
  { label: 'Every hour', cron: '0 * * * *' },
  { label: 'Weekdays 09:00 UTC', cron: '0 9 * * 1-5' },
  { label: 'Daily 02:00 UTC', cron: '0 2 * * *' },
  { label: 'Mondays 08:00 UTC', cron: '0 8 * * 1' },
];

function CommandSchedules({ base, cmdSlug }: { base: string; cmdSlug: string }) {
  const [rows, setRows] = useState<Schedule[]>([]);
  const [cron, setCron] = useState('');
  const [busy, setBusy] = useState(false);
  const load = useCallback(async () => {
    try { setRows(await apiFetch<Schedule[]>(`${base}/${cmdSlug}/schedules`)); } catch { setRows([]); }
  }, [base, cmdSlug]);
  useEffect(() => { load(); }, [load]);

  const add = async () => {
    if (!cron.trim()) return;
    setBusy(true);
    try {
      await apiFetch(`${base}/${cmdSlug}/schedules`, { method: 'POST', body: JSON.stringify({ cron: cron.trim() }) });
      setCron(''); await load(); toast.success('Schedule added');
    } catch (e: any) { toast.error(e?.message || 'Invalid schedule'); } finally { setBusy(false); }
  };
  const remove = async (id: string) => {
    try { await apiFetch(`${base}/schedules/${id}`, { method: 'DELETE' }); await load(); }
    catch (e: any) { toast.error(e?.message || 'Could not delete'); }
  };

  return (
    <div className="mt-2 rounded-md bg-muted/40 p-2">
      <div className="mb-1.5 flex items-center gap-1.5 text-xs font-medium text-muted-foreground">
        <Clock className="h-3 w-3" /> Schedules (UTC)
      </div>
      {rows.length > 0 && (
        <ul className="mb-1.5 space-y-1">
          {rows.map((r) => (
            <li key={r.id} className="flex items-center gap-2 text-[11px]">
              <code className="rounded bg-background px-1">{r.cron}</code>
              <span className="text-muted-foreground">{r.last_run_at ? `last ran ${new Date(r.last_run_at).toLocaleString()}` : 'not run yet'}</span>
              <button type="button" onClick={() => remove(r.id)} className="ml-auto text-muted-foreground hover:text-destructive">
                <Trash2 className="h-3 w-3" />
              </button>
            </li>
          ))}
        </ul>
      )}
      <div className="flex items-center gap-1.5">
        <select className="h-7 rounded border border-input bg-background px-1 text-[11px]" value=""
          onChange={(e) => e.target.value && setCron(e.target.value)}>
          <option value="">Preset…</option>
          {CRON_PRESETS.map((p) => <option key={p.cron} value={p.cron}>{p.label}</option>)}
        </select>
        <input value={cron} onChange={(e) => setCron(e.target.value)} placeholder="min hour day month weekday"
          className="h-7 flex-1 rounded border border-input bg-background px-2 font-mono text-[11px]" />
        <Button size="sm" variant="outline" className="h-7 shrink-0 gap-1 px-2" onClick={add} disabled={busy || !cron.trim()}>
          <Plus className="h-3 w-3" /> Add
        </Button>
      </div>
    </div>
  );
}
