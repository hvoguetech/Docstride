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
import { useRouter } from 'next/navigation';
import { apiFetch } from '@/lib/use-api';
import { useCurrentUser } from '@/lib/use-current-user';
import { SpecStudioChat } from '../dashboard/spec-studio-chat';
import { SpecQuestionsPanel } from '../[owner]/[repo]/docs/[docId]/spec-questions-panel';
import { ImportRepoDialog } from '@/components/builder/import-repo-dialog';
import { Dialog, DialogContent, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { GenerateAppPane } from '@/components/preview/generate-app-pane';
import { toast } from 'sonner';
import { SessionChat } from '@/components/builder/session-chat';
import { BuilderLibrary } from '@/components/builder/builder-library';
import { OpenQuestionsPanel } from './builder-changes';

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
  const { user } = useCurrentUser();
  // The Builder's single "active spec" — set by a completed generate/upload OR by picking a spec
  // in the Plan tab. The middle questions, the Plan tab, and the Decisions tab all track it.
  // Repo-bound → {owner, repo, docId}; a repo-less (workspace-level) spec → {slug, docId} (no owner/repo).
  const [activeDoc, setActiveDoc] = useState<{ owner?: string; repo?: string; slug?: string; docId: string } | null>(null);
  // Right-pane tab focus.
  // Every spec across the user's projects — powers the category-grouped spec switcher.
  const [allSpecs, setAllSpecs] = useState<BuilderSpecRow[]>([]);
  // Bumped when a chat slash-command (/refine) edits the active spec → refetch the Spec tab.
  const [specRefreshTick, setSpecRefreshTick] = useState(0);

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
    loadSpecs(); // pick up the freshly-created spec in the switcher
  };

  // A project-less generate drafts a WORKSPACE-level spec — open it IN the Builder canvas (the Spec
  // tab renders repo-less specs via the workspace doc route). Repo-only tabs (Plan/Runs/…) stay in
  // their empty state until a project is bound.
  const onWorkspaceSpecCreated = (info: { slug: string; docId: string; specUrl?: string | null }) => {
    setActiveSessionId(null);
    setActiveRepo('');
    setActiveDoc({ slug: info.slug, docId: info.docId });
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
          } else if (linkWs && linkDoc) {
            // "Open in Builder" from a WORKSPACE (repo-less) doc: /builder?ws=&doc= (atlas #446). Bind
            // it as a workspace-level spec so the Spec tab renders it and the studio treats it as the
            // active spec — the repo-less twin of the owner/repo/doc branch above. Without this the doc
            // param was dropped, so the doc never showed up as the spec.
            if (cancelled) return;
            setActiveRepo('');
            setActiveDoc({ slug: linkWs, docId: linkDoc });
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
  // A repo-less (workspace-level) active spec, resolved to {slug, docId}.
  const wsActive = activeDoc && !activeDoc.owner && activeDoc.slug
    ? { slug: activeDoc.slug, docId: activeDoc.docId } : null;
  // The active spec's id: the repo-bound doc when it belongs to the focused project, else the
  // repo-less workspace doc.
  const activeDocId =
    (activeDoc && activeDoc.owner === owner && activeDoc.repo === repo ? activeDoc.docId : '')
    || (wsActive?.docId ?? '');

  // Open the active spec in the single Document editor — its post-approval tabs (Spec / Readiness /
  // Context / Runs / Plan / Decisions / Preview / Details / Approvals) replace the old in-Ask canvas.
  const openActiveInEditor = () => {
    if (activeDocId && workspaceSlug) router.push(`/workspaces/${workspaceSlug}/docs/${activeDocId}`);
  };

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

  // The active spec's row (from the cross-project list) → its title seeds the composer's spec chip.
  const activeSpecRow = allSpecs.find((s) => s.id === activeDocId) || null;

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
  };



  return (
    <div className="builder-scope flex h-screen flex-col gap-2 overflow-hidden bg-background p-2">
      {/* No top "Ask" title bar — the left nav already labels this view, the workspace switcher lives in
          the sidebar, and the active spec's status / "Open" live in the right Spec pane. Dropping it
          keeps Ask chat-first and gives the panes the full height. */}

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
            onSelectDoc={(id) => { setActiveSessionId(null); setActiveDoc({ slug: workspaceSlug, docId: id }); }}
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
              // Opening a document leaves Ask for the single Document editor (never an in-Ask editor).
              onOpenSpec={(docId) => router.push(`/workspaces/${workspaceSlug}/docs/${docId}`)}
              onImportRepo={() => setImportOpen(true)}
              onGenerateApp={() => { setGenPrompt(''); setGenOpen(true); }}
              // Artifacts (Spec/Preview/Plan/…) now live in the single Document editor, not an in-Ask
              // canvas — so these open the doc there instead of switching a right-pane tab.
              onPreview={() => openActiveInEditor()}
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
            // Plan / AI-review / Preview live in the Document editor now (no in-Ask canvas) — open there.
            onOpenPlan={() => openActiveInEditor()}
            onOpenAiReview={() => openActiveInEditor()}
            onPreview={() => openActiveInEditor()}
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

      </div>
    </div>
  );
}
