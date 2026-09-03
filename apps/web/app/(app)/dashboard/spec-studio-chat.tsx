'use client';

/**
 * Spec Studio — a Lovable-style box on the dashboard. Type an idea to GENERATE a spec, or
 * UPLOAD one, pick (or create) the target project, and it invokes the orchestrator: a background
 * run through the RunEngine port whose live timeline streams right here.
 *
 * - Generate → POST /studio/specs/generate → a `spec_writer` run drafts the spec (streamed).
 * - Upload   → POST /studio/specs/upload   → a `spec_planner` run decomposes it (streamed).
 * Both return {run_id, stream_url, document_id, spec_url}; we subscribe to the run's SSE
 * (GET /runs/{id}/stream?token=…, the same auth pattern the run inspector uses) and render the
 * reasoning/answer deltas until run_completed, then link through to the spec and the run.
 */

import { useEffect, useRef, useState } from 'react';
import Link from 'next/link';
import { apiFetch, API_URL, getToken } from '@/lib/use-api';
import { WorkspaceSearchDialog } from '@/components/builder/workspace-search-dialog';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Textarea } from '@/components/ui/textarea';
import { Input } from '@/components/ui/input';
import { Dialog, DialogContent, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { Sparkles, Upload, Loader2, FileText, Activity, Plus, X, Send, Check, UserPlus, GitBranch, Puzzle, Plug, Folder, Rocket } from 'lucide-react';
import { useRouter } from 'next/navigation';
import { toast } from 'sonner';
import {
  DropdownMenu, DropdownMenuTrigger, DropdownMenuContent, DropdownMenuItem,
  DropdownMenuSub, DropdownMenuSubTrigger, DropdownMenuSubContent, DropdownMenuSeparator, DropdownMenuLabel,
} from '@/components/ui/dropdown-menu';
import { ComposerPlusMenu } from '@/components/builder/composer-plus-menu';
import { ComposerActionsHeader } from '@/components/builder/composer-actions-header';
import { cn } from '@/lib/utils';
import { subscribeRunStream, subscribeEventStream } from '@/lib/run-stream';
import { Reasoning } from '@/components/ai/reasoning';
import { Response } from '@/components/ai/response';

interface Repo {
  id?: string;
  name: string;
  workspace_id?: string | null;
  owner?: { username: string } | null;
}

interface LaunchResponse {
  run_id: string;
  status: string;
  stream_url: string;
  document_id: string;
  spec_url: string;
}

type Launch = LaunchResponse & { owner: string; repo: string };

// Minimal LCS line diff for the refine proposal preview (atlas #446).
function lineDiff(a: string, b: string): { t: 'ctx' | 'add' | 'del'; s: string }[] {
  const al = a.split('\n'); const bl = b.split('\n');
  const m = al.length; const n = bl.length;
  const dp: number[][] = Array.from({ length: m + 1 }, () => new Array<number>(n + 1).fill(0));
  for (let i = m - 1; i >= 0; i--) for (let j = n - 1; j >= 0; j--)
    dp[i][j] = al[i] === bl[j] ? dp[i + 1][j + 1] + 1 : Math.max(dp[i + 1][j], dp[i][j + 1]);
  const out: { t: 'ctx' | 'add' | 'del'; s: string }[] = [];
  let i = 0; let j = 0;
  while (i < m && j < n) {
    if (al[i] === bl[j]) { out.push({ t: 'ctx', s: al[i] }); i++; j++; }
    else if (dp[i + 1][j] >= dp[i][j + 1]) { out.push({ t: 'del', s: al[i] }); i++; }
    else { out.push({ t: 'add', s: bl[j] }); j++; }
  }
  while (i < m) { out.push({ t: 'del', s: al[i] }); i++; }
  while (j < n) { out.push({ t: 'add', s: bl[j] }); j++; }
  return out;
}

interface PendingRefine { proposed: string; current: string; owner: string; repo: string; docId: string; section?: string | null }

// Unified result of the agent-native router (POST …/assistant, atlas #495): the agent self-routes
// edit/plan/answer/clarify and returns this normalized shape — no classifier, no SDK-specific fields.
interface AssistantResult {
  intent: string;
  reply?: string;
  proposed_content?: string | null;
  action?: string | null;
  options?: string[];
  enabled?: boolean;
}

// A turn in the shared, persisted spec-session conversation (atlas #464 P2). Seeded from the server
// on open, streamed live to every participant, and posted back when the local user contributes.
interface SessionMsg {
  id: string;
  role: 'user' | 'assistant' | 'system' | string;
  author_username?: string | null;
  content: string;
  meta?: { kind?: string; q?: string; citations?: string[]; [k: string]: unknown } | null;
  created_at?: string | null;
}

// Chat slash-commands — a keyboard-navigable menu appears while typing "/".
const COMMANDS = [
  { cmd: '/spec', args: '[type] — [extra steer]', hint: 'draft a spec from this conversation',
    usage: 'Usage: /spec — drafts a spec from the whole conversation. Add a type/steer: '
      + '/spec Product Spec — focus on billing  ·  or on an empty chat /spec API — a login system' },
  { cmd: '/ask', args: '<question>', hint: 'answer from the spec + its decision trail (read-only)',
    usage: 'Usage: /ask <question> — e.g. /ask what did we decide about auth?' },
  { cmd: '/refine', args: '<instruction>  ·  or  <section> - <change>',
    hint: 'propose changes to the spec (review a diff); add "<section> -" to scope to one section',
    usage: 'Usage: /refine <instruction> (whole-spec proposed changes to review)  ·  /refine <section> - <change> (just that section)  ·  e.g. /refine add rate-limiting NFRs   |   /refine Goals - add scalability' },
  { cmd: '/invite', args: '@member | link', hint: 'share this spec — a member, or a link anyone signed-in can open',
    usage: 'Usage: /invite @username (share with a member)  ·  /invite link (a link anyone signed in can open to watch)' },
  { cmd: '/preview', args: '[vN] [steer]', hint: 'render an interactive prototype of the spec in the Preview pane',
    usage: 'Usage: /preview (prototype the current spec)  ·  /preview v3 (a version)  ·  /preview make it dark (steer)' },
  { cmd: '/search', args: '[query]', hint: 'search across all specs in this workspace',
    usage: 'Usage: /search <query> — search across every spec in this workspace' },
  { cmd: '/aireview', args: '', hint: 'AI review of this spec — multi-lens findings (opens in the Spec tab)',
    usage: 'Usage: /aireview — run an AI review of the active spec (requirements / security / architecture / acceptance lenses)' },
  { cmd: '/review', args: '', hint: 'submit this spec for review (draft → in review)',
    usage: 'Usage: /review — submit the active spec for engineering review (every section needs ≥1 acceptance criterion)' },
  { cmd: '/finalize', args: '', hint: 'finalize the outline into a complete spec (refine the active spec)',
    usage: 'Usage: /finalize — flesh the current outline into a complete spec (sections + acceptance criteria), as a reviewable diff' },
];

// The instruction /finalize sends to the refine engine — unambiguous "complete this outline" path.
const FINALIZE_INSTRUCTION =
  'Finalize this spec: expand the current outline into a complete, well-structured spec — ' +
  'flesh out every section with concrete detail and add acceptance criteria where missing. ' +
  'Keep the existing intent and structure; do not start over.';

// A node of a document type's structure template (atlas #372) — title + hint, optional flag, nesting.
interface TplSection { title: string; hint?: string; required?: boolean; children?: TplSection[] }

// Render a template's section tree as a compact outline (the "this is what we'll draft" preview).
function TemplateOutline({ sections, level = 0 }: { sections: TplSection[]; level?: number }) {
  return (
    <ul className={level ? 'ml-3 mt-0.5 space-y-1 border-l pl-3' : 'space-y-1.5'}>
      {sections.map((s, i) => (
        <li key={`${s.title}-${i}`}>
          <div className="flex items-baseline gap-1.5">
            <span className="text-sm font-medium">{s.title}</span>
            {s.required === false && (
              <span className="text-[10px] uppercase tracking-wide text-muted-foreground">optional</span>
            )}
          </div>
          {s.hint && <div className="text-xs text-muted-foreground">{s.hint}</div>}
          {s.children?.length ? <TemplateOutline sections={s.children} level={level + 1} /> : null}
        </li>
      ))}
    </ul>
  );
}

export function SpecStudioChat({
  repos: initialRepos,
  onSpecCreated,
  onWorkspaceSpecCreated,
  workspaceSlug,
  activeRepo,
  activeDocId,
  activeSpecTitle,
  onClearActiveSpec,
  onNewBlankSpec,
  onSpecEdited,
  onOpenPlan,
  onOpenAiReview,
  onPreview,
  presetCategory,
  presetPrompt,
  branch,
  scanRepos,
  onOpenScanPicker,
  onImportRepo,
  onGenerateApp,
  specs,
  onSelectSpec,
  activeSpecId,
  onRemoveScanRepo,
  layout = 'card',
  children,
}: {
  repos: Repo[];
  // Fired when a generate/upload run finishes and a spec doc exists — lets a host (the Builder)
  // surface the doc's captured clarifying questions as separate answerable cards.
  onSpecCreated?: (info: { owner: string; repo: string; docId: string }) => void;
  // Fired when a project-less generate drafts a WORKSPACE-level spec (atlas #401 Phase 2b): there
  // is no owner/repo, only the workspace + the new doc. Host routes to the workspace doc-view.
  onWorkspaceSpecCreated?: (info: { slug: string; docId: string; specUrl?: string | null }) => void;
  // The Builder's active workspace — enables the repo-less "draft without a project" path.
  workspaceSlug?: string;
  // Builder host context: when set, the project is chosen upstream, so we drop the redundant
  // project picker; the GitHub attach CTA lives here too.
  activeRepo?: string;
  // The active spec is chosen in the Builder's TOP-BAR switcher (not here). We reflect it as an
  // @-reference chip in the composer and key refine/build/intent-routing off it; the title and a
  // clear-callback (chip ✕ → "New spec") come with it.
  activeDocId?: string;
  activeSpecTitle?: string;
  onClearActiveSpec?: () => void;
  onNewBlankSpec?: () => void;               // start a blank, project-less spec (clears repo + active)
  // Fired after a chat slash-command edits the spec (e.g. /refine) so the host can refresh the Spec tab.
  onSpecEdited?: () => void;
  // Fired when a free-text message is classified as a "plan" intent (atlas #495) so the host opens
  // the Plan tab (the planner lives there).
  onOpenPlan?: () => void;
  onOpenAiReview?: () => void;
  onPreview?: () => void;
  // The document type to draft the NEXT new spec as — the Builder's "+ New" menu sets this when the
  // user picks a doc type. Seeds the composer's category (which they can still change).
  presetCategory?: string;
  // The Builder's "+ New → Spec → <type>" seeds the composer with a "/spec <type> — " command line
  // so the user can see and complete the spec-creation command (they can still edit it).
  presetPrompt?: string;
  // The active PROJECT repo's branch — shown as the base chip in the "repos in scope" bar (panel).
  branch?: string;
  // Repos attached to SCAN for grounding (atlas #502) — EXTRA sources beyond the project repo, no
  // project created. Shown as removable chips in the scope bar; ride the workspace-generate call.
  scanRepos?: { owner: string; repo: string; github_url: string; branch: string | null }[];
  onOpenScanPicker?: () => void;             // open the multi-select "attach repos to scan" picker
  onImportRepo?: () => void;                 // open the "Import repo from GitHub" dialog (the + > GitHub CTA)
  onGenerateApp?: (prompt: string) => void;  // + > Generate app (atlas #590): scaffold a live app from the prompt
  // The cross-project spec switcher, folded into the + menu — pick a spec to make it active.
  specs?: { id: string; title: string; readiness?: string; category?: { name: string } | null }[];
  onSelectSpec?: (id: string) => void;
  activeSpecId?: string | null;
  onRemoveScanRepo?: (githubUrl: string) => void;  // detach one scan repo
  // 'card'  → the dashboard widget (bordered Card, everything stacked).
  // 'panel' → the Builder middle pane: a full-height chat column whose transcript (empty-state,
  //           streamed run, and `children` such as the clarifying-questions panel) scrolls above
  //           a sticky composer pinned to the bottom.
  layout?: 'card' | 'panel';
  children?: React.ReactNode;
}) {
  const [repos, setRepos] = useState<Repo[]>(initialRepos);
  useEffect(() => { setRepos(initialRepos); }, [initialRepos]);

  // Only repos we can resolve an owner for can host a spec.
  const usable = repos.filter((r) => r.owner?.username);
  const [target, setTarget] = useState<string>(''); // "owner/name"
  useEffect(() => {
    // Auto-pick a project ONLY in the standalone dashboard card. In the Builder panel the host
    // owns the project (incl. the deliberate "no project → workspace spec" mode), so we never
    // second-guess it with a default — else the repo-less draft path would be unreachable.
    if (layout !== 'panel' && !activeRepo && !target && usable.length) {
      setTarget(`${usable[0].owner!.username}/${usable[0].name}`);
    }
  }, [usable, target, activeRepo, layout]);
  // Builder controls the project via the top-bar switcher → mirror it, and clear on "no project".
  useEffect(() => {
    if (activeRepo) setTarget(activeRepo);
    else if (layout === 'panel') setTarget('');
  }, [activeRepo, layout]);

  // The active spec is chosen in the Builder's top-bar switcher and passed in as activeDocId;
  // refine / build / intent-routing all key off it.
  const pickedSpec = activeDocId || '';

  const [prompt, setPrompt] = useState('');
  const [search, setSearch] = useState<{ q: string } | null>(null);   // /search → workspace spec search
  // "Kind of spec" = the target project's document category. Drives which structure template the
  // backend spec_writer drafts against (product-spec by default). Fetched per project.
  const [category, setCategory] = useState('product-spec');
  const [categories, setCategories] = useState<{ slug: string; name: string }[]>([]);
  // Resolved structure templates per document type — used to PREVIEW the selected type's structure
  // in the intro so you see what you're about to draft (atlas #372).
  const [templates, setTemplates] = useState<{ category_slug: string; name: string; sections: TplSection[] }[]>([]);
  // Upload flow: a picked file waits here until the user confirms its document TYPE (atlas #372) — we
  // no longer assume an upload is a product spec and send it to the planner blind.
  const [pendingUpload, setPendingUpload] = useState<File | null>(null);
  const [uploadCat, setUploadCat] = useState('product-spec');
  // Files uploaded via the "+" menu — shown as chips above the composer so an upload is visible,
  // not just a toast (atlas #612 follow-up).
  const [attachments, setAttachments] = useState<{ id: string; name: string }[]>([]);
  // Skills picked in the "+" → Skills menu (atlas #634 P2) — sent as skill_slugs so the agent loads
  // just these into ~/.claude/skills for the run. Empty → all active workspace skills (baseline).
  const [selSkills, setSelSkills] = useState<{ slug: string; name: string }[]>([]);
  useEffect(() => {
    const [o, r] = target.split('/');
    // Spec types come from the project when one is attached, else from the WORKSPACE — so a repo-less
    // draft still lists the real types (product/tech/api/…) instead of only 'Product Spec'.
    const path = (o && r)
      ? `/repos/${o}/${r}/document-categories`
      : (workspaceSlug ? `/workspaces/${workspaceSlug}/document-categories` : null);
    if (!path) { setCategories([]); return; }
    let cancelled = false;
    apiFetch<{ slug: string; name: string }[]>(path)
      .then((rows) => {
        if (cancelled) return;
        const list = Array.isArray(rows) ? rows : [];
        setCategories(list);
        // Keep a valid selection: prefer product-spec, else the first category.
        setCategory((cur) =>
          list.some((c) => c.slug === cur)
            ? cur
            : (list.find((c) => c.slug === 'product-spec')?.slug ?? list[0]?.slug ?? 'product-spec'),
        );
      })
      .catch(() => { if (!cancelled) setCategories([]); });
    return () => { cancelled = true; };
  }, [target, workspaceSlug]);

  // The Builder's "+ New" menu picks a doc type → seed the composer's category with it (the user can
  // still change it in the composer). Runs when the host changes presetCategory.
  useEffect(() => {
    if (presetCategory) setCategory(presetCategory);
  }, [presetCategory]);

  // "+ New → Spec → <type>" also seeds the composer with the "/spec <type> — " command line, so the
  // spec-creation command is visible and ready to complete. Keyed on presetPrompt.
  useEffect(() => {
    if (presetPrompt) setPrompt(presetPrompt);
  }, [presetPrompt]);

  // Resolved structure templates for this workspace's document types — to preview the selected type.
  useEffect(() => {
    if (!workspaceSlug) { setTemplates([]); return; }
    let cancelled = false;
    apiFetch<{ category_slug: string; name: string; sections: TplSection[] }[]>(
      `/workspaces/${encodeURIComponent(workspaceSlug)}/document-templates`)
      .then((rows) => { if (!cancelled) setTemplates(Array.isArray(rows) ? rows : []); })
      .catch(() => { if (!cancelled) setTemplates([]); });
    return () => { cancelled = true; };
  }, [workspaceSlug]);

  // Reference documents (@ mention / + picker): ANY doc the user can access, across projects — not
  // just the active project's — so each carries its project (owner/repo) for disambiguation.
  const [docs, setDocs] = useState<{ id: string; title: string; owner: string; repo: string }[]>([]);
  const [refs, setRefs] = useState<{ id: string; title: string; owner?: string; repo?: string }[]>([]);
  // Mentionable workspace members — powers the @-picker in /invite context (vs the doc picker).
  const [members, setMembers] = useState<{ username: string; avatar_url?: string | null; user_type?: string }[]>([]);
  const [mention, setMention] = useState<{ open: boolean; query: string; start: number }>({ open: false, query: '', start: -1 });
  const [mentionIdx, setMentionIdx] = useState(0);
  const [cmdIdx, setCmdIdx] = useState(0);
  const [sectionIdx, setSectionIdx] = useState(0);
  const [specSections, setSpecSections] = useState<string[]>([]);   // active spec's headings — power /refine intellisense
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  useEffect(() => {
    let cancelled = false;
    apiFetch<{ documents: { id: string; title: string; owner: string; repo: string }[] }>('/builder/documents')
      .then((d) => { if (!cancelled) setDocs(Array.isArray(d?.documents) ? d.documents : []); })
      .catch(() => { if (!cancelled) setDocs([]); });
    return () => { cancelled = true; };
  }, []);

  // "+" composer menu (atlas): skills · file/folder upload · connectors (Jira/Linear) · workspace docs.
  const router = useRouter();
  // Skills · uploads · connectors · the docs list now live in the shared <ComposerPlusMenu/> (see
  // the composer render below). This composer passes its ref-grounding (onAttachDoc) + @-mention
  // docs picker (onOpenDocsPicker) so those keep grounding spec generation, and injects its
  // spec-only items (New spec / Specs switcher) via the menu's `header`.

  // Group the switcher's specs by category for the + > Specs submenu (parity with the top switcher).
  const specMenuGroups: { name: string; items: NonNullable<typeof specs> }[] = [];
  (specs || []).forEach((s) => {
    const name = s.category?.name || 'Uncategorized';
    let g = specMenuGroups.find((x) => x.name === name);
    if (!g) { g = { name, items: [] }; specMenuGroups.push(g); }
    g.items.push(s);
  });

  // Attach a doc as a REFERENCE so the next generate/refine grounds on it (#580) — passed to
  // ComposerPlusMenu as onAttachDoc (connector import + its docs list use it).
  const attachRefDoc = (d: { id: string; title: string }) =>
    setRefs((prev) => (prev.some((x) => x.id === d.id) ? prev : [...prev, { id: d.id, title: d.title }]));

  // Append text (a skill instruction) into the composer — passed to ComposerPlusMenu as onInsert.
  const insertIntoPrompt = (text: string) => {
    setPrompt((p) => (p.trim() ? p.replace(/\s*$/, '') + '\n\n' : '') + text + ' ');
    textareaRef.current?.focus();
  };

  const openDocsPicker = () => {
    setMention({ open: true, query: '', start: -1 });
    setMentionIdx(0);
    textareaRef.current?.focus();
  };

  // Start a NEW spec of a chosen type (folded in from the old header "New" menu): drop the active
  // spec, set the type, and seed the /spec command so the user just types the description.
  const startNewSpec = (cat: { slug: string; name: string }) => {
    onClearActiveSpec?.();
    setCategory(cat.slug);
    setPrompt(`/spec ${cat.name} — `);
    textareaRef.current?.focus();
  };
  const newSpecTypes = categories.length ? categories : [{ slug: 'product-spec', name: 'Product Spec' }];

  // Fetch mentionable workspace members while the @-picker is open in /invite context — prefix-searched
  // server-side (repo's workspace members + owner) so /invite @ suggests people, not documents.
  useEffect(() => {
    if (!mention.open || !/^\/invite\b/.test(prompt)) { setMembers([]); return; }
    const [o, ...rest] = (target || '').split('/');
    const r = rest.join('/');
    if (!o || !r) { setMembers([]); return; }
    let cancelled = false;
    apiFetch<{ users: { username: string; avatar_url?: string | null; user_type?: string }[] }>(
      `/repos/${encodeURIComponent(o)}/${encodeURIComponent(r)}/mentions/suggest?q=${encodeURIComponent(mention.query)}`)
      .then((d) => { if (!cancelled) setMembers(Array.isArray(d?.users) ? d.users : []); })
      .catch(() => { if (!cancelled) setMembers([]); });
    return () => { cancelled = true; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [mention.open, mention.query, prompt, target]);

  // The active spec's section headings (## and deeper) — the known values that power /refine's
  // argument intellisense, so the section is *selected* from a list rather than delimiter-parsed.
  useEffect(() => {
    const [o, ...rest] = (target || '').split('/');
    const r = rest.join('/');
    if (!pickedSpec || !o || !r) { setSpecSections([]); return; }
    let cancelled = false;
    apiFetch<{ content_text?: string; current_revision?: { content_text?: string } }>(
      `/repos/${o}/${r}/documents/${pickedSpec}`)
      .then((d) => {
        if (cancelled) return;
        const body = d.content_text || d.current_revision?.content_text || '';
        const heads: string[] = [];
        for (const line of body.split('\n')) {
          const m = line.match(/^#{2,6}\s+(.+?)\s*#*\s*$/);
          if (m) heads.push(m[1].trim());
        }
        setSpecSections(heads);
      })
      .catch(() => { if (!cancelled) setSpecSections([]); });
    return () => { cancelled = true; };
  }, [pickedSpec, target]);

  // Attached references are context-specific — clear them when the project or active spec changes.
  useEffect(() => { setRefs([]); }, [activeDocId, target]);

  const [busy, setBusy] = useState(false);
  const [routing, setRouting] = useState(false);   // (legacy) intent classification — replaced by mode
  // Composer mode (explicit, replaces auto intent-routing): Plan = shape the spec (draft/refine),
  // Build = execute the active spec (run agents). Build requires a selected spec.
  const [mode, setMode] = useState<'plan' | 'build'>('plan');
  const [askIntent, setAskIntent] = useState(false); // classifier was unsure → ask refine vs new
  // Chat slash-commands: /ask answers (read-only Q&A over the spec + its decision trail) accumulate here.
  const [askAnswers, setAskAnswers] = useState<{ q: string; a: string; citations: string[] }[]>([]);
  const [asking, setAsking] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // The shared, persisted spec-session conversation (atlas #464 P2) — seeded on open + streamed live.
  const [sessionMsgs, setSessionMsgs] = useState<SessionMsg[]>([]);
  const sessionAbortRef = useRef<AbortController | null>(null);

  // Inline "create new project" — name + optional stack (drives code-gen scaffolding).
  const [creating, setCreating] = useState(false);
  const [newName, setNewName] = useState('');
  const [newType, setNewType] = useState('');   // '' = no stack; else a PROJECT_TYPES value

  // Live run state.
  const [launch, setLaunch] = useState<Launch | null>(null);
  const [thinking, setThinking] = useState('');
  const [output, setOutput] = useState('');
  const [streaming, setStreaming] = useState(false);
  const [following, setFollowing] = useState(false);   // this stream is someone else's run we're watching
  const [pendingRefine, setPendingRefine] = useState<PendingRefine | null>(null);
  const [applying, setApplying] = useState(false);
  // Open working draft on the active spec (publish/discard from the chat, per the draft workflow).
  const [draftInfo, setDraftInfo] = useState<{ num?: number; liveNum?: number } | null>(null);
  const [draftActing, setDraftActing] = useState(false);
  const [done, setDone] = useState(false);
  // Transport + rAF-batched buffers: token deltas accumulate in a ref and flush to state once per
  // frame so a fast stream doesn't trigger a re-render storm.
  const abortRef = useRef<AbortController | null>(null);
  const bufRef = useRef({ thinking: '', output: '' });
  const rafRef = useRef<number | null>(null);
  const followRef = useRef<string | null>(null);   // run id we're already following (watch-along)

  useEffect(() => () => {
    abortRef.current?.abort();
    if (rafRef.current != null) cancelAnimationFrame(rafRef.current);
  }, []);

  const splitTarget = () => {
    const [owner, ...rest] = target.split('/');
    return { owner, repo: rest.join('/') };
  };

  async function createProject() {
    const name = newName.trim();
    if (!name) return;
    setError(null);
    try {
      await apiFetch('/repos', {
        method: 'POST',
        body: JSON.stringify({ name, visibility: 'private', project_type: newType || undefined }),
      });
      const res = await apiFetch<{ repositories: Repo[] }>('/repos');
      const next = res.repositories || [];
      setRepos(next);
      const made = next.find((r) => r.name === name && r.owner?.username);
      if (made) setTarget(`${made.owner!.username}/${made.name}`);
      setCreating(false);
      setNewName('');
      setNewType('');
    } catch (e: any) {
      setError(e?.message || 'Could not create the project');
    }
  }

  function scheduleFlush() {
    if (rafRef.current != null) return;
    rafRef.current = requestAnimationFrame(() => {
      rafRef.current = null;
      setThinking(bufRef.current.thinking);
      setOutput(bufRef.current.output);
    });
  }

  // Pull the run's persisted timeline (thinking + drafted answer) and fill anything the live
  // stream hasn't. This is what makes the window show the result regardless of the live path:
  // it works whenever the run actually executed, independent of RUN_STREAM_FANOUT / eager timing.
  async function consolidate(runId: string): Promise<string> {
    let status = '';
    try {
      const run = await apiFetch<{ status: string }>(`/runs/${runId}`);
      status = (run.status || '').toLowerCase();
    } catch { /* keep polling */ }
    try {
      const res = await apiFetch<{ events: Array<{ type: string; role?: string | null; preview?: string | null }> }>(
        `/runs/${runId}/events`,
      );
      const rows = res.events || [];
      if (!bufRef.current.thinking) {
        const think = rows.filter((e) => e.type === 'thinking').map((e) => e.preview || '').join('\n').trim();
        if (think) { bufRef.current.thinking = think; setThinking(think); }
      }
      if (!bufRef.current.output) {
        const msg = [...rows].reverse().find((e) => e.type === 'message' && e.role === 'assistant' && e.preview);
        if (msg?.preview) { bufRef.current.output = msg.preview; setOutput(msg.preview); }
      }
    } catch { /* ignore — poll will retry */ }
    return status;
  }

  async function startStream(l: Launch) {
    abortRef.current?.abort();
    const ac = new AbortController();
    abortRef.current = ac;
    bufRef.current = { thinking: '', output: '' };
    setThinking(''); setOutput(''); setDone(false); setError(null); setStreaming(true);

    // (1) Live token stream — best-effort (needs a worker + RUN_STREAM_FANOUT=redis to deliver
    // frames cross-process). Degrades silently to the poll below when it can't.
    const live = subscribeRunStream(l.run_id, {
      signal: ac.signal,
      onFrame: (f) => {
        if (f.type === 'thinking_delta') { bufRef.current.thinking += f.text ?? ''; scheduleFlush(); return; }
        if (f.type === 'text_delta') { bufRef.current.output += f.text ?? ''; scheduleFlush(); return; }
        if (f.type === 'run_completed' || f.type === 'reconciled') { ac.abort(); return; }
        if (f.type === 'message' && f.role === 'assistant' && f.preview && !bufRef.current.output) {
          bufRef.current.output = f.preview; scheduleFlush();
        }
      },
    }).catch((e: any) => { if (e?.name !== 'AbortError') { /* the poll surfaces the result */ } });

    // (2) Durable consolidation poll — finalizes from the persisted timeline whether or not the
    // live stream delivered, so the window shows the result as long as the run executed.
    const poll = (async () => {
      const t0 = Date.now();
      const DEADLINE_MS = 180_000;
      for (;;) {
        await new Promise((r) => setTimeout(r, 2000));
        if (ac.signal.aborted) return;
        const status = await consolidate(l.run_id);
        if (status === 'completed' || status === 'failed' || status === 'aborted') { ac.abort(); return; }
        if (Date.now() - t0 > DEADLINE_MS) { ac.abort(); return; }
      }
    })();

    try {
      await Promise.race([live, poll]);
      await consolidate(l.run_id); // final pass (covers the live run_completed path)
    } finally {
      ac.abort(); // stop the dangling poll
      if (rafRef.current != null) { cancelAnimationFrame(rafRef.current); rafRef.current = null; }
      setThinking(bufRef.current.thinking);
      setOutput(bufRef.current.output);
      setStreaming(false);
      setDone(true);
      // Draft produced → the doc exists and its open questions are captured; let the host surface
      // them as answerable cards.
      if (bufRef.current.output && l.document_id) {
        onSpecCreated?.({ owner: l.owner, repo: l.repo, docId: l.document_id });
      }
      if (!bufRef.current.output && !bufRef.current.thinking) {
        setError(
          'No output yet — the run may still be pending. Make sure the background worker is running ' +
          '(and set RUN_STREAM_FANOUT=redis for live token streaming).',
        );
      }
    }
  }

  // Watch-along (atlas #272): when a spec is open in the Builder and we're NOT the one running it,
  // poll for an active authoring run on that doc and follow it live — an invited member then sees the
  // owner's draft stream in real time (the run stream fans out to every subscriber). Guarded off while
  // we have our own run going (launch/streaming/busy) so the initiator never double-subscribes.
  useEffect(() => {
    if (layout !== 'panel' || !pickedSpec || streaming || busy || launch) return;
    const { owner, repo } = splitTarget();
    if (!owner || !repo) return;
    let stop = false;
    // The interval only ticks while we're idle (the effect early-returns and tears the interval down
    // once streaming starts), so a tick attaches to at most one run; when it ends we resume and can
    // attach to the next. followRef holds the last-followed id so we never re-subscribe to the same run.
    const tick = async () => {
      if (stop) return;
      try {
        const res = await apiFetch<{ runs: Array<{ run_id: string; status?: string; started_at?: string }> }>(
          `/runs?owner=${encodeURIComponent(owner)}&repo=${encodeURIComponent(repo)}&document_id=${pickedSpec}&limit=5`);
        const now = Date.now();
        const live = (res.runs || []).find((r) => {
          const s = (r.status || '').toLowerCase();
          if (s !== 'running' && s !== 'queued' && s !== 'pending') return false;
          // Ignore stale "running" rows that never closed — only follow a recently-started run.
          const started = r.started_at ? Date.parse(r.started_at) : now;
          return Number.isNaN(started) || now - started < 15 * 60_000;
        });
        if (live && !stop && live.run_id !== followRef.current) {
          followRef.current = live.run_id;
          const l: Launch = {
            run_id: live.run_id, status: live.status || 'running',
            stream_url: `/api/v1/runs/${live.run_id}/stream`,
            document_id: pickedSpec, spec_url: `/${owner}/${repo}/docs/${pickedSpec}`,
            owner, repo,
          };
          setFollowing(true);
          setLaunch(l);                                  // render the live-run panel for the watcher too
          startStream(l).finally(() => setFollowing(false));
        }
      } catch { /* transient — retry next tick */ }
    };
    tick();
    const iv = setInterval(tick, 5000);
    return () => { stop = true; clearInterval(iv); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [pickedSpec, target, layout, streaming, busy, launch]);

  // A fresh spec / project clears any prior follow so we can attach to that doc's own live run.
  useEffect(() => { followRef.current = null; setFollowing(false); }, [pickedSpec, target]);

  // Append a session message, de-duped by id (the poster gets it from the POST response AND the SSE
  // echo; remote participants only from SSE — id-dedupe keeps exactly one).
  const appendSessionMsg = (m: SessionMsg) =>
    setSessionMsgs((prev) => (prev.some((x) => x.id === m.id) ? prev : [...prev, m]));

  // Persist a turn to the shared session (server broadcasts it to every participant). Best-effort:
  // a failure to record the conversation must never block the actual action.
  const postSessionMessage = async (role: SessionMsg['role'], content: string, meta?: SessionMsg['meta']) => {
    const { owner, repo } = splitTarget();
    if (!pickedSpec || !owner || !repo) return;
    try {
      const m = await apiFetch<SessionMsg>(
        `/repos/${encodeURIComponent(owner)}/${encodeURIComponent(repo)}/documents/${pickedSpec}/session/messages`,
        { method: 'POST', body: JSON.stringify({ role, content, meta: meta ?? null }) });
      if (m?.id) appendSessionMsg(m);
    } catch { /* conversation record is best-effort */ }
  };

  // Shared session: seed the conversation (late-join replay) then subscribe to its live SSE feed, so
  // every participant viewing this spec sees the same messages in real time (atlas #464 P2).
  useEffect(() => {
    sessionAbortRef.current?.abort();
    setSessionMsgs([]);
    const { owner, repo } = splitTarget();
    if (layout !== 'panel' || !pickedSpec || !owner || !repo) return;
    const ac = new AbortController();
    sessionAbortRef.current = ac;
    const bd = `/repos/${encodeURIComponent(owner)}/${encodeURIComponent(repo)}/documents/${pickedSpec}/session`;
    apiFetch<{ messages: SessionMsg[] }>(`${bd}/messages`)
      .then((d) => { if (!ac.signal.aborted) setSessionMsgs(Array.isArray(d?.messages) ? d.messages : []); })
      .catch(() => { /* no access / none yet */ });
    subscribeEventStream(`/api/v1${bd}/stream`, {
      signal: ac.signal,
      onFrame: (f) => {
        if (f.type === 'session_message' && f.message) appendSessionMsg(f.message as SessionMsg);
      },
    }).catch(() => { /* stream drops are non-fatal — the seeded list still holds */ });
    return () => { ac.abort(); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [pickedSpec, target, layout]);

  async function run(mode: 'generate' | 'upload' | 'refine' | 'build', file?: File, uploadCategory?: string,
                     promptOverride?: string, categoryOverride?: string) {
    if (busy) return;
    const { owner, repo } = splitTarget();
    // /spec passes a clean description + resolved type; otherwise use the composer + category state.
    const effPrompt = promptOverride ?? prompt;
    const effCategory = categoryOverride ?? category;
    // Repo-less path (#401 Phase 2b): no project attached, but a workspace is active → draft a
    // WORKSPACE-level spec. It streams server-side; we hand the new doc to the host to open in the
    // read-only workspace doc-view (the repo-keyed panes don't apply until a project is bound).
    if (mode === 'generate' && (!owner || !repo) && workspaceSlug) {
      if (!effPrompt.trim()) { setError('Describe the spec you want'); return; }
      setBusy(true); setError(null); setLaunch(null);
      try {
        const res = await apiFetch<{ document_id: string; spec_url?: string | null }>(
          `/studio/workspaces/${encodeURIComponent(workspaceSlug)}/specs/generate`,
          { method: 'POST', body: JSON.stringify({
            prompt: effPrompt, category: effCategory,
            // Attach repos to SCAN for grounding (atlas #502) — the spec stays project-less.
            ...(scanRepos?.length ? { scan_repos: scanRepos } : {}),
            // Attached workspace docs (imported items / picked docs) ground the draft too.
            ...(refs.length ? { reference_document_ids: refs.map((r) => r.id) } : {}),
            ...(selSkills.length ? { skill_slugs: selSkills.map((s) => s.slug) } : {}),
          }) });
        onWorkspaceSpecCreated?.({ slug: workspaceSlug, docId: res.document_id, specUrl: res.spec_url });
      } catch (e: any) {
        setError(e?.message || 'Something went wrong');
      } finally {
        setBusy(false);
      }
      return;
    }
    if (!owner || !repo) { setError('Pick or create a project first'); return; }
    if (mode === 'generate' && !effPrompt.trim()) { setError('Describe the spec you want'); return; }
    if (mode === 'refine') {
      if (!pickedSpec) { setError('Select a spec to refine'); return; }
      if (!effPrompt.trim()) { setError('Describe the change to make'); return; }
      // Propose-only (atlas #446): preview the revised spec (ID-preserving), show a diff + Apply
      // gate — no direct write. Apply persists via POST .../revisions (recomputes structure/conformance).
      setBusy(true); setError(null);
      try {
        const pr = await apiFetch<{ proposed_body: string; current_body: string }>(
          `/repos/${encodeURIComponent(owner)}/${encodeURIComponent(repo)}/documents/${pickedSpec}/refine`,
          { method: 'POST', body: JSON.stringify({ instruction: effPrompt, reference_document_ids: refs.map((r) => r.id),
            ...(selSkills.length ? { skill_slugs: selSkills.map((s) => s.slug) } : {}), preview: true }) });
        setPendingRefine({ proposed: pr.proposed_body, current: pr.current_body, owner, repo, docId: pickedSpec, section: null });
      } catch (e: any) {
        setError(e?.message || 'Refine failed');
      } finally { setBusy(false); }
      return;
    }
    if (mode === 'build' && !pickedSpec) { setError('Select a spec to build'); return; }
    setBusy(true); setError(null); setLaunch(null);
    try {
      let res: LaunchResponse;
      if (mode === 'generate') {
        res = await apiFetch<LaunchResponse>('/studio/specs/generate', {
          method: 'POST',
          body: JSON.stringify({ owner, repo, prompt: effPrompt, category: effCategory,
            reference_document_ids: refs.map((r) => r.id),
            ...(selSkills.length ? { skill_slugs: selSkills.map((s) => s.slug) } : {}) }),
        });
      } else if (mode === 'build') {
        // Build the selected spec — the execution router picks preview vs autonomous.
        const br = await apiFetch<{ run_id: string; stream_url: string; route?: string }>(
          '/studio/build',
          { method: 'POST', body: JSON.stringify({ owner, repo, document_id: pickedSpec, mode: 'interactive' }) });
        res = { run_id: br.run_id, status: 'running', stream_url: br.stream_url,
                document_id: pickedSpec, spec_url: `/${owner}/${repo}/docs/${pickedSpec}` };
      } else {
        const fd = new FormData();
        fd.append('file', file!);
        fd.append('owner', owner);
        fd.append('repo', repo);
        fd.append('category', uploadCategory || category);  // the type the user picked on upload
        const token = getToken();
        const r = await fetch(`${API_URL}/api/v1/studio/specs/upload`, {
          method: 'POST', headers: token ? { Authorization: `Bearer ${token}` } : {}, body: fd,
        });
        if (!r.ok) throw new Error((await r.json().catch(() => ({})))?.detail || `Upload failed (${r.status})`);
        res = await r.json();
      }
      const l = { ...res, owner, repo };
      if (mode === 'upload' && !(res as any).run_id) {
        // A non-product-spec upload is imported (no planner run) — open the doc, don't stream a run.
        if ((res as any).document_id) onSpecCreated?.({ owner, repo, docId: (res as any).document_id });
      } else {
        setLaunch(l);
        startStream(l);
      }
    } catch (e: any) {
      setError(e?.message || 'Something went wrong');
    } finally {
      setBusy(false);
    }
  }

  // Apply a previewed refine as a new revision (atlas #446) — POST .../revisions recomputes
  // structure/ACs/conformance; the host refreshes the Spec tab via onSpecEdited.
  async function applyRefine() {
    if (!pendingRefine) return;
    const section = pendingRefine.section;
    setApplying(true);
    try {
      await apiFetch(
        `/repos/${encodeURIComponent(pendingRefine.owner)}/${encodeURIComponent(pendingRefine.repo)}/documents/${pendingRefine.docId}/revisions`,
        { method: 'POST', body: JSON.stringify({
          content_json: { type: 'doc', format: 'markdown', source: pendingRefine.proposed },
          content_html: '', content_text: pendingRefine.proposed, summary: 'Refined via Builder chat',
          draft: true,   // stage into the working draft — live version stays frozen until Publish
        }) });
      setPendingRefine(null); setPrompt('');
      // Leave a persistent trail in the conversation so a refine isn't an invisible mutation.
      await postSessionMessage('system',
        `✓ Saved to the draft of “${activeSpecTitle || 'the spec'}”${section ? ` — ${section} section` : ''}.`,
        { kind: 'refine-drafted', section: section ?? null });
      loadDraftInfo();   // surface Publish/Discard for the staged draft, in the chat
      onSpecEdited?.();
    } catch (e: any) {
      setError(e?.message || 'Failed to apply the change');
    } finally { setApplying(false); }
  }

  // Draft workflow — publish/discard the staged draft FROM the chat (where the edit was staged), so the
  // Spec tab stays a quiet status view. draftInfo is refreshed on spec change + after each stage.
  const loadDraftInfo = async () => {
    const { owner, repo } = splitTarget();
    if (!pickedSpec || !owner || !repo) { setDraftInfo(null); return; }
    try {
      const revs = await apiFetch<Array<{ revision_number: number; is_live?: boolean; is_draft?: boolean }>>(
        `/repos/${encodeURIComponent(owner)}/${encodeURIComponent(repo)}/documents/${pickedSpec}/revisions`);
      const draft = revs.find((r) => r.is_draft);
      const live = revs.find((r) => r.is_live);
      setDraftInfo(draft ? { num: draft.revision_number, liveNum: live?.revision_number } : null);
    } catch { setDraftInfo(null); }
  };
  const publishDraft = async () => {
    const { owner, repo } = splitTarget();
    if (!pickedSpec || !owner || !repo || draftActing) return;
    setDraftActing(true);
    try {
      await apiFetch(`/repos/${encodeURIComponent(owner)}/${encodeURIComponent(repo)}/documents/${pickedSpec}/publish`, { method: 'POST' });
      await postSessionMessage('system', `✓ Published${draftInfo?.num ? ` v${draftInfo.num}` : ''} — it's now the live version.`, { kind: 'publish' });
      setDraftInfo(null); onSpecEdited?.();
    } catch (e: any) { setError(e?.message || 'Publish failed'); }
    finally { setDraftActing(false); }
  };
  const discardDraft = async () => {
    const { owner, repo } = splitTarget();
    if (!pickedSpec || !owner || !repo || draftActing) return;
    setDraftActing(true);
    try {
      await apiFetch(`/repos/${encodeURIComponent(owner)}/${encodeURIComponent(repo)}/documents/${pickedSpec}/draft`, { method: 'DELETE' });
      await postSessionMessage('system', 'Discarded the draft — the live version is unchanged.', { kind: 'discard' });
      setDraftInfo(null); onSpecEdited?.();
    } catch (e: any) { setError(e?.message || 'Discard failed'); }
    finally { setDraftActing(false); }
  };

  // Reject a previewed refine — clear the diff and record that nothing changed, so the chat reflects
  // the decision either way (not just applies).
  async function discardRefine() {
    if (!pendingRefine || applying) return;
    const section = pendingRefine.section;
    setPendingRefine(null);
    await postSessionMessage('system',
      `Discarded the proposed changes${section ? ` to the ${section} section` : ''} — the spec is unchanged.`,
      { kind: 'refine-discarded', section: section ?? null });
  }

  // eslint-disable-next-line react-hooks/exhaustive-deps
  useEffect(() => { loadDraftInfo(); }, [pickedSpec, target]);

  // The staged-draft follow-up, IN the chat: publish it live or discard it (the Spec tab is status-only).
  const draftActionCard = draftInfo ? (
    <div className="flex flex-wrap items-center gap-2 rounded-lg border bg-muted/30 px-3 py-2 text-xs">
      <GitBranch className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />
      <span className="font-medium">Draft v{draftInfo.num} staged</span>
      <span className="text-muted-foreground">· live is v{draftInfo.liveNum ?? '—'} — publish to make it live, or keep refining.</span>
      <div className="ml-auto flex items-center gap-1.5">
        <Button size="sm" className="h-7 gap-1.5" onClick={publishDraft} disabled={draftActing}>
          {draftActing ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Check className="h-3.5 w-3.5" />} Publish
        </Button>
        <Button size="sm" variant="ghost" className="h-7" onClick={discardDraft} disabled={draftActing}>Discard</Button>
      </div>
    </div>
  ) : null;

  // Pick the document TYPE before an upload is processed — so we don't assume it's a product spec
  // (which drives its structure template + whether it's decomposed into stories) (atlas #372).
  const uploadTypeDialog = (
    <Dialog open={pendingUpload !== null} onOpenChange={(o) => { if (!o && !busy) setPendingUpload(null); }}>
      <DialogContent className="max-w-md">
        <DialogHeader><DialogTitle>What kind of document is this?</DialogTitle></DialogHeader>
        <p className="text-sm text-muted-foreground">
          Importing <span className="font-medium text-foreground">{pendingUpload?.name}</span>. Its type sets the
          structure it&apos;s checked against — and only a Product Spec is decomposed into an epic + user stories.
        </p>
        <select
          value={uploadCat}
          onChange={(e) => setUploadCat(e.target.value)}
          className="h-9 w-full rounded-md border bg-background px-2 text-sm"
        >
          {categories.length === 0 && <option value="product-spec">Product Spec</option>}
          {categories.map((c) => <option key={c.slug} value={c.slug}>{c.name}</option>)}
        </select>
        <div className="flex justify-end gap-2">
          <Button variant="ghost" onClick={() => setPendingUpload(null)} disabled={busy}>Cancel</Button>
          <Button
            onClick={() => { const f = pendingUpload; setPendingUpload(null); if (f) run('upload', f, uploadCat); }}
            disabled={busy}
            className="gap-1.5"
          >
            {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : <Upload className="h-4 w-4" />} Import
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  );

  const refineDialog = (
    <Dialog open={pendingRefine !== null} onOpenChange={(o) => { if (!o && !applying) discardRefine(); }}>
      <DialogContent className="max-w-3xl w-[92vw]">
        <DialogHeader><DialogTitle>Review proposed changes{pendingRefine?.section ? ` · ${pendingRefine.section}` : ''}</DialogTitle></DialogHeader>
        <div className="max-h-[60vh] overflow-auto rounded-md border p-2 font-mono text-[11px] leading-relaxed">
          {pendingRefine && lineDiff(pendingRefine.current, pendingRefine.proposed).map((d, idx) => (
            <div
              key={idx}
              className={d.t === 'add'
                ? 'bg-emerald-500/10 text-emerald-700 dark:text-emerald-300'
                : d.t === 'del' ? 'bg-red-500/10 text-red-700 dark:text-red-300'
                : 'text-muted-foreground'}
            >
              <span className="select-none pr-2 opacity-60">{d.t === 'add' ? '+' : d.t === 'del' ? '−' : ' '}</span>
              {d.s || ' '}
            </div>
          ))}
        </div>
        <div className="flex justify-end gap-2">
          <Button variant="ghost" onClick={discardRefine} disabled={applying}>Discard</Button>
          <Button onClick={applyRefine} disabled={applying} className="gap-1.5">
            {applying ? <Loader2 className="h-4 w-4 animate-spin" /> : <Check className="h-4 w-4" />} Apply
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  );

  // The proposed-changes response rendered INLINE in the conversation (Builder panel) — the diff reads
  // as the assistant's turn, right in the thread, instead of a modal popup. Save stages into the draft.
  const refineCard = pendingRefine ? (
    <div className="rounded-lg border border-[hsl(var(--copper-border))]">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b bg-[hsl(var(--copper-soft))]/40 px-3 py-2">
        <span className="flex items-center gap-1.5 text-xs font-medium">
          <Sparkles className="h-3.5 w-3.5 text-[hsl(var(--copper))]" />
          Proposed changes{pendingRefine.section ? ` · ${pendingRefine.section}` : ''}
        </span>
        <div className="flex items-center gap-1.5">
          <Button size="sm" className="h-7 gap-1.5" onClick={applyRefine} disabled={applying}>
            {applying ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Check className="h-3.5 w-3.5" />} Save to draft
          </Button>
          <Button size="sm" variant="ghost" className="h-7" onClick={discardRefine} disabled={applying}>Discard</Button>
        </div>
      </div>
      <pre className="max-h-72 overflow-auto p-2 font-mono text-[11px] leading-relaxed">
        {lineDiff(pendingRefine.current, pendingRefine.proposed).map((d, idx) => (
          <div key={idx} className={d.t === 'add'
            ? 'bg-emerald-500/10 text-emerald-700 dark:text-emerald-300'
            : d.t === 'del' ? 'bg-red-500/10 text-red-700 dark:text-red-300'
            : 'text-muted-foreground'}>
            <span className="select-none pr-2 opacity-60">{d.t === 'add' ? '+' : d.t === 'del' ? '−' : ' '}</span>
            {d.s || ' '}
          </div>
        ))}
      </pre>
    </div>
  ) : null;

  // Stage-aware: with a spec selected, the primary action is to build it (+ refine); otherwise draft.
  const specSelected = Boolean(activeRepo && pickedSpec);
  // Build mode only applies once a spec is selected; otherwise the composer is always in Plan/draft.
  const effMode: 'plan' | 'build' = specSelected ? mode : 'plan';

  // ── Reusable pieces (shared by the card + panel layouts) ───────────────────
  // Deliberate "no project" mode (Builder chose it + a workspace exists): the draft lands at the
  // workspace scope, so show that state instead of a project picker (#401 Phase 2b).
  const noProjectMode = layout === 'panel' && !activeRepo && Boolean(workspaceSlug);
  // Builder picks the active spec in the top-bar switcher (no in-chat picker); the dashboard still
  // shows a Project picker.
  const pickerRow = activeRepo ? null : noProjectMode ? (
    <div className="flex flex-wrap items-center gap-2 text-sm text-muted-foreground">
      <span className="inline-flex items-center gap-1.5 rounded-md bg-muted px-2 py-1 text-xs">
        <FileText className="h-3 w-3" /> Workspace spec — no project
      </span>
      {/* Repos to scan live in the "repos in scope" bar atop the chat (atlas #502). */}
      <span className="text-xs">Drafts to the workspace; attach repos to scan above.</span>
    </div>
  ) : (
    <div className="flex items-center gap-2 flex-wrap">
      <span className="text-sm text-muted-foreground">Project</span>
      {creating ? (
        <>
          <Input
            autoFocus value={newName} onChange={(e) => setNewName(e.target.value)}
            placeholder="new-project-name" className="h-8 w-56"
            onKeyDown={(e) => { if (e.key === 'Enter') createProject(); }}
          />
          <select
            value={newType}
            onChange={(e) => setNewType(e.target.value)}
            className="h-8 rounded-md border bg-background px-2 text-sm"
            title="Stack — seeds a prebuilt template for code generation"
          >
            <option value="">No stack</option>
            <option value="python">Python</option>
            <option value="nextjs">Next.js</option>
            <option value="java-spring-boot">Java / Spring Boot</option>
          </select>
          <Button size="sm" onClick={createProject}>Create</Button>
          <Button size="sm" variant="ghost" onClick={() => { setCreating(false); setNewName(''); setNewType(''); }}>Cancel</Button>
        </>
      ) : (
        <>
          <select
            value={target}
            onChange={(e) => setTarget(e.target.value)}
            className="h-8 rounded-md border bg-background px-2 text-sm"
          >
            {usable.length === 0 && <option value="">No projects yet</option>}
            {usable.map((r) => {
              const key = `${r.owner!.username}/${r.name}`;
              return <option key={key} value={key}>{key}</option>;
            })}
          </select>
        </>
      )}
    </div>
  );

  // Reference-doc autocomplete: available whenever a project is active — references seed a NEW draft
  // OR add authoritative context to a refine. The active spec itself is excluded (already in play).
  const refsEnabled = Boolean(target);
  // @ is context-aware: inside an /invite command it picks a workspace MEMBER; otherwise a reference
  // document. This is how we differentiate the two — same key, different known-value list.
  const mentionIsMember = mention.open && /^\/invite\b/.test(prompt);
  const mentionMatches = mention.open && refsEnabled && !mentionIsMember
    ? docs.filter((d) => d.id !== pickedSpec && !refs.some((r) => r.id === d.id) &&
        (!mention.query ||
          d.title.toLowerCase().includes(mention.query.toLowerCase()) ||
          `${d.owner}/${d.repo}`.toLowerCase().includes(mention.query.toLowerCase()))).slice(0, 8)
    : [];
  const memberMatches = mentionIsMember ? members.slice(0, 8) : [];   // server already prefix-filtered by q
  const addRef = (doc: { id: string; title: string; owner?: string; repo?: string }) =>
    setRefs((prev) => (prev.some((r) => r.id === doc.id) ? prev : [...prev, doc]));
  const removeRef = (id: string) => setRefs((prev) => prev.filter((r) => r.id !== id));
  const closeMention = () => setMention({ open: false, query: '', start: -1 });
  // Pick a member in /invite context: replace the @token with "@username " so Send parses it.
  const pickMember = (username: string) => {
    const pos = textareaRef.current?.selectionStart ?? prompt.length;
    if (mention.start >= 0) {
      setPrompt(prompt.slice(0, mention.start) + `@${username} ` + prompt.slice(pos));
    } else {
      setPrompt((p) => `${p}@${username} `);
    }
    closeMention();
    requestAnimationFrame(() => textareaRef.current?.focus());
  };

  // Command menu: open while typing a BARE command (no space/args yet) — "/", "/a", "/refine".
  const cmdMatch = !mention.open ? prompt.match(/^\/(\w*)$/) : null;
  const cmdMatches = cmdMatch ? COMMANDS.filter((c) => c.cmd.startsWith(`/${cmdMatch[1]}`)) : [];
  const cmdSel = Math.min(cmdIdx, Math.max(0, cmdMatches.length - 1));
  const pickCmd = (c: typeof COMMANDS[number]) => {
    setPrompt(`${c.cmd} `);   // insert the command; the user types the argument next
    requestAnimationFrame(() => textareaRef.current?.focus());
  };

  // /refine section intellisense (atlas #401): once "/refine " is typed, the SECTION argument is
  // chosen from the spec's known headings — so we identify it by matching a known heading (no
  // delimiter needed), and offer an autocomplete while it's still being typed.
  const sectionsByLen = [...specSections].sort((a, b) => b.length - a.length);
  const matchKnownSection = (arg: string): string | null => {
    const q = arg.toLowerCase();
    return sectionsByLen.find((s) => q === s.toLowerCase() || q.startsWith(`${s.toLowerCase()} `)) || null;
  };
  const refineArg = (!mention.open && /^\/refine\s+/.test(prompt)) ? prompt.replace(/^\/refine\s+/, '') : null;
  // A section is "chosen" once its known title is followed by a space (i.e. the user moved on to the change).
  const chosenSection = refineArg != null
    ? (sectionsByLen.find((s) => refineArg.toLowerCase().startsWith(`${s.toLowerCase()} `)) || null)
    : null;
  const sectionSuggest = (refineArg != null && !chosenSection && specSections.length)
    ? specSections.filter((s) => !refineArg.trim() || s.toLowerCase().includes(refineArg.trim().toLowerCase())).slice(0, 8)
    : [];
  const sectionSel = Math.min(sectionIdx, Math.max(0, sectionSuggest.length - 1));
  const pickSection = (s: string) => {
    setPrompt(`/refine ${s} `);   // section chosen → user types the change next
    requestAnimationFrame(() => textareaRef.current?.focus());
  };

  function onPromptChange(e: React.ChangeEvent<HTMLTextAreaElement>) {
    const val = e.target.value;
    setPrompt(val);
    if (askIntent) setAskIntent(false);   // editing the message invalidates the pending choice
    if (/^\/\w*$/.test(val)) setCmdIdx(0);      // typing a command filter → reset the highlight
    if (/^\/refine\s/.test(val)) setSectionIdx(0); // typing the section arg → reset the section highlight
    if (!refsEnabled) return;
    const pos = e.target.selectionStart ?? val.length;
    const m = val.slice(0, pos).match(/(?:^|\s)@([\w .\-]{0,40})$/);
    if (m) { setMention({ open: true, query: m[1], start: pos - m[1].length - 1 }); setMentionIdx(0); }
    else if (mention.open) closeMention();
  }

  function pickDoc(doc: { id: string; title: string; owner?: string; repo?: string }) {
    addRef(doc);
    if (mention.start >= 0) {   // came from an @-token in the text → strip it back out
      const pos = textareaRef.current?.selectionStart ?? prompt.length;
      setPrompt(prompt.slice(0, mention.start) + prompt.slice(pos));
    }
    closeMention();
    requestAnimationFrame(() => textareaRef.current?.focus());
  }

  function onComposerKeyDown(e: React.KeyboardEvent<HTMLTextAreaElement>) {
    const activeMention = mentionIsMember ? memberMatches : mentionMatches;
    if (mention.open && activeMention.length) {
      if (e.key === 'ArrowDown') { e.preventDefault(); setMentionIdx((i) => Math.min(i + 1, activeMention.length - 1)); return; }
      if (e.key === 'ArrowUp') { e.preventDefault(); setMentionIdx((i) => Math.max(i - 1, 0)); return; }
      if (e.key === 'Enter' && !e.metaKey && !e.ctrlKey) {
        e.preventDefault();
        const idx = Math.min(mentionIdx, activeMention.length - 1);
        if (mentionIsMember) pickMember(memberMatches[idx].username); else pickDoc(mentionMatches[idx]);
        return;
      }
      if (e.key === 'Escape') { e.preventDefault(); closeMention(); return; }
    }
    if (cmdMatches.length) {
      if (e.key === 'ArrowDown') { e.preventDefault(); setCmdIdx((i) => Math.min(i + 1, cmdMatches.length - 1)); return; }
      if (e.key === 'ArrowUp') { e.preventDefault(); setCmdIdx((i) => Math.max(i - 1, 0)); return; }
      if (e.key === 'Enter' && !e.metaKey && !e.ctrlKey && !e.shiftKey) {
        e.preventDefault();
        // Enter EXECUTES a fully-typed no-arg command (/plan, /review) right away; for a command
        // that still needs an argument (or a partial the user is filtering), it completes it first.
        const typed = prompt.trim();
        const exact = COMMANDS.find((c) => c.cmd === typed);
        if (exact && !exact.args) handleSend();
        else pickCmd(exact || cmdMatches[cmdSel]);
        return;
      }
      if (e.key === 'Escape') { e.preventDefault(); setPrompt(''); return; }
    }
    if (sectionSuggest.length) {
      if (e.key === 'ArrowDown') { e.preventDefault(); setSectionIdx((i) => Math.min(i + 1, sectionSuggest.length - 1)); return; }
      if (e.key === 'ArrowUp') { e.preventDefault(); setSectionIdx((i) => Math.max(i - 1, 0)); return; }
      if (e.key === 'Enter' && !e.metaKey && !e.ctrlKey) { e.preventDefault(); pickSection(sectionSuggest[sectionSel]); return; }
    }
    // A fully-typed slash command with its argument (menu closed) — plain Enter runs it, so commands
    // feel like commands. Normal prose still sends on ⌘/Ctrl+Enter (Enter = newline) below.
    if (e.key === 'Enter' && !e.shiftKey && !e.metaKey && !e.ctrlKey && !mention.open && /^\/\S+\s/.test(prompt)) {
      e.preventDefault(); handleSend(); return;
    }
    if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) { e.preventDefault(); handleSend(); }
  }

  // Unified "Send": no active spec → draft a new one; active spec → let the LLM judge whether the
  // message refines THAT spec or describes a new one, then dispatch to the matching flow.
  async function handleSend() {
    if (busy || routing || asking) return;
    const text = prompt.trim();
    if (!text && mode !== 'build') { setError('Type a message'); return; }  // Build can run the spec as-is
    const { owner, repo } = splitTarget();

    // /spec <type> — <what to build> : draft a NEW spec of a given type. The Builder's
    // "+ New → Spec → <type>" seeds this command; the type resolves to a category (falling back to
    // the current one), and only the description after the dash is sent as the spec prompt.
    if (text === '/spec' || text.startsWith('/spec ')) {
      // Draft a spec FROM the whole conversation (atlas #630): send the transcript to the spec writer,
      // with an optional "<type> — <extra steer>". Falls back to a description-only draft when there's
      // no conversation yet, so `/spec API — a login system` still works on an empty chat.
      const arg = text.slice(5).trim();
      let steer = arg, typeName = '';
      const m = arg.match(/^(.+?)\s+(?:—|--|-)\s+([\s\S]+)$/);
      if (m) { typeName = m[1].trim(); steer = m[2].trim(); }
      let catSlug = category;
      if (typeName) {
        const found = categories.find(
          (c) => c.slug === typeName.toLowerCase() || c.name.toLowerCase() === typeName.toLowerCase());
        if (found) catSlug = found.slug;
      }
      const transcript = sessionMsgs
        .filter((mm) => mm.role === 'user' || mm.role === 'assistant')
        .map((mm) => `${(mm.role || 'user').toUpperCase()}: ${mm.content}`)
        .join('\n\n');
      let genPrompt = steer;
      if (transcript) {
        const brief = steer || 'Turn the conversation below into a complete, well-structured product specification.';
        genPrompt = `${brief}\n\nUse this conversation as the source material for the spec:\n"""\n${transcript}\n"""`;
      }
      if (!genPrompt) { setError('Have a conversation first (or describe the spec after /spec) — then /spec turns it into a spec.'); return; }
      setCategory(catSlug);
      setPrompt('');
      run('generate', undefined, undefined, genPrompt, catSlug);
      return;
    }

    // /preview [vN] [steer] — prototype the active spec into HTML in the Preview pane (parity with the
    // conversation composer). Doc-id based, so it works for repo-bound AND workspace-level specs.
    if (text === '/preview' || text.startsWith('/preview ')) {
      if (!activeDocId) { setError('Open or generate a spec first, then /preview.'); return; }
      const rest = text.slice(8).trim();
      const vm = rest.match(/^v(\d+)\b\s*([\s\S]*)$/i);
      const revision = vm ? parseInt(vm[1], 10) : undefined;
      const instruction = (vm ? vm[2] : rest).trim();
      setError(null); setPrompt('');
      try {
        await apiFetch(`/studio/documents/${activeDocId}/preview`, {
          method: 'POST',
          body: JSON.stringify({ ...(revision ? { revision_number: revision } : {}), ...(instruction ? { instruction } : {}) }),
        });
        onPreview?.();   // switch to + refresh the Preview tab (host-owned)
      } catch (e: any) { setError(e?.message || 'Could not generate the preview'); }
      return;
    }

    // /search [query] — open the workspace-wide spec search (parity with the conversation composer).
    if (text === '/search' || text.startsWith('/search ')) {
      if (!workspaceSlug) { setError('Search needs a workspace context.'); return; }
      setSearch({ q: text.slice(7).trim() }); setPrompt('');
      return;
    }

    // Slash-commands (chat-native). /ask = read-only Q&A; /refine = section-scoped edit.
    if (text === '/ask' || text.startsWith('/ask ')) {
      const q = text.slice(4).trim();
      if (!q) { setError(COMMANDS[1].usage); return; }
      if (!pickedSpec || !owner || !repo) { setError('Open a spec first, then /ask about it'); return; }
      setAsking(true); setError(null);
      try {
        const res = await apiFetch<{ answer: string; citations: string[] }>(
          `/repos/${encodeURIComponent(owner)}/${encodeURIComponent(repo)}/documents/${pickedSpec}/ask`,
          { method: 'POST', body: JSON.stringify({ question: q }) });
        // Share the Q&A with the whole session (persisted + broadcast), not just this browser.
        await postSessionMessage('assistant', res.answer, { kind: 'ask', q, citations: res.citations || [] });
        setPrompt('');
      } catch (e: any) { setError(e?.message || 'Ask failed'); }
      finally { setAsking(false); }
      return;
    }
    if (text === '/refine' || text.startsWith('/refine ')) {
      if (!pickedSpec || !owner || !repo) { setError('Open a spec first, then /refine it'); return; }
      const arg = text.slice(7).trim();
      if (!arg) { setError(COMMANDS[2].usage); return; }
      // "/refine <section> - <change>" (or a known section heading) → refine ONLY that section (direct).
      // Prefer matching a KNOWN section heading (chosen from the intellisense list) — no delimiter
      // needed; the remainder is the change.
      let section = matchKnownSection(arg);
      let change = section ? arg.slice(section.length).trim() : '';
      if (!section) {
        // Fallback when sections aren't loaded / the section is unknown: split on a colon or a spaced
        // dash/em-dash (spaced so a hyphenated title like "Non-goals" isn't split at its own hyphen).
        const m = arg.match(/^(.+?)(?:\s*:\s*|\s+(?:—|--|-)\s+)([\s\S]+)$/);
        if (m) { section = m[1].trim(); change = m[2].trim(); }
      }
      if (section && change) {
        // Section-scoped refine is now GATED like the whole-spec path: preview the one-section splice,
        // record the command in the chat, and show the diff + Apply/Discard gate (no direct write).
        setBusy(true); setError(null);
        try {
          const pr = await apiFetch<{ proposed_body: string; current_body: string; section?: string }>(
            `/repos/${encodeURIComponent(owner)}/${encodeURIComponent(repo)}/documents/${pickedSpec}/sections/refine`,
            { method: 'POST', body: JSON.stringify({ section_title: section, instruction: change, preview: true }) });
          await postSessionMessage('user', text);
          setPendingRefine({ proposed: pr.proposed_body, current: pr.current_body, owner, repo,
                             docId: pickedSpec, section: pr.section || section });
          setPrompt('');
        } catch (e: any) { setError(e?.message || `Couldn't refine “${section}” — check the section name`); }
        finally { setBusy(false); }
        return;
      }
      // No section identified → treat the whole arg as a WHOLE-SPEC instruction: propose changes across
      // the spec with a diff + Apply gate. This is the EXPLICIT path to the proposed-changes preview —
      // plain messages never trigger it (they converse).
      setPrompt('');
      await postSessionMessage('user', text);   // record the command so the refine has a chat trace
      run('refine', undefined, undefined, arg);
      return;
    }
    if (text === '/invite' || text.startsWith('/invite ')) {
      if (!pickedSpec || !owner || !repo) { setError('Open a spec first, then /invite a member — or /invite link'); return; }
      const arg = text.slice(7).trim();
      const base = `/repos/${encodeURIComponent(owner)}/${encodeURIComponent(repo)}/documents/${pickedSpec}`;
      // "/invite link" (or bare "/invite") → mint a shareable link anyone signed-in can open to watch.
      if (arg === '' || arg.toLowerCase() === 'link') {
        setAsking(true); setError(null);
        try {
          const res = await apiFetch<{ link: { token: string; url: string } }>(`${base}/share-link`, { method: 'POST' });
          // Build the link from the current origin (reliable regardless of the API's configured base URL).
          const url = typeof window !== 'undefined'
            ? `${window.location.origin}/builder?owner=${encodeURIComponent(owner)}&repo=${encodeURIComponent(repo)}&doc=${pickedSpec}&s=${res.link.token}`
            : res.link.url;
          try { if (navigator?.clipboard) await navigator.clipboard.writeText(url); } catch { /* clipboard optional */ }
          setAskAnswers((prev) => [...prev, {
            q: '/invite link',
            a: `✓ Created a share link for this spec — link copied. Anyone signed in who opens it is granted view access and can watch it live as you draft. It stays active until you disable it (run /invite link again anytime to copy it).`,
            citations: [url],
          }]);
          setPrompt('');
        } catch (e: any) {
          setError(e?.message || 'Could not create a share link');
        } finally { setAsking(false); }
        return;
      }
      const who = arg.replace(/^@/, '');   // "@jane" or "jane"
      if (!who) { setError(COMMANDS[3].usage); return; }
      setAsking(true); setError(null);
      try {
        // Reuse the doc-share grant — a viewer grant lets a workspace member open the spec and
        // (being a member) follow its live authoring run. Idempotent if they already have access.
        await apiFetch(`${base}/shares`, { method: 'POST', body: JSON.stringify({ username: who, role: 'viewer' }) });
        const link = typeof window !== 'undefined'
          ? `${window.location.origin}/builder?owner=${encodeURIComponent(owner)}&repo=${encodeURIComponent(repo)}&doc=${pickedSpec}`
          : '';
        try { if (link && navigator?.clipboard) await navigator.clipboard.writeText(link); } catch { /* clipboard optional */ }
        setAskAnswers((prev) => [...prev, {
          q: `/invite @${who}`,
          a: `✓ Shared this spec with @${who} — it's in their inbox now, and they can open it and watch it live as you draft. Link also copied to your clipboard.`,
          citations: link ? [link] : [],
        }]);
        setPrompt('');
      } catch (e: any) {
        setError(e?.message || `Couldn't invite @${who} — check the username is a workspace member`);
      } finally { setAsking(false); }
      return;
    }
    // /plan — decompose the active spec into an epic + INVEST stories. Reuses the Plan tab, which
    // launches (or restores) the spec_planner run on open (POST /plan/stream) — so this is the
    // explicit, discoverable twin of the free-text "plan" intent. Propose-only; a human confirms.
    if (text === '/plan' || text.startsWith('/plan ')) {
      if (!pickedSpec || !owner || !repo) { setError('Open a project spec first, then /plan to break it down'); return; }
      await postSessionMessage('system', 'Breaking the spec into an epic + user stories — review it in the Plan tab.',
        { kind: 'plan' });
      setPrompt('');
      onOpenPlan?.();   // switch to the Plan tab → it launches/restores the planner run
      return;
    }
    // /aireview — AI review of the active spec (multi-lens findings). No toolbar button; opens the
    // AI-review panel in the Spec tab (mirrors /plan opening the Plan tab).
    if (text === '/aireview' || text.startsWith('/aireview ')) {
      if (!pickedSpec || !owner || !repo) { setError('Open a project spec first, then /aireview'); return; }
      await postSessionMessage('system', 'Opening an AI review of this spec — see the Spec tab.',
        { kind: 'route', intent: 'aireview' });
      setPrompt('');
      onOpenAiReview?.();
      return;
    }
    // /review — submit the active spec for engineering review (readiness draft → in_review). Gated
    // server-side: the transition must be allowed and every section needs ≥1 acceptance criterion.
    if (text === '/review' || text.startsWith('/review ')) {
      if (!pickedSpec || !owner || !repo) { setError('Open a project spec first, then /review to submit it'); return; }
      setAsking(true); setError(null);
      try {
        await apiFetch(
          `/repos/${encodeURIComponent(owner)}/${encodeURIComponent(repo)}/documents/${pickedSpec}/submit-for-review`,
          { method: 'POST', body: JSON.stringify({}) });
        await postSessionMessage('system', 'Submitted this spec for review — readiness is now “In review”.',
          { kind: 'review' });
        setPrompt('');
        onSpecEdited?.();   // let the host refresh the spec (status/readiness)
      } catch (e: any) {
        setError(e?.message || 'Could not submit for review — every section needs at least one acceptance criterion');
      } finally { setAsking(false); }
      return;
    }
    // /finalize — the explicit, unambiguous "complete this outline into a full spec" path: refine the
    // active spec with a finalize instruction (propose-only diff), so the user never has to rely on
    // the classifier reading "finalize and create it" correctly.
    if (text === '/finalize' || text.startsWith('/finalize ')) {
      if (!pickedSpec || !owner || !repo) { setError('Open or start a spec first, then /finalize to complete it'); return; }
      setAskIntent(false);
      run('refine', undefined, undefined, FINALIZE_INSTRUCTION);
      setPrompt('');
      return;
    }
    if (text.startsWith('/')) {
      setError('Unknown command. Type / to see available commands (/ask, /refine, /invite, /plan, /review, /finalize).');
      return;
    }

    // Build mode is an EXPLICIT override → execute the active spec, no classification needed.
    if (mode === 'build') {
      if (!specSelected) { setError('Select a spec to build first.'); return; }
      if (!owner || !repo) { setError('Pick or create a project first'); return; }
      setAskIntent(false);
      postSessionMessage('user', text || 'Build this spec.');
      run('build');
      return;
    }
    // Plan mode, no spec yet → draft a new one.
    if (!specSelected) {
      // A fresh draft needs a project OR an active workspace — run('generate') routes a project-less
      // draft to the workspace endpoint (#401 Phase 2b). Only block when there's neither.
      if ((!owner || !repo) && !workspaceSlug) { setError('Pick or create a project first'); return; }
      setAskIntent(false);
      run('generate');
      return;
    }
    // Plan mode on an existing spec → AGENT-NATIVE ROUTING (atlas #495): the agent self-routes
    // edit / plan / answer / clarify (no brittle upstream classifier) and returns a normalized result.
    // Build is the explicit Build toggle above; a brand-new spec is /spec.
    if (!owner || !repo) { setError('Pick or create a project first'); return; }
    setAskIntent(false);
    postSessionMessage('user', text);
    setPrompt('');
    setRouting(true); setError(null);
    try {
      const res = await apiFetch<AssistantResult>(
        `/repos/${encodeURIComponent(owner)}/${encodeURIComponent(repo)}/documents/${pickedSpec}/assistant`,
        { method: 'POST', body: JSON.stringify({
          messages: [
            ...sessionMsgs.slice(-8)
              .filter((m) => m.role === 'user' || m.role === 'assistant')
              .map((m) => ({ role: m.role, content: m.content })),
            { role: 'user', content: text },
          ],
        }) });
      setRouting(false);
      const intent = res?.intent || 'qa';
      if (intent === 'plan' || res?.action === 'open_plan') {
        onOpenPlan?.();
        await postSessionMessage('assistant', res?.reply || 'Opening the planner to break this spec into an epic + issues.',
          { kind: 'route', intent: 'plan' });
      } else if (intent === 'spec_edit' && res?.proposed_content) {
        // The agent proposed a spec change → review it as a diff + Save to draft (same gate as /refine).
        if (res.reply) await postSessionMessage('assistant', res.reply, { kind: 'spec_edit' });
        const cur = await apiFetch<{ current_revision?: { content_text?: string } }>(
          `/repos/${encodeURIComponent(owner)}/${encodeURIComponent(repo)}/documents/${pickedSpec}`).catch(() => null);
        setPendingRefine({ proposed: res.proposed_content, current: cur?.current_revision?.content_text || '',
                           owner, repo, docId: pickedSpec, section: null });
      } else if (intent === 'clarify' && (res?.options?.length || 0) > 0) {
        await postSessionMessage('assistant', res?.reply || 'I can take that a few ways — refine the spec, or start a new one?',
          { kind: 'clarify' });
        setAskIntent(true);   // surface the refine-vs-new choice
      } else {
        // qa (or a spec_edit turn with no proposal) — the agent already answered; show its reply.
        await postSessionMessage('assistant', res?.reply || '…', { kind: intent === 'qa' ? 'ask' : 'route' });
      }
    } catch {
      setRouting(false);
      // Fail-open: the assistant path errored → a read-only answer so the message never dead-ends.
      setAsking(true);
      try {
        const a = await apiFetch<{ answer: string; citations: string[] }>(
          `/repos/${encodeURIComponent(owner)}/${encodeURIComponent(repo)}/documents/${pickedSpec}/ask`,
          { method: 'POST', body: JSON.stringify({ question: text }) });
        await postSessionMessage('assistant', a.answer, { kind: 'ask', q: text, citations: a.citations || [] });
      } catch (e2: any) { setError(e2?.message || 'Assistant failed'); }
      finally { setAsking(false); }
    }
  }

  const composer = (
    <>
      {(specSelected || refs.length > 0) && (
        <div className="flex flex-wrap items-center gap-1.5">
          {/* The spec picked in the top-bar switcher, reflected as an @-reference chip. ✕ = "New spec". */}
          {specSelected && (
            <span className="inline-flex items-center gap-1 rounded-full border border-[hsl(var(--copper-border))] bg-[hsl(var(--copper-soft))]/60 px-2 py-0.5 text-xs text-[hsl(var(--copper))]">
              <FileText className="h-3 w-3" />
              <span className="max-w-[220px] truncate">@{activeSpecTitle || 'spec'}</span>
              {onClearActiveSpec && (
                <button type="button" onClick={onClearActiveSpec} className="opacity-70 hover:opacity-100" aria-label="Clear spec (start a new one)">
                  <X className="h-3 w-3" />
                </button>
              )}
            </span>
          )}
          {/* Additional attached references — seed a new draft, or add context to the refine. */}
          {refs.map((r) => (
            <span key={r.id} className="inline-flex items-center gap-1 rounded-full border bg-muted/50 px-2 py-0.5 text-xs">
              <FileText className="h-3 w-3 text-muted-foreground" />
              <span className="max-w-[180px] truncate">{r.title || 'Untitled'}</span>
              <button type="button" onClick={() => removeRef(r.id)} className="text-muted-foreground hover:text-foreground" aria-label="Remove reference">
                <X className="h-3 w-3" />
              </button>
            </span>
          ))}
          {specSelected && (
            <span className="text-[11px] text-muted-foreground">refines this spec — type @ or use + to add references</span>
          )}
        </div>
      )}
      <div className="relative">
        <Textarea
          ref={textareaRef}
          value={prompt}
          onChange={onPromptChange}
          placeholder={specSelected
            ? 'Describe a change or addition to this spec (type @ to add a reference), or a new spec — then Send…'
            : 'e.g. A Slack integration that posts an alert to a channel when a run fails…  (type @ to reference a doc)'}
          // Start compact (one row, grows to max-h-40) in the Builder so the empty-state input is the
          // same size as the in-chat composer; the dashboard card keeps its taller 3-row box.
          rows={layout === 'panel' ? 1 : 3}
          disabled={busy}
          onKeyDown={onComposerKeyDown}
          onBlur={() => requestAnimationFrame(closeMention)}
          // In the Builder (panel) the composer lives inside a white card (see footer) so the field is
          // transparent — identical chrome to the in-chat composer. The dashboard card keeps the default.
          className={cn(layout === 'panel' &&
            'max-h-40 min-h-[44px] resize-none border-0 bg-transparent px-0 py-0 shadow-none focus-visible:ring-0 focus-visible:ring-offset-0')}
        />
        {mention.open && mentionMatches.length > 0 && (
          <div className="absolute left-0 right-0 bottom-full z-50 mb-1 max-h-56 overflow-y-auto rounded-md border bg-popover p-1 shadow-lg">
            <div className="px-2 py-1 text-[11px] uppercase tracking-wide text-muted-foreground">Reference a document</div>
            {mentionMatches.map((d, i) => (
              <button
                key={d.id}
                type="button"
                // onMouseDown (not onClick) so it fires before the textarea's onBlur closes the menu.
                onMouseDown={(e) => { e.preventDefault(); pickDoc(d); }}
                className={`flex w-full items-center gap-2 rounded-sm px-2 py-1.5 text-left text-sm ${i === mentionIdx ? 'bg-muted' : 'hover:bg-muted'}`}
              >
                <FileText className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />
                <span className="min-w-0 flex-1 truncate">{d.title || 'Untitled'}</span>
                <span className="shrink-0 truncate text-[11px] text-muted-foreground">{d.owner}/{d.repo}</span>
              </button>
            ))}
          </div>
        )}
        {mention.open && mentionIsMember && (
          <div className="absolute left-0 right-0 bottom-full z-50 mb-1 max-h-56 overflow-y-auto rounded-md border bg-popover p-1 shadow-lg">
            <div className="px-2 py-1 text-[11px] uppercase tracking-wide text-muted-foreground">Invite a member · ↑↓ Enter</div>
            {memberMatches.length > 0 ? memberMatches.map((u, i) => (
              <button
                key={u.username}
                type="button"
                onMouseDown={(e) => { e.preventDefault(); pickMember(u.username); }}
                className={`flex w-full items-center gap-2 rounded-sm px-2 py-1.5 text-left text-sm ${i === mentionIdx ? 'bg-muted' : 'hover:bg-muted'}`}
              >
                <UserPlus className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />
                <span className="min-w-0 flex-1 truncate">@{u.username}</span>
                {u.user_type === 'agent' && <span className="shrink-0 text-[10px] uppercase text-muted-foreground">agent</span>}
              </button>
            )) : (
              <div className="px-2 py-1.5 text-xs text-muted-foreground">
                {mention.query ? `No member matching “${mention.query}”` : 'Type a name to find a workspace member'}
              </div>
            )}
          </div>
        )}
        {cmdMatches.length > 0 && (
          <div className="absolute left-0 right-0 bottom-full z-40 mb-1 max-h-48 overflow-y-auto rounded-md border bg-popover p-1 text-xs shadow-lg">
            <div className="px-2 py-1 text-[11px] uppercase tracking-wide text-muted-foreground">Commands · ↑↓ Enter</div>
            {cmdMatches.map((c, i) => (
              <button
                key={c.cmd}
                type="button"
                // onMouseDown (not onClick) so it fires before the textarea's onBlur.
                onMouseDown={(e) => { e.preventDefault(); pickCmd(c); }}
                className={`flex w-full flex-col items-start gap-0.5 rounded-sm px-2 py-1.5 text-left ${i === cmdSel ? 'bg-muted' : 'hover:bg-muted'}`}
              >
                <span><code className="text-primary">{c.cmd}</code> <span className="text-muted-foreground">{c.args}</span></span>
                <span className="text-[11px] text-muted-foreground">{c.hint}</span>
              </button>
            ))}
          </div>
        )}
        {sectionSuggest.length > 0 && (
          <div className="absolute left-0 right-0 bottom-full z-40 mb-1 max-h-48 overflow-y-auto rounded-md border bg-popover p-1 text-xs shadow-lg">
            <div className="px-2 py-1 text-[11px] uppercase tracking-wide text-muted-foreground">Section to refine · ↑↓ Enter, then type the change</div>
            {sectionSuggest.map((s, i) => (
              <button
                key={s}
                type="button"
                onMouseDown={(e) => { e.preventDefault(); pickSection(s); }}
                className={`flex w-full items-center gap-2 rounded-sm px-2 py-1.5 text-left ${i === sectionSel ? 'bg-muted' : 'hover:bg-muted'}`}
              >
                <FileText className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />
                <span className="truncate">{s}</span>
              </button>
            ))}
          </div>
        )}
      </div>

      {askIntent && specSelected && (
        <div className="flex flex-wrap items-center gap-2 rounded-md border border-amber-300 bg-amber-50 px-3 py-2 text-sm dark:border-amber-800 dark:bg-amber-950/40">
          <span className="text-amber-800 dark:text-amber-200">Not sure what you meant — update the current spec, or start a new one?</span>
          <Button size="sm" variant="outline" onClick={() => { setAskIntent(false); run('refine'); }} disabled={busy}>
            Refine / extend this spec
          </Button>
          <Button size="sm" variant="outline" onClick={() => { setAskIntent(false); run('generate'); }} disabled={busy}>
            New spec
          </Button>
          <button type="button" className="ml-auto text-muted-foreground hover:text-foreground" onClick={() => setAskIntent(false)} aria-label="Dismiss">
            <X className="h-4 w-4" />
          </button>
        </div>
      )}

      {(attachments.length > 0 || selSkills.length > 0) && (
        <div className="flex flex-wrap gap-1.5">
          {selSkills.map((s) => (
            <span key={`skill-${s.slug}`} className="inline-flex max-w-[220px] items-center gap-1 rounded-full border border-primary/40 bg-primary/10 px-2 py-0.5 text-xs text-primary">
              <Puzzle className="h-3 w-3 shrink-0" />
              <span className="truncate">{s.name}</span>
              <button type="button" onClick={() => setSelSkills((p) => p.filter((x) => x.slug !== s.slug))} aria-label={`Remove skill ${s.name}`} className="shrink-0 hover:opacity-70">
                <X className="h-3 w-3" />
              </button>
            </span>
          ))}
          {attachments.map((a, i) => (
            <span key={a.id || `${a.name}-${i}`} className="inline-flex max-w-[220px] items-center gap-1 rounded-full border bg-muted px-2 py-0.5 text-xs">
              <FileText className="h-3 w-3 shrink-0" />
              <span className="truncate">{a.name}</span>
              <button type="button" onClick={() => setAttachments((p) => p.filter((x) => x !== a))} aria-label={`Remove ${a.name}`} className="shrink-0 text-muted-foreground hover:text-foreground">
                <X className="h-3 w-3" />
              </button>
            </span>
          ))}
        </div>
      )}
      <div className="flex items-center gap-2">
        <ComposerPlusMenu
          workspaceSlug={workspaceSlug || ''}
          disabled={busy}
          onInsert={insertIntoPrompt}
          onUploaded={(fs) => fs.forEach((f) => f.documentId
            ? attachRefDoc({ id: f.documentId, title: f.name })   // readable → grounded reference chip
            : setAttachments((p) => [...p, f]))}                  // non-parseable → plain file chip
          selectedSkillSlugs={selSkills.map((s) => s.slug)}
          onToggleSkill={(s) => setSelSkills((p) => p.some((x) => x.slug === s.slug) ? p.filter((x) => x.slug !== s.slug) : [...p, s])}
          onAttachDoc={attachRefDoc}
          onOpenDocsPicker={openDocsPicker}
          docsEnabled={refsEnabled}
          onImportRepo={onImportRepo}
          header={
            <ComposerActionsHeader
              workspaceSlug={workspaceSlug}
              onNewSpec={startNewSpec}
              onNewBlankSpec={onNewBlankSpec ? () => { onNewBlankSpec(); setPrompt(''); textareaRef.current?.focus(); } : undefined}
              specs={specs}
              onSelectSpec={onSelectSpec}
              activeSpecId={activeSpecId}
              onOpenScanPicker={onOpenScanPicker}
              onGenerateApp={onGenerateApp && workspaceSlug ? () => onGenerateApp(prompt) : undefined}
            />
          }
        />
        {/* Plan / Build only appears once a spec is selected (Build executes it). While drafting a new
            spec there's just one action, so no toggle — and the spec TYPE is chosen in + ▸ New spec. */}
        {specSelected && (
          <div className="inline-flex overflow-hidden rounded-md border">
            <button type="button" onClick={() => setMode('plan')}
              className={cn('px-2.5 py-1.5 text-xs font-medium transition-colors',
                effMode === 'plan' ? 'bg-primary text-primary-foreground' : 'text-muted-foreground hover:bg-muted')}
              title="Plan: draft/refine the spec (/plan to decompose into epic + stories)">
              Plan
            </button>
            <button type="button" onClick={() => setMode('build')}
              className={cn('px-2.5 py-1.5 text-xs font-medium transition-colors',
                effMode === 'build' ? 'bg-primary text-primary-foreground' : 'text-muted-foreground hover:bg-muted')}
              title="Build: run agents to implement this spec">
              Build
            </button>
          </div>
        )}
        <Button onClick={handleSend}
          disabled={busy || routing || (effMode === 'build' ? false : (!prompt.trim() || (!specSelected && !target && !workspaceSlug)))}>
          {busy || routing ? <Loader2 className="h-4 w-4 mr-1 animate-spin" />
            : effMode === 'build' ? <Sparkles className="h-4 w-4 mr-1" /> : <Send className="h-4 w-4 mr-1" />}
          {routing ? 'Routing…' : effMode === 'build' ? 'Build' : 'Send'}
        </Button>
        <span className="text-xs text-muted-foreground ml-auto">
          {effMode === 'build' ? 'Build — run agents to implement this spec'
            : specSelected ? 'Plan — auto-routes refine · plan · build (/ask to ask)'
            : 'Plan — describe the spec to draft'}
        </span>
      </div>
      {search && workspaceSlug && (
        <WorkspaceSearchDialog
          workspaceSlug={workspaceSlug}
          initialQuery={search.q}
          onClose={() => setSearch(null)}
        />
      )}
    </>
  );

  const errorNode = error ? <p className="text-sm text-destructive">{error}</p> : null;

  // Read-only /ask results (grounded on the spec + its decision trail) — accumulate in the transcript.
  // The shared session conversation (atlas #464 P2) — everyone viewing this spec sees these turns.
  const sessionNode = sessionMsgs.length > 0 ? (
    <div className="space-y-2">
      {sessionMsgs.map((m) => {
        const cites = Array.isArray(m.meta?.citations) ? (m.meta!.citations as string[]) : [];
        return (
          <div key={m.id} className={`rounded-lg border p-3 text-sm ${m.role === 'user' ? 'bg-background' : 'bg-muted/20'}`}>
            <div className="mb-1 flex items-center gap-1.5 text-xs font-medium text-muted-foreground">
              {m.role === 'assistant' ? (
                <><Sparkles className="h-3.5 w-3.5 shrink-0" />{m.meta?.q ? <span className="min-w-0 truncate">{m.meta.q as string}</span> : <span>Assistant</span>}</>
              ) : m.role === 'system' ? (
                <><Check className="h-3.5 w-3.5 shrink-0" /><span>Update</span></>
              ) : (
                <span className="rounded bg-muted px-1.5 py-0.5">@{m.author_username || 'someone'}</span>
              )}
            </div>
            <div className="whitespace-pre-wrap">{m.content}</div>
            {cites.length > 0 && (
              <div className="mt-1.5 flex flex-wrap items-center gap-1 text-xs text-muted-foreground">
                Sources: {cites.map((c) => (
                  <span key={c} className="rounded border bg-background px-1.5 py-0.5">{c}</span>
                ))}
              </div>
            )}
          </div>
        );
      })}
    </div>
  ) : null;

  const askNode = (askAnswers.length > 0 || asking) ? (
    <div className="space-y-2">
      {askAnswers.map((it, i) => (
        <div key={i} className="rounded-lg border bg-muted/20 p-3 text-sm">
          <div className="mb-1 flex items-center gap-1.5 text-xs font-medium text-muted-foreground">
            <Sparkles className="h-3.5 w-3.5" /> {it.q}
          </div>
          <div className="whitespace-pre-wrap">{it.a}</div>
          {it.citations.length > 0 && (
            <div className="mt-1.5 flex flex-wrap items-center gap-1 text-xs text-muted-foreground">
              Sources: {it.citations.map((c) => (
                <span key={c} className="rounded border bg-background px-1.5 py-0.5">{c}</span>
              ))}
            </div>
          )}
        </div>
      ))}
      {asking && (
        <div className="flex items-center gap-2 text-sm text-muted-foreground">
          <Loader2 className="h-4 w-4 animate-spin" /> Answering…
        </div>
      )}
    </div>
  ) : null;

  const liveRunNode = launch ? (
    <div className="rounded-xl border bg-muted/30 p-3 space-y-2">
      <div className="flex items-center gap-2 text-sm">
        {streaming
          ? <><Loader2 className="h-4 w-4 animate-spin text-primary" /> <span>{following ? 'Watching live draft…' : 'Orchestrator running…'}</span></>
          : done
            ? <><Activity className="h-4 w-4 text-green-600" /> <span>{following ? 'Live draft updated' : 'Done'}</span></>
            : <span>{following ? 'Connecting to live draft…' : 'Starting…'}</span>}
        {following && (
          <span className="rounded-full bg-primary/10 px-2 py-0.5 text-[10px] font-medium text-primary">watching</span>
        )}
        <div className="ml-auto flex items-center gap-3 text-xs">
          <Link className="underline" href={`/${launch.owner}/${launch.repo}/docs/${launch.document_id}`}>
            <FileText className="h-3.5 w-3.5 inline mr-1" />Open spec
          </Link>
          <Link className="underline" href={`/${launch.owner}/${launch.repo}/runs/${launch.run_id}`}>
            Open run
          </Link>
        </div>
      </div>
      <Reasoning text={thinking} active={streaming && !output} />
      {output && (
        <div className="max-h-80 overflow-auto rounded-lg border bg-background p-3">
          <Response>{output}</Response>
        </div>
      )}
    </div>
  ) : null;

  // ── Panel layout: full-height chat column with a sticky composer (Builder) ──
  if (layout === 'panel') {
    const showIntro = !launch && !children;
    // The structure the selected document type will be drafted with — previewed in the intro.
    const currentTemplate = templates.find((t) => t.category_slug === category) || null;
    return (
      <div className="flex h-full flex-col">
        {/* "Repos in scope" bar (atlas #499/#500/#501/#502) — every repo the spec is grounded in: the
            bound PROJECT's repo (base, non-removable) plus any attached SCAN repos (removable), and a
            "+ repo" to attach more. Works with OR without a project. */}
        {(target || (scanRepos && scanRepos.length > 0) || onOpenScanPicker) && (
          <div className="flex shrink-0 flex-wrap items-center gap-1.5 border-b px-4 py-1.5 text-[11px] text-muted-foreground">
            <span className="shrink-0 opacity-70">Repos in scope</span>
            {target && (
              <span className="inline-flex items-center gap-1 rounded bg-muted px-1.5 py-0.5" title="This spec's project repo">
                <GitBranch className="h-3 w-3 opacity-70" />
                <span className="font-medium text-foreground/70">{target}</span>
                <span className="font-mono text-[10px] opacity-70">{branch || 'main'}</span>
              </span>
            )}
            {(scanRepos || []).map((r) => (
              <span key={r.github_url}
                    className="inline-flex items-center gap-1 rounded border border-[hsl(var(--copper-border))] bg-[hsl(var(--copper-soft))] px-1.5 py-0.5 text-[hsl(var(--copper))]">
                <GitBranch className="h-3 w-3 opacity-80" />
                <span className="font-medium">{r.owner}/{r.repo}</span>
                <span className="font-mono text-[10px] opacity-80">{r.branch || 'main'}</span>
                {onRemoveScanRepo && (
                  <button type="button" onClick={() => onRemoveScanRepo(r.github_url)}
                          className="ml-0.5 rounded hover:bg-black/10" title="Detach this scan repo">
                    <X className="h-3 w-3" />
                  </button>
                )}
              </span>
            ))}
            {onOpenScanPicker && (
              <button type="button" onClick={onOpenScanPicker}
                      className="inline-flex items-center gap-1 rounded border px-1.5 py-0.5 hover:bg-accent hover:text-accent-foreground"
                      title="Attach repos for the agent to scan — no project is created">
                <Plus className="h-3 w-3" /> repo
              </button>
            )}
            {!target && !(scanRepos && scanRepos.length > 0) && (
              <span className="opacity-70">— attach a repo so the agent can ground the spec in code</span>
            )}
          </div>
        )}
        <div className="flex-1 space-y-4 overflow-y-auto p-4">
          {showIntro && (
            // The design's chat-first Ask empty state: a clean centered welcome. When a spec
            // template is active, its structure is available in a collapsible preview rather than
            // dominating the pane.
            <div className="mx-auto flex h-full max-w-md flex-col items-center justify-center px-6 py-10 text-center">
              <div className="mb-3.5 flex h-14 w-14 items-center justify-center rounded-2xl bg-gradient-to-br from-[hsl(var(--copper))] to-[hsl(var(--terracotta))] text-white shadow-lg shadow-[hsl(var(--copper))]/20">
                <Sparkles className="h-7 w-7" />
              </div>
              <h2 className="text-lg font-semibold tracking-tight">What do you want to work on today?</h2>
              <p className="mt-1.5 max-w-sm text-sm text-muted-foreground">
                Describe an idea to draft a spec, upload one, or resume an existing spec —
                then watch the orchestrator take it from there.
              </p>
              {currentTemplate && currentTemplate.sections?.length ? (
                <details className="mt-5 w-full text-left">
                  <summary className="cursor-pointer list-none text-xs font-medium text-muted-foreground hover:text-foreground">
                    New {currentTemplate.name} — preview the structure
                  </summary>
                  <div className="mt-2 rounded-lg border bg-muted/20 p-3">
                    <TemplateOutline sections={currentTemplate.sections} />
                  </div>
                </details>
              ) : null}
            </div>
          )}
          {sessionNode}
          {refineCard}
          {draftActionCard}
          {askNode}
          {liveRunNode}
          {/* In-transcript activity indicator: the button spinner alone left the chat window looking
              idle between Send and the first streamed token (classifier + run startup). Show a working
              bubble whenever we're routing/generating and the live run hasn't started streaming yet. */}
          {(routing || busy || asking) && !launch && (
            <div className="flex items-center gap-2 rounded-lg bg-muted/40 px-3 py-2 text-sm text-muted-foreground">
              <Loader2 className="h-4 w-4 shrink-0 animate-spin" />
              <span>{routing ? 'Understanding your request…' : asking ? 'Looking that up…' : 'Working on it…'}</span>
            </div>
          )}
          {children}
          {uploadTypeDialog}
        </div>
        <div className="shrink-0 space-y-2 border-t border-border bg-card p-3">
          {pickerRow}
          {/* White, rounded composer — identical chrome to the in-chat (SessionChat) composer, so the
              input looks the same whether or not a chat is open. */}
          <div className="space-y-2 rounded-[24px] border border-border bg-card px-4 pb-2.5 pt-3 shadow-panel">
            {composer}
          </div>
          {errorNode}
        </div>
      </div>
    );
  }

  // ── Card layout: the dashboard widget (unchanged) ──────────────────────────
  return (
    <Card className="border-primary/20">
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <Sparkles className="h-5 w-5 text-primary" /> Start with a spec
        </CardTitle>
        <p className="text-sm text-muted-foreground">
          Describe an idea to draft a spec, or upload one — then watch the orchestrator take it from there.
        </p>
      </CardHeader>
      <CardContent className="space-y-3">
        {pickerRow}
        {composer}
        {errorNode}
        {askNode}
        {liveRunNode}
        {refineDialog}
        {uploadTypeDialog}
      </CardContent>
    </Card>
  );
}
