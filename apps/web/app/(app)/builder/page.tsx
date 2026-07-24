'use client';

/**
 * Builder — a top-level, intent-first workspace: describe an idea in the chat and it becomes a
 * spec, plan, and preview in one surface. Layout: a top context bar (a lightweight project
 * switcher for *context* + spec status + Open-spec), the streamed Spec Studio chat with a sticky
 * composer + clarifying questions (middle), and a tabbed artifact canvas (right: Spec / Plan /
 * Context / Runs / Decisions / Preview, with Attach-repo / Design / Test Report under "More").
 * Project *management* (browse, create, invite, settings) lives at /projects — the Builder only
 * switches which project is active. A spec born here appears on the Spec Board unchanged.
 *
 * The whole surface is wrapped in `.builder-scope`, which re-tints the semantic tokens to a warm
 * copper/terracotta accent (see globals.css) — scoped so the rest of the app stays neutral.
 */

import { useEffect, useState } from 'react';
import Link from 'next/link';
import { apiFetch } from '@/lib/use-api';
import { cn } from '@/lib/utils';
import { SpecStudioChat } from '../dashboard/spec-studio-chat';
import { BuilderResume } from './builder-resume';
import { BuilderDecisions } from './builder-decisions';
import { BuilderRuns } from './builder-runs';
import { BuilderContext } from './builder-context';
import { BuilderSpec } from './builder-spec';
import { SpecQuestionsPanel } from '../[owner]/[repo]/docs/[docId]/spec-questions-panel';
import { AttachRepo } from '@/components/builder/attach-repo';
import { Tabs, TabsContent } from '@/components/ui/tabs';
import { Button } from '@/components/ui/button';
import {
  DropdownMenu, DropdownMenuTrigger, DropdownMenuContent, DropdownMenuItem, DropdownMenuSeparator,
} from '@/components/ui/dropdown-menu';
import {
  Sparkles, Plus, LayoutGrid, PenTool, ClipboardCheck, Monitor, Activity, ArrowRight,
  ScrollText, Github, FolderOpen, ChevronDown, ExternalLink, Network, FileText,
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
interface SpecOverview {
  id: string;
  title: string;
  readiness: string; // draft | in_review | agent_ready
}

type Tone = 'neutral' | 'copper' | 'amber' | 'green';

const TONE_CLS: Record<Tone, string> = {
  neutral: 'bg-muted text-muted-foreground',
  copper: 'bg-[hsl(var(--copper-soft))] text-[hsl(var(--copper))] ring-1 ring-inset ring-[hsl(var(--copper-border))]',
  amber: 'bg-amber-100 text-amber-800 dark:bg-amber-950/50 dark:text-amber-200',
  green: 'bg-emerald-100 text-emerald-800 dark:bg-emerald-950/50 dark:text-emerald-200',
};

// Primary tabs (always visible) + the secondary set tucked under a "More" menu.
const PRIMARY_TABS = [
  { v: 'spec', label: 'Spec', icon: FileText },
  { v: 'plan', label: 'Plan', icon: LayoutGrid },
  { v: 'context', label: 'Context', icon: Network },
  { v: 'runs', label: 'Runs', icon: Activity },
  { v: 'decisions', label: 'Decisions', icon: ScrollText },
  { v: 'preview', label: 'Preview', icon: Monitor },
] as const;
const MORE_TABS = [
  { v: 'attach', label: 'Attach repo', icon: Github },
  { v: 'design', label: 'Design', icon: PenTool },
  { v: 'test', label: 'Test Report', icon: ClipboardCheck },
] as const;

export default function BuilderPage() {
  const [repos, setRepos] = useState<Repo[]>([]);
  const [activeRepo, setActiveRepo] = useState<string>(''); // "owner/name"
  // The Builder's single "active spec" — set by a completed generate/upload OR by picking a spec
  // in the Plan tab. The middle questions, the Plan tab, and the Decisions tab all track it.
  const [activeDoc, setActiveDoc] = useState<{ owner: string; repo: string; docId: string } | null>(null);
  // Right-pane tab focus + the chat-side "attach a repo" front door.
  const [activeTab, setActiveTab] = useState('plan');
  const [attachGithub, setAttachGithub] = useState('');
  // Specs of the active project — powers the top-bar spec chip + status pill.
  const [specs, setSpecs] = useState<SpecOverview[]>([]);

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
      } catch {
        /* the switcher simply stays empty */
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

  // Pull the active project's specs so the top bar can name + status the active spec.
  useEffect(() => {
    if (!owner || !repo) { setSpecs([]); return; }
    let cancelled = false;
    apiFetch<SpecOverview[]>(`/repos/${owner}/${repo}/documents/specs-overview`)
      .then((rows) => { if (!cancelled) setSpecs(Array.isArray(rows) ? rows : []); })
      .catch(() => { if (!cancelled) setSpecs([]); });
    return () => { cancelled = true; };
  }, [owner, repo]);

  const activeSpec = specs.find((s) => s.id === activeDocId) || null;
  const status: { label: string; tone: Tone } = !activeDocId
    ? { label: 'New project', tone: 'neutral' }
    : activeSpec?.readiness === 'agent_ready'
      ? { label: 'Approved', tone: 'green' }
      : activeSpec?.readiness === 'in_review'
        ? { label: 'In review', tone: 'amber' }
        : { label: activeSpec ? 'Draft' : 'Active spec', tone: 'copper' };

  const moreActive = MORE_TABS.find((t) => t.v === activeTab) || null;

  return (
    <div className="builder-scope flex h-[calc(100vh-4rem)] flex-col overflow-hidden bg-background">
      {/* ── Top: context bar ────────────────────────────────────────────────── */}
      <header className="flex h-14 shrink-0 items-center gap-3 border-b bg-gradient-to-r from-[hsl(var(--copper-soft))] via-background to-background px-4">
        <div className="flex items-center gap-2">
          <span className="flex h-7 w-7 items-center justify-center rounded-lg bg-gradient-to-br from-[hsl(var(--copper))] to-[hsl(var(--terracotta))] text-white shadow-sm">
            <Sparkles className="h-4 w-4" />
          </span>
          <span className="bg-gradient-to-r from-[hsl(var(--copper))] to-[hsl(var(--terracotta))] bg-clip-text text-base font-semibold text-transparent">
            Builder
          </span>
        </div>

        {/* Project switcher */}
        {usable.length > 0 && (
          <>
            <span className="text-muted-foreground/40">/</span>
            <DropdownMenu>
              <DropdownMenuTrigger asChild>
                <button className="inline-flex items-center gap-1.5 rounded-lg px-2 py-1 text-sm font-medium hover:bg-accent hover:text-accent-foreground">
                  {repo || 'Select project'}
                  <ChevronDown className="h-3.5 w-3.5 opacity-60" />
                </button>
              </DropdownMenuTrigger>
              <DropdownMenuContent align="start" className="max-h-72 overflow-y-auto">
                {usable.map((r) => {
                  const key = `${r.owner!.username}/${r.name}`;
                  return (
                    <DropdownMenuItem key={key} onClick={() => setActiveRepo(key)} className="gap-2">
                      <span className={cn('h-1.5 w-1.5 rounded-full', activeRepo === key ? 'bg-[hsl(var(--copper))]' : 'bg-transparent')} />
                      {key}
                    </DropdownMenuItem>
                  );
                })}
                <DropdownMenuSeparator />
                <DropdownMenuItem asChild className="gap-2 text-muted-foreground">
                  <Link href="/projects"><FolderOpen className="h-4 w-4" /> All projects</Link>
                </DropdownMenuItem>
                <DropdownMenuItem asChild className="gap-2 text-muted-foreground">
                  <Link href="/repositories/new"><Plus className="h-4 w-4" /> New project</Link>
                </DropdownMenuItem>
              </DropdownMenuContent>
            </DropdownMenu>
          </>
        )}

        {/* Active spec chip */}
        {activeSpec && (
          <span className="hidden max-w-[240px] items-center gap-1.5 truncate rounded-md bg-muted px-2 py-1 text-xs text-muted-foreground sm:inline-flex">
            <ScrollText className="h-3 w-3 shrink-0" />
            <span className="truncate">{activeSpec.title || 'Untitled spec'}</span>
          </span>
        )}

        {/* Status + Open spec */}
        <div className="ml-auto flex items-center gap-2">
          <span className={cn('inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-xs font-medium', TONE_CLS[status.tone])}>
            <span className="h-1.5 w-1.5 rounded-full bg-current opacity-70" />
            {status.label}
          </span>
          {activeDocId && repoBase && (
            <Button asChild size="sm" variant="outline" className="h-8 gap-1.5">
              <Link href={`${repoBase}/docs/${activeDocId}`}>
                Open spec <ExternalLink className="h-3.5 w-3.5" />
              </Link>
            </Button>
          )}
        </div>
      </header>

      {/* ── Panes ───────────────────────────────────────────────────────────── */}
      <div className="flex min-h-0 flex-1 overflow-hidden">
        {/* Middle: chat (sticky composer) + clarifying questions */}
        <div className="flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden border-r">
          <SpecStudioChat
            layout="panel"
            repos={repos}
            onSpecCreated={onSpecCreated}
            activeRepo={owner && repo ? activeRepo : undefined}
            onAttachRepo={(text) => { setAttachGithub(text.trim()); setActiveTab('attach'); }}
            onSpecSelected={(docId) => { if (owner && repo) { setActiveDoc({ owner, repo, docId }); setActiveTab('plan'); } }}
          >
            {/* Open clarifying questions as answerable cards (answer → Refine). Live dialogue lives
                here in the conversation; the resolved record is the right-pane Decisions tab. */}
            {activeDoc && (
              <SpecQuestionsPanel owner={activeDoc.owner} repo={activeDoc.repo} docId={activeDoc.docId} />
            )}
          </SpecStudioChat>
        </div>

        {/* Right: artifact canvas */}
        <div className="hidden w-[42%] max-w-[720px] shrink-0 flex-col overflow-hidden lg:flex">
          <Tabs value={activeTab} onValueChange={setActiveTab} className="flex h-full flex-col">
            <div className="flex items-center gap-1 border-b px-2 py-2">
              {PRIMARY_TABS.map((t) => (
                <TabPill key={t.v} active={activeTab === t.v} onClick={() => setActiveTab(t.v)} icon={t.icon}>
                  {t.label}
                </TabPill>
              ))}
              <DropdownMenu>
                <DropdownMenuTrigger asChild>
                  <button
                    className={cn(
                      'ml-auto inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1.5 text-xs font-medium transition-colors',
                      moreActive
                        ? 'bg-[hsl(var(--copper))] text-white shadow-sm'
                        : 'text-muted-foreground hover:bg-accent hover:text-accent-foreground',
                    )}
                  >
                    {moreActive ? <moreActive.icon className="h-3.5 w-3.5" /> : null}
                    {moreActive ? moreActive.label : 'More'}
                    <ChevronDown className="h-3.5 w-3.5 opacity-70" />
                  </button>
                </DropdownMenuTrigger>
                <DropdownMenuContent align="end">
                  {MORE_TABS.map((t) => (
                    <DropdownMenuItem key={t.v} onClick={() => setActiveTab(t.v)} className="gap-2">
                      <t.icon className="h-4 w-4" /> {t.label}
                    </DropdownMenuItem>
                  ))}
                </DropdownMenuContent>
              </DropdownMenu>
            </div>

            <div className="min-h-0 flex-1 overflow-y-auto p-4">
              <TabsContent value="spec" className="mt-0">
                {owner && repo ? (
                  <BuilderSpec owner={owner} repo={repo} docId={activeDocId || undefined} />
                ) : (
                  <EmptyState icon={FileText} title="Spec" blurb="Generate or pick a spec to read it here." />
                )}
              </TabsContent>

              <TabsContent value="plan" className="mt-0">
                {owner && repo ? (
                  <BuilderResume
                    owner={owner}
                    repo={repo}
                    docId={activeDocId}
                    onSelectSpec={(id) => setActiveDoc(id ? { owner, repo, docId: id } : null)}
                  />
                ) : (
                  <EmptyState
                    icon={LayoutGrid}
                    title="Start from an idea"
                    blurb="Describe what you want to build in the chat to draft a spec — no project needed. Attach or pick a project on the left for a code-grounded spec, or to resume one of its specs."
                  />
                )}
              </TabsContent>

              <TabsContent value="context" className="mt-0">
                {owner && repo ? (
                  <BuilderContext owner={owner} repo={repo} docId={activeDocId || undefined} />
                ) : (
                  <EmptyState icon={Network} title="Context" blurb="Once a spec is active — draft one in the chat, or pick a project's spec — its related docs, issues, graph, and a grounded Ask appear here." />
                )}
              </TabsContent>

              <TabsContent value="runs" className="mt-0">
                <BuilderRuns owner={owner} repo={repo} docId={activeDocId || undefined} />
              </TabsContent>

              <TabsContent value="decisions" className="mt-0">
                <BuilderDecisions owner={owner} repo={repo} docId={activeDocId || null} />
              </TabsContent>

              <TabsContent value="preview" className="mt-0">
                <EmptyState
                  icon={Monitor}
                  title="Live preview"
                  blurb="A live preview of the built app runs here (the preview environment)."
                  links={repoBase ? [{ href: `${repoBase}/preview`, label: 'Open preview', icon: Monitor }] : []}
                />
              </TabsContent>

              <TabsContent value="attach" className="mt-0">
                {owner && repo ? (
                  <AttachRepo owner={owner} repo={repo} initialGithub={attachGithub} />
                ) : (
                  <EmptyState
                    icon={Github}
                    title="Attach a repo"
                    blurb="Attaching a codebase is optional — it grounds a spec in real code. Pick or create a project on the left, then attach an existing GitHub repo (installed or by URL) to scan it, preview it live, and open a PR."
                  />
                )}
              </TabsContent>

              <TabsContent value="design" className="mt-0">
                <EmptyState
                  icon={PenTool}
                  title="Design"
                  blurb="Design artifacts and mockups for the active spec will render here (Figma integration is a later phase)."
                />
              </TabsContent>

              <TabsContent value="test" className="mt-0">
                <EmptyState
                  icon={ClipboardCheck}
                  title="Test Report"
                  blurb="The coding agent's end-to-end test report artifact — with the Verified badge once a human attests. (The live run list is in the Runs tab.)"
                />
              </TabsContent>
            </div>
          </Tabs>
        </div>
      </div>
    </div>
  );
}

function TabPill({
  active,
  onClick,
  icon: Icon,
  children,
}: {
  active: boolean;
  onClick: () => void;
  icon: React.ComponentType<{ className?: string }>;
  children: React.ReactNode;
}) {
  return (
    <button
      onClick={onClick}
      className={cn(
        'inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1.5 text-xs font-medium transition-colors',
        active
          ? 'bg-[hsl(var(--copper))] text-white shadow-sm'
          : 'text-muted-foreground hover:bg-accent hover:text-accent-foreground',
      )}
    >
      <Icon className="h-3.5 w-3.5" /> {children}
    </button>
  );
}

function EmptyState({
  icon: Icon,
  title,
  blurb,
  links = [],
}: {
  icon: React.ComponentType<{ className?: string }>;
  title: string;
  blurb: string;
  links?: { href: string; label: string; icon: React.ComponentType<{ className?: string }> }[];
}) {
  return (
    <div className="flex flex-col items-center justify-center rounded-2xl border border-dashed border-[hsl(var(--copper-border))] bg-[hsl(var(--copper-soft))]/40 px-6 py-12 text-center">
      <div className="mb-3 flex h-12 w-12 items-center justify-center rounded-2xl bg-background text-[hsl(var(--copper))] shadow-sm">
        <Icon className="h-6 w-6" />
      </div>
      <div className="text-sm font-semibold">{title}</div>
      <p className="mt-1 max-w-xs text-xs text-muted-foreground">{blurb}</p>
      {links.length > 0 && (
        <div className="mt-4 flex flex-wrap justify-center gap-2">
          {links.map((l) => (
            <Link
              key={l.href}
              href={l.href}
              className="inline-flex items-center gap-1.5 rounded-md border border-[hsl(var(--copper-border))] bg-background px-2.5 py-1.5 text-xs font-medium text-[hsl(var(--copper))] hover:bg-[hsl(var(--copper-soft))]"
            >
              <l.icon className="h-3.5 w-3.5" /> {l.label}
              <ArrowRight className="h-3 w-3 opacity-60" />
            </Link>
          ))}
        </div>
      )}
    </div>
  );
}
