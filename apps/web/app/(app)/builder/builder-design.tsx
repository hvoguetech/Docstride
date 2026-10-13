'use client';

/**
 * Builder › Design tab. Shows the typed artifacts (mockups, diagrams, data models, drawings) linked
 * to the active spec as live thumbnails, and creates new ones already linked to the spec
 * (spec → artifact document reference). Opening a card goes to the artifact's full editor.
 */

import { useState } from 'react';
import Link from 'next/link';
import { useQueryClient } from '@tanstack/react-query';
import { toast } from 'sonner';
import { Loader2, PenTool, Plus, ExternalLink } from 'lucide-react';
import { useApiQuery } from '@/lib/api-query';
import { apiFetch } from '@/lib/use-api';
import { queryKeys } from '@/lib/query-keys';
import { Button } from '@/components/ui/button';
import { getEditor, isVisualKind, kindLabel, listVisualEditors } from '@/lib/editors/registry';
import type { VisualKind } from '@/lib/editors/types';
import { ArtifactViewer } from '@/components/artifacts/artifact-viewer';
import { KindIcon } from '@/components/artifacts/kind-icon';

interface RefDoc { id: string; title: string; artifact_kind?: string | null; updated_at?: string }
interface DocDetail { id: string; title: string; artifact_kind?: string | null; current_revision?: { content_json?: unknown } | null }

const refsKey = (owner: string, repo: string, docId: string) => ['docs', owner, repo, 'doc', docId, 'references'] as const;

function ArtifactCard({ owner, repo, doc }: { owner: string; repo: string; doc: RefDoc & { artifact_kind: VisualKind } }) {
  const { data, isLoading } = useApiQuery<DocDetail>(
    queryKeys.docs.detail(owner, repo, doc.id),
    `/repos/${owner}/${repo}/documents/${doc.id}`,
  );
  return (
    <Link
      href={`/${owner}/${repo}/docs/${doc.id}`}
      className="group flex flex-col overflow-hidden rounded-lg border bg-card transition-colors hover:border-[hsl(var(--copper-border))]"
    >
      <div className="pointer-events-none relative h-40 overflow-hidden border-b bg-muted/30">
        {isLoading || !data ? (
          <div className="flex h-full items-center justify-center"><Loader2 className="h-4 w-4 animate-spin text-muted-foreground" /></div>
        ) : (
          <ArtifactViewer kind={doc.artifact_kind} contentJson={data.current_revision?.content_json} compact />
        )}
      </div>
      <div className="flex items-center gap-2 px-3 py-2 text-xs">
        <KindIcon kind={doc.artifact_kind} className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />
        <span className="min-w-0 flex-1 truncate font-medium">{doc.title}</span>
        <span className="text-muted-foreground">{kindLabel(doc.artifact_kind)}</span>
        <ExternalLink className="h-3 w-3 opacity-0 transition-opacity group-hover:opacity-60" />
      </div>
    </Link>
  );
}

export function BuilderDesign({ owner, repo, docId, specTitle }: { owner: string; repo: string; docId: string; specTitle?: string | null }) {
  const qc = useQueryClient();
  const [creating, setCreating] = useState<VisualKind | null>(null);
  const { data: refs, isLoading } = useApiQuery<RefDoc[]>(
    refsKey(owner, repo, docId),
    `/repos/${owner}/${repo}/documents/${docId}/references`,
  );
  const artifacts = (refs ?? []).filter((d): d is RefDoc & { artifact_kind: VisualKind } => isVisualKind(d.artifact_kind));

  async function create(kind: VisualKind) {
    if (creating) return;
    setCreating(kind);
    const def = getEditor(kind);
    const base = specTitle ? `${specTitle} — ${def.label}` : def.label;
    // Number only when that exact name is taken: "… — Mockup", then "… — Mockup 2", …
    const count = artifacts.filter((a) => a.title === base || a.title.startsWith(`${base} `)).length;
    const title = count ? `${base} ${count + 1}` : base;
    try {
      const doc = await apiFetch<{ id: string }>(`/repos/${owner}/${repo}/documents`, {
        method: 'POST',
        body: JSON.stringify({ title, artifact_kind: kind, content_json: def.empty() }),
      });
      await apiFetch(`/repos/${owner}/${repo}/documents/${docId}/references/${doc.id}`, { method: 'POST' });
      qc.invalidateQueries({ queryKey: refsKey(owner, repo, docId) });
      qc.invalidateQueries({ queryKey: queryKeys.docs.all(owner, repo) });
      toast.success(`${def.label} created and linked to this spec`);
    } catch (e: any) {
      toast.error(e?.message || `Could not create the ${def.label.toLowerCase()}`);
    } finally {
      setCreating(null);
    }
  }

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap gap-2">
        {listVisualEditors().map((def) => (
          <Button key={def.kind} variant="outline" size="sm" className="h-8 gap-1.5" disabled={!!creating}
                  onClick={() => create(def.kind)} title={def.description}>
            {creating === def.kind ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Plus className="h-3.5 w-3.5" />}
            {def.label}
          </Button>
        ))}
      </div>

      {isLoading ? (
        <div className="flex items-center justify-center py-12"><Loader2 className="h-5 w-5 animate-spin text-muted-foreground" /></div>
      ) : artifacts.length === 0 ? (
        <div className="flex flex-col items-center rounded-2xl border border-dashed px-6 py-12 text-center">
          <PenTool className="mb-3 h-6 w-6 text-[hsl(var(--copper))]" />
          <div className="text-sm font-semibold">No design artifacts yet</div>
          <p className="mt-1 max-w-xs text-xs text-muted-foreground">
            Add a mockup, diagram, data model or drawing above, or ask the agent to create one. They stay linked to this spec.
          </p>
        </div>
      ) : (
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          {artifacts.map((a) => <ArtifactCard key={a.id} owner={owner} repo={repo} doc={a} />)}
        </div>
      )}
    </div>
  );
}
