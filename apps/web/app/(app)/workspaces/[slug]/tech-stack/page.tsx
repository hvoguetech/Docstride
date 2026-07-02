'use client';

/**
 * Tech Stack Profile setup wizard (Architecture Phase 2b + s25.8).
 *
 * The workspace-default palette the Architect picks from (docs §6.2). You pick
 * providers and the specific services you use; the platform already knows what each
 * service is for (PROVIDER_CATALOG), so **capabilities are auto-derived** — no manual
 * mapping. Population paths: pick providers (services pre-populate from the catalog),
 * or Seed with AI. Saves via PUT /workspaces/{slug}/tech-stack (server derives caps).
 */

import { useEffect, useState } from 'react';
import { useParams } from 'next/navigation';
import { apiFetch } from '@/lib/use-api';
import { useApiQuery } from '@/lib/api-query';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Badge } from '@/components/ui/badge';
import { Input } from '@/components/ui/input';
import { Textarea } from '@/components/ui/textarea';
import {
  Dialog, DialogContent, DialogHeader, DialogTitle, DialogDescription, DialogFooter,
} from '@/components/ui/dialog';
import { Boxes, Plus, X, Sparkles, Save, Cloud, Loader2, Wand2, FileSearch } from 'lucide-react';
import { toast } from 'sonner';

type Providers = Record<string, { services: string[] }>;
type Catalog = Record<string, Record<string, string[]>>; // provider → service → capabilities
type Stacks = Record<string, string[]>; // category → framework names
interface Fragment {
  providers: Providers;
  capabilities?: Record<string, string[]>;
  stacks?: Stacks;
  palette?: string[];
  catalog?: Catalog;
  stack_catalog?: Record<string, string[]>;
}

// Derive the capability map from selected providers/services via the catalog — the
// same rule the server applies on save (shown read-only so users see the result).
function deriveCaps(providers: Providers, catalog: Catalog): Record<string, string[]> {
  const caps: Record<string, string[]> = {};
  for (const [prov, entry] of Object.entries(providers)) {
    const svcMap = catalog[prov] || {};
    for (const svc of entry.services || []) {
      for (const cap of svcMap[svc] || []) {
        const id = `${prov}:${svc}`;
        (caps[cap] ||= []);
        if (!caps[cap].includes(id)) caps[cap].push(id);
      }
    }
  }
  return caps;
}

export default function TechStackPage() {
  const { slug } = useParams<{ slug: string }>();
  const { data, isLoading } = useApiQuery<Fragment>(['ws-tech-stack', slug], `/workspaces/${slug}/tech-stack`);

  const [providers, setProviders] = useState<Providers>({});
  const [catalog, setCatalog] = useState<Catalog>({});
  const [stacks, setStacks] = useState<Stacks>({});
  const [stackCatalog, setStackCatalog] = useState<Record<string, string[]>>({});
  const [dirty, setDirty] = useState(false);
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    if (data) {
      setProviders(data.providers ?? {});
      setCatalog(data.catalog ?? {});
      setStacks(data.stacks ?? {});
      setStackCatalog(data.stack_catalog ?? {});
    }
  }, [data]);

  const derived = deriveCaps(providers, catalog);
  const knownProviders = Object.keys(catalog);

  // ── mutators ──
  const addProvider = (name: string) => {
    const p = name.trim().toLowerCase();
    if (!p || providers[p]) return;
    // Pre-populate with ALL known services for this provider (user trims what they don't use).
    const preset = Object.keys(catalog[p] || {});
    setProviders({ ...providers, [p]: { services: preset } });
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
    setDirty(true);
  };
  const toggleStack = (cat: string, name: string) => {
    const cur = stacks[cat] ?? [];
    const next = cur.includes(name) ? cur.filter((n) => n !== name) : [...cur, name];
    setStacks({ ...stacks, [cat]: next });
    setDirty(true);
  };
  const addCustomStack = (cat: string, name: string) => {
    const n = name.trim();
    if (!n) return;
    const cur = stacks[cat] ?? [];
    if (cur.includes(n)) return;
    setStacks({ ...stacks, [cat]: [...cur, n] });
    setDirty(true);
  };

  const save = async () => {
    setSaving(true);
    try {
      // Send providers + stacks — the server derives capabilities from the catalog.
      const cleanStacks: Stacks = {};
      for (const [cat, names] of Object.entries(stacks)) if (names.length) cleanStacks[cat] = names;
      await apiFetch(`/workspaces/${slug}/tech-stack`, {
        method: 'PUT',
        body: JSON.stringify({ providers, stacks: cleanStacks }),
      });
      toast.success('Tech stack saved');
      setDirty(false);
    } catch (e: any) {
      toast.error(e?.message || 'Failed to save');
    } finally {
      setSaving(false);
    }
  };

  const mergeProposed = (frag: Fragment) => {
    const merged: Providers = { ...providers };
    for (const [p, e] of Object.entries(frag.providers ?? {})) {
      const existing = merged[p]?.services ?? [];
      merged[p] = { services: Array.from(new Set([...existing, ...(e.services ?? [])])) };
    }
    setProviders(merged);
    if (frag.stacks) {
      const mergedStacks: Stacks = { ...stacks };
      for (const [cat, names] of Object.entries(frag.stacks)) {
        mergedStacks[cat] = Array.from(new Set([...(mergedStacks[cat] ?? []), ...names]));
      }
      setStacks(mergedStacks);
    }
    setDirty(true);
  };

  return (
    <div className="container mx-auto px-4 py-6 space-y-6">
      <div className="flex items-start justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold flex items-center gap-2">
            <Boxes className="h-6 w-6" /> Tech Stack
          </h1>
          <p className="text-sm text-muted-foreground mt-1 max-w-2xl">
            The palette of providers and services your team runs on. Pick your providers and
            services — we already know what each service does, so capabilities fill in
            automatically. The Architect picks from this instead of inventing infra.
          </p>
        </div>
        <Button onClick={save} disabled={saving || !dirty}>
          {saving ? <Loader2 className="h-4 w-4 mr-2 animate-spin" /> : <Save className="h-4 w-4 mr-2" />}
          Save
        </Button>
      </div>

      <SeedRow slug={slug} onProposed={mergeProposed} />

      {isLoading ? (
        <div className="flex items-center text-muted-foreground text-sm">
          <Loader2 className="h-4 w-4 mr-2 animate-spin" /> Loading…
        </div>
      ) : (
        <div className="grid gap-6 lg:grid-cols-2">
          {/* Providers & services */}
          <Card>
            <CardHeader>
              <CardTitle className="text-base">Providers &amp; services</CardTitle>
              <CardDescription>Pick a provider — its services pre-populate; remove any you don't use.</CardDescription>
            </CardHeader>
            <CardContent className="space-y-4">
              <AddProvider onAdd={addProvider} existing={Object.keys(providers)} known={knownProviders} />
              {Object.keys(providers).length === 0 && (
                <p className="text-sm text-muted-foreground">No providers yet. Add one above or seed with AI.</p>
              )}
              {Object.entries(providers).map(([prov, entry]) => {
                const catalogServices = Object.keys(catalog[prov] || {});
                const unused = catalogServices.filter((s) => !(entry.services ?? []).includes(s));
                return (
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
                        <span className="text-xs text-muted-foreground">No services selected.</span>
                      )}
                    </div>
                    {/* Quick-add known services from the catalog. */}
                    {unused.length > 0 && (
                      <div className="flex flex-wrap gap-1">
                        {unused.map((s) => (
                          <button
                            key={s}
                            onClick={() => addService(prov, s)}
                            className="text-[11px] rounded-full border px-2 py-0.5 text-muted-foreground hover:bg-muted"
                          >
                            + {s}
                          </button>
                        ))}
                      </div>
                    )}
                    <AddService onAdd={(svc) => addService(prov, svc)} />
                  </div>
                );
              })}
            </CardContent>
          </Card>

          {/* Capabilities — auto-derived, read-only */}
          <Card>
            <CardHeader>
              <CardTitle className="text-base flex items-center gap-1.5">
                <Wand2 className="h-4 w-4 text-violet-500" /> Capabilities <span className="text-xs font-normal text-muted-foreground">(auto)</span>
              </CardTitle>
              <CardDescription>
                Derived from your services — these are the options the Architect chooses from.
              </CardDescription>
            </CardHeader>
            <CardContent className="space-y-2">
              {Object.keys(derived).length === 0 ? (
                <p className="text-sm text-muted-foreground">
                  Add providers &amp; services and their capabilities appear here automatically.
                </p>
              ) : (
                Object.entries(derived).sort().map(([cap, ids]) => (
                  <div key={cap} className="flex items-start gap-2 rounded-md border p-2.5">
                    <span className="text-sm font-medium min-w-[8rem]">{cap}</span>
                    <div className="flex flex-wrap gap-1">
                      {ids.map((id) => (
                        <Badge key={id} variant="outline" className="text-[10px]">{id}</Badge>
                      ))}
                    </div>
                  </div>
                ))
              )}
            </CardContent>
          </Card>

          {/* Application stack — frameworks by category (backend/frontend/mobile/middleware) */}
          <Card className="lg:col-span-2">
            <CardHeader>
              <CardTitle className="text-base">Application stack</CardTitle>
              <CardDescription>
                The frameworks/languages your apps use, by category. Pick from popular options or add your own.
              </CardDescription>
            </CardHeader>
            <CardContent className="grid gap-4 sm:grid-cols-2">
              {Object.keys(stackCatalog).map((cat) => (
                <StackCategory
                  key={cat}
                  category={cat}
                  options={stackCatalog[cat] || []}
                  selected={stacks[cat] ?? []}
                  onToggle={(name) => toggleStack(cat, name)}
                  onAddCustom={(name) => addCustomStack(cat, name)}
                />
              ))}
            </CardContent>
          </Card>
        </div>
      )}
    </div>
  );
}

// ── population paths: pick providers (above) or Seed with AI ──
function SeedRow({ slug, onProposed }: { slug: string; onProposed: (f: Fragment) => void }) {
  const [aiOpen, setAiOpen] = useState(false);
  const [desc, setDesc] = useState('');
  const [proposing, setProposing] = useState(false);
  const [extractOpen, setExtractOpen] = useState(false);
  const [ghOwner, setGhOwner] = useState('');
  const [ghRepo, setGhRepo] = useState('');
  const [extracting, setExtracting] = useState(false);

  const applyProposal = (frag: Fragment, verb: string) => {
    const provCount = Object.keys(frag.providers ?? {}).length;
    const stackCount = Object.values(frag.stacks ?? {}).reduce((n, a) => n + a.length, 0);
    if (provCount === 0 && stackCount === 0) {
      toast.message('Nothing found', { description: 'No providers/stacks detected (or the App/API key isn\'t set).' });
      return false;
    }
    onProposed(frag);
    toast.success(`${verb} ${provCount} provider(s) + ${stackCount} stack(s) — review and save.`);
    return true;
  };

  const propose = async () => {
    setProposing(true);
    try {
      const frag = await apiFetch<Fragment>(`/workspaces/${slug}/tech-stack/propose`, {
        method: 'POST',
        body: JSON.stringify({ description: desc }),
      });
      if (applyProposal(frag, 'Proposed')) { setAiOpen(false); setDesc(''); }
    } catch (e: any) {
      toast.error(e?.message || 'Propose failed');
    } finally {
      setProposing(false);
    }
  };

  const extract = async () => {
    setExtracting(true);
    try {
      const frag = await apiFetch<Fragment>(`/workspaces/${slug}/tech-stack/extract`, {
        method: 'POST',
        body: JSON.stringify({ owner: ghOwner, repo: ghRepo }),
      });
      if (applyProposal(frag, 'Extracted')) { setExtractOpen(false); setGhOwner(''); setGhRepo(''); }
    } catch (e: any) {
      toast.error(e?.message || 'Extract failed');
    } finally {
      setExtracting(false);
    }
  };

  return (
    <>
      <div className="flex flex-wrap gap-2">
        <span className="text-xs text-muted-foreground self-center mr-1">Populate:</span>
        <Badge variant="outline" className="py-1">Pick providers below</Badge>
        <Button variant="outline" size="sm" onClick={() => setExtractOpen(true)}>
          <FileSearch className="h-4 w-4 mr-1.5 text-blue-500" /> Extract from code
        </Button>
        <Button variant="outline" size="sm" onClick={() => setAiOpen(true)}>
          <Sparkles className="h-4 w-4 mr-1.5 text-violet-500" /> Seed with AI
        </Button>
        <Button variant="outline" size="sm" disabled title="Needs a connected Railway account — coming soon">
          <Cloud className="h-4 w-4 mr-1.5" /> Auto-detect from Railway
          <Badge variant="secondary" className="ml-2 text-[10px]">soon</Badge>
        </Button>
      </div>

      <Dialog open={extractOpen} onOpenChange={setExtractOpen}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Extract from existing code</DialogTitle>
            <DialogDescription>
              Point at a GitHub repo the app is installed on. We read its dependency manifests
              (package.json, pom.xml, requirements.txt, go.mod, …) and map them to your stack —
              you review and edit before saving.
            </DialogDescription>
          </DialogHeader>
          <div className="flex items-center gap-2">
            <Input value={ghOwner} onChange={(e) => setGhOwner(e.target.value)} placeholder="owner (org/user)" className="h-9" />
            <span className="text-muted-foreground">/</span>
            <Input value={ghRepo} onChange={(e) => setGhRepo(e.target.value)} placeholder="repo" className="h-9" />
          </div>
          <DialogFooter>
            <Button variant="outline" onClick={() => setExtractOpen(false)} disabled={extracting}>Cancel</Button>
            <Button onClick={extract} disabled={extracting || !ghOwner.trim() || !ghRepo.trim()}>
              {extracting ? <Loader2 className="h-4 w-4 mr-2 animate-spin" /> : <FileSearch className="h-4 w-4 mr-2" />}
              Extract
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      <Dialog open={aiOpen} onOpenChange={setAiOpen}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Seed with AI</DialogTitle>
            <DialogDescription>
              Describe your infrastructure in plain language. The agent proposes providers/services
              you review and edit before saving — nothing is saved automatically.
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

function AddProvider({ onAdd, existing, known }: { onAdd: (name: string) => void; existing: string[]; known: string[] }) {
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
        {known.filter((p) => !existing.includes(p)).map((p) => (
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

function StackCategory({ category, options, selected, onToggle, onAddCustom }: {
  category: string; options: string[]; selected: string[];
  onToggle: (name: string) => void; onAddCustom: (name: string) => void;
}) {
  const [custom, setCustom] = useState('');
  // Custom (user-added) entries not in the catalog options.
  const extras = selected.filter((s) => !options.includes(s));
  return (
    <div className="rounded-md border p-3 space-y-2">
      <div className="text-sm font-medium capitalize">{category}</div>
      <div className="flex flex-wrap gap-1.5">
        {options.map((name) => {
          const on = selected.includes(name);
          return (
            <button
              key={name}
              onClick={() => onToggle(name)}
              className={`text-xs rounded-full border px-2.5 py-1 transition-colors ${
                on ? 'bg-primary text-primary-foreground border-primary' : 'text-muted-foreground hover:bg-muted'
              }`}
            >
              {name}
            </button>
          );
        })}
        {extras.map((name) => (
          <button
            key={name}
            onClick={() => onToggle(name)}
            className="text-xs rounded-full border border-primary bg-primary text-primary-foreground px-2.5 py-1 gap-1 inline-flex items-center"
          >
            {name} <X className="h-3 w-3" />
          </button>
        ))}
      </div>
      <div className="flex gap-2">
        <Input
          value={custom}
          onChange={(e) => setCustom(e.target.value)}
          onKeyDown={(e) => { if (e.key === 'Enter') { onAddCustom(custom); setCustom(''); } }}
          placeholder="Add your own…"
          className="h-8 text-sm"
        />
        <Button size="sm" variant="ghost" onClick={() => { onAddCustom(custom); setCustom(''); }}>
          <Plus className="h-4 w-4" />
        </Button>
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
        placeholder="Add another service…"
        className="h-8 text-sm"
      />
      <Button size="sm" variant="ghost" onClick={() => { onAdd(svc); setSvc(''); }}>
        <Plus className="h-4 w-4" />
      </Button>
    </div>
  );
}
