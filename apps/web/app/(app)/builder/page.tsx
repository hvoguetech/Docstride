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

import { useCallback, useEffect, useState } from 'react';
import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { apiFetch } from '@/lib/use-api';
import { useCurrentUser } from '@/lib/use-current-user';
import { cn } from '@/lib/utils';
import { SpecStudioChat } from '../dashboard/spec-studio-chat';
import { BuilderResume } from './builder-resume';
import { BuilderDecisions } from './builder-decisions';
import { BuilderRuns } from './builder-runs';
import { BuilderContext } from './builder-context';
import { BuilderSpec } from './builder-spec';
import { SpecActions } from './spec-actions';
import { SpecQuestionsPanel } from '../[owner]/[repo]/docs/[docId]/spec-questions-panel';
import { ImportRepoDialog } from '@/components/builder/import-repo-dialog';
import { Tabs, TabsContent } from '@/components/ui/tabs';
import { Button } from '@/components/ui/button';
import {
  DropdownMenu, DropdownMenuTrigger, DropdownMenuContent, DropdownMenuItem,
  DropdownMenuLabel, DropdownMenuSub, DropdownMenuSubTrigger, DropdownMenuSubContent,
} from '@/components/ui/dropdown-menu';
import {
  Sparkles, Plus, LayoutGrid, PenTool, ClipboardCheck, Monitor, Activity, ArrowRight,
  ScrollText, Github, Search, ChevronDown, ExternalLink, Network, FileText, MessageSquare,
  Rocket, MoreHorizontal, Loader2, SlidersHorizontal, Pencil, Trash2,
} from 'lucide-react';
import { toast } from 'sonner';
import { SessionChat } from '@/components/builder/session-chat';
import { DocumentPropertiesPanel } from '@/app/(app)/[owner]/[repo]/docs/[docId]/document-properties-panel';
import { AcAttributionPanel } from '@/app/(app)/[owner]/[repo]/docs/[docId]/ac-attribution-panel';
import { DocumentGovernancePanel } from '@/app/(app)/[owner]/[repo]/docs/[docId]/document-governance-panel';
import { SpecParticipantsPanel } from '@/app/(app)/[owner]/[repo]/docs/[docId]/spec-participants-panel';

interface Repo {
  id?: string;
  name: string;
  workspace_id?: string | null;
  owner?: { username: string } | null;
  github_default_branch?: string | null;
}
interface ReposResponse {
  repositories: Repo[];
}
// A repo attached to a spec purely for the agent to SCAN/ground on (atlas #502) — no project created.
type ScanRepo = { owner: string; repo: string; github_url: string; branch: string | null };

// Compact "3m ago" style stamp for the Chats rail; falls back to a local date past a week.
function relTime(iso?: string | null): string {
  if (!iso) return '';
  const then = new Date(iso).getTime();
  if (Number.isNaN(then)) return '';
  const secs = Math.max(0, Math.round((Date.now() - then) / 1000));
  if (secs < 45) return 'just now';
  const mins = Math.round(secs / 60);
  if (mins < 60) return `${mins}m ago`;
  const hrs = Math.round(mins / 60);
  if (hrs < 24) return `${hrs}h ago`;
  const days = Math.round(hrs / 24);
  if (days < 7) return `${days}d ago`;
  const weeks = Math.round(days / 7);
  if (weeks < 5) return `${weeks}w ago`;
  return new Date(iso).toLocaleDateString();
}
// "Attach repos to scan" (#502) is hidden per product decision — it served no clear purpose in the
// Builder. The backend (scan-repos endpoints, scan_repos on generate) is left intact; flip this to
// re-enable the UI (the menu item, the picker dialog, and the scope-bar attach chips/button).
const SCAN_ENABLED = false;
// A spec row for the cross-project switcher (GET /builder/specs). Each carries its project
// (owner/repo) — so selecting a spec binds both the active doc and its project — plus its
// editorial category, so the switcher can group by category.
interface BuilderSpecRow {
  id: string;
  title: string;
  readiness: string; // draft | in_review | agent_ready
  owner: string;
  repo: string;
  category: { slug: string; name: string } | null;
  updated_at: string | null;
}

const READINESS_LABEL: Record<string, string> = {
  draft: 'Draft', in_review: 'In review', agent_ready: 'Approved',
};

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
  { v: 'details', label: 'Governance', icon: SlidersHorizontal },
] as const;
const MORE_TABS = [
  { v: 'preview', label: 'Preview', icon: Monitor },
  { v: 'design', label: 'Design', icon: PenTool },
  { v: 'test', label: 'Test Report', icon: ClipboardCheck },
] as const;

export default function BuilderPage() {
  const router = useRouter();
  const [repos, setRepos] = useState<Repo[]>([]);
  const [activeRepo, setActiveRepo] = useState<string>(''); // "owner/name"
  const [activeBranch, setActiveBranch] = useState<string>(''); // the active repo's branch (shown atop chat)
  const [importOpen, setImportOpen] = useState(false);      // "Import repo from GitHub" dialog
  const [scanOpen, setScanOpen] = useState(false);          // "Attach repos to scan" dialog (#501/#502)
  // Repos attached to SCAN for grounding (atlas #502) — extra grounding sources, no project created.
  // For a project-bound spec these are IN ADDITION to the project's own repo (the base).
  const [scanRepos, setScanRepos] = useState<ScanRepo[]>([]);
  const [docTypes, setDocTypes] = useState<{ slug: string; name: string }[]>([]); // platform doc types
  const [presetCategory, setPresetCategory] = useState('');  // "+ New" picks a type → seeds the composer
  const [presetPrompt, setPresetPrompt] = useState('');      // …and seeds the "/spec <type> — " command line
  const [creatingRelease, setCreatingRelease] = useState(false);  // "Release from spec" top-bar CTA
  // The active workspace (drives the repo-less "draft without a project" path — #401 Phase 2b).
  const [workspaceSlug, setWorkspaceSlug] = useState<string>('');
  const [workspaces, setWorkspaces] = useState<{ slug: string; name?: string; owner_id?: string }[]>([]);
  const { user } = useCurrentUser();
  // The Builder's single "active spec" — set by a completed generate/upload OR by picking a spec
  // in the Plan tab. The middle questions, the Plan tab, and the Decisions tab all track it.
  const [activeDoc, setActiveDoc] = useState<{ owner: string; repo: string; docId: string } | null>(null);
  // Right-pane tab focus.
  const [activeTab, setActiveTab] = useState('plan');
  // Bumped when the chat asks to plan (/plan command or the "plan" intent) → the Plan tab auto-runs
  // the planner instead of just opening (atlas #525 follow-up).
  const [planNonce, setPlanNonce] = useState(0);
  // Every spec across the user's projects — powers the category-grouped spec switcher.
  const [allSpecs, setAllSpecs] = useState<BuilderSpecRow[]>([]);
  // Bumped when a chat slash-command (/refine) edits the active spec → refetch the Spec tab.
  const [specRefreshTick, setSpecRefreshTick] = useState(0);
  // Line-comment "Annotate" mode for the Spec tab — lifted here so the SpecActions toolbar hosts the
  // toggle while BuilderSpec renders the view (BuilderSpec still auto-opens it when the doc has comments).
  const [specAnnotate, setSpecAnnotate] = useState(false);
  const [specSearch, setSpecSearch] = useState('');

  // Chat sessions (atlas #527) — pre-spec conversations that live in the Builder. Only the
  // NOT-yet-promoted ones (no document_id) are "chats"; promoted ones appear as specs above.
  const [sessions, setSessions] = useState<{ id: string; title: string | null; updated_at?: string | null; last_message?: string | null }[]>([]);
  const [activeSessionId, setActiveSessionId] = useState<string | null>(null);

  const loadSpecs = useCallback(() => {
    apiFetch<{ specs: BuilderSpecRow[] }>('/builder/specs')
      .then((r) => setAllSpecs(Array.isArray(r?.specs) ? r.specs : []))
      .catch(() => { /* switcher just shows New spec / All projects */ });
  }, []);

  const loadSessions = useCallback((slug: string) => {
    if (!slug) { setSessions([]); return; }
    apiFetch<{ sessions: { id: string; title: string | null; document_id: string | null; updated_at?: string | null; last_message?: string | null }[] }>(
      `/workspaces/${slug}/chat-sessions`)
      .then((r) => setSessions((r?.sessions ?? []).filter((s) => !s.document_id)
        .map((s) => ({ id: s.id, title: s.title, updated_at: s.updated_at, last_message: s.last_message }))))
      .catch(() => setSessions([]));
  }, []);

  const activeSessionTitle = sessions.find((s) => s.id === activeSessionId)?.title ?? null;

  // A finished generation focuses its project + spec so every pane lines up on it.
  const onSpecCreated = (info: { owner: string; repo: string; docId: string }) => {
    setActiveDoc(info);
    setActiveRepo(`${info.owner}/${info.repo}`);
    setActiveTab('spec'); // land on the Spec tab (where the action toolbar lives)
    loadSpecs(); // pick up the freshly-created spec in the switcher
  };

  // A project-less generate drafts a WORKSPACE-level spec — open it in the read-only workspace
  // doc-view (the repo-keyed panes don't apply until a project is bound). Runs server-side, so
  // navigating away is safe (#401 Phase 2b).
  const onWorkspaceSpecCreated = (info: { slug: string; docId: string; specUrl?: string | null }) => {
    router.push(info.specUrl || `/workspaces/${info.slug}/docs/${info.docId}`);
  };

  // Load the workspace's pre-spec chats whenever the active workspace changes.
  useEffect(() => { loadSessions(workspaceSlug); }, [workspaceSlug, loadSessions]);

  // Start a fresh pre-spec chat: create a session, enter session mode (no spec bound).
  const newChat = async () => {
    if (!workspaceSlug) return;
    try {
      const s = await apiFetch<{ id: string; title: string | null }>(
        `/workspaces/${workspaceSlug}/chat-sessions`, { method: 'POST', body: '{}' });
      setActiveDoc(null);
      setActiveSessionId(s.id);
      loadSessions(workspaceSlug);
    } catch { /* stay put on failure */ }
  };

  const pickSession = (id: string) => { setActiveDoc(null); setActiveSessionId(id); };

  // Rail row actions — rename / delete / promote-to-spec, so a chat is manageable in place.
  const renameSession = async (id: string, current: string | null) => {
    const next = window.prompt('Rename chat', current || '');
    if (next === null) return;                       // cancelled
    const title = next.trim();
    // optimistic: reflect the new title immediately, then persist
    setSessions((prev) => prev.map((s) => (s.id === id ? { ...s, title: title || null } : s)));
    try {
      await apiFetch(`/chat-sessions/${id}`, { method: 'PATCH', body: JSON.stringify({ title }) });
    } catch {
      toast.error('Could not rename chat');
      loadSessions(workspaceSlug);                   // reconcile on failure
    }
  };

  const deleteSession = async (id: string) => {
    if (!window.confirm('Delete this chat and its conversation? This cannot be undone.')) return;
    try {
      await apiFetch(`/chat-sessions/${id}`, { method: 'DELETE' });
      setSessions((prev) => prev.filter((s) => s.id !== id));
      if (activeSessionId === id) setActiveSessionId(null);
    } catch (e) {
      // 409 = promoted to a spec; other = generic
      toast.error(e instanceof Error && /promoted/i.test(e.message)
        ? 'This chat was promoted to a spec — delete the spec instead.'
        : 'Could not delete chat');
    }
  };

  const promoteSession = async (id: string) => {
    try {
      const r = await apiFetch<{ document_id: string }>(
        `/chat-sessions/${id}/promote`, { method: 'POST', body: '{}' });
      handleSessionPromoted(r.document_id);
    } catch {
      toast.error('Could not promote chat to a spec');
    }
  };

  // Promote a session → a spec: leave session mode, focus the new spec (repo-bound if it shows in
  // the switcher, else open the workspace doc view). Reload both lists.
  const handleSessionPromoted = (docId: string) => {
    setActiveSessionId(null);
    loadSessions(workspaceSlug);
    apiFetch<{ specs: BuilderSpecRow[] }>('/builder/specs')
      .then((r) => {
        const specs = Array.isArray(r?.specs) ? r.specs : [];
        setAllSpecs(specs);
        const row = specs.find((s) => s.id === docId);
        if (row) {
          setActiveDoc({ owner: row.owner, repo: row.repo, docId });
          setActiveRepo(`${row.owner}/${row.repo}`);
          setActiveTab('spec');
        } else {
          router.push(`/workspaces/${workspaceSlug}/docs/${docId}`);  // workspace-only spec
        }
      })
      .catch(() => router.push(`/workspaces/${workspaceSlug}/docs/${docId}`));
  };

  // Resolve the active workspace (the one Settings persisted, else the first) so the chat can
  // offer the repo-less draft path.
  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const res = await apiFetch<{ workspaces: { slug: string; name?: string; owner_id?: string }[] }>('/workspaces');
        const arr = Array.isArray(res?.workspaces) ? res.workspaces : [];
        if (cancelled || !arr.length) return;
        setWorkspaces(arr);
        const params = typeof window !== 'undefined' ? new URLSearchParams(window.location.search) : null;
        const wsParam = params?.get('ws');  // "Open in Builder" from a workspace doc (atlas #446)
        const saved = typeof window !== 'undefined' ? localStorage.getItem('settings.workspaceSlug') : null;
        // Prefer an explicit ?ws=, else the remembered workspace, else the one the user OWNS (its AI key
        // lives there), else the first. /workspaces also returns auto-joined domain workspaces (member,
        // not owner) which usually have no Anthropic key — picking those newest-first is what caused
        // "spec writer isn't configured".
        const owned = user?.id ? arr.find((w) => w.owner_id === user.id) : undefined;
        setWorkspaceSlug(
          (wsParam ? arr.find((w) => w.slug === wsParam)?.slug : undefined)
          ?? arr.find((w) => w.slug === saved)?.slug ?? owned?.slug ?? arr[0].slug,
        );
      } catch {
        /* no workspace resolved → repo-less path simply stays unavailable */
      }
    })();
    return () => { cancelled = true; };
  }, [user?.id]);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const res = await apiFetch<ReposResponse>('/repos');
        const list = Array.isArray(res?.repositories) ? res.repositories : [];
        if (!cancelled) {
          setRepos(list);
          const params = typeof window !== 'undefined' ? new URLSearchParams(window.location.search) : null;
          // Deep-link from a spec ("Open in Builder", /builder?owner=&repo=&doc=) → bind that spec so
          // you can keep refining it (Spec tab + chat Send). Takes precedence over the first-project default.
          const linkOwner = params?.get('owner');
          const linkRepo = params?.get('repo');
          const linkDoc = params?.get('doc');
          const shareToken = params?.get('s');   // share-link token (atlas #272) → claim viewer on open
          // /builder?new=workspace opens a fresh WORKSPACE-level (repo-less) draft — don't auto-bind a project.
          const wantsWorkspaceNew = params?.get('new') === 'workspace';
          if (linkOwner && linkRepo && linkDoc) {
            if (shareToken) {
              // Claim-on-open: redeem the share link BEFORE binding the spec so the doc load has access.
              // Idempotent; a member/author just no-ops through. Invalid/disabled links fall through to
              // the normal access check (they may still have access another way).
              try {
                await apiFetch(`/repos/${linkOwner}/${linkRepo}/documents/${linkDoc}/share-link/redeem`,
                  { method: 'POST', body: JSON.stringify({ token: shareToken }) });
              } catch { /* invalid/disabled — let the doc load decide */ }
              // Drop the token from the URL so it doesn't linger or re-run on refresh.
              if (typeof window !== 'undefined') {
                const u = new URL(window.location.href); u.searchParams.delete('s');
                window.history.replaceState({}, '', u.toString());
              }
            }
            if (cancelled) return;
            setActiveRepo(`${linkOwner}/${linkRepo}`);
            setActiveDoc({ owner: linkOwner, repo: linkRepo, docId: linkDoc });
            setActiveTab('spec');
          } else {
            const first = list.find((r) => r.owner?.username);
            if (first && !wantsWorkspaceNew) setActiveRepo(`${first.owner!.username}/${first.name}`);
          }
        }
      } catch {
        /* the switcher simply stays empty */
      }
    })();
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => { loadSpecs(); }, [loadSpecs]);

  // Document types the platform (+ this workspace) supports — power the "+ New" menu. Scoped to the
  // active project when one is bound, else the workspace; empty → the menu falls back to Product Spec.
  useEffect(() => {
    let cancelled = false;
    const [o, r] = activeRepo.split('/');
    const url = o && r
      ? `/repos/${encodeURIComponent(o)}/${encodeURIComponent(r)}/document-categories`
      : (workspaceSlug ? `/workspaces/${encodeURIComponent(workspaceSlug)}/document-categories` : null);
    if (!url) { setDocTypes([]); return; }
    apiFetch<{ slug: string; name: string }[]>(url)
      .then((rows) => { if (!cancelled) setDocTypes(Array.isArray(rows) ? rows : []); })
      .catch(() => { if (!cancelled) setDocTypes([]); });
    return () => { cancelled = true; };
  }, [activeRepo, workspaceSlug]);

  const usable = repos.filter((r) => r.owner?.username);
  const [owner, repo] = activeRepo.split('/');

  // Resolve the active repo's branch from the loaded projects (each carries github_default_branch).
  // Import threads the branch up-front (setActiveBranch in onImported); this fills it in for the
  // spec-selection / deep-link / reload paths, and only overwrites when a match is found so a
  // freshly-imported repo's threaded branch survives until /repos refreshes.
  useEffect(() => {
    if (!owner || !repo) { setActiveBranch(''); return; }
    const match = repos.find((r) => r.owner?.username === owner && r.name === repo);
    if (match?.github_default_branch) setActiveBranch(match.github_default_branch);
  }, [owner, repo, repos]);

  const repoBase = owner && repo ? `/${owner}/${repo}` : null;
  // The active spec's id when it belongs to the currently-focused project (drives Plan + Decisions).
  const activeDocId =
    activeDoc && activeDoc.owner === owner && activeDoc.repo === repo ? activeDoc.docId : '';

  // Scan repos (atlas #502): load the active spec's attached list; keep the locally-built list for a
  // not-yet-created draft (project-less), which rides the workspace-generate call.
  useEffect(() => {
    if (!activeDocId) return;
    let cancelled = false;
    apiFetch<{ repos: ScanRepo[] }>(`/studio/documents/${activeDocId}/scan-repos`)
      .then((r) => { if (!cancelled) setScanRepos(Array.isArray(r?.repos) ? r.repos : []); })
      .catch(() => { if (!cancelled) setScanRepos([]); });
    return () => { cancelled = true; };
  }, [activeDocId]);

  // Persist the scan set to the active doc (best-effort; local state already reflects the change).
  const persistScanRepos = (repos: ScanRepo[]) => {
    if (!activeDocId) return; // no doc yet → sent with the workspace-generate call instead
    apiFetch(`/studio/documents/${activeDocId}/scan-repos`,
      { method: 'PUT', body: JSON.stringify({ repos }) }).catch(() => { /* best-effort */ });
  };
  const toggleScanRepo = (info: ScanRepo) => {
    setScanRepos((cur) => {
      const next = cur.some((r) => r.github_url === info.github_url)
        ? cur.filter((r) => r.github_url !== info.github_url)
        : [...cur, info];
      persistScanRepos(next);
      return next;
    });
  };
  const removeScanRepo = (url: string) => {
    setScanRepos((cur) => { const next = cur.filter((r) => r.github_url !== url); persistScanRepos(next); return next; });
  };

  // The active spec's row (from the cross-project list) → names + statuses the top bar.
  const activeSpecRow = allSpecs.find((s) => s.id === activeDocId) || null;
  const status: { label: string; tone: Tone } = !activeDocId
    ? { label: 'New spec', tone: 'neutral' }
    : activeSpecRow?.readiness === 'agent_ready'
      ? { label: 'Approved', tone: 'green' }
      : activeSpecRow?.readiness === 'in_review'
        ? { label: 'In review', tone: 'amber' }
        : { label: activeSpecRow ? 'Draft' : 'Active spec', tone: 'copper' };

  // Pick a spec anywhere → bind both the active doc and its project (and leave session mode).
  const pickSpec = (s: BuilderSpecRow) => {
    setActiveSessionId(null);
    setActiveDoc({ owner: s.owner, repo: s.repo, docId: s.id });
    setActiveRepo(`${s.owner}/${s.repo}`);
    setActiveTab('spec');  // selecting a spec → show the spec first
  };

  // "Release from spec" CTA — create a release seeded from the active spec, then jump to it.
  const createReleaseFromSpec = async () => {
    if (!activeDocId || !owner || !repo || creatingRelease) return;
    setCreatingRelease(true);
    try {
      const rel = await apiFetch<{ id: string }>(`/repos/${owner}/${repo}/releases`, {
        method: 'POST', body: JSON.stringify({ spec_document_id: activeDocId }),
      });
      router.push(`/${owner}/${repo}/releases/${rel.id}`);
    } catch (e: any) {
      toast.error(e?.message || 'Failed to create release from spec');
      setCreatingRelease(false);
    }
  };

  // Search + group the specs by category (first-seen order; list is already newest-first).
  const specQuery = specSearch.trim().toLowerCase();
  const visibleSpecs = specQuery
    ? allSpecs.filter((s) =>
        s.title.toLowerCase().includes(specQuery) ||
        `${s.owner}/${s.repo}`.toLowerCase().includes(specQuery) ||
        (s.category?.name.toLowerCase().includes(specQuery) ?? false))
    : allSpecs;
  const specGroups: { name: string; items: BuilderSpecRow[] }[] = [];
  const groupIndex = new Map<string, number>();
  for (const s of visibleSpecs) {
    const k = s.category?.name || 'Uncategorized';
    if (!groupIndex.has(k)) { groupIndex.set(k, specGroups.length); specGroups.push({ name: k, items: [] }); }
    specGroups[groupIndex.get(k)!].items.push(s);
  }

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

        {/* Spec switcher — pick a spec (grouped by category) to work on; a spec implies its project.
            Replaces the old project dropdown (project management lives at /projects). */}
        {(usable.length > 0 || allSpecs.length > 0 || sessions.length > 0) && (
          <>
            <span className="text-muted-foreground/40">/</span>
            <DropdownMenu>
              <DropdownMenuTrigger asChild>
                <button className="inline-flex max-w-[280px] items-center gap-1.5 rounded-lg px-2 py-1 text-sm font-medium hover:bg-accent hover:text-accent-foreground">
                  {activeSessionId && !activeDocId
                    ? <MessageSquare className="h-3.5 w-3.5 shrink-0 opacity-60" />
                    : <ScrollText className="h-3.5 w-3.5 shrink-0 opacity-60" />}
                  <span className="truncate">
                    {activeSessionId && !activeDocId
                      ? (activeSessionTitle || 'New chat')
                      : (activeSpecRow?.title || 'Select spec')}
                  </span>
                  {activeSpecRow && !activeSessionId && (
                    <span className="hidden shrink-0 text-xs font-normal text-muted-foreground md:inline">
                      · {activeSpecRow.owner}/{activeSpecRow.repo}
                    </span>
                  )}
                  <ChevronDown className="h-3.5 w-3.5 shrink-0 opacity-60" />
                </button>
              </DropdownMenuTrigger>
              <DropdownMenuContent align="start" className="max-h-[70vh] w-80 overflow-y-auto p-0">
                <div className="sticky top-0 z-10 border-b bg-popover p-2">
                  <div className="relative">
                    <Search className="pointer-events-none absolute left-2 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted-foreground" />
                    <input
                      value={specSearch}
                      onChange={(e) => setSpecSearch(e.target.value)}
                      onKeyDown={(e) => e.stopPropagation()} // don't let the menu's typeahead eat keystrokes
                      placeholder="Search specs"
                      className="h-8 w-full rounded-md border bg-background pl-7 pr-2 text-xs outline-none focus-visible:ring-2 focus-visible:ring-ring"
                    />
                  </div>
                </div>
                <div className="p-1">
                  {sessions.length > 0 && (
                    <div>
                      <DropdownMenuLabel className="px-2 pt-2 text-[10px] font-semibold uppercase tracking-wide text-muted-foreground">
                        Chats
                      </DropdownMenuLabel>
                      {sessions.map((s) => (
                        <DropdownMenuItem key={s.id} onClick={() => pickSession(s.id)} className="gap-2">
                          <MessageSquare className={cn('h-3.5 w-3.5 shrink-0', s.id === activeSessionId ? 'text-[hsl(var(--copper))]' : 'opacity-60')} />
                          <span className="truncate">{s.title || 'Untitled chat'}</span>
                        </DropdownMenuItem>
                      ))}
                    </div>
                  )}
                  {specGroups.length === 0 ? (
                    <div className="px-2 py-6 text-center text-xs text-muted-foreground">
                      {allSpecs.length === 0
                        ? 'No specs yet — describe an idea below to draft one.'
                        : 'No specs match your search.'}
                    </div>
                  ) : specGroups.map((g) => (
                    <div key={g.name}>
                      <DropdownMenuLabel className="px-2 pt-2 text-[10px] font-semibold uppercase tracking-wide text-muted-foreground">
                        {g.name}
                      </DropdownMenuLabel>
                      {g.items.map((s) => (
                        <DropdownMenuItem key={s.id} onClick={() => pickSpec(s)} className="flex-col items-start gap-0.5">
                          <div className="flex w-full items-center gap-1.5">
                            <span className={cn('h-1.5 w-1.5 shrink-0 rounded-full', s.id === activeDocId ? 'bg-[hsl(var(--copper))]' : 'bg-transparent')} />
                            <span className="min-w-0 flex-1 truncate text-sm">{s.title || 'Untitled spec'}</span>
                            <span className="shrink-0 text-[10px] uppercase text-muted-foreground">{READINESS_LABEL[s.readiness] || s.readiness}</span>
                          </div>
                          <span className="pl-3 text-[11px] text-muted-foreground">{s.owner}/{s.repo}</span>
                        </DropdownMenuItem>
                      ))}
                    </div>
                  ))}
                </div>
              </DropdownMenuContent>
            </DropdownMenu>
          </>
        )}

        {/* + Create menu — new spec / import a repo / manage projects. A dedicated button so these
            actions stay reachable no matter how long the spec list gets (they used to sit under it). */}
        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <button
              className="inline-flex items-center gap-1 rounded-lg border px-2 py-1 text-sm font-medium text-foreground/80 hover:bg-accent hover:text-accent-foreground"
              title="New spec, import a repo, …"
            >
              <Plus className="h-4 w-4" /> New
            </button>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="start" className="max-h-[70vh] w-64 overflow-y-auto p-1">
            {/* Chat first (a pre-spec conversation), then Spec → its document types. */}
            {workspaceSlug && (
              <DropdownMenuItem onClick={newChat} className="gap-2">
                <MessageSquare className="h-4 w-4 shrink-0 text-[hsl(var(--copper))]" />
                <span className="truncate">Chat</span>
                <span className="ml-auto text-[10px] text-muted-foreground">no spec yet</span>
              </DropdownMenuItem>
            )}
            {/* Spec — the document types (each drives the spec's structure) nest under here. */}
            <DropdownMenuSub>
              <DropdownMenuSubTrigger className="gap-2">
                <FileText className="h-4 w-4 shrink-0 text-[hsl(var(--copper))]" />
                <span className="truncate">Spec</span>
              </DropdownMenuSubTrigger>
              <DropdownMenuSubContent className="max-h-[70vh] w-56 overflow-y-auto">
                <DropdownMenuLabel className="px-2 pb-1 text-[10px] font-semibold uppercase tracking-wide text-muted-foreground">
                  Document type{owner && repo ? ` · ${owner}/${repo}` : ''}
                </DropdownMenuLabel>
                {(docTypes.length ? docTypes : [{ slug: 'product-spec', name: 'Product Spec' }]).map((t) => (
                  <DropdownMenuItem
                    key={t.slug}
                    onClick={() => { setActiveSessionId(null); setActiveDoc(null); setPresetCategory(t.slug); setPresetPrompt(`/spec ${t.name} — `); setSpecSearch(''); }}
                    className="gap-2"
                  >
                    <FileText className="h-4 w-4 shrink-0 text-[hsl(var(--copper))]" />
                    <span className="truncate">{t.name}</span>
                  </DropdownMenuItem>
                ))}
                {workspaceSlug && (
                  <DropdownMenuItem
                    onClick={() => { setActiveSessionId(null); setActiveDoc(null); setActiveRepo(''); setPresetCategory(''); setSpecSearch(''); }}
                    className="mt-1 gap-2 border-t pt-2"
                  >
                    <Sparkles className="h-4 w-4 shrink-0 text-[hsl(var(--copper))]" /> Blank — no project
                  </DropdownMenuItem>
                )}
              </DropdownMenuSubContent>
            </DropdownMenuSub>
            <DropdownMenuItem onClick={() => setImportOpen(true)} className="mt-1 gap-2 border-t pt-2">
              <Github className="h-4 w-4 shrink-0" /> Import repo from GitHub
            </DropdownMenuItem>
            {/* Attach repos the agent SCANS for grounding (atlas #501/#502) — works with or without a
                project; extras add to the project's own repo. Opens the multi-select picker. */}
            {SCAN_ENABLED && workspaceSlug && (
              <DropdownMenuItem onClick={() => setScanOpen(true)} className="gap-2">
                <Search className="h-4 w-4 shrink-0" /> Attach repos to scan
              </DropdownMenuItem>
            )}
          </DropdownMenuContent>
        </DropdownMenu>

        {/* Status + Open spec */}
        <div className="ml-auto flex items-center gap-2">
          {workspaces.length > 1 && (
            <select
              value={workspaceSlug}
              onChange={(e) => {
                const s = e.target.value;
                if (typeof window !== 'undefined') localStorage.setItem('settings.workspaceSlug', s);
                setWorkspaceSlug(s);
              }}
              title="Workspace for project-less specs (its AI key is used)"
              className="h-8 rounded-md border bg-background px-2 text-xs"
              aria-label="Workspace"
            >
              {workspaces.map((w) => <option key={w.slug} value={w.slug}>{w.name || w.slug}</option>)}
            </select>
          )}
          {/* Active spec's document type — so the selected type is always visible on the top bar. */}
          {activeDocId && !activeSessionId && activeSpecRow?.category?.name && (
            <span className="inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs font-medium text-muted-foreground">
              <FileText className="h-3 w-3 text-[hsl(var(--copper))]" />
              {activeSpecRow.category.name}
            </span>
          )}
          <span className={cn('inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-xs font-medium', TONE_CLS[status.tone])}>
            <span className="h-1.5 w-1.5 rounded-full bg-current opacity-70" />
            {status.label}
          </span>
          {/* Important spec CTAs — reachable without leaving the Builder (atlas). */}
          {activeDocId && repoBase && (
            <>
              <DropdownMenu>
                <DropdownMenuTrigger asChild>
                  <Button size="sm" variant="ghost" className="h-8 px-2" title="More spec actions">
                    <MoreHorizontal className="h-4 w-4" />
                  </Button>
                </DropdownMenuTrigger>
                <DropdownMenuContent align="end">
                  <DropdownMenuItem onClick={() => setActiveTab('plan')} className="gap-2">
                    <Sparkles className="h-4 w-4" /> Plan issues
                  </DropdownMenuItem>
                  <DropdownMenuItem onClick={createReleaseFromSpec} disabled={creatingRelease} className="gap-2">
                    {creatingRelease ? <Loader2 className="h-4 w-4 animate-spin" /> : <Rocket className="h-4 w-4" />}
                    Release from spec
                  </DropdownMenuItem>
                </DropdownMenuContent>
              </DropdownMenu>
            </>
          )}
          {activeDocId && repoBase && (
            <Button asChild size="sm" variant="outline" className="h-8 gap-1.5">
              <Link href={`${repoBase}/docs/${activeDocId}`}>
                Open spec <ExternalLink className="h-3.5 w-3.5" />
              </Link>
            </Button>
          )}
        </div>
      </header>

      {/* Import a GitHub repo as a project (leverages the workspace's GitHub App) → bind it here. */}
      <ImportRepoDialog
        open={importOpen}
        onOpenChange={setImportOpen}
        username={user?.username || ''}
        onImported={({ owner, repo, branch }) => {
          setImportOpen(false);
          setActiveRepo(`${owner}/${repo}`);
          setActiveBranch(branch || '');   // show the picked repo's branch atop the chat right away
          setScanRepos([]);     // fresh project spec — start with just the project repo as the base
          setActiveDoc(null);   // fresh project → start a new spec against it
          loadSpecs();          // refresh the switcher so the imported project's specs appear
        }}
      />

      {/* Attach repos to SCAN for grounding (atlas #501/#502) — hidden (SCAN_ENABLED). */}
      {SCAN_ENABLED && (
        <ImportRepoDialog
          open={scanOpen}
          onOpenChange={setScanOpen}
          username={user?.username || ''}
          onImported={() => { /* unused in scan mode */ }}
          onScanSelected={toggleScanRepo}
          scanSelectedUrls={scanRepos.map((r) => r.github_url)}
        />
      )}

      {/* ── Panes ───────────────────────────────────────────────────────────── */}
      <div className="flex min-h-0 flex-1 overflow-hidden">
        {/* Left: Chats rail (atlas #527) — all pre-spec chat sessions, first-class + resumable. Keeps
            chat unified with the Builder (no separate /chat tab) while making sessions visible instead
            of buried in the switcher dropdown. Workspace-scoped, so shown only with a workspace. */}
        {workspaceSlug && (
          <aside className="hidden w-56 shrink-0 flex-col overflow-hidden border-r md:flex">
            <div className="flex items-center justify-between border-b px-3 py-2">
              <span className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">Chats</span>
              <Button size="icon" variant="ghost" className="h-6 w-6" onClick={newChat} title="New chat">
                <Plus className="h-4 w-4" />
              </Button>
            </div>
            <div className="min-h-0 flex-1 overflow-y-auto p-1">
              {sessions.length === 0 ? (
                <p className="px-2 py-4 text-center text-xs text-muted-foreground">
                  No chats yet. Start one with +, or describe an idea below.
                </p>
              ) : sessions.map((s) => {
                const active = s.id === activeSessionId && !activeDocId;
                return (
                  <div
                    key={s.id}
                    className={cn(
                      'group relative rounded-md',
                      active ? 'bg-[hsl(var(--copper-soft))]' : 'hover:bg-muted',
                    )}
                  >
                    <button
                      type="button"
                      onClick={() => pickSession(s.id)}
                      className="flex w-full flex-col gap-0.5 rounded-md px-2 py-1.5 pr-7 text-left"
                    >
                      <span className="flex items-center gap-2">
                        <MessageSquare className={cn('h-3.5 w-3.5 shrink-0', active ? 'text-[hsl(var(--copper))]' : 'opacity-70')} />
                        <span className={cn('truncate text-sm', active && 'text-[hsl(var(--copper))]')}>{s.title || 'Untitled chat'}</span>
                      </span>
                      {s.last_message ? (
                        <span className="truncate pl-[22px] text-[11px] leading-tight text-muted-foreground">{s.last_message}</span>
                      ) : null}
                      {s.updated_at ? (
                        <span className="pl-[22px] text-[10px] leading-tight text-muted-foreground/70">{relTime(s.updated_at)}</span>
                      ) : null}
                    </button>
                    <DropdownMenu>
                      <DropdownMenuTrigger asChild>
                        <button
                          type="button"
                          title="Chat actions"
                          onClick={(e) => e.stopPropagation()}
                          className="absolute right-1 top-1 rounded p-1 text-muted-foreground opacity-0 hover:bg-background/60 focus:opacity-100 group-hover:opacity-100 data-[state=open]:opacity-100"
                        >
                          <MoreHorizontal className="h-3.5 w-3.5" />
                        </button>
                      </DropdownMenuTrigger>
                      <DropdownMenuContent align="end" className="w-44">
                        <DropdownMenuItem onClick={() => promoteSession(s.id)} className="gap-2">
                          <FileText className="h-4 w-4" /> Promote to spec
                        </DropdownMenuItem>
                        <DropdownMenuItem onClick={() => renameSession(s.id, s.title)} className="gap-2">
                          <Pencil className="h-4 w-4" /> Rename
                        </DropdownMenuItem>
                        <DropdownMenuItem
                          onClick={() => deleteSession(s.id)}
                          className="gap-2 text-destructive focus:text-destructive"
                        >
                          <Trash2 className="h-4 w-4" /> Delete
                        </DropdownMenuItem>
                      </DropdownMenuContent>
                    </DropdownMenu>
                  </div>
                );
              })}
            </div>
          </aside>
        )}
        {/* Middle: chat (sticky composer) + clarifying questions. In session mode (a pre-spec chat
            selected, no spec bound) this is the session conversation; otherwise the spec studio. */}
        <div className="flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden border-r">
          {activeSessionId && !activeDocId ? (
            <SessionChat
              slug={workspaceSlug}
              sessionId={activeSessionId}
              sessionTitle={activeSessionTitle}
              onPromoted={handleSessionPromoted}
            />
          ) : (
          <SpecStudioChat
            layout="panel"
            repos={repos}
            onSpecCreated={onSpecCreated}
            onWorkspaceSpecCreated={onWorkspaceSpecCreated}
            workspaceSlug={workspaceSlug || undefined}
            activeRepo={owner && repo ? activeRepo : undefined}
            branch={owner && repo ? (activeBranch || undefined) : undefined}
            scanRepos={SCAN_ENABLED ? scanRepos : []}
            onOpenScanPicker={SCAN_ENABLED ? () => setScanOpen(true) : undefined}
            onImportRepo={() => setImportOpen(true)}
            specs={allSpecs}
            onSelectSpec={(id) => { const s = allSpecs.find((x) => x.id === id); if (s) pickSpec(s); }}
            activeSpecId={activeDocId || null}
            onRemoveScanRepo={SCAN_ENABLED ? removeScanRepo : undefined}
            activeDocId={activeDocId || undefined}
            activeSpecTitle={activeSpecRow?.title || undefined}
            onClearActiveSpec={() => setActiveDoc(null)}
            onSpecEdited={() => { setSpecRefreshTick((t) => t + 1); loadSpecs(); }}
            onOpenPlan={() => { setActiveTab('plan'); setPlanNonce((n) => n + 1); }}
            presetCategory={presetCategory}
            presetPrompt={presetPrompt}
          >
            {/* Open clarifying questions as answerable cards (answer → Refine). Live dialogue lives
                here in the conversation; the resolved record is the right-pane Decisions tab. */}
            {activeDoc && (
              <SpecQuestionsPanel owner={activeDoc.owner} repo={activeDoc.repo} docId={activeDoc.docId} />
            )}
          </SpecStudioChat>
          )}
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
                  <>
                    {/* Contextual action toolbar — Review ▾ (readiness + comments), AI review, History, Annotate, Share. */}
                    {activeDocId && <SpecActions owner={owner} repo={repo} docId={activeDocId} annotate={specAnnotate} onAnnotateChange={setSpecAnnotate} />}
                    <BuilderSpec owner={owner} repo={repo} docId={activeDocId || undefined} refreshTick={specRefreshTick} annotate={specAnnotate} onAnnotateChange={setSpecAnnotate} />
                  </>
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
                    autoPlanSignal={planNonce}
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

              <TabsContent value="context" className="mt-0 h-full">
                {owner && repo ? (
                  <BuilderContext owner={owner} repo={repo} docId={activeDocId || undefined} />
                ) : (
                  <EmptyState icon={Network} title="Context" blurb="Once a spec is active — draft one in the chat, or pick a project's spec — ask questions grounded in it, or trace a #123, commit, or file path back to the spec it came from." />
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

              <TabsContent value="details" className="mt-0">
                {owner && repo && activeDocId ? (
                  <div className="space-y-3">
                    <SpecParticipantsPanel owner={owner} repo={repo} docId={activeDocId} />
                    <DocumentPropertiesPanel owner={owner} repo={repo} docId={activeDocId} />
                    <AcAttributionPanel owner={owner} repo={repo} docId={activeDocId} />
                    <DocumentGovernancePanel owner={owner} repo={repo} docId={activeDocId} />
                  </div>
                ) : (
                  <EmptyState icon={SlidersHorizontal} title="Governance" blurb="Pick or draft a spec to manage its properties, AC attribution, and retention / legal hold here." />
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
