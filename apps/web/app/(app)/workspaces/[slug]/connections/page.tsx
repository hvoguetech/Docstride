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
import {
  Dialog, DialogContent, DialogHeader, DialogTitle, DialogDescription, DialogFooter,
} from '@/components/ui/dialog';
import { Plug, Loader2, Search, ExternalLink, Trash2, CheckCircle2 } from 'lucide-react';
import { toast } from 'sonner';

interface Connector {
  key: string; piece_name: string; name: string; description: string;
  logo_url: string | null; categories: string[]; auth_type: string | null;
  connectable: boolean; actions: number; triggers: number;
}
interface ConnectorsResponse { configured: boolean; reachable?: boolean; connectors: Connector[] }
interface Connection { id: string; connector_key: string; piece_name: string; display_name: string; created_at: string | null }
interface ConnectionsResponse { configured: boolean; connections: Connection[] }

export default function ConnectionsPage() {
  const { slug } = useParams<{ slug: string }>();
  const qc = useQueryClient();
  const catalogKey = ['ws-connectors', slug];
  const connKey = ['ws-connections', slug];
  const { data, isLoading } = useApiQuery<ConnectorsResponse>(catalogKey, `/workspaces/${slug}/connectors`);
  const { data: connData } = useApiQuery<ConnectionsResponse>(connKey, `/workspaces/${slug}/connectors/connections`);
  const [q, setQ] = useState('');
  const [draft, setDraft] = useState<{ connector: Connector; display_name: string; secret: string } | null>(null);
  const [saving, setSaving] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);

  const connectors = data?.connectors ?? [];
  const connections = connData?.connections ?? [];
  const filtered = useMemo(() => {
    const s = q.trim().toLowerCase();
    return s ? connectors.filter((c) => c.name.toLowerCase().includes(s) || c.key.includes(s)) : connectors;
  }, [connectors, q]);

  const refresh = () => qc.invalidateQueries({ queryKey: connKey });
  const notConfigured = data && !data.configured;
  const unreachable = data && data.configured && data.reachable === false;

  const create = async () => {
    if (!draft) return;
    if (!draft.secret.trim()) { toast.error('Paste the key/token'); return; }
    setSaving(true);
    try {
      await apiFetch(`/workspaces/${slug}/connectors/connections`, {
        method: 'POST',
        body: JSON.stringify({
          connector_key: draft.connector.key, piece_name: draft.connector.piece_name,
          display_name: draft.display_name.trim() || draft.connector.name, secret: draft.secret,
        }),
      });
      toast.success(`Connected ${draft.connector.name}`);
      setDraft(null); refresh();
    } catch (e: any) { toast.error(e?.message || 'Failed to connect'); } finally { setSaving(false); }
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
              <div className="divide-y rounded-lg border">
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
                                onClick={() => setDraft({ connector: c, display_name: c.name, secret: '' })}>
                          <Plug className="h-3.5 w-3.5" /> Connect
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

      {/* Connect (SECRET_TEXT) dialog */}
      <Dialog open={!!draft} onOpenChange={(o) => !o && setDraft(null)}>
        <DialogContent className="sm:max-w-md">
          <DialogHeader>
            <DialogTitle className="flex items-center gap-2"><Plug className="h-4 w-4" /> Connect {draft?.connector.name}</DialogTitle>
            <DialogDescription>
              Paste this app’s API key / token. It’s stored encrypted by the connector engine; we keep only a reference, scoped to this workspace.
            </DialogDescription>
          </DialogHeader>
          {draft && (
            <div className="space-y-4 py-1">
              <div className="space-y-1.5">
                <Label className="text-xs font-medium">Name</Label>
                <Input value={draft.display_name} onChange={(e) => setDraft({ ...draft, display_name: e.target.value })} placeholder={draft.connector.name} />
              </div>
              <div className="space-y-1.5">
                <Label className="text-xs font-medium">API key / token</Label>
                <Input type="password" value={draft.secret} onChange={(e) => setDraft({ ...draft, secret: e.target.value })} placeholder="paste the key…" autoFocus />
              </div>
            </div>
          )}
          <DialogFooter>
            <Button variant="ghost" onClick={() => setDraft(null)} disabled={saving}>Cancel</Button>
            <Button onClick={create} disabled={saving || !draft?.secret.trim()} className="gap-1.5">
              {saving ? <Loader2 className="h-4 w-4 animate-spin" /> : <Plug className="h-4 w-4" />} Connect
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}
