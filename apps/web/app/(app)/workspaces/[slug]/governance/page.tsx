'use client';

/**
 * Workspace Governance (atlas #644/#629, reorganized) — the single workspace surface for quality &
 * governance, in four clear tabs (the old three crammed the whole knowledge graph + policy config +
 * glossary into one scrolling "Glossary" tab):
 *   Proposals       — pending proposals (unioned across the workspace's repos); a human decides.
 *   Decisions       — the record of what was decided.
 *   Glossary        — authored definitions + quality findings (near-duplicates / conflicts / merges).
 *   Knowledge graph — the per-workspace graph explorer + rebuild.
 * The detection policy (a wall of knobs) is demoted from an inline card to a dialog off the Glossary
 * toolbar, so neither content tab opens as a wall of stacked cards.
 */

import { useEffect, useState } from 'react';
import { useParams, useSearchParams } from 'next/navigation';
import { useQuery } from '@tanstack/react-query';
import { apiFetch } from '@/lib/use-api';
import { toast } from 'sonner';
import { ShieldCheck, Inbox, CheckCircle2, BookOpen, Network, Loader2, SlidersHorizontal, RefreshCw } from 'lucide-react';
import { Tabs, TabsList, TabsTrigger, TabsContent } from '@/components/ui/tabs';
import { Dialog, DialogContent, DialogHeader, DialogTitle, DialogDescription, DialogTrigger } from '@/components/ui/dialog';
import { Button } from '@/components/ui/button';
import { ProposalsSection } from '@/components/governance/proposals-section';
import { DecisionsSection } from '@/components/governance/decisions-section';
import { GlossaryQualityPanel } from '@/components/governance/glossary-quality-panel';
import { GlossaryPolicyCard } from '@/components/governance/glossary-policy-card';
import { RichKgPanel } from '@/components/governance/rich-kg-panel';

const TABS = new Set(['proposals', 'decisions', 'glossary', 'graph']);
// Back-compat with old ?tab= deep-links (decide→proposals).
const ALIAS: Record<string, string> = { decide: 'proposals' };

export default function WorkspaceGovernancePage() {
  const { slug } = useParams<{ slug: string }>();
  const raw = useSearchParams().get('tab');
  const seed = raw ? (ALIAS[raw] ?? raw) : null;
  const [tab, setTab] = useState(seed && TABS.has(seed) ? seed : 'proposals');

  const { data: ws } = useQuery<{ id: string }>({
    queryKey: ['workspace', slug],
    enabled: !!slug,
    queryFn: () => apiFetch<{ id: string }>(`/workspaces/${slug}`),
  });
  const workspaceId = ws?.id;

  // Owner-gate glossary/graph management (reindex + policy) via the owner-only /storage probe.
  const [canManage, setCanManage] = useState<boolean | null>(null);
  useEffect(() => {
    if (!slug) return;
    apiFetch(`/workspaces/${slug}/storage`).then(() => setCanManage(true)).catch(() => setCanManage(false));
  }, [slug]);

  const [reindexing, setReindexing] = useState(false);
  const [policyOpen, setPolicyOpen] = useState(false);
  const reindex = async () => {
    setReindexing(true);
    try {
      await apiFetch(`/workspaces/${slug}/graph/reindex`, { method: 'POST' });
      toast.success('Reindex started — the knowledge graph updates in the background (structural spine + term glossary).');
    } catch (e: any) { toast.error(e?.message || 'Reindex failed'); }
    finally { setReindexing(false); }
  };

  const ReindexButton = () => (
    <Button size="sm" variant="outline" className="gap-1.5" onClick={reindex} disabled={reindexing}>
      {reindexing ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <RefreshCw className="h-3.5 w-3.5" />} Reindex
    </Button>
  );

  const ownerNote = (
    <p className="rounded-lg border border-dashed p-4 text-sm text-muted-foreground">
      Only workspace owners can manage the glossary and knowledge graph.
    </p>
  );

  return (
    <div className="mx-auto max-w-5xl space-y-6 p-4">
      <div>
        <h1 className="flex items-center gap-2 t-h1"><ShieldCheck className="h-6 w-6" /> Governance</h1>
        <p className="mt-1 text-sm text-muted-foreground">
          Agents propose and surface options; humans decide. Approve proposals, review decisions, and
          keep the workspace glossary &amp; knowledge graph clean.
        </p>
      </div>

      <Tabs value={tab} onValueChange={setTab}>
        <TabsList>
          <TabsTrigger value="proposals" className="gap-1.5"><Inbox className="h-4 w-4" /> Proposals</TabsTrigger>
          <TabsTrigger value="decisions" className="gap-1.5"><CheckCircle2 className="h-4 w-4" /> Decisions</TabsTrigger>
          <TabsTrigger value="glossary" className="gap-1.5"><BookOpen className="h-4 w-4" /> Glossary</TabsTrigger>
          <TabsTrigger value="graph" className="gap-1.5"><Network className="h-4 w-4" /> Knowledge graph</TabsTrigger>
        </TabsList>

        {/* Proposals — the human-decides inbox. */}
        <TabsContent value="proposals" className="mt-4">
          {workspaceId ? <ProposalsSection workspaceId={workspaceId} />
            : <p className="text-sm text-muted-foreground">Loading…</p>}
        </TabsContent>

        {/* Decisions — the record. */}
        <TabsContent value="decisions" className="mt-4">
          {workspaceId ? <DecisionsSection workspaceId={workspaceId} />
            : <p className="text-sm text-muted-foreground">Loading…</p>}
        </TabsContent>

        {/* Glossary — definitions + quality findings; policy lives in a dialog, not an inline wall. */}
        <TabsContent value="glossary" className="mt-4 space-y-4">
          {canManage === false && ownerNote}
          {canManage && (
            <>
              <div className="flex items-center justify-between gap-2 rounded-lg border bg-muted/30 p-2">
                <span className="pl-1 text-xs text-muted-foreground">
                  Authored definitions, near-duplicate terms &amp; conflicting definitions.
                </span>
                <div className="flex items-center gap-1.5">
                  <ReindexButton />
                  <Dialog open={policyOpen} onOpenChange={setPolicyOpen}>
                    <DialogTrigger asChild>
                      <Button size="sm" variant="outline" className="gap-1.5">
                        <SlidersHorizontal className="h-3.5 w-3.5" /> Detection policy
                      </Button>
                    </DialogTrigger>
                    <DialogContent className="max-h-[85vh] overflow-y-auto sm:max-w-2xl">
                      <DialogHeader>
                        <DialogTitle>Detection policy</DialogTitle>
                        <DialogDescription>
                          How the glossary scans surface duplicates &amp; conflicts, and how the authored
                          glossary grounds document generation. Owner-only; every change is audited.
                        </DialogDescription>
                      </DialogHeader>
                      <GlossaryPolicyCard wsSlug={slug} />
                    </DialogContent>
                  </Dialog>
                </div>
              </div>
              <GlossaryQualityPanel wsSlug={slug} />
            </>
          )}
        </TabsContent>

        {/* Knowledge graph — the explorer + rebuild (moved out of the Glossary dump). */}
        <TabsContent value="graph" className="mt-4 space-y-4">
          {canManage === false && ownerNote}
          {canManage && (
            <>
              <div className="flex items-center justify-between gap-2 rounded-lg border bg-muted/30 p-2">
                <span className="pl-1 text-xs text-muted-foreground">
                  Documents, specs, issues &amp; decisions indexed into a per-workspace graph — kept fresh
                  automatically. Rebuild if needed.
                </span>
                <ReindexButton />
              </div>
              <RichKgPanel wsSlug={slug} />
            </>
          )}
        </TabsContent>
      </Tabs>
    </div>
  );
}
