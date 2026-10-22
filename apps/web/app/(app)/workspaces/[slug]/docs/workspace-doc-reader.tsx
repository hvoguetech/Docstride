'use client';

/**
 * Right-pane spec reader for the workspace Documents master-detail (atlas #445). Fetches
 * GET /workspaces/{slug}/documents/{docId} and renders the current revision's HTML read-only, plus
 * the "attach to a project" action for repo-less specs. Rendered in place by WorkspaceDocsExplorer —
 * selecting a doc in the tree swaps this pane without a URL change.
 */

import { useEffect, useState } from 'react';
import { useRouter } from 'next/navigation';
import Link from 'next/link';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import { apiFetch } from '@/lib/use-api';
import { Button } from '@/components/ui/button';
import { Badge } from '@/components/ui/badge';
import { Loader2, Lock, FolderInput, PenLine } from 'lucide-react';
import { RepoDocSurface } from '@/app/(app)/[owner]/[repo]/docs/[docId]/repo-doc-surface';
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

export function WorkspaceDocReader({ slug, docId }: { slug: string; docId: string }) {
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

  if (loading) {
    return (
      <div className="flex items-center gap-2 py-16 text-sm text-muted-foreground">
        <Loader2 className="h-4 w-4 animate-spin" /> Loading spec…
      </div>
    );
  }
  if (error) {
    return <div className="rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-6 text-sm text-destructive">{error}</div>;
  }
  if (!doc) return null;

  // Repo-bound docs get FULL project-board parity by reusing the repo doc surface (atlas #449):
  // References · Share · More{Plan/Coverage/Release/Transfer} + the editor's Review/readiness, ⋯ menu
  // (Sections · Info · Version history · Lock · Promote), and Comments — all scoped to owner/repo.
  if (doc.owner && doc.repo) {
    return (
      <div className="h-full">
        <RepoDocSurface owner={doc.owner} repo={doc.repo} docId={docId} />
      </div>
    );
  }

  // Repo-less specs stay on the minimal reader + "Attach to a project" (repo-keyed actions can't run
  // without a project). Spec-writer / workspace drafts store MARKDOWN in content_text (content_html is empty), so render
  // the markdown with prose styling; fall back to stored HTML for docs that only have that.
  const md = doc.current_revision?.content_text?.trim();
  const html = doc.current_revision?.content_html?.trim();
  const readiness = doc.readiness ? (READINESS_LABEL[doc.readiness] ?? doc.readiness) : null;
  // Repo-less typed artifacts are read-only here (revisions are repo-scoped); attach to a project to edit.
  const visualKind = ARTIFACT_EDITORS_ENABLED && isVisualKind(doc.artifact_kind) ? doc.artifact_kind : null;

  return (
    <div className="max-w-3xl">
      <div className="mb-4 flex flex-wrap items-center gap-2">
        <h1 className="text-2xl font-semibold tracking-tight">{doc.title || 'Untitled spec'}</h1>
        {readiness && <Badge variant="secondary">{readiness}</Badge>}
        {doc.is_locked && <Badge variant="outline" className="gap-1"><Lock className="h-3 w-3" /> Locked</Badge>}
        {visualKind && <Badge variant="outline" className="gap-1"><KindIcon kind={visualKind} className="h-3 w-3" /> {kindLabel(visualKind)}</Badge>}
        {/* Open this spec in the Builder to refine it via chat (atlas #446). */}
        {!visualKind && <Button asChild size="sm" variant="outline" className="ml-auto h-8 gap-1.5">
          <Link href={`/builder?ws=${slug}&doc=${docId}`}><PenLine className="h-3.5 w-3.5" /> Open in Builder</Link>
        </Button>}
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
  );
}
