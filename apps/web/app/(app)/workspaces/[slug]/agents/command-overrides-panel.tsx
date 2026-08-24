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
import { Label } from '@/components/ui/label';
import { toast } from 'sonner';
import { Loader2, Plus, Trash2, Webhook, Link2, Copy, RefreshCw } from 'lucide-react';

interface CapabilitiesResp {
  overridable: string[];
  contract_version: number;
  capabilities: Record<string, { description: string; required: Record<string, string>; optional: Record<string, string> }>;
}
interface Command {
  id: string; slug: string; title: string; agent_username?: string | null; enabled: boolean;
  delivery_mode: string;
  // Inbound signed-URL trigger. trigger_url is a RELATIVE path; prepend API_URL for a pasteable URL.
  trigger_url?: string | null; has_trigger?: boolean;
}
interface Binding { id: string; capability: string; command_slug: string; repository_id?: string | null; enabled: boolean; }

// The command a capability maps to, in composer terms.
const CAP_LABEL: Record<string, string> = { refine: '/refine', review: '/aireview', plan: '/plan', preview: '/preview' };

export function CommandOverridesPanel({ slug }: { slug: string }) {
  const base = `/workspaces/${slug}/commands`;
  const [caps, setCaps] = useState<CapabilitiesResp | null>(null);
  const [commands, setCommands] = useState<Command[]>([]);
  const [bindings, setBindings] = useState<Binding[]>([]);
  const [loading, setLoading] = useState(true);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const [c, cmds, bs] = await Promise.all([
        apiFetch<CapabilitiesResp>(`${base}/capabilities`),
        apiFetch<Command[]>(base),
        apiFetch<Binding[]>(`${base}/bindings`),
      ]);
      setCaps(c); setCommands(cmds ?? []); setBindings(bs ?? []);
    } catch { /* owner-only surface; leave empty on 403 */ } finally { setLoading(false); }
  }, [base]);
  useEffect(() => { load(); }, [load]);

  const pushCommands = commands.filter((c) => c.delivery_mode === 'push' && c.enabled);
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

  // Register a command (push webhook to a minted agent's endpoint).
  const [showForm, setShowForm] = useState(false);
  const empty = { slug: '', title: '', endpoint_url: '', signing_secret: '' };
  const [form, setForm] = useState(empty);
  const [creating, setCreating] = useState(false);
  const createCommand = async () => {
    if (!form.slug.trim() || !form.endpoint_url.trim()) {
      toast.error('Slug and endpoint URL are required'); return;
    }
    setCreating(true);
    try {
      await apiFetch(base, { method: 'POST', body: JSON.stringify({
        slug: form.slug.trim(), title: form.title.trim() || form.slug.trim(), delivery_mode: 'push',
        endpoint_url: form.endpoint_url.trim(), signing_secret: form.signing_secret.trim() || null,
      }) });
      toast.success('Command registered'); setForm(empty); setShowForm(false); await load();
    } catch (e: any) { toast.error(e?.message || 'Could not register command'); } finally { setCreating(false); }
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

  return (
    <div className="space-y-6">
      <p className="text-sm text-muted-foreground">
        Route a built-in command to an <span className="font-medium text-foreground">external agent</span> (crewai,
        LangGraph, any HTTP service). Bind a capability to a push command; when the command runs, we POST an
        HMAC-signed request to the agent&apos;s endpoint and use its response — <span className="font-medium text-foreground">only
        if it matches the capability&apos;s output contract</span> (otherwise the command fails, so a spec is never
        corrupted). No binding = the built-in in-app agent runs.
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
          <h3 className="text-sm font-semibold">External commands</h3>
          <Button size="sm" variant="outline" className="gap-1.5" onClick={() => setShowForm((v) => !v)}>
            <Plus className="h-3.5 w-3.5" /> Register command
          </Button>
        </div>
        {commands.length === 0 && !showForm && (
          <p className="text-xs text-muted-foreground">None yet. Register a command, then bind a capability to it above.</p>
        )}
        <div className="space-y-2">
          {commands.map((cmd) => (
            <div key={cmd.id} className="rounded-md border px-2.5 py-2 text-sm">
              <div className="flex items-center gap-2">
                <Webhook className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />
                <code className="font-medium">{cmd.slug}</code>
                <span className="text-xs text-muted-foreground">{cmd.delivery_mode}</span>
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
            </div>
          ))}
        </div>

        {showForm && (
          <div className="mt-3 space-y-2 rounded-lg border p-3">
            <div className="grid grid-cols-2 gap-2">
              <div><Label className="text-xs">Slug</Label><Input value={form.slug} onChange={(e) => setForm({ ...form, slug: e.target.value })} placeholder="my-refiner" /></div>
              <div><Label className="text-xs">Title</Label><Input value={form.title} onChange={(e) => setForm({ ...form, title: e.target.value })} placeholder="My refiner" /></div>
            </div>
            <div><Label className="text-xs">Endpoint URL</Label><Input value={form.endpoint_url} onChange={(e) => setForm({ ...form, endpoint_url: e.target.value })} placeholder="https://your-crew.example.com/run" /></div>
            <div><Label className="text-xs">Signing secret (optional)</Label><Input type="password" value={form.signing_secret} onChange={(e) => setForm({ ...form, signing_secret: e.target.value })} placeholder="verifies our X-Signature HMAC" /></div>
            <div className="flex justify-end gap-2">
              <Button size="sm" variant="ghost" onClick={() => { setShowForm(false); setForm(empty); }} disabled={creating}>Cancel</Button>
              <Button size="sm" onClick={createCommand} disabled={creating} className="gap-1.5">
                {creating && <Loader2 className="h-3.5 w-3.5 animate-spin" />} Register
              </Button>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
