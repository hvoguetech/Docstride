'use client';

/**
 * Workspace "Connections" (atlas #503/#505). Lists the connector catalog from our self-hosted
 * Activepieces engine (curated, proxied by our API) and the workspace's real connections. Connect
 * an API-key (SECRET_TEXT) connector by pasting its key; disconnect removes it. OAuth connectors
 * need per-provider app setup first, so they're marked "needs setup" for now. Connections are
 * scoped to this workspace by our mapping table (the tenant boundary).
 */

import { useMemo, useState } from 'react';
import { useParams } from 'next/navigation';
import { apiFetch } from '@/lib/use-api';
import { useApiQuery } from '@/lib/api-query';
import { useQueryClient } from '@tanstack/react-query';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Badge } from '@/components/ui/badge';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Textarea } from '@/components/ui/textarea';
import {
  Dialog, DialogContent, DialogHeader, DialogTitle, DialogDescription, DialogFooter,
} from '@/components/ui/dialog';
import { Plug, Loader2, Search, ExternalLink, Trash2, CheckCircle2, Sparkles, Bot, Play } from 'lucide-react';
import { toast } from 'sonner';

interface AuthField { name: string; label: string; type: string; required: boolean; secret: boolean }
interface Connector {
  key: string; piece_name: string; name: string; description: string;
  logo_url: string | null; categories: string[]; auth_type: string | null;
  auth_fields?: AuthField[]; oauth?: boolean;
  enabled?: boolean; connectable: boolean; actions: number; triggers: number;
}
interface ConnectorsResponse { configured: boolean; reachable?: boolean; connectors: Connector[] }
interface Connection { id: string; connector_key: string; piece_name: string; display_name: string; created_at: string | null }
interface ConnectionsResponse { configured: boolean; connections: Connection[] }
interface AgentMcpStatus { configured: boolean; enabled: boolean; provisioned: boolean; ap_project_id: string | null; safe_tools: string[] }
interface AgentToolCall { tool: string; allowed: boolean }
interface AgentRunResult { ok: boolean; reply: string; tool_calls: AgentToolCall[] }

export default function ConnectionsPage() {
  const { slug } = useParams<{ slug: string }>();
  const qc = useQueryClient();
  const catalogKey = ['ws-connectors', slug];
  const connKey = ['ws-connections', slug];
  const { data, isLoading } = useApiQuery<ConnectorsResponse>(catalogKey, `/workspaces/${slug}/connectors`);
  const { data: connData } = useApiQuery<ConnectionsResponse>(connKey, `/workspaces/${slug}/connectors/connections`);
  const { data: agentStatus } = useApiQuery<AgentMcpStatus>(['ws-agent-mcp', slug], `/workspaces/${slug}/connectors/agent-mcp`);
  const [q, setQ] = useState('');
  const [draft, setDraft] = useState<{ connector: Connector; display_name: string; values: Record<string, string> } | null>(null);
  const [saving, setSaving] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);
  const [instruction, setInstruction] = useState('');
  const [running, setRunning] = useState(false);
  const [runResult, setRunResult] = useState<AgentRunResult | null>(null);

  const connectors = data?.connectors ?? [];
  const connections = connData?.connections ?? [];
  const filtered = useMemo(() => {
    const s = q.trim().toLowerCase();
    return s ? connectors.filter((c) => c.name.toLowerCase().includes(s) || c.key.includes(s)) : connectors;
  }, [connectors, q]);

  const refresh = () => qc.invalidateQueries({ queryKey: connKey });
  const notConfigured = data && !data.configured;
  const unreachable = data && data.configured && data.reachable === false;

  const draftFields = draft?.connector.auth_fields ?? [];
  const draftIncomplete = draftFields.some((f) => f.required && !(draft?.values[f.name] ?? '').trim());

  // OAuth2 connectors: exchange client creds for a consent URL, open a popup, wait for the callback.
  const startOAuth = async () => {
    if (!draft) return;
    setSaving(true);
    try {
      const { authorize_url } = await apiFetch<{ authorize_url: string }>(`/connector-oauth/start`, {
        method: 'POST',
        body: JSON.stringify({
          slug, connector_key: draft.connector.key, piece_name: draft.connector.piece_name,
          display_name: draft.display_name.trim() || draft.connector.name,
          client_id: draft.values.client_id ?? '', client_secret: draft.values.client_secret ?? '',
        }),
      });
      const popup = window.open(authorize_url, 'connector-oauth', 'width=600,height=780');
      const onMsg = (e: MessageEvent) => {
        if (e?.data?.source !== 'connector-oauth') return;
        window.removeEventListener('message', onMsg);
        setSaving(false);
        if (e.data.ok) { toast.success(`Connected ${draft.connector.name}`); setDraft(null); refresh(); }
        else { toast.error(e.data.message || 'Connection failed'); }
      };
      window.addEventListener('message', onMsg);
      if (!popup) { window.removeEventListener('message', onMsg); setSaving(false); toast.error('Popup blocked — allow popups and retry'); }
    } catch (e: any) { toast.error(e?.message || 'Failed to start authorization'); setSaving(false); }
  };

  const create = async () => {
    if (!draft) return;
    if (draftIncomplete) { toast.error('Fill in all required fields'); return; }
    if (draft.connector.oauth) { return startOAuth(); }
    setSaving(true);
    try {
      await apiFetch(`/workspaces/${slug}/connectors/connections`, {
        method: 'POST',
        body: JSON.stringify({
          connector_key: draft.connector.key, piece_name: draft.connector.piece_name,
          display_name: draft.display_name.trim() || draft.connector.name,
          auth_type: draft.connector.auth_type, fields: draft.values,
        }),
      });
      toast.success(`Connected ${draft.connector.name}`);
      setDraft(null); refresh();
    } catch (e: any) { toast.error(e?.message || 'Failed to connect'); } finally { setSaving(false); }
  };

  const runTask = async () => {
    const text = instruction.trim();
    if (!text) { toast.error('Describe what to do'); return; }
    setRunning(true); setRunResult(null);
    try {
      const res = await apiFetch<AgentRunResult>(`/workspaces/${slug}/connectors/agent-run`, {
        method: 'POST', body: JSON.stringify({ instruction: text }),
      });
      setRunResult(res);
      toast.success('Task complete');
    } catch (e: any) { toast.error(e?.message || 'Task failed'); } finally { setRunning(false); }
  };

  const disconnect = async (c: Connection) => {
    if (!window.confirm(`Disconnect “${c.display_name}”?`)) return;
    setBusy(c.id);
    try {
      await apiFetch(`/workspaces/${slug}/connectors/connections/${c.id}`, { method: 'DELETE' });
      toast.success('Disconnected'); refresh();
    } catch (e: any) { toast.error(e?.message || 'Failed to disconnect'); } finally { setBusy(null); }
  };

  return (
    <div className="container mx-auto max-w-5xl px-4 py-8 space-y-6">
      <div>
        <h1 className="flex items-center gap-2 text-2xl font-bold"><Plug className="h-6 w-6 text-primary" /> Connections</h1>
        <p className="mt-1 text-sm text-muted-foreground">
          Connect external apps so your agents and pipelines can act on them. Connections are scoped to this workspace.
        </p>
      </div>

      {isLoading ? (
        <div className="flex items-center gap-2 text-muted-foreground"><Loader2 className="h-4 w-4 animate-spin" /> Loading connectors…</div>
      ) : notConfigured ? (
        <Card><CardContent className="py-12 text-center text-sm text-muted-foreground">
          The connector engine isn’t configured yet. Once it’s set up, available apps appear here.
        </CardContent></Card>
      ) : unreachable ? (
        <Card><CardContent className="py-12 text-center text-sm text-muted-foreground">
          The connector engine is configured but not reachable right now. Try again shortly.
        </CardContent></Card>
      ) : (
        <>
          {/* Your connections */}
          <section className="space-y-2">
            <h2 className="text-sm font-semibold">Your connections <span className="font-normal text-muted-foreground">({connections.length})</span></h2>
            {connections.length === 0 ? (
              <Card><CardContent className="py-8 text-center text-sm text-muted-foreground">
                No connections yet. Connect an app below to get started.
              </CardContent></Card>
            ) : (
              <div className="divide-y divide-border rounded-lg border border-border">
                {connections.map((c) => (
                  <div key={c.id} className="flex items-center gap-2 px-3 py-2 text-sm">
                    <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-500" />
                    <span className="font-medium">{c.display_name}</span>
                    <code className="rounded bg-muted px-1.5 py-0.5 text-[11px] text-muted-foreground">{c.connector_key}</code>
                    <Button variant="ghost" size="sm" className="ml-auto h-8 gap-1.5 text-destructive hover:text-destructive"
                            onClick={() => disconnect(c)} disabled={busy === c.id}>
                      {busy === c.id ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Trash2 className="h-3.5 w-3.5" />} Disconnect
                    </Button>
                  </div>
                ))}
              </div>
            )}
          </section>

          {/* Run a task with your connectors (atlas #506) */}
          <section className="space-y-2">
            <h2 className="flex items-center gap-1.5 text-sm font-semibold">
              <Sparkles className="h-4 w-4 text-primary" /> Run a task with your connectors
            </h2>
            <Card>
              <CardContent className="space-y-3 py-4">
                {agentStatus && !agentStatus.enabled ? (
                  <p className="text-sm text-muted-foreground">
                    Connector agent runs aren’t turned on for this workspace yet.
                  </p>
                ) : (
                  <>
                    <p className="text-xs text-muted-foreground">
                      Describe a task in plain language — an agent uses your connected apps to do it. It can only run
                      connector actions and read your connections, nothing else.
                    </p>
                    <Textarea
                      value={instruction}
                      onChange={(e) => setInstruction(e.target.value)}
                      placeholder="e.g. Use OpenAI to draft a one-line welcome message"
                      rows={3}
                      disabled={running}
                    />
                    <div className="flex flex-wrap items-center gap-2">
                      <Button onClick={runTask} disabled={running || !instruction.trim()} className="gap-1.5">
                        {running ? <Loader2 className="h-4 w-4 animate-spin" /> : <Play className="h-4 w-4" />}
                        {running ? 'Running…' : 'Run task'}
                      </Button>
                      {running && <span className="text-xs text-muted-foreground">This can take a minute or two.</span>}
                      {!running && connections.length === 0 && (
                        <span className="text-xs text-amber-600">Connect an app first for the agent to use.</span>
                      )}
                    </div>
                    {runResult && (
                      <div className="space-y-2 rounded-lg border bg-muted/30 p-3">
                        <div className="flex items-center gap-1.5 text-xs font-medium text-muted-foreground">
                          <Bot className="h-3.5 w-3.5" /> Result
                        </div>
                        <p className="whitespace-pre-wrap text-sm">{runResult.reply || '(no reply)'}</p>
                        {runResult.tool_calls?.length > 0 && (
                          <div className="flex flex-wrap gap-1 pt-1">
                            {runResult.tool_calls.map((tc, i) => (
                              <Badge
                                key={i}
                                variant={tc.allowed ? 'outline' : 'secondary'}
                                className={`text-[10px] ${tc.allowed ? '' : 'line-through opacity-60'}`}
                                title={tc.allowed ? 'ran' : 'blocked (outside the connector surface)'}
                              >
                                {tc.tool}
                              </Badge>
                            ))}
                          </div>
                        )}
                      </div>
                    )}
                  </>
                )}
              </CardContent>
            </Card>
          </section>

          {/* Available connectors */}
          <section className="space-y-3">
            <div className="flex items-center justify-between gap-3">
              <h2 className="text-sm font-semibold">Available apps <span className="font-normal text-muted-foreground">({connectors.length})</span></h2>
              <div className="relative w-56">
                <Search className="pointer-events-none absolute left-2 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted-foreground" />
                <Input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search apps" className="h-8 pl-7 text-sm" />
              </div>
            </div>

            {filtered.length === 0 ? (
              <p className="py-6 text-center text-sm text-muted-foreground">No apps match “{q}”.</p>
            ) : (
              <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
                {filtered.map((c) => (
                  <Card key={c.key} className="transition-colors hover:border-primary/40">
                    <CardHeader className="pb-2">
                      <div className="flex items-center gap-2.5">
                        {c.logo_url
                          // eslint-disable-next-line @next/next/no-img-element
                          ? <img src={c.logo_url} alt="" className="h-7 w-7 rounded object-contain" />
                          : <span className="flex h-7 w-7 items-center justify-center rounded bg-muted text-xs font-semibold">{c.name.charAt(0)}</span>}
                        <CardTitle className="text-sm">{c.name}</CardTitle>
                      </div>
                    </CardHeader>
                    <CardContent className="space-y-2 pt-0">
                      <p className="line-clamp-2 text-xs text-muted-foreground">{c.description || '—'}</p>
                      <div className="flex flex-wrap items-center gap-1">
                        {c.auth_type && <Badge variant="outline" className="text-[10px]">{c.auth_type}</Badge>}
                        <span className="text-[10px] text-muted-foreground">{c.actions} actions · {c.triggers} triggers</span>
                      </div>
                      {c.connectable ? (
                        <Button size="sm" variant="outline" className="w-full gap-1.5"
                                onClick={() => setDraft({ connector: c, display_name: c.name, values: {} })}>
                          <Plug className="h-3.5 w-3.5" /> Connect
                        </Button>
                      ) : c.enabled === false ? (
                        <Button size="sm" variant="outline" className="w-full gap-1.5" disabled
                                title="Not enabled for this instance (an admin can enable it)">
                          Not enabled
                        </Button>
                      ) : (
                        <Button size="sm" variant="outline" className="w-full gap-1.5" disabled
                                title="OAuth connectors need per-provider app setup (coming next)">
                          Needs setup
                        </Button>
                      )}
                    </CardContent>
                  </Card>
                ))}
              </div>
            )}
          </section>

          <p className="flex items-center gap-1 text-[11px] text-muted-foreground">
            <ExternalLink className="h-3 w-3" /> Powered by a self-hosted connector engine — your keys are stored encrypted; connections are scoped to this workspace.
          </p>
        </>
      )}

      {/* Connect dialog — renders the connector's own auth fields (API key, or multi-field like Jira). */}
      <Dialog open={!!draft} onOpenChange={(o) => !o && setDraft(null)}>
        <DialogContent className="sm:max-w-md">
          <DialogHeader>
            <DialogTitle className="flex items-center gap-2"><Plug className="h-4 w-4" /> Connect {draft?.connector.name}</DialogTitle>
            <DialogDescription>
              {draft?.connector.oauth
                ? 'Enter your OAuth app’s Client ID and secret, then authorize in the popup. Tokens are stored encrypted by the connector engine; we keep only a reference.'
                : 'Enter this app’s credentials. They’re validated and stored encrypted by the connector engine; we keep only a reference, scoped to this workspace.'}
            </DialogDescription>
          </DialogHeader>
          {draft && (
            <div className="space-y-4 py-1">
              <div className="space-y-1.5">
                <Label className="text-xs font-medium">Name</Label>
                <Input value={draft.display_name} onChange={(e) => setDraft({ ...draft, display_name: e.target.value })} placeholder={draft.connector.name} />
              </div>
              {draftFields.map((f, i) => (
                <div key={f.name} className="space-y-1.5">
                  <Label className="text-xs font-medium">{f.label}{f.required ? '' : ' (optional)'}</Label>
                  <Input
                    type={f.secret ? 'password' : 'text'}
                    value={draft.values[f.name] ?? ''}
                    onChange={(e) => setDraft({ ...draft, values: { ...draft.values, [f.name]: e.target.value } })}
                    placeholder={f.secret ? 'paste the value…' : ''}
                    autoFocus={i === 0}
                  />
                </div>
              ))}
              {draftFields.length === 0 && (
                <p className="text-xs text-muted-foreground">This connector has no form fields to configure.</p>
              )}
            </div>
          )}
          <DialogFooter>
            <Button variant="ghost" onClick={() => setDraft(null)} disabled={saving}>Cancel</Button>
            <Button onClick={create} disabled={saving || draftIncomplete} className="gap-1.5">
              {saving ? <Loader2 className="h-4 w-4 animate-spin" /> : <Plug className="h-4 w-4" />}
              {draft?.connector.oauth ? 'Authorize' : 'Connect'}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}
