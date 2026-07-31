'use client';

/**
 * Workspace "Connections" (atlas #504, first UI slice of #503). Surfaces the connector catalog
 * from our self-hosted Activepieces engine (curated allow-list, proxied by our API) so users can
 * see what they can connect. Actually creating a connection (OAuth) + using it in pipelines lands
 * in P2/#505 — the Connect buttons are stubbed until then.
 */

import { useMemo, useState } from 'react';
import { useParams } from 'next/navigation';
import { useApiQuery } from '@/lib/api-query';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Badge } from '@/components/ui/badge';
import { Input } from '@/components/ui/input';
import { Plug, Loader2, Search, ExternalLink } from 'lucide-react';
import { toast } from 'sonner';

interface Connector {
  key: string;
  name: string;
  description: string;
  logo_url: string | null;
  categories: string[];
  auth_type: string | null;
  actions: number;
  triggers: number;
}
interface ConnectorsResponse {
  configured: boolean;
  reachable?: boolean;
  connectors: Connector[];
}

export default function ConnectionsPage() {
  const { slug } = useParams<{ slug: string }>();
  const { data, isLoading } = useApiQuery<ConnectorsResponse>(
    ['ws-connectors', slug], `/workspaces/${slug}/connectors`,
  );
  const [q, setQ] = useState('');

  const connectors = data?.connectors ?? [];
  const filtered = useMemo(() => {
    const s = q.trim().toLowerCase();
    return s ? connectors.filter((c) => c.name.toLowerCase().includes(s) || c.key.includes(s)) : connectors;
  }, [connectors, q]);

  const notConfigured = data && !data.configured;
  const unreachable = data && data.configured && data.reachable === false;

  return (
    <div className="container mx-auto max-w-5xl px-4 py-8 space-y-6">
      <div>
        <h1 className="flex items-center gap-2 text-2xl font-bold">
          <Plug className="h-6 w-6 text-primary" /> Connections
        </h1>
        <p className="mt-1 text-sm text-muted-foreground">
          Connect external apps so your agents and pipelines can act on them. Pick an app to connect;
          your connections stay scoped to this workspace.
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
          {/* Your connections — empty until P2 wires OAuth. */}
          <section className="space-y-2">
            <h2 className="text-sm font-semibold">Your connections</h2>
            <Card><CardContent className="py-8 text-center text-sm text-muted-foreground">
              No connections yet. Connect an app below to get started.
            </CardContent></Card>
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
                      <Button
                        size="sm" variant="outline" className="w-full gap-1.5"
                        onClick={() => toast.info(`Connecting ${c.name} lands in the next step (OAuth + workspace-scoped connections).`)}
                      >
                        <Plug className="h-3.5 w-3.5" /> Connect
                      </Button>
                    </CardContent>
                  </Card>
                ))}
              </div>
            )}
          </section>

          <p className="flex items-center gap-1 text-[11px] text-muted-foreground">
            <ExternalLink className="h-3 w-3" /> Powered by a self-hosted connector engine — connections are scoped to this workspace.
          </p>
        </>
      )}
    </div>
  );
}
