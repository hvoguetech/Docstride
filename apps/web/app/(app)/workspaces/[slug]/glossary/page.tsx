'use client';

/**
 * Workspace Glossary (atlas #629) — first-class home for knowledge-graph glossary work: authored term
 * definitions, near-duplicate + conflicting-definition review, applied merges/resolutions, and rebuilding
 * the graph. Promoted out of Settings (it's an active workflow, not config). Owner-gated via the same
 * probe Settings uses (the owner-only /storage GET 403s for non-owners).
 */

import { useEffect, useState } from 'react';
import { useParams } from 'next/navigation';
import { apiFetch } from '@/lib/use-api';
import { toast } from 'sonner';
import { Card, CardHeader, CardTitle, CardDescription, CardContent } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Loader2, Network, BookOpen } from 'lucide-react';
import { GlossaryQualityPanel } from '@/components/governance/glossary-quality-panel';

export default function WorkspaceGlossaryPage() {
  const { slug } = useParams<{ slug: string }>();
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
        <h1 className="flex items-center gap-2 text-2xl font-bold"><BookOpen className="h-6 w-6" /> Glossary</h1>
        <p className="mt-1 text-sm text-muted-foreground">
          Your workspace&apos;s shared vocabulary: define terms, review near-duplicates and conflicting
          definitions, and reference them from PRDs with <code className="rounded bg-muted px-1">[[term]]</code>.
          Detection is AI-assisted — a human approves every merge.
        </p>
      </div>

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
          <GlossaryQualityPanel wsSlug={slug} />
        </>
      )}
    </div>
  );
}
