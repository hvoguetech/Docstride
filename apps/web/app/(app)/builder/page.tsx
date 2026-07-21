'use client';

/**
 * Builder — a top-level, Lovable-style workspace that composes primitives we already own into
 * one surface: a Sessions rail (left), the streamed Spec Studio chat + decisions (middle), and a
 * tabbed artifact canvas (right: Plan / Design / Test Report / Desktop). It is a new *view* over
 * existing entities (documents, clarifying questions, runs, artifacts, preview) — a spec born
 * here appears on the Spec Board unchanged. Phase 1: the shell + the proven chat; the right-pane
 * tabs are functional navigators into each project's Plan/Runs/Preview and deepen in later phases.
 */

import { useEffect, useState } from 'react';
import Link from 'next/link';
import { apiFetch } from '@/lib/use-api';
import { cn } from '@/lib/utils';
import { SpecStudioChat } from '../dashboard/spec-studio-chat';
import { BuilderResume } from './builder-resume';
import { BuilderDecisions } from './builder-decisions';
import { BuilderRuns } from './builder-runs';
import { SpecQuestionsPanel } from '../[owner]/[repo]/docs/[docId]/spec-questions-panel';
import { AttachRepo } from '@/components/builder/attach-repo';
import { ProjectActionsMenu } from '@/components/members/project-actions-menu';
import { Tabs, TabsList, TabsTrigger, TabsContent } from '@/components/ui/tabs';
import { Button } from '@/components/ui/button';
import {
  Sparkles, Plus, LayoutGrid, PenTool, ClipboardCheck, Monitor, Activity, ArrowRight, ScrollText, Github,
} from 'lucide-react';

interface Repo {
  id?: string;
  name: string;
  workspace_id?: string | null;
  owner?: { username: string } | null;
}
interface ReposResponse {
  repositories: Repo[];
}

export default function BuilderPage() {
  const [repos, setRepos] = useState<Repo[]>([]);
  const [activeRepo, setActiveRepo] = useState<string>(''); // "owner/name"
  const [loading, setLoading] = useState(true);
  // workspace_id → slug, so a project row can offer member actions scoped to its workspace.
  const [wsSlugById, setWsSlugById] = useState<Map<string, string>>(new Map());
  // The Builder's single "active spec" — set by a completed generate/upload OR by picking a spec
  // in the Plan tab. The middle questions, the Plan tab, and the Decisions tab all track it.
  const [activeDoc, setActiveDoc] = useState<{ owner: string; repo: string; docId: string } | null>(null);
  // Right-pane tab focus + the chat-side "attach a repo" front door.
  const [activeTab, setActiveTab] = useState('plan');
  const [attachGithub, setAttachGithub] = useState('');

  // A finished generation focuses its project + spec so every pane lines up on it.
  const onSpecCreated = (info: { owner: string; repo: string; docId: string }) => {
    setActiveDoc(info);
    setActiveRepo(`${info.owner}/${info.repo}`);
  };

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const res = await apiFetch<ReposResponse>('/repos');
        const list = Array.isArray(res?.repositories) ? res.repositories : [];
        if (!cancelled) {
          setRepos(list);
          const first = list.find((r) => r.owner?.username);
          if (first) setActiveRepo(`${first.owner!.username}/${first.name}`);
        }
        // Resolve workspace slugs (best-effort; member actions just hide without them).
        try {
          const ws = await apiFetch<{ workspaces: { id: string; slug: string }[] }>('/workspaces');
          if (!cancelled) setWsSlugById(new Map((ws?.workspaces ?? []).map((w) => [w.id, w.slug])));
        } catch { /* member actions degrade gracefully */ }
      } catch {
        /* left rail simply shows the empty state */
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, []);

  const usable = repos.filter((r) => r.owner?.username);
  const [owner, repo] = activeRepo.split('/');
  const repoBase = owner && repo ? `/${owner}/${repo}` : null;
  // The active spec's id when it belongs to the currently-focused project (drives Plan + Decisions).
  const activeDocId =
    activeDoc && activeDoc.owner === owner && activeDoc.repo === repo ? activeDoc.docId : '';

  return (
    <div className="flex h-[calc(100vh-4rem)] overflow-hidden border-t bg-background">
      {/* ── Left: Sessions rail ─────────────────────────────────────────────── */}
      <aside className="hidden w-64 shrink-0 flex-col border-r bg-muted/20 md:flex">
        <div className="flex items-center gap-1.5 border-b px-3 py-3 text-sm font-semibold">
          <Sparkles className="h-4 w-4 text-primary" /> Builder
        </div>
        <div className="p-2">
          <Button size="sm" variant="secondary" className="w-full justify-start gap-2">
            <Plus className="h-4 w-4" /> New session
          </Button>
        </div>
        <div className="px-3 pb-1 pt-2 text-[11px] font-medium uppercase tracking-wide text-muted-foreground">
          Projects
        </div>
        <div className="flex-1 space-y-0.5 overflow-y-auto px-2 pb-3">
          {usable.map((r) => {
            const key = `${r.owner!.username}/${r.name}`;
            return (
              <div
                key={key}
                className={cn(
                  'group flex items-center rounded-md pr-1 hover:bg-muted',
                  activeRepo === key && 'bg-muted',
                )}
              >
                <button
                  onClick={() => setActiveRepo(key)}
                  className={cn(
                    'min-w-0 flex-1 truncate rounded-md px-2 py-1.5 text-left text-sm',
                    activeRepo === key && 'font-medium',
                  )}
                  title={key}
                >
                  {r.name}
                </button>
                <ProjectActionsMenu
                  owner={r.owner!.username}
                  repo={r.name}
                  repoId={r.id}
                  workspaceSlug={r.workspace_id ? wsSlugById.get(r.workspace_id) : undefined}
                  // Always visible (subtle) so the affordance is discoverable — including on touch,
                  // where hover-reveal never fires; brightens on hover / when open.
                  className="opacity-60 hover:opacity-100 data-[state=open]:opacity-100"
                />
              </div>
            );
          })}
          {!loading && usable.length === 0 && (
            <p className="px-2 py-4 text-xs text-muted-foreground">
              No projects yet — generate a spec on the right to start one.
            </p>
          )}
        </div>
      </aside>

      {/* ── Middle: chat + decisions ────────────────────────────────────────── */}
      <div className="flex min-w-0 flex-1 flex-col overflow-hidden border-r">
        <div className="flex-1 space-y-4 overflow-y-auto p-4">
          <SpecStudioChat
            repos={repos}
            onSpecCreated={onSpecCreated}
            activeRepo={owner && repo ? activeRepo : undefined}
            onAttachRepo={(text) => { setAttachGithub(text.trim()); setActiveTab('attach'); }}
            onSpecSelected={(docId) => { if (owner && repo) { setActiveDoc({ owner, repo, docId }); setActiveTab('plan'); } }}
          />
          {/* Open clarifying questions as answerable cards (answer → Refine). Live dialogue lives
              here in the conversation; the resolved record is the right-pane Decisions tab. */}
          {activeDoc && (
            <SpecQuestionsPanel
              owner={activeDoc.owner}
              repo={activeDoc.repo}
              docId={activeDoc.docId}
            />
          )}
        </div>
      </div>

      {/* ── Right: artifact canvas ──────────────────────────────────────────── */}
      <div className="hidden w-[42%] max-w-[720px] shrink-0 flex-col overflow-hidden lg:flex">
        <Tabs value={activeTab} onValueChange={setActiveTab} className="flex h-full flex-col">
          <TabsList className="m-2 self-start">
            <TabsTrigger value="plan" className="gap-1.5">
              <LayoutGrid className="h-3.5 w-3.5" /> Plan
            </TabsTrigger>
            <TabsTrigger value="decisions" className="gap-1.5">
              <ScrollText className="h-3.5 w-3.5" /> Decisions
            </TabsTrigger>
            <TabsTrigger value="runs" className="gap-1.5">
              <Activity className="h-3.5 w-3.5" /> Runs
            </TabsTrigger>
            <TabsTrigger value="attach" className="gap-1.5">
              <Github className="h-3.5 w-3.5" /> Attach repo
            </TabsTrigger>
            <TabsTrigger value="design" className="gap-1.5">
              <PenTool className="h-3.5 w-3.5" /> Design
            </TabsTrigger>
            <TabsTrigger value="test" className="gap-1.5">
              <ClipboardCheck className="h-3.5 w-3.5" /> Test Report
            </TabsTrigger>
            <TabsTrigger value="desktop" className="gap-1.5">
              <Monitor className="h-3.5 w-3.5" /> Desktop
            </TabsTrigger>
          </TabsList>

          <div className="flex-1 overflow-y-auto p-4">
            <TabsContent value="plan" className="mt-0">
              {owner && repo ? (
                <BuilderResume
                  owner={owner}
                  repo={repo}
                  docId={activeDocId}
                  onSelectSpec={(id) => setActiveDoc(id ? { owner, repo, docId: id } : null)}
                />
              ) : (
                <CanvasPane
                  title="Plan"
                  blurb="Select a project on the left to resume one of its specs — see its plan, approval state, and build it. Or generate a new spec in the chat."
                  links={[]}
                />
              )}
            </TabsContent>

            <TabsContent value="decisions" className="mt-0">
              <BuilderDecisions owner={owner} repo={repo} docId={activeDocId || null} />
            </TabsContent>

            <TabsContent value="runs" className="mt-0">
              <BuilderRuns owner={owner} repo={repo} docId={activeDocId || undefined} />
            </TabsContent>

            <TabsContent value="attach" className="mt-0">
              {owner && repo ? (
                <AttachRepo owner={owner} repo={repo} initialGithub={attachGithub} />
              ) : (
                <CanvasPane
                  title="Attach a repo"
                  blurb="Select a project on the left, then attach an existing GitHub repo — pick an installed one or paste a URL — to scan it, preview it live, and open a PR."
                  links={[]}
                />
              )}
            </TabsContent>

            <TabsContent value="design" className="mt-0">
              <CanvasPane
                title="Design"
                blurb="Design artifacts and mockups for the active spec will render here (Figma integration is a later phase)."
                links={[]}
              />
            </TabsContent>

            <TabsContent value="test" className="mt-0">
              <CanvasPane
                title="Test Report"
                blurb="The coding agent's end-to-end test report artifact — with the Verified badge once a human attests. (The live run list is now in the Runs tab.)"
                links={[]}
              />
            </TabsContent>

            <TabsContent value="desktop" className="mt-0">
              <CanvasPane
                title="Desktop"
                blurb="A live preview of the built app runs here (the preview environment). Open the project's preview to see it."
                links={repoBase ? [{ href: `${repoBase}/preview`, label: 'Preview', icon: Monitor }] : []}
              />
            </TabsContent>
          </div>
        </Tabs>
      </div>
    </div>
  );
}

function CanvasPane({
  title,
  blurb,
  links,
}: {
  title: string;
  blurb: string;
  links: { href: string; label: string; icon: React.ComponentType<{ className?: string }> }[];
}) {
  return (
    <div className="rounded-lg border border-dashed p-6 text-sm">
      <div className="mb-1 font-semibold">{title}</div>
      <p className="mb-4 text-muted-foreground">{blurb}</p>
      {links.length > 0 ? (
        <div className="flex flex-wrap gap-2">
          {links.map((l) => (
            <Link
              key={l.href}
              href={l.href}
              className="inline-flex items-center gap-1.5 rounded-md border px-2.5 py-1.5 text-xs font-medium hover:bg-muted"
            >
              <l.icon className="h-3.5 w-3.5" /> {l.label}
              <ArrowRight className="h-3 w-3 opacity-60" />
            </Link>
          ))}
        </div>
      ) : (
        <p className="text-xs text-muted-foreground">Select a project on the left to open its artifacts.</p>
      )}
    </div>
  );
}
