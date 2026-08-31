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

import { useCallback, useEffect, useRef, useState } from 'react';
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
import { Dialog, DialogContent, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { GenerateAppPane } from '@/components/preview/generate-app-pane';
import { SpecPreviewPane } from '@/components/preview/spec-preview-pane';
import { Tabs, TabsContent } from '@/components/ui/tabs';
import { Button } from '@/components/ui/button';
import {
  DropdownMenu, DropdownMenuTrigger, DropdownMenuContent, DropdownMenuItem,
  DropdownMenuLabel, DropdownMenuSub, DropdownMenuSubTrigger, DropdownMenuSubContent,
} from '@/components/ui/dropdown-menu';
import {
  Sparkles, Plus, LayoutGrid, PenTool, ClipboardCheck, Monitor, Activity, ArrowRight,
  ScrollText, Github, Search, ChevronDown, ExternalLink, Network, FileText, MessageSquare,
  Loader2, SlidersHorizontal, Pencil, Trash2, Zap, Radar, X, Check, History,
  PanelRightClose, PanelRightOpen,
} from 'lucide-react';
import { toast } from 'sonner';
import { SessionChat } from '@/components/builder/session-chat';
import { BuilderLibrary } from '@/components/builder/builder-library';
import { BuilderChanges, BuilderChangesDigest, OpenQuestionsPanel } from './builder-changes';
import { BuilderImpact } from './builder-impact';
import { DocumentPropertiesPanel } from '@/app/(app)/[owner]/[repo]/docs/[docId]/document-properties-panel';
import { AcAttributionPanel } from '@/app/(app)/[owner]/[repo]/docs/[docId]/ac-attribution-panel';
import { DocumentGovernancePanel } from '@/app/(app)/[owner]/[repo]/docs/[docId]/document-governance-panel';
import { ApprovalStageBadge } from '@/components/approvals/approval-stage-badge';
import { ApprovalJourney } from '@/components/approvals/approval-journey';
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
  owner: string | null;   // null for a repo-less workspace spec
  repo: string | null;
  category: { slug: string; name: string } | null;
  product: { id: string; name: string } | null;   // the Product this doc belongs to (atlas #675)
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

// Primary tabs (always visible) + the secondary set tucked under a "More" menu. Keep the always-on
// bar to the two core artifacts (Spec, Plan); Context / Decisions / Governance / Preview / Design
// live under "More" so the canvas header reads clean instead of a wall of pills.
// The redesign's canvas exposes four inline tabs — Spec · Readiness · Context · Runs (the
// design's tabSpec/tabReady/tabCtx/tabRuns). Everything else (Plan, Decisions, Governance,
// History, Preview, Design, Test) stays available under the "More" menu.
const PRIMARY_TABS = [
  { v: 'spec', label: 'Spec', icon: FileText },
  { v: 'readiness', label: 'Readiness', icon: Radar },
  { v: 'context', label: 'Context', icon: Network },
  { v: 'runs', label: 'Runs', icon: Activity },
] as const;
const MORE_TABS = [
  { v: 'plan', label: 'Plan', icon: LayoutGrid },
  { v: 'decisions', label: 'Decisions', icon: ScrollText },
  { v: 'details', label: 'Governance', icon: SlidersHorizontal },
  { v: 'history', label: 'History', icon: History },
  { v: 'preview', label: 'Preview', icon: Monitor },
  { v: 'design', label: 'Design', icon: PenTool },
  { v: 'test', label: 'Test Report', icon: ClipboardCheck },
] as const;
// Tabs hidden from the Builder bar. The tabs + their TabsContent stay defined below so restoring
// one is just deleting it from this set. (Runs is surfaced per the redesign; Plan + Test stay
// tucked away — Plan is reachable via its own action, the run timeline also lives at
// /{owner}/{repo}/runs.) Empty set → nothing hidden.
const HIDDEN_TABS = new Set<string>(['test', 'plan']);
const VISIBLE_PRIMARY = PRIMARY_TABS.filter((t) => !HIDDEN_TABS.has(t.v));
const VISIBLE_MORE = MORE_TABS.filter((t) => !HIDDEN_TABS.has(t.v));

export default function BuilderPage() {
  const router = useRouter();
  const [repos, setRepos] = useState<Repo[]>([]);
  const [activeRepo, setActiveRepo] = useState<string>(''); // "owner/name"
  const [activeBranch, setActiveBranch] = useState<string>(''); // the active repo's branch (shown atop chat)
  const [importOpen, setImportOpen] = useState(false);      // "Import repo from GitHub" dialog
  const [scanOpen, setScanOpen] = useState(false);          // "Attach repos to scan" dialog (#501/#502)
  const [genOpen, setGenOpen] = useState(false);            // "Generate app" dialog (atlas #590)
  const [genPrompt, setGenPrompt] = useState('');           // prompt seeded from the composer
  // Repos attached to SCAN for grounding (atlas #502) — extra grounding sources, no project created.
  // For a project-bound spec these are IN ADDITION to the project's own repo (the base).
  const [scanRepos, setScanRepos] = useState<ScanRepo[]>([]);
  const [docTypes, setDocTypes] = useState<{ slug: string; name: string }[]>([]); // platform doc types
  const [presetCategory, setPresetCategory] = useState('');  // "+ New" picks a type → seeds the composer
  const [presetPrompt, setPresetPrompt] = useState('');      // …and seeds the "/spec <type> — " command line
  // The active workspace (drives the repo-less "draft without a project" path — #401 Phase 2b).
  const [workspaceSlug, setWorkspaceSlug] = useState<string>('');
  const [workspaces, setWorkspaces] = useState<{ slug: string; name?: string; owner_id?: string }[]>([]);
  const { user } = useCurrentUser();
  // The Builder's single "active spec" — set by a completed generate/upload OR by picking a spec
  // in the Plan tab. The middle questions, the Plan tab, and the Decisions tab all track it.
  // Repo-bound → {owner, repo, docId}; a repo-less (workspace-level) spec → {slug, docId} (no owner/repo).
  const [activeDoc, setActiveDoc] = useState<{ owner?: string; repo?: string; slug?: string; docId: string } | null>(null);
  // Right-pane tab focus.
  const [activeTab, setActiveTab] = useState('spec');
  // Canvas presentation (the design's Split vs Overlay, from Settings › Open artifacts in) + a
  // collapse toggle. Default split+open = the prior always-on behavior, so nothing changes unless
  // the user picks overlay or collapses the canvas.
  const [canvasMode, setCanvasMode] = useState<'split' | 'overlay'>('split');
  // Chat-first (the design's Ask): the canvas stays closed until there's an artifact to show,
  // then opens automatically (see the activeDocId effect below). Users can still toggle it.
  const [canvasOpen, setCanvasOpen] = useState(false);
  useEffect(() => {
    try { const m = localStorage.getItem('settings.canvasMode'); if (m === 'overlay' || m === 'split') setCanvasMode(m); } catch { /* ignore */ }
  }, []);
  // Secondary ("More") tabs the user has opened — they persist as pills in the canvas header instead of
  // collapsing back into the More menu, and accumulate as you open more. Kept in localStorage so the set
  // survives reloads. Opening = add + focus; the × on a pill closes it.
  const [openedMore, setOpenedMore] = useState<string[]>([]);
  useEffect(() => {
    try {
      const raw = localStorage.getItem('builder:openedTabs');
      const arr = raw ? JSON.parse(raw) : null;
      if (Array.isArray(arr)) setOpenedMore(arr.filter((v: string) => VISIBLE_MORE.some((t) => t.v === v)));
    } catch { /* ignore bad/absent storage */ }
  }, []);
  useEffect(() => {
    try { localStorage.setItem('builder:openedTabs', JSON.stringify(openedMore)); } catch { /* ignore */ }
  }, [openedMore]);
  const openMoreTab = (v: string) => {
    setOpenedMore((prev) => (prev.includes(v) ? prev : [...prev, v]));
    setActiveTab(v);
  };
  const closeMoreTab = (v: string) => {
    setOpenedMore((prev) => prev.filter((x) => x !== v));
    setActiveTab((cur) => (cur === v ? 'spec' : cur));
  };

  // User-draggable, persisted order for the artifact-canvas tab pills (UI-only, localStorage —
  // no backend). A pill not present in the saved order falls back to its default position.
  type PillDef = { v: string; label: string; icon: React.ComponentType<{ className?: string }> };
  const [tabOrder, setTabOrder] = useState<string[]>([]);
  const [dragTab, setDragTab] = useState<string | null>(null);
  useEffect(() => {
    try {
      const raw = localStorage.getItem('builder:tabOrder');
      const arr = raw ? JSON.parse(raw) : null;
      if (Array.isArray(arr)) setTabOrder(arr.filter((v: unknown): v is string => typeof v === 'string'));
    } catch { /* ignore bad/absent storage */ }
  }, []);
  useEffect(() => {
    try { localStorage.setItem('builder:tabOrder', JSON.stringify(tabOrder)); } catch { /* ignore */ }
  }, [tabOrder]);
  // The pills currently shown = always-on primary tabs + any opened "More" tabs, sorted by the saved order.
  const visiblePills: PillDef[] = [
    ...VISIBLE_PRIMARY,
    ...(openedMore.map((v) => VISIBLE_MORE.find((t) => t.v === v)).filter(Boolean) as PillDef[]),
  ];
  const orderedPills = [...visiblePills].sort((a, b) => {
    const ra = tabOrder.indexOf(a.v), rb = tabOrder.indexOf(b.v);
    const ka = ra === -1 ? 1000 + visiblePills.findIndex((t) => t.v === a.v) : ra;
    const kb = rb === -1 ? 1000 + visiblePills.findIndex((t) => t.v === b.v) : rb;
    return ka - kb;
  });
  const onDropTab = (toV: string) => {
    const from = dragTab;
    setDragTab(null);
    if (!from || from === toV) return;
    const cur = orderedPills.map((t) => t.v);
    const fi = cur.indexOf(from), ti = cur.indexOf(toV);
    if (fi === -1 || ti === -1) return;
    const next = [...cur];
    next.splice(fi, 1);
    next.splice(ti, 0, from);
    setTabOrder(next);
  };
  // Bumped when the chat asks to plan (/plan command or the "plan" intent) → the Plan tab auto-runs
  // the planner instead of just opening (atlas #525 follow-up).
  const [planNonce, setPlanNonce] = useState(0);
  const [aiReviewNonce, setAiReviewNonce] = useState(0);  // /aireview command → open the AI-review panel
  // Every spec across the user's projects — powers the category-grouped spec switcher.
  const [allSpecs, setAllSpecs] = useState<BuilderSpecRow[]>([]);
  // Bumped when a chat slash-command (/refine) edits the active spec → refetch the Spec tab.
  const [specRefreshTick, setSpecRefreshTick] = useState(0);
  const [previewTick, setPreviewTick] = useState(0);   // bump → SpecPreviewPane refetches after /preview
  // Line-comment "Annotate" mode for the Spec tab — lifted here so the SpecActions toolbar hosts the
  // toggle while BuilderSpec renders the view (BuilderSpec still auto-opens it when the doc has comments).
  const [specAnnotate, setSpecAnnotate] = useState(false);
  const [specSearch, setSpecSearch] = useState('');

  // Chat sessions (atlas #527) — pre-spec conversations that live in the Builder. Only the
  // NOT-yet-promoted ones (no document_id) are "chats"; promoted ones appear as specs above.
  const [sessions, setSessions] = useState<{ id: string; title: string | null; folder?: string | null; document_id?: string | null; product_id?: string | null; product?: { id: string; name: string } | null; updated_at?: string | null; last_message?: string | null }[]>([]);
  const [activeSessionId, setActiveSessionId] = useState<string | null>(null);
  // A one-shot message anchor from a deep-link (/builder?chat=…&msg=…, e.g. an "Ask" inbox item):
  // SessionChat scrolls to + highlights this turn once, then clears it.
  const [focusMsgId, setFocusMsgId] = useState<string | null>(null);

  const loadSpecs = useCallback(() => {
    // Pass the active workspace so the switcher also lists its repo-less (workspace-level) specs —
    // otherwise a /spec from a workspace chat creates a spec that never appears here (atlas).
    const qs = workspaceSlug ? `?workspace=${encodeURIComponent(workspaceSlug)}` : '';
    apiFetch<{ specs: BuilderSpecRow[] }>(`/builder/specs${qs}`)
      .then((r) => setAllSpecs(Array.isArray(r?.specs) ? r.specs : []))
      .catch(() => { /* switcher just shows New spec / All projects */ });
  }, [workspaceSlug]);

  const loadSessions = useCallback((slug: string) => {
    if (!slug) { setSessions([]); return; }
    apiFetch<{ sessions: { id: string; title: string | null; folder?: string | null; document_id: string | null; product_id?: string | null; product?: { id: string; name: string } | null; updated_at?: string | null; last_message?: string | null }[] }>(
      `/workspaces/${slug}/chat-sessions`)
      // Show ALL chats — including ones already turned into a spec (document_id set). They're real
      // conversations that persist; filtering promoted ones out made them vanish on refresh (atlas #630).
      // Keep document_id: a promoted chat's spec must stay reachable so selecting it shows the spec
      // in the right-pane Spec tab (dropping it here left every chat's Spec tab blank, atlas #630).
      .then((r) => setSessions((r?.sessions ?? [])
        .map((s) => ({ id: s.id, title: s.title, folder: s.folder, document_id: s.document_id, product_id: s.product_id ?? null, product: s.product ?? null, updated_at: s.updated_at, last_message: s.last_message }))))
      .catch(() => setSessions([]));
  }, []);

  const activeSessionTitle = sessions.find((s) => s.id === activeSessionId)?.title ?? null;

  // Reflect the selected chat in the browser URL (/builder?chat=<id>) so each conversation is a
  // shareable, refresh-safe, back/forward-navigable link. We skip the first run so the initial
  // deep-link params (?chat/?msg above) are read before this can strip them; the one-shot ?msg
  // anchor is never persisted past the first navigation.
  const urlSyncReady = useRef(false);
  useEffect(() => {
    if (typeof window === 'undefined') return;
    if (!urlSyncReady.current) { urlSyncReady.current = true; return; }
    const u = new URL(window.location.href);
    if (activeSessionId) u.searchParams.set('chat', activeSessionId);
    else u.searchParams.delete('chat');
    u.searchParams.delete('msg');
    window.history.replaceState({}, '', u.toString());
  }, [activeSessionId]);

  // A finished generation focuses its project + spec so every pane lines up on it.
  const onSpecCreated = (info: { owner: string; repo: string; docId: string }) => {
    setActiveDoc(info);
    setActiveRepo(`${info.owner}/${info.repo}`);
    setActiveTab('spec'); // land on the Spec tab (where the action toolbar lives)
    loadSpecs(); // pick up the freshly-created spec in the switcher
  };

  // A project-less generate drafts a WORKSPACE-level spec — open it IN the Builder canvas (the Spec
  // tab renders repo-less specs via the workspace doc route). Repo-only tabs (Plan/Runs/…) stay in
  // their empty state until a project is bound.
  const onWorkspaceSpecCreated = (info: { slug: string; docId: string; specUrl?: string | null }) => {
    setActiveSessionId(null);
    setActiveRepo('');
    setActiveDoc({ slug: info.slug, docId: info.docId });
    setActiveTab('spec');
    loadSpecs();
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

  // Select a chat: the conversation owns the middle pane. If this chat already produced a spec
  // (document_id set), bind it so the right-pane Spec tab shows that spec immediately on select or
  // refresh — otherwise a promoted chat's Spec tab sat permanently blank (atlas #630). Repo-bound
  // specs resolve owner/repo from the spec list; a repo-less workspace spec renders via the slug.
  const pickSession = (id: string) => {
    setActiveSessionId(id);
    const docId = sessions.find((s) => s.id === id)?.document_id || null;
    if (!docId) { setActiveDoc(null); setActiveRepo(''); return; }
    const row = allSpecs.find((s) => s.id === docId);
    if (row?.owner && row?.repo) {
      setActiveRepo(`${row.owner}/${row.repo}`);
      setActiveDoc({ owner: row.owner, repo: row.repo, docId });
    } else {
      setActiveRepo('');
      setActiveDoc({ slug: workspaceSlug, docId });
    }
    setActiveTab('spec');   // land on the spec so a promoted chat's doc is visible right away
  };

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

  // Move a chat into a folder (a flat named bucket) for grouping in the rail — or out of it (null).
  const setChatFolder = async (id: string, folder: string | null) => {
    const f = (folder || '').trim() || null;
    setSessions((prev) => prev.map((s) => (s.id === id ? { ...s, folder: f } : s)));  // optimistic
    try {
      await apiFetch(`/chat-sessions/${id}`, { method: 'PATCH', body: JSON.stringify({ folder: f }) });
    } catch {
      toast.error('Could not move chat');
      loadSessions(workspaceSlug);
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

  // Promote a session → a spec: focus the new spec IN the Builder (repo-bound if it belongs to a
  // project, else the repo-less workspace Spec tab — never a full-page /docs redirect, atlas #630).
  const handleSessionPromoted = (docId: string) => {
    setActiveSessionId(null);
    loadSessions(workspaceSlug);
    setActiveTab('spec');
    const qs = workspaceSlug ? `?workspace=${encodeURIComponent(workspaceSlug)}` : '';
    apiFetch<{ specs: BuilderSpecRow[] }>(`/builder/specs${qs}`)
      .then((r) => {
        const specs = Array.isArray(r?.specs) ? r.specs : [];
        setAllSpecs(specs);
        const row = specs.find((s) => s.id === docId);
        if (row?.owner && row?.repo) {
          setActiveRepo(`${row.owner}/${row.repo}`);
          setActiveDoc({ owner: row.owner, repo: row.repo, docId });
        } else {
          setActiveRepo('');                              // repo-less spec — render in-builder, not /docs
          setActiveDoc({ slug: workspaceSlug, docId });
        }
      })
      .catch(() => { setActiveRepo(''); setActiveDoc({ slug: workspaceSlug, docId }); });
  };

  // /spec drafted a spec from the active chat → STAY in the same conversation AND show the drafting
  // spec in the right-pane Spec tab (atlas #630). We keep activeSessionId (the conversation wins the
  // middle pane), and bind the repo-less doc so wsActive renders it in the Spec tab — no redirect to
  // the /docs window, no project required.
  const handleSpecDrafted = (docId: string) => {
    // NB: do NOT loadSessions here — promote sets the session's document_id, and loadSessions filters
    // promoted sessions out, which would yank the active chat out of the switcher mid-use (atlas #630).
    loadSpecs();
    setActiveRepo('');                              // repo-less: use the workspace Spec render
    setActiveDoc({ slug: workspaceSlug, docId });   // show it in the Spec tab (wsActive path)
    setActiveTab('spec');
    // The spec drafts in a BACKGROUND run (promote) that doesn't stream into this chat, so the Spec
    // tab's one-shot read lands before the draft does → it looks "still empty". Poll-refresh it until
    // the content lands (bounded ~90s; each tick just bumps refreshTick → BuilderSpec refetches).
    let n = 0;
    const iv = setInterval(() => {
      setSpecRefreshTick((t) => t + 1);
      if (++n >= 30) clearInterval(iv);
    }, 3000);
    // NOTE: activeSessionId stays set — the middle pane keeps showing this conversation.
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
          const linkWs = params?.get('ws');      // /builder?ws=<slug>&doc=<id> → a WORKSPACE (repo-less) doc
          const linkChat = params?.get('chat');  // /builder?chat=<id> → open that chat ("Copy session link")
          const linkMsg = params?.get('msg');    // …&msg=<id> → scroll to + highlight that turn (Ask deep-link)
          const shareToken = params?.get('s');   // share-link token (atlas #272) → claim viewer on open
          // /builder?new=workspace opens a fresh WORKSPACE-level (repo-less) draft — don't auto-bind a project.
          const wantsWorkspaceNew = params?.get('new') === 'workspace';
          if (linkChat) {
            setActiveSessionId(linkChat);   // open the shared chat
            if (linkMsg) setFocusMsgId(linkMsg);   // …and anchor to the linked turn
          } else if (linkOwner && linkRepo && linkDoc) {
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
          } else if (linkWs && linkDoc) {
            // "Open in Builder" from a WORKSPACE (repo-less) doc: /builder?ws=&doc= (atlas #446). Bind
            // it as a workspace-level spec so the Spec tab renders it and the studio treats it as the
            // active spec — the repo-less twin of the owner/repo/doc branch above. Without this the doc
            // param was dropped, so the doc never showed up as the spec.
            if (cancelled) return;
            setActiveRepo('');
            setActiveDoc({ slug: linkWs, docId: linkDoc });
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

  // Bind the active chat's spec to the Spec tab whenever the session (once loaded) has a document_id —
  // for ANY path that opens a session, not just the rail click (pickSession). Deep-links (/builder?chat=…),
  // shared links, inbox links, and refresh only set activeSessionId, so a promoted chat's Spec tab sat
  // blank until /spec re-bound it (atlas). Binds ONCE per session (boundSessionRef) so it doesn't fight
  // deliberate in-session navigation to a different spec (e.g. clicking a grounding-citation chip).
  const boundSessionRef = useRef<string | null>(null);
  useEffect(() => {
    if (!activeSessionId) { boundSessionRef.current = null; return; }
    if (boundSessionRef.current === activeSessionId) return;
    const sess = sessions.find((s) => s.id === activeSessionId);
    if (!sess) return;                       // sessions not loaded yet → wait for them
    boundSessionRef.current = activeSessionId;
    const docId = sess.document_id || null;
    if (!docId) return;                      // an unpromoted chat — leave the Spec tab as-is
    if (activeDoc?.docId === docId) return;  // already showing this spec
    const row = allSpecs.find((s) => s.id === docId);
    if (row?.owner && row?.repo) {
      setActiveRepo(`${row.owner}/${row.repo}`);
      setActiveDoc({ owner: row.owner, repo: row.repo, docId });
    } else {
      setActiveRepo('');
      setActiveDoc({ slug: workspaceSlug, docId });   // repo-less workspace spec
    }
  }, [activeSessionId, sessions, allSpecs, workspaceSlug, activeDoc?.docId]);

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
  // A repo-less (workspace-level) active spec — rendered in-canvas via the workspace doc route.
  const wsActive = activeDoc && !activeDoc.owner && activeDoc.slug
    ? { slug: activeDoc.slug, docId: activeDoc.docId } : null;
  // The active spec's id: the repo-bound doc when it belongs to the focused project (drives Plan +
  // Decisions), else the repo-less workspace doc (drives the Spec tab).
  const activeDocId =
    (activeDoc && activeDoc.owner === owner && activeDoc.repo === repo ? activeDoc.docId : '')
    || (wsActive?.docId ?? '');

  // Canvas follows the artifact: open when a spec/doc is active (chat-first Ask), closed for a
  // fresh chat. Manual collapse/open is respected between artifact changes.
  useEffect(() => { setCanvasOpen(!!activeDocId); }, [activeDocId]);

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
    if (s.owner && s.repo) {
      setActiveDoc({ owner: s.owner, repo: s.repo, docId: s.id });
      setActiveRepo(`${s.owner}/${s.repo}`);
    } else {
      // Repo-less workspace spec — bind it to the workspace, render in the in-builder Spec tab.
      setActiveRepo('');
      setActiveDoc({ slug: workspaceSlug, docId: s.id });
    }
    setActiveTab('spec');  // selecting a spec → show the spec first
  };



  return (
    <div className="builder-scope flex h-screen flex-col gap-2 overflow-hidden bg-background p-2">
      {/* ── Top: context bar ────────────────────────────────────────────────── */}
      <header className="flex h-14 shrink-0 items-center gap-3 rounded-xl border border-border bg-card px-4 shadow-panel">
        <div className="flex items-center gap-2">
          <span className="flex h-7 w-7 items-center justify-center rounded-lg bg-primary/10 text-primary">
            <Sparkles className="h-4 w-4" />
          </span>
          <span className="text-base font-semibold tracking-tight">Ask</span>
        </div>

        {/* Spec selection lives in the composer's + menu (+ ▸ Specs); the active spec/chat shows in
            the right pane, so no top-bar breadcrumb here. */}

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
          {/* At-a-glance approval-workflow stage (atlas #681) — renders only when a run exists. */}
          {activeDocId && !activeSessionId && workspaceSlug && (
            <ApprovalStageBadge slug={workspaceSlug} docId={activeDocId} />
          )}
          {/* The "…" menu (Plan issues / Release from spec) is gone — planning is the /plan command,
              and a release is created from the repo's Releases page. */}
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

      {/* Generate app (atlas #590/#591) — prompt → scaffolded Vite+React+Supabase app + live preview. */}
      <Dialog open={genOpen} onOpenChange={setGenOpen}>
        <DialogContent className="max-w-4xl">
          <DialogHeader><DialogTitle>Generate an app</DialogTitle></DialogHeader>
          {workspaceSlug
            ? <GenerateAppPane workspaceSlug={workspaceSlug} initialPrompt={genPrompt} />
            : <p className="text-sm text-muted-foreground">Pick a workspace first.</p>}
        </DialogContent>
      </Dialog>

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
      <div className="relative flex min-h-0 flex-1 gap-2 overflow-hidden">
        {/* Left: Chats rail (atlas #527) — all pre-spec chat sessions, first-class + resumable. Keeps
            chat unified with the Builder (no separate /chat tab) while making sessions visible instead
            of buried in the switcher dropdown. Workspace-scoped, so shown only with a workspace. */}
        {workspaceSlug && (
          <BuilderLibrary
            workspaceSlug={workspaceSlug}
            specs={allSpecs}
            sessions={sessions}
            activeSpecId={activeDocId || null}
            activeSessionId={activeSessionId}
            onSelectSpec={(id) => { const s = allSpecs.find((x) => x.id === id); if (s) pickSpec(s); }}
            onSelectChat={pickSession}
            onSelectDoc={(id) => { setActiveSessionId(null); setActiveDoc({ slug: workspaceSlug, docId: id }); setActiveTab('spec'); }}
            onNewChat={newChat}
            onRenameChat={renameSession}
            onDeleteChat={deleteSession}
            onPromoteChat={promoteSession}
            onSetChatFolder={setChatFolder}
            refreshTick={specRefreshTick}
          />
        )}
        {/* Middle: chat (sticky composer) + clarifying questions. When a chat session is active the
            conversation OWNS the middle pane (even after /spec binds a draft doc — the spec shows in
            the right-pane Spec tab, atlas #630); otherwise the spec studio. */}
        <div className="panel flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden">
          {activeSessionId ? (
            <SessionChat
              slug={workspaceSlug}
              sessionId={activeSessionId}
              sessionTitle={activeSessionTitle}
              focusMessageId={focusMsgId}
              onFocusHandled={() => setFocusMsgId(null)}
              boundDocId={sessions.find((s) => s.id === activeSessionId)?.document_id || null}
              productId={sessions.find((s) => s.id === activeSessionId)?.product_id || null}
              refreshSignal={specRefreshTick}
              onPromoted={handleSpecDrafted}
              onSpecEdited={() => { setSpecRefreshTick((t) => t + 1); loadSpecs(); }}
              onForked={(newId) => { setActiveDoc(null); setActiveRepo(''); setActiveSessionId(newId); loadSessions(workspaceSlug); }}
              onOpenSpec={(docId) => { setActiveRepo(''); setActiveDoc({ slug: workspaceSlug, docId }); setActiveTab('spec'); }}
              onImportRepo={() => setImportOpen(true)}
              onGenerateApp={() => { setGenPrompt(''); setGenOpen(true); }}
              onPreview={() => { setActiveTab('preview'); setPreviewTick((t) => t + 1); }}
              onNewSpec={(cat) => { setActiveSessionId(null); setActiveDoc(null); setActiveRepo(''); setPresetCategory(cat.slug); }}
              onNewBlankSpec={() => { setActiveSessionId(null); setActiveDoc(null); setActiveRepo(''); setPresetCategory(''); }}
              specs={allSpecs}
              onSelectSpec={(id) => { const s = allSpecs.find((x) => x.id === id); if (s) pickSpec(s); }}
              activeSpecId={activeDocId || null}
              onOpenScanPicker={SCAN_ENABLED ? () => setScanOpen(true) : undefined}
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
            onGenerateApp={(p) => { setGenPrompt(p); setGenOpen(true); }}
            specs={allSpecs}
            onSelectSpec={(id) => { const s = allSpecs.find((x) => x.id === id); if (s) pickSpec(s); }}
            activeSpecId={activeDocId || null}
            onRemoveScanRepo={SCAN_ENABLED ? removeScanRepo : undefined}
            activeDocId={activeDocId || undefined}
            activeSpecTitle={activeSpecRow?.title || undefined}
            onClearActiveSpec={() => setActiveDoc(null)}
            onNewBlankSpec={() => { setActiveSessionId(null); setActiveDoc(null); setActiveRepo(''); setPresetCategory(''); }}
            onSpecEdited={() => { setSpecRefreshTick((t) => t + 1); loadSpecs(); }}
            onOpenPlan={() => { setActiveTab('plan'); setPlanNonce((n) => n + 1); }}
            onOpenAiReview={() => { setActiveTab('spec'); setAiReviewNonce((n) => n + 1); }}
            onPreview={() => { setActiveTab('preview'); setPreviewTick((t) => t + 1); }}
            presetCategory={presetCategory}
            presetPrompt={presetPrompt}
          >
            {/* Open clarifying questions as answerable cards, right in the conversation so they can't
                be missed (atlas #612). Repo-bound specs use the richer MCQ + Refine card; repo-less
                workspace specs use the §15-taxonomy card on the workspace endpoints. Either way the
                resolved record still lands in the right-pane Decisions tab. */}
            {activeDoc?.owner && activeDoc.repo ? (
              <SpecQuestionsPanel owner={activeDoc.owner} repo={activeDoc.repo} docId={activeDoc.docId} />
            ) : activeDocId ? (
              <OpenQuestionsPanel slug={workspaceSlug} docId={activeDocId} variant="conversation" />
            ) : null}
          </SpecStudioChat>
          )}
        </div>

        {/* Reopen affordance when the canvas is collapsed. */}
        {!canvasOpen && (
          <button onClick={() => setCanvasOpen(true)} title="Open canvas"
            className="absolute right-2 top-2 z-20 hidden items-center gap-1.5 rounded-lg border border-border bg-card px-2.5 py-1.5 text-xs font-medium text-muted-foreground shadow-panel transition-colors hover:text-foreground lg:inline-flex">
            <PanelRightOpen className="h-3.5 w-3.5" /> Canvas
          </button>
        )}
        {/* Dim backdrop behind the overlay canvas (click to collapse). */}
        {canvasOpen && canvasMode === 'overlay' && (
          <div onClick={() => setCanvasOpen(false)} className="absolute inset-0 z-20 hidden bg-foreground/20 lg:block" />
        )}
        {/* Right: artifact canvas — split column or floating overlay per the Settings preference. */}
        <div className={cn(
          'panel hidden flex-col overflow-hidden',
          canvasOpen ? 'lg:flex' : 'lg:hidden',
          canvasMode === 'overlay'
            ? 'absolute inset-y-0 right-0 z-30 w-[560px] max-w-[calc(100%-0.5rem)] shadow-2xl'
            : 'w-[42%] max-w-[720px] shrink-0',
        )}>
          <Tabs value={activeTab} onValueChange={setActiveTab} className="flex h-full flex-col">
            <div className="flex items-center gap-1 border-b px-2 py-2">
              {/* Primary + opened "More" tabs in one draggable, persisted order. Each opened "More"
                  pill is closable with its ×; drag any pill to reorder (saved to localStorage). */}
              {orderedPills.map((t) => {
                const isMore = MORE_TABS.some((x) => x.v === t.v);
                return (
                  <TabPill
                    key={t.v}
                    active={activeTab === t.v}
                    onClick={() => setActiveTab(t.v)}
                    icon={t.icon}
                    onClose={isMore ? () => closeMoreTab(t.v) : undefined}
                    draggable
                    dragging={dragTab === t.v}
                    onDragStart={() => setDragTab(t.v)}
                    onDragOver={(e) => e.preventDefault()}
                    onDrop={() => onDropTab(t.v)}
                  >
                    {t.label}
                  </TabPill>
                );
              })}
              {VISIBLE_MORE.length > 0 && (
              <DropdownMenu>
                <DropdownMenuTrigger asChild>
                  <button
                    className={cn(
                      'ml-auto inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1.5 text-xs font-medium transition-colors',
                      'text-muted-foreground hover:bg-accent hover:text-accent-foreground',
                    )}
                  >
                    <Plus className="h-3.5 w-3.5" />
                    More
                    <ChevronDown className="h-3.5 w-3.5 opacity-70" />
                  </button>
                </DropdownMenuTrigger>
                <DropdownMenuContent align="end">
                  {VISIBLE_MORE.map((t) => (
                    <DropdownMenuItem key={t.v} onClick={() => openMoreTab(t.v)} className="gap-2">
                      <t.icon className="h-4 w-4" /> {t.label}
                      {openedMore.includes(t.v) && <Check className="ml-auto h-3.5 w-3.5 opacity-60" />}
                    </DropdownMenuItem>
                  ))}
                </DropdownMenuContent>
              </DropdownMenu>
              )}
              {/* Collapse the canvas (reopen via the floating "Canvas" button). */}
              <button onClick={() => setCanvasOpen(false)} title="Collapse canvas"
                className={cn('inline-flex items-center rounded-lg p-1.5 text-muted-foreground transition-colors hover:bg-accent hover:text-accent-foreground', VISIBLE_MORE.length === 0 && 'ml-auto')}>
                <PanelRightClose className="h-3.5 w-3.5" />
              </button>
            </div>

            <div className="min-h-0 flex-1 overflow-y-auto p-4">
              <TabsContent value="spec" className="mt-0">
                {owner && repo ? (
                  <>
                    {/* Contextual action toolbar — Review ▾ (readiness + comments), AI review, History, Annotate, Share. */}
                    {activeDocId && <SpecActions owner={owner} repo={repo} docId={activeDocId} annotate={specAnnotate} onAnnotateChange={setSpecAnnotate} openAiReviewSignal={aiReviewNonce} />}
                    <BuilderSpec owner={owner} repo={repo} docId={activeDocId || undefined} refreshTick={specRefreshTick} annotate={specAnnotate} onAnnotateChange={setSpecAnnotate}
                      onDraftChanged={() => { setSpecRefreshTick((t) => t + 1); loadSpecs(); }} />
                  </>
                ) : wsActive ? (
                  // Repo-less (workspace-level) spec — specs are repo-independent, so it gets the same
                  // Review/Comment/History/Share toolbar via the workspace-scoped doc routes (the
                  // repo-only readiness/request-review/AI-review items degrade inside SpecActions).
                  <>
                    <SpecActions slug={wsActive.slug} docId={wsActive.docId} annotate={specAnnotate} onAnnotateChange={setSpecAnnotate} />
                    <BuilderSpec slug={wsActive.slug} docId={wsActive.docId} refreshTick={specRefreshTick} annotate={specAnnotate} onAnnotateChange={setSpecAnnotate}
                    onDraftChanged={() => { setSpecRefreshTick((t) => t + 1); loadSpecs(); }}
                    onEditInChat={() => {
                      // "Edit this version in chat" from History: focus the chat attached to this spec
                      // (so the next message edits the just-reverted head), and refresh the Spec tab.
                      const sess = sessions.find((s) => s.document_id === wsActive.docId);
                      if (sess) setActiveSessionId(sess.id);
                      setSpecRefreshTick((t) => t + 1);
                      loadSpecs();
                    }} />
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

              {/* Readiness = merged Changes + Impact (atlas #629): the full readiness workspace (coverage,
                  assumptions, open questions, capture-a-change) + the graph blast-radius/referenced-terms.
                  BuilderImpact runs graphOnly so it adds only its unique graph bits, no duplication. */}
              <TabsContent value="readiness" className="mt-0">
                {activeDocId && workspaceSlug ? (
                  <div className="space-y-6">
                    <BuilderChanges slug={workspaceSlug} docId={activeDocId} />
                    <BuilderImpact slug={workspaceSlug} docId={activeDocId} owner={owner} repo={repo} graphOnly />
                  </div>
                ) : workspaceSlug ? (
                  <BuilderChangesDigest
                    slug={workspaceSlug}
                    onOpenSpec={(docId) => { setActiveSessionId(null); setActiveDoc({ slug: workspaceSlug, docId }); }}
                  />
                ) : (
                  <p className="py-8 text-center text-sm text-muted-foreground">Select a workspace.</p>
                )}
              </TabsContent>

              <TabsContent value="preview" className="mt-0 h-full">
                {activeDocId ? (
                  <SpecPreviewPane docId={activeDocId} refreshSignal={previewTick} />
                ) : (
                  <EmptyState
                    icon={Monitor}
                    title="Preview"
                    blurb="Open a spec, then run /preview in the chat to render an HTML prototype of it here."
                  />
                )}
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

              <TabsContent value="history" className="mt-0">
                {activeDocId && workspaceSlug ? (
                  <ApprovalJourney slug={workspaceSlug} docId={activeDocId} />
                ) : (
                  <EmptyState icon={History} title="History" blurb="Pick or draft a spec to see its approval journey — every stage decision, question, answer, and the final approval, with who did it and when." />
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
  onClose,
  icon: Icon,
  children,
  draggable,
  dragging,
  onDragStart,
  onDragOver,
  onDrop,
}: {
  active: boolean;
  onClick: () => void;
  onClose?: () => void;
  icon: React.ComponentType<{ className?: string }>;
  children: React.ReactNode;
  draggable?: boolean;
  dragging?: boolean;
  onDragStart?: React.DragEventHandler<HTMLSpanElement>;
  onDragOver?: React.DragEventHandler<HTMLSpanElement>;
  onDrop?: React.DragEventHandler<HTMLSpanElement>;
}) {
  return (
    <span
      draggable={draggable}
      onDragStart={onDragStart}
      onDragOver={onDragOver}
      onDrop={onDrop}
      className={cn(
        'inline-flex items-center rounded-lg text-xs font-medium transition-colors',
        draggable && 'cursor-grab active:cursor-grabbing',
        dragging && 'opacity-50',
        active
          ? 'bg-[hsl(var(--copper))] text-white shadow-sm'
          : 'text-muted-foreground hover:bg-accent hover:text-accent-foreground',
      )}
    >
      <button onClick={onClick} className={cn('inline-flex items-center gap-1.5 py-1.5 pl-2.5', onClose ? 'pr-1' : 'pr-2.5')}>
        <Icon className="h-3.5 w-3.5" /> {children}
      </button>
      {onClose && (
        <button
          type="button"
          aria-label="Close tab"
          onClick={(e) => { e.stopPropagation(); onClose(); }}
          className={cn('mr-1 rounded p-0.5 opacity-60 hover:opacity-100', active ? 'hover:bg-white/20' : 'hover:bg-accent-foreground/10')}
        >
          <X className="h-3 w-3" />
        </button>
      )}
    </span>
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
