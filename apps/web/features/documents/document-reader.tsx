'use client';

/**
 * Right-pane spec reader for the workspace Documents master-detail (atlas #445). Fetches
 * GET /workspaces/{slug}/documents/{docId} and renders it inside the Specs-page style pane (a flex
 * row hanging from the tab bar, beside the Explorer): project docs get the same in-place view as a
 * project's Specs page (DocWorkspace); repo-less specs get the read-only reader + "attach to a
 * project", under the same one-line header (explorer toggle + title).
 */

import { useEffect, useState } from 'react';
import { useRouter } from 'next/navigation';
import Link from 'next/link';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import { apiFetch } from '@/lib/use-api';
import { Button } from '@/components/ui/button';
import { Badge } from '@/components/ui/badge';
import { Loader2, Lock, FolderInput, Wand2, PanelLeftClose, PanelLeftOpen } from 'lucide-react';
import { IconTooltip } from '@/components/ui/icon-tooltip';
import { DocWorkspace, DocHeaderRow } from '@/app/(app)/[owner]/[repo]/docs/[docId]/doc-workspace';
import { ArtifactViewer } from '@/components/artifacts/artifact-viewer';
import { KindIcon } from '@/components/artifacts/kind-icon';
import { mermaidMarkdownComponents } from '@/components/editors/mermaid/mermaid-block';
import { isVisualKind, kindLabel } from '@/lib/editors/registry';
import { ARTIFACT_EDITORS_ENABLED } from '@/lib/editors/feature-flag';

interface Revision { id: string; content_html?: string; content_text?: string; content_json?: unknown }
interface WorkspaceDoc {
  id: string; title: string; readiness?: string | null; is_locked?: boolean;
  artifact_kind?: string | null;
  // owner/repo are set for repo-bound docs (null for repo-less specs) — atlas #449.
  repository_id?: string | null; owner?: string | null; repo?: string | null;
  current_revision?: Revision | null;
}
interface Project { id: string; name: string; owner?: string | null }

const READINESS_LABEL: Record<string, string> = {
  agent_ready: 'Approved', in_review: 'In review', draft: 'Draft',
};

export function DocumentReader({ slug, docId, explorerOpen, onToggleExplorer }: {
  slug: string; docId: string;
  // The header's toggle hides / shows the Explorer beside the open item (as on the Specs page).
  explorerOpen: boolean; onToggleExplorer: () => void;
}) {
  const router = useRouter();
  const [doc, setDoc] = useState<WorkspaceDoc | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [projects, setProjects] = useState<Project[]>([]);
  const [target, setTarget] = useState('');
  const [binding, setBinding] = useState(false);
  const [bindError, setBindError] = useState<string | null>(null);

  useEffect(() => {
    if (!slug || !docId) return;
    let cancelled = false;
    setLoading(true); setDoc(null); setError(null);
    apiFetch<WorkspaceDoc>(`/workspaces/${slug}/documents/${docId}`)
      .then((d) => { if (!cancelled) setDoc(d); })
      .catch((e: any) => { if (!cancelled) setError(e?.message || 'Could not load this spec'); })
      .finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; };
  }, [slug, docId]);

  useEffect(() => {
    if (!slug) return;
    let cancelled = false;
    apiFetch<{ repositories?: Project[] }>(`/workspaces/${slug}/dashboard`)
      .then((d) => {
        if (cancelled) return;
        const list = Array.isArray(d?.repositories) ? d.repositories : [];
        setProjects(list);
        setTarget((cur) => cur || (list[0] ? `${list[0].owner}/${list[0].name}` : ''));
      })
      .catch(() => { if (!cancelled) setProjects([]); });
    return () => { cancelled = true; };
  }, [slug]);

  async function attach() {
    const [owner, repo] = target.split('/');
    if (!owner || !repo) { setBindError('Pick a project'); return; }
    setBinding(true); setBindError(null);
    try {
      const res = await apiFetch<{ spec_url?: string }>(
        `/workspaces/${slug}/documents/${docId}/route`,
        { method: 'POST', body: JSON.stringify({ owner, repo }) });
      router.push(res.spec_url || `/${owner}/${repo}/docs/${docId}`);
    } catch (e: any) {
      setBindError(e?.message || 'Could not attach to that project');
      setBinding(false);
    }
  }

  // Same one-line header as an item opened on the Specs page: explorer toggle + kind icon + title.
  const headerRow = (
    <div className="flex items-center gap-2 px-3 py-0">
      <IconTooltip label={explorerOpen ? 'Hide explorer' : 'Show explorer'}>
        <Button
          variant="ghost" size="sm" className="h-8 w-8 shrink-0 p-0"
          onClick={onToggleExplorer}
          aria-label={explorerOpen ? 'Hide explorer' : 'Show explorer'}
        >
          {explorerOpen ? <PanelLeftClose className="h-4 w-4" /> : <PanelLeftOpen className="h-4 w-4" />}
        </Button>
      </IconTooltip>
      <h2 className="flex min-w-0 flex-1 items-center gap-2 text-base font-semibold">
        <KindIcon kind={doc?.artifact_kind} className="h-4 w-4 shrink-0 text-primary" />
        <span className="truncate" title={doc?.title}>{doc ? doc.title || 'Untitled spec' : loading ? 'Loading…' : 'Document'}</span>
      </h2>
    </div>
  );

  // Project docs get the same in-place view as the project's Specs page (atlas #449 parity):
  // References · Share · More, the Spec Agent toggle, panels as dialogs, Review / readiness.
  if (doc?.owner && doc?.repo) {
    return (
      <DocWorkspace
        key={docId}
        owner={doc.owner}
        repo={doc.repo}
        docId={docId}
        inlineHeader
        panelDialogs
        compactMeta
        agentDefaultOpen={false}
        agentStorageKey="spec-agent-open-specs-page"
        header={
          <DocHeaderRow
            owner={doc.owner}
            repo={doc.repo}
            docId={docId}
            variant="title"
            className="px-3 py-0"
            explorerOpen={explorerOpen}
            onToggleExplorer={onToggleExplorer}
          />
        }
      />
    );
  }

  const shell = (actions: React.ReactNode, body: React.ReactNode) => (
    <div className="flex min-w-0 flex-1 flex-col overflow-hidden">
      <div className="shrink-0 border-b">
        <div className="flex items-center gap-2 py-1.5 pr-3">
          <div className="min-w-0 flex-1">{headerRow}</div>
          {actions}
        </div>
      </div>
      <div className="flex-1 overflow-y-auto">{body}</div>
    </div>
  );

  if (loading) {
    return shell(null, (
      <div className="flex items-center justify-center gap-2 py-16 text-sm text-muted-foreground">
        <Loader2 className="h-4 w-4 animate-spin" /> Loading…
      </div>
    ));
  }
  if (error || !doc) {
    return shell(null, (
      <div className="m-5 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-6 text-sm text-destructive">
        {error || 'Could not load this spec'}
      </div>
    ));
  }

  // Repo-less specs stay on the minimal reader + "Attach to a project" (repo-keyed actions can't run
  // without a project). Spec-writer / workspace drafts store MARKDOWN in content_text (content_html is empty), so render
  // the markdown with prose styling; fall back to stored HTML for docs that only have that.
  const md = doc.current_revision?.content_text?.trim();
  const html = doc.current_revision?.content_html?.trim();
  const readiness = doc.readiness ? (READINESS_LABEL[doc.readiness] ?? doc.readiness) : null;
  // Repo-less typed artifacts are read-only here (revisions are repo-scoped); attach to a project to edit.
  const visualKind = ARTIFACT_EDITORS_ENABLED && isVisualKind(doc.artifact_kind) ? doc.artifact_kind : null;

  // Open this spec in the Builder to refine it via chat (atlas #446) — an icon on the header row.
  const actions = !visualKind ? (
    <IconTooltip label="Open in Builder">
      <Button asChild variant="ghost" size="sm" className="h-8 w-8 shrink-0 p-0">
        <Link href={`/builder?ws=${slug}&doc=${docId}`} aria-label="Open in Builder"><Wand2 className="h-4 w-4" /></Link>
      </Button>
    </IconTooltip>
  ) : null;

  return shell(actions, (
    <div className="max-w-3xl px-5 py-5">
      <div className="mb-4 flex flex-wrap items-center gap-2">
        <h1 className="text-2xl font-semibold tracking-tight">{doc.title || 'Untitled spec'}</h1>
        {readiness && <Badge variant="secondary">{readiness}</Badge>}
        {doc.is_locked && <Badge variant="outline" className="gap-1"><Lock className="h-3 w-3" /> Locked</Badge>}
        {visualKind && <Badge variant="outline" className="gap-1"><KindIcon kind={visualKind} className="h-3 w-3" /> {kindLabel(visualKind)}</Badge>}
      </div>
      {visualKind ? (
        <div className="h-[560px] overflow-hidden rounded-lg border">
          <ArtifactViewer kind={visualKind} contentJson={doc.current_revision?.content_json} />
        </div>
      ) : md ? (
        <article className="prose prose-sm max-w-none dark:prose-invert">
          <ReactMarkdown remarkPlugins={[remarkGfm]} components={ARTIFACT_EDITORS_ENABLED ? mermaidMarkdownComponents : undefined}>{md}</ReactMarkdown>
        </article>
      ) : html ? (
        <article className="prose prose-sm max-w-none dark:prose-invert" dangerouslySetInnerHTML={{ __html: html }} />
      ) : (
        <p className="py-12 text-sm text-muted-foreground">
          This spec has no content yet. It’s still being drafted — check back once the run completes.
        </p>
      )}

      {!doc.repository_id && (
        <div className="mt-8 rounded-lg border bg-muted/30 p-4">
          <div className="flex items-center gap-2 text-sm font-medium">
            <FolderInput className="h-4 w-4 text-muted-foreground" /> Attach to a project
          </div>
          <p className="mt-1 text-xs text-muted-foreground">
            {visualKind
              ? 'This artifact has no project yet. Attach it to a project to edit it and keep version history.'
              : 'This spec has no project yet. Attach it to a project to edit, refine, and break it into work — it then appears on that project’s Spec Board.'}
          </p>
          {projects.length === 0 ? (
            <p className="mt-3 text-xs text-muted-foreground">No projects in this workspace yet.</p>
          ) : (
            <div className="mt-3 flex flex-wrap items-center gap-2">
              <select value={target} onChange={(e) => setTarget(e.target.value)} disabled={binding}
                      className="h-9 rounded-md border bg-background px-2 text-sm">
                {projects.map((p) => {
                  const key = `${p.owner}/${p.name}`;
                  return <option key={p.id} value={key}>{key}</option>;
                })}
              </select>
              <Button size="sm" onClick={attach} disabled={binding} className="gap-1.5">
                {binding && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
                Attach + open editor
              </Button>
            </div>
          )}
          {bindError && <p className="mt-2 text-xs text-destructive">{bindError}</p>}
        </div>
      )}
    </div>
  ));
}
