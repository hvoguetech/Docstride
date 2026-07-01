'use client';

/**
 * Tech Stack Profile setup wizard (Architecture Phase 2b).
 *
 * The workspace-default palette the Architect picks from (docs §6.2). Three
 * population paths: (1) Manual — edit providers/services + capability mapping
 * directly; (2) Seed with AI — describe your stack, an agent proposes a fragment
 * you confirm; (3) Auto-detect from Railway — deferred (needs per-workspace
 * Railway credentials; tracked separately). Saves via PUT /workspaces/{slug}/tech-stack.
 */

import { useEffect, useState } from 'react';
import { useParams } from 'next/navigation';
import { apiFetch } from '@/lib/use-api';
import { useApiQuery } from '@/lib/api-query';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Badge } from '@/components/ui/badge';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Textarea } from '@/components/ui/textarea';
import { Checkbox } from '@/components/ui/checkbox';
import {
  Dialog, DialogContent, DialogHeader, DialogTitle, DialogDescription, DialogFooter,
} from '@/components/ui/dialog';
import { Boxes, Plus, X, Sparkles, Save, Cloud, Loader2 } from 'lucide-react';
import { toast } from 'sonner';

type Providers = Record<string, { services: string[] }>;
type Capabilities = Record<string, string[]>;
interface Fragment {
  providers: Providers;
  capabilities: Capabilities;
  palette?: string[];
  suggested_capabilities?: string[];
}

const SUGGESTED_PROVIDERS = ['aws', 'gcp', 'azure', 'railway', 'vercel', 'cloudflare', 'supabase', 'fly'];

const emptyFragment = (): Fragment => ({ providers: {}, capabilities: {} });

// Flatten providers → "prov:Service" ids for capability mapping + palette preview.
function paletteOf(providers: Providers): string[] {
  const ids: string[] = [];
  for (const [prov, entry] of Object.entries(providers)) {
    for (const svc of entry.services || []) ids.push(`${prov}:${svc}`);
  }
  return ids.sort();
}

export default function TechStackPage() {
  const { slug } = useParams<{ slug: string }>();
  const { data, isLoading } = useApiQuery<Fragment>(['ws-tech-stack', slug], `/workspaces/${slug}/tech-stack`);

  const [providers, setProviders] = useState<Providers>({});
  const [capabilities, setCapabilities] = useState<Capabilities>({});
  const [suggestedCaps, setSuggestedCaps] = useState<string[]>([]);
  const [dirty, setDirty] = useState(false);
  const [saving, setSaving] = useState(false);

  // Seed local editor state once the profile loads.
  useEffect(() => {
    if (data) {
      setProviders(data.providers ?? {});
      setCapabilities(data.capabilities ?? {});
      setSuggestedCaps(data.suggested_capabilities ?? []);
    }
  }, [data]);

  const palette = paletteOf(providers);
  const capabilityKeys = Array.from(new Set([...suggestedCaps, ...Object.keys(capabilities)]));

  // ── mutators ──
  const addProvider = (name: string) => {
    const p = name.trim().toLowerCase();
    if (!p || providers[p]) return;
    setProviders({ ...providers, [p]: { services: [] } });
    setDirty(true);
  };
  const removeProvider = (p: string) => {
    const next = { ...providers };
    delete next[p];
    setProviders(next);
    setDirty(true);
  };
  const addService = (p: string, svc: string) => {
    const s = svc.trim();
    if (!s) return;
    const services = providers[p]?.services ?? [];
    if (services.includes(s)) return;
    setProviders({ ...providers, [p]: { services: [...services, s] } });
    setDirty(true);
  };
  const removeService = (p: string, svc: string) => {
    const services = (providers[p]?.services ?? []).filter((x) => x !== svc);
    setProviders({ ...providers, [p]: { services } });
    // Drop any capability entry that referenced it.
    const id = `${p}:${svc}`;
    const nextCaps: Capabilities = {};
    for (const [c, vals] of Object.entries(capabilities)) nextCaps[c] = vals.filter((v) => v !== id);
    setCapabilities(nextCaps);
    setDirty(true);
  };
  const toggleCapability = (cap: string, id: string, on: boolean) => {
    const vals = capabilities[cap] ?? [];
    const next = on ? Array.from(new Set([...vals, id])) : vals.filter((v) => v !== id);
    setCapabilities({ ...capabilities, [cap]: next });
    setDirty(true);
  };

  const save = async () => {
    setSaving(true);
    try {
      // Prune empty capability lists before save.
      const caps: Capabilities = {};
      for (const [c, vals] of Object.entries(capabilities)) if (vals.length) caps[c] = vals;
      await apiFetch(`/workspaces/${slug}/tech-stack`, {
        method: 'PUT',
        body: JSON.stringify({ providers, capabilities: caps }),
      });
      toast.success('Tech stack saved');
      setDirty(false);
    } catch (e: any) {
      toast.error(e?.message || 'Failed to save');
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="container mx-auto px-4 py-6 space-y-6">
      <div className="flex items-start justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold flex items-center gap-2">
            <Boxes className="h-6 w-6" /> Tech Stack
          </h1>
          <p className="text-sm text-muted-foreground mt-1 max-w-2xl">
            The palette of providers and services your team runs on. When planning architecture,
            the Architect picks from this instead of inventing infra — and asks you when there's a gap.
          </p>
        </div>
        <Button onClick={save} disabled={saving || !dirty}>
          {saving ? <Loader2 className="h-4 w-4 mr-2 animate-spin" /> : <Save className="h-4 w-4 mr-2" />}
          Save
        </Button>
      </div>

      {/* Population paths */}
      <SeedRow slug={slug} onProposed={(frag) => {
        // Merge proposed providers/capabilities into the editor (union).
        const mergedProviders: Providers = { ...providers };
        for (const [p, e] of Object.entries(frag.providers ?? {})) {
          const existing = mergedProviders[p]?.services ?? [];
          mergedProviders[p] = { services: Array.from(new Set([...existing, ...(e.services ?? [])])) };
        }
        const mergedCaps: Capabilities = { ...capabilities };
        for (const [c, vals] of Object.entries(frag.capabilities ?? {})) {
          mergedCaps[c] = Array.from(new Set([...(mergedCaps[c] ?? []), ...vals]));
        }
        setProviders(mergedProviders);
        setCapabilities(mergedCaps);
        setDirty(true);
      }} />

      {isLoading ? (
        <div className="flex items-center text-muted-foreground text-sm">
          <Loader2 className="h-4 w-4 mr-2 animate-spin" /> Loading…
        </div>
      ) : (
        <div className="grid gap-6 lg:grid-cols-2">
          {/* Providers */}
          <Card>
            <CardHeader>
              <CardTitle className="text-base">Providers &amp; services</CardTitle>
              <CardDescription>What you run on, and the specific services you use.</CardDescription>
            </CardHeader>
            <CardContent className="space-y-4">
              <AddProvider onAdd={addProvider} existing={Object.keys(providers)} />
              {Object.keys(providers).length === 0 && (
                <p className="text-sm text-muted-foreground">No providers yet. Add one above or seed with AI.</p>
              )}
              {Object.entries(providers).map(([prov, entry]) => (
                <div key={prov} className="rounded-md border p-3 space-y-2">
                  <div className="flex items-center justify-between">
                    <span className="font-medium">{prov}</span>
                    <Button variant="ghost" size="sm" onClick={() => removeProvider(prov)}>
                      <X className="h-4 w-4" />
                    </Button>
                  </div>
                  <div className="flex flex-wrap gap-1.5">
                    {(entry.services ?? []).map((svc) => (
                      <Badge key={svc} variant="secondary" className="gap-1">
                        {svc}
                        <button onClick={() => removeService(prov, svc)} className="hover:text-destructive">
                          <X className="h-3 w-3" />
                        </button>
                      </Badge>
                    ))}
                    {(entry.services ?? []).length === 0 && (
                      <span className="text-xs text-muted-foreground">No services yet.</span>
                    )}
                  </div>
                  <AddService onAdd={(svc) => addService(prov, svc)} />
                </div>
              ))}
            </CardContent>
          </Card>

          {/* Capabilities */}
          <Card>
            <CardHeader>
              <CardTitle className="text-base">Capability mapping</CardTitle>
              <CardDescription>
                Which service provides each capability. These become the options the Architect chooses from.
              </CardDescription>
            </CardHeader>
            <CardContent className="space-y-3">
              {palette.length === 0 && (
                <p className="text-sm text-muted-foreground">Add providers &amp; services first.</p>
              )}
              {palette.length > 0 && capabilityKeys.map((cap) => (
                <div key={cap} className="rounded-md border p-3">
                  <div className="text-sm font-medium mb-2">{cap}</div>
                  <div className="flex flex-wrap gap-x-4 gap-y-1.5">
                    {palette.map((id) => {
                      const on = (capabilities[cap] ?? []).includes(id);
                      return (
                        <label key={id} className="flex items-center gap-1.5 text-xs cursor-pointer">
                          <Checkbox checked={on} onCheckedChange={(v) => toggleCapability(cap, id, !!v)} />
                          {id}
                        </label>
                      );
                    })}
                  </div>
                </div>
              ))}
            </CardContent>
          </Card>
        </div>
      )}
    </div>
  );
}

// ── The three population paths ──
function SeedRow({ slug, onProposed }: { slug: string; onProposed: (f: Fragment) => void }) {
  const [aiOpen, setAiOpen] = useState(false);
  const [desc, setDesc] = useState('');
  const [proposing, setProposing] = useState(false);

  const propose = async () => {
    setProposing(true);
    try {
      const frag = await apiFetch<Fragment>(`/workspaces/${slug}/tech-stack/propose`, {
        method: 'POST',
        body: JSON.stringify({ description: desc }),
      });
      const count = Object.keys(frag.providers ?? {}).length;
      if (count === 0) {
        toast.message('Nothing proposed', { description: 'The agent found no services (or no API key is set).' });
      } else {
        onProposed(frag);
        toast.success(`Proposed ${count} provider(s) — review and save.`);
        setAiOpen(false);
        setDesc('');
      }
    } catch (e: any) {
      toast.error(e?.message || 'Propose failed');
    } finally {
      setProposing(false);
    }
  };

  return (
    <>
      <div className="flex flex-wrap gap-2">
        <span className="text-xs text-muted-foreground self-center mr-1">Populate:</span>
        <Badge variant="outline" className="py-1">Manual (edit below)</Badge>
        <Button variant="outline" size="sm" onClick={() => setAiOpen(true)}>
          <Sparkles className="h-4 w-4 mr-1.5 text-violet-500" /> Seed with AI
        </Button>
        <Button variant="outline" size="sm" disabled title="Needs a connected Railway account — coming soon">
          <Cloud className="h-4 w-4 mr-1.5" /> Auto-detect from Railway
          <Badge variant="secondary" className="ml-2 text-[10px]">soon</Badge>
        </Button>
      </div>

      <Dialog open={aiOpen} onOpenChange={setAiOpen}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Seed with AI</DialogTitle>
            <DialogDescription>
              Describe your infrastructure in plain language. The agent proposes a palette you review
              and edit before saving — nothing is saved automatically.
            </DialogDescription>
          </DialogHeader>
          <Textarea
            value={desc}
            onChange={(e) => setDesc(e.target.value)}
            placeholder="e.g. We deploy on Railway (Postgres + Redis), store files in AWS S3, and use SQS for background jobs."
            className="min-h-[120px]"
          />
          <DialogFooter>
            <Button variant="outline" onClick={() => setAiOpen(false)} disabled={proposing}>Cancel</Button>
            <Button onClick={propose} disabled={proposing || !desc.trim()}>
              {proposing ? <Loader2 className="h-4 w-4 mr-2 animate-spin" /> : <Sparkles className="h-4 w-4 mr-2" />}
              Propose
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  );
}

function AddProvider({ onAdd, existing }: { onAdd: (name: string) => void; existing: string[] }) {
  const [name, setName] = useState('');
  return (
    <div className="space-y-2">
      <div className="flex gap-2">
        <Input
          value={name}
          onChange={(e) => setName(e.target.value)}
          onKeyDown={(e) => { if (e.key === 'Enter') { onAdd(name); setName(''); } }}
          placeholder="Add a provider (e.g. aws)"
          className="h-9"
        />
        <Button size="sm" variant="outline" onClick={() => { onAdd(name); setName(''); }}>
          <Plus className="h-4 w-4" />
        </Button>
      </div>
      <div className="flex flex-wrap gap-1">
        {SUGGESTED_PROVIDERS.filter((p) => !existing.includes(p)).map((p) => (
          <button
            key={p}
            onClick={() => onAdd(p)}
            className="text-[11px] rounded-full border px-2 py-0.5 text-muted-foreground hover:bg-muted"
          >
            + {p}
          </button>
        ))}
      </div>
    </div>
  );
}

function AddService({ onAdd }: { onAdd: (svc: string) => void }) {
  const [svc, setSvc] = useState('');
  return (
    <div className="flex gap-2">
      <Input
        value={svc}
        onChange={(e) => setSvc(e.target.value)}
        onKeyDown={(e) => { if (e.key === 'Enter') { onAdd(svc); setSvc(''); } }}
        placeholder="Add a service (e.g. S3)"
        className="h-8 text-sm"
      />
      <Button size="sm" variant="ghost" onClick={() => { onAdd(svc); setSvc(''); }}>
        <Plus className="h-4 w-4" />
      </Button>
    </div>
  );
}
