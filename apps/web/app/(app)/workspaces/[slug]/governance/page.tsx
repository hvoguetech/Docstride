'use client';

/**
 * Workspace Governance (atlas #644/#629) — the single workspace surface for quality & governance.
 * Glossary findings PROPOSE (a merge / a resolution) → Decide approves → Decisions records, so the
 * three live under one roof as tabs:
 *   Decide     — pending proposals (unioned across the workspace's repos), accept/reject.
 *   Decisions  — the record of what was decided.
 *   Glossary   — definitions / near-duplicates / conflicting definitions / applied merges + reindex.
 */

import { useEffect, useState } from 'react';
import { useParams, useSearchParams } from 'next/navigation';
import { useQuery } from '@tanstack/react-query';
import { apiFetch } from '@/lib/use-api';
import { toast } from 'sonner';
import { ShieldCheck, Inbox, GitBranch, BookOpen, Network, Loader2 } from 'lucide-react';
import { Tabs, TabsList, TabsTrigger, TabsContent } from '@/components/ui/tabs';
import { Card, CardHeader, CardTitle, CardDescription, CardContent } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { ProposalsSection } from '@/components/governance/proposals-section';
import { DecisionsSection } from '@/components/governance/decisions-section';
import { GlossaryQualityPanel } from '@/components/governance/glossary-quality-panel';
import { GlossaryPolicyCard } from '@/components/governance/glossary-policy-card';
import { RichKgPanel } from '@/components/governance/rich-kg-panel';

const TABS = new Set(['decide', 'decisions', 'glossary']);

export default function WorkspaceGovernancePage() {
  const { slug } = useParams<{ slug: string }>();
  const initial = useSearchParams().get('tab');
  const [tab, setTab] = useState(initial && TABS.has(initial) ? initial : 'decide');

  const { data: ws } = useQuery<{ id: string }>({
    queryKey: ['workspace', slug],
    enabled: !!slug,
    queryFn: () => apiFetch<{ id: string }>(`/workspaces/${slug}`),
  });
  const workspaceId = ws?.id;

  // Owner-gate the Glossary tab (reindex + manage) via the owner-only /storage probe.
  const [canManage, setCanManage] = useState<boolean | null>(null);
  useEffect(() => {
    if (!slug) return;
    apiFetch(`/workspaces/${slug}/storage`).then(() => setCanManage(true)).catch(() => setCanManage(false));
  }, [slug]);

  const [reindexing, setReindexing] = useState(false);
  const reindex = async () => {
    setReindexing(true);
    try {
      await apiFetch(`/workspaces/${slug}/graph/reindex`, { method: 'POST' });
      toast.success('Reindex started — the knowledge graph updates in the background (structural spine + term glossary).');
    } catch (e: any) { toast.error(e?.message || 'Reindex failed'); }
    finally { setReindexing(false); }
  };

  return (
    <div className="space-y-6">
      <div>
        <h1 className="flex items-center gap-2 text-2xl font-bold">
          <ShieldCheck className="h-6 w-6" /> Governance
        </h1>
        <p className="mt-1 text-sm text-muted-foreground">
          Agents propose and surface options; humans decide. Approve pending proposals, review the
          decisions made, and manage the workspace glossary.
        </p>
      </div>

      <Tabs value={tab} onValueChange={setTab}>
        <TabsList>
          <TabsTrigger value="decide" className="gap-1.5"><Inbox className="h-4 w-4" /> Decide</TabsTrigger>
          <TabsTrigger value="decisions" className="gap-1.5"><GitBranch className="h-4 w-4" /> Decisions</TabsTrigger>
          <TabsTrigger value="glossary" className="gap-1.5"><BookOpen className="h-4 w-4" /> Glossary</TabsTrigger>
        </TabsList>

        <TabsContent value="decide" className="mt-4">
          {workspaceId
            ? <ProposalsSection workspaceId={workspaceId} />
            : <p className="text-sm text-muted-foreground">Loading…</p>}
        </TabsContent>
        <TabsContent value="decisions" className="mt-4">
          {workspaceId
            ? <DecisionsSection workspaceId={workspaceId} />
            : <p className="text-sm text-muted-foreground">Loading…</p>}
        </TabsContent>
        <TabsContent value="glossary" className="mt-4 space-y-6">
          {canManage === false && (
            <p className="text-sm text-muted-foreground">Only workspace owners can manage the glossary.</p>
          )}
          {canManage && (
            <>
              <Card>
                <CardHeader>
                  <CardTitle className="flex items-center gap-2"><Network className="h-5 w-5" /> Knowledge graph</CardTitle>
                  <CardDescription>
                    This workspace&apos;s documents, specs, issues &amp; decisions are indexed into a per-workspace
                    knowledge graph (structural links + a term glossary), kept fresh automatically. Rebuild it now if needed.
                  </CardDescription>
                </CardHeader>
                <CardContent>
                  <Button size="sm" onClick={reindex} disabled={reindexing}>
                    {reindexing && <Loader2 className="mr-1 h-4 w-4 animate-spin" />} Reindex now
                  </Button>
                </CardContent>
              </Card>
              <GlossaryPolicyCard wsSlug={slug} />
              <GlossaryQualityPanel wsSlug={slug} />
              <RichKgPanel wsSlug={slug} />
            </>
          )}
        </TabsContent>
      </Tabs>
    </div>
  );
}
