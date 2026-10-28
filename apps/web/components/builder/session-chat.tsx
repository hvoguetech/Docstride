'use client';

/**
 * SessionChat (atlas #527) — a workspace chat session as an embeddable pane, used INSIDE the
 * Builder (not a separate tab). Persists turns to /chat-sessions/{id}/messages, gets an assistant
 * reply after each user turn, and turns the session into a spec via the `/spec` command: everything
 * after `/spec` is an extra prompt that (with the transcript) seeds a spec_writer draft. The session
 * LIST lives in the Builder's switcher; this component owns one conversation.
 */

import { useCallback, useEffect, useRef, useState } from 'react';
import { apiFetch, getToken, API_URL } from '@/lib/use-api';
import { cn } from '@/lib/utils';
import { Button } from '@/components/ui/button';
import { Textarea } from '@/components/ui/textarea';
import { Loader2, Send, Sparkles, ArrowUpRight, FileText, X, Puzzle, Copy, GitFork, AtSign, Download, GitMerge, Search, Quote, Boxes, Monitor, HelpCircle, PenLine, UserPlus } from 'lucide-react';
import { toast } from 'sonner';
import { ComposerPlusMenu } from './composer-plus-menu';
import { ComposerActionsHeader } from './composer-actions-header';
import { AskDialog } from './ask-dialog';
import { DraftMergeDialog } from './draft-merge-dialog';
import { PublishRationaleDialog } from './publish-rationale-dialog';
import { WorkspaceSearchDialog } from './workspace-search-dialog';

interface Msg {
  id: string;
  role: 'user' | 'assistant' | 'system';
  content: string;
  created_at: string | null;
  // When the assistant edits the attached spec, it stages a draft and carries it here so the chat can
  // offer Publish/Discard and refresh the Spec tab (atlas): {spec_updated, draft, document_id, …}.
  meta?: Record<string, any> | null;
}

// `/spec` (optionally followed by an extra prompt). Matches "/spec", "/spec ", "/spec do X" — but not
// "/specification". The captured group 1 is the trailing instruction, if any.
const SPEC_CMD = /^\/spec(?:\s+([\s\S]*))?$/i;

// `/search [query]` — a command (not a chat turn) that opens the workspace-wide spec search dialog.
// Group 1 is the query, auto-run on open; bare "/search" opens an empty search. Scope stays distinct
// from the chat: this searches ACROSS all specs, it doesn't route the turn into the session thread.
const SEARCH_CMD = /^\/search(?:\s+([\s\S]*))?$/i;

// `/preview [vN] [freeform steer]` — prototype the active spec (a version, else current) into HTML
// shown in the Preview pane. Group 1 = the args (an optional `vN` + an optional guidance prompt, e.g.
// "/preview v3 make it dark"). Parsed in runPreviewCommand.
const PREVIEW_CMD = /^\/preview(?:\s+([\s\S]*))?$/i;

// Spec-operating commands (shared with the spec-studio composer so both offer the same menu).
// They need a spec attached to the session (activeSpecId) — greyed/blocked otherwise.
const ASK_CMD = /^\/ask(?:\s+([\s\S]*))?$/i;         // read-only Q&A over the attached spec
const REFINE_CMD = /^\/refine(?:\s+([\s\S]*))?$/i;   // stage a reviewable edit to the attached spec
const INVITE_CMD = /^\/invite(?:\s+([\s\S]*))?$/i;   // invite a member / notify the team

// A slash command: its trigger regex + how to run it, plus autosuggest/hint metadata. The single
// source that drives BOTH the autosuggest menu AND send() dispatch, so they can't drift (the class of
// bug that let `/preview <prompt>` fall through to the intent router). Built in-component (the `run`
// callbacks close over the handlers) — see `COMMANDS` below.
type SlashCommand = {
  cmd: string;
  desc: string;   // autosuggest description
  hint: string;   // one-line hint under the composer while this command is typed
  icon: React.ComponentType<{ className?: string }>;
  match: RegExp;  // full-grammar matcher (anchored); group 1 = args
  needsSpec?: boolean;  // requires a spec attached to the session — greyed/blocked until one is
  run: (m: RegExpMatchArray) => void | Promise<void>;
};

function fmtBytes(n: number): string {
  if (!Number.isFinite(n) || n < 1024) return `${Math.max(0, n | 0)} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(0)} KB`;
  return `${(n / (1024 * 1024)).toFixed(1)} MB`;
}

// One-line "impact of this edit" summary for a chat-staged draft (atlas — impact preview): which
// requirement ids it drops/adds and how many sections change, so the blast radius is visible before
// Publish/Discard. `im` is the message meta's `impact` object from the backend.
function impactLine(im: { removed_ids?: string[]; added_ids?: string[]; sections?: { added?: number; modified?: number; removed?: number } } | null | undefined): string {
  if (!im) return '';
  const parts: string[] = [];
  if (im.removed_ids?.length) parts.push(`removes ${im.removed_ids.join(', ')}`);
  if (im.added_ids?.length) parts.push(`adds ${im.added_ids.join(', ')}`);
  const s = im.sections || {};
  const secs = (s.added || 0) + (s.modified || 0) + (s.removed || 0);
  if (secs) parts.push(`${secs} section${secs === 1 ? '' : 's'} changed`);
  return parts.join(' · ') || 'minor edits';
}

export function SessionChat({
  slug, sessionId, sessionTitle, boundDocId, refreshSignal, onPromoted, onSpecEdited, onForked, onOpenSpec, onImportRepo,
  onNewSpec, onNewBlankSpec, specs, onSelectSpec, activeSpecId, onOpenScanPicker, onGenerateApp, onPreview,
  focusMessageId, onFocusHandled, seedReference, seedPrompt,
}: {
  slug: string;
  sessionId: string;
  sessionTitle?: string | null;
  // Bumped by the host whenever the spec changed elsewhere (e.g. a merge from the Spec pane) → the
  // chat re-derives its staged-draft CTA state from the doc, so both surfaces stay in sync.
  refreshSignal?: number;
  // A turn to scroll to + briefly highlight once (e.g. an "Ask" inbox deep-link, /builder?chat=…&msg=…).
  focusMessageId?: string | null;
  onFocusHandled?: () => void;
  // The spec this session is already attached to (its document_id), so reopening an attached chat
  // still shows the spec link — local draftedDocId only knows about a /spec run in THIS mount (atlas).
  boundDocId?: string | null;
  // Called after /spec drafts a spec — the host refreshes its lists. It does NOT navigate: /spec
  // keeps you in the conversation (the spec drafts in the right-pane Spec tab).
  onPromoted?: (documentId: string) => void;
  // Called after a chat message edits the attached spec (staged as a draft, or published/discarded)
  // so the host refreshes the right-pane Spec tab to show the change.
  onSpecEdited?: () => void;
  // Called after a message is forked into a new chat (ChatGPT-style branch) so the host opens it.
  onForked?: (newSessionId: string) => void;
  // Focus the drafted spec in the Builder's Spec tab (in-place — NOT a full-page /docs redirect).
  onOpenSpec?: (documentId: string) => void;
  onImportRepo?: () => void;
  // Shared composer "+" actions (atlas: identical menu in chat + spec composers) — see ComposerActionsHeader.
  onNewSpec?: (cat: { slug: string; name: string }) => void;
  onNewBlankSpec?: () => void;
  specs?: { id: string; title: string; readiness?: string; category?: { name: string } | null }[];
  onSelectSpec?: (id: string) => void;
  activeSpecId?: string | null;
  onOpenScanPicker?: () => void;
  onGenerateApp?: () => void;
  // `/preview` generated an HTML prototype for this spec → host opens the Preview tab + reloads it.
  onPreview?: (docId: string) => void;
  // "Add to chat" from the document: a selected quote to drop into the composer as a blockquote
  // reference (bumped `nonce` re-triggers it for the same text).
  seedReference?: { text: string; nonce: number } | null;
  // A prompt to pre-fill the composer with (e.g. a starter from the Documents welcome screen). The user
  // still reviews it and presses Send. Applied once per `nonce`.
  seedPrompt?: { text: string; nonce: number } | null;
}) {
  const [messages, setMessages] = useState<Msg[]>([]);
  const [loading, setLoading] = useState(true);
  const [draft, setDraft] = useState('');
  const [sending, setSending] = useState(false);
  const [thinking, setThinking] = useState(false);
  const [converting, setConverting] = useState(false);
  // Set once /spec has drafted a spec from this chat — drives the "open spec" banner. We stay in the
  // conversation instead of navigating away.
  const [draftedDocId, setDraftedDocId] = useState<string | null>(null);
  // Files uploaded via the "+" menu this composing session — shown as chips above the composer so an
  // upload is visible, not a silent toast (atlas #623). Readable ones are ingested as reference docs
  // whose ids ride the next assistant turn so the agent actually READS them.
  const [attachments, setAttachments] = useState<{ id: string; name: string; documentId?: string }[]>([]);
  // Skills picked in the "+" → Skills menu (atlas #634 P2) — ride /spec as skill_slugs so the draft
  // agent loads just these. Empty → all active workspace skills (baseline).
  const [selSkills, setSelSkills] = useState<{ slug: string; name: string }[]>([]);
  // Draft edits staged from chat: track which draft revisions were published/discarded so the action
  // card collapses to a status line after you act (keyed by the message's draft_revision_id).
  const [resolvedDrafts, setResolvedDrafts] = useState<Record<string, 'published' | 'discarded'>>({});
  // Clarify MCQ cards, once answered: message id → chosen intent, so the options lock after a pick.
  const [clarifyDone, setClarifyDone] = useState<Record<string, string>>({});
  // Highlighted row in the slash-command autosuggest (↑/↓); Tab/Enter accepts it.
  const [slashIdx, setSlashIdx] = useState(0);
  // Workspace-defined custom commands (atlas #677) surfaced in the slash-menu; fetched per slug.
  const [customCommands, setCustomCommands] = useState<
    { slug: string; title: string; description: string | null; action_type: string }[]>([]);
  const [draftActing, setDraftActing] = useState(false);
  const [forking, setForking] = useState(false);
  // Open the "Ask" dialog for this conversation (pull a teammate/team into the chat via the inbox).
  const [asking, setAsking] = useState(false);
  // Note the Ask dialog opens with. The per-response "Ask" CTA opens it empty; the "Ask" CTA on a
  // double-clicked response line seeds the quoted line as context.
  const [askNote, setAskNote] = useState('');
  // Double-click a line in an assistant response to select it (Perplexity-style) and reveal the
  // Followup/Ask CTAs under that line. { msgId, line index, text }; null = nothing selected.
  const [lineSel, setLineSel] = useState<{ msgId: string; line: number; text: string } | null>(null);
  // The turn currently flashed from a deep-link anchor (focusMessageId); cleared after the highlight.
  const [flashId, setFlashId] = useState<string | null>(null);
  // The staged draft targeted by "Review & merge" (section-level pick-and-choose). null = closed.
  const [mergeDraft, setMergeDraft] = useState<{ docId: string; draftRevId: string } | null>(null);
  // The staged draft targeted by "Publish all" — opens the rationale prompt before publishing so the
  // published version records WHY (its summary), not just the AI-worded diff. null = closed.
  const [publishFor, setPublishFor] = useState<{ docId: string; draftRevId: string } | null>(null);
  // The file currently downloading (a message's meta.file.id), so its card shows a spinner.
  const [downloadingId, setDownloadingId] = useState<string | null>(null);
  // Workspace-wide spec search dialog: null = closed; { q } = open, seeded with a `/search` query (or
  // '' from the "+"-menu "Ask across all specs"). Distinct scope from this chat — see SEARCH_CMD.
  const [search, setSearch] = useState<{ q: string } | null>(null);
  const scrollRef = useRef<HTMLDivElement>(null);
  const composerRef = useRef<HTMLTextAreaElement>(null);
  // Guards async /spec run polling from calling setState after unmount.
  const mountedRef = useRef(true);
  useEffect(() => () => { mountedRef.current = false; }, []);

  // Per-message CTAs (ChatGPT-style). Copy the response; Fork = branch the conversation up to this
  // message into a NEW, unattached chat so you can explore a different direction (atlas).
  const copyMsg = async (text: string) => {
    try { await navigator.clipboard.writeText(text); toast.success('Copied'); }
    catch { toast.error('Copy failed'); }
  };
  const forkFrom = async (messageId: string) => {
    if (forking) return;
    setForking(true);
    try {
      const r = await apiFetch<{ id: string }>(`/chat-sessions/${sessionId}/fork`,
        { method: 'POST', body: JSON.stringify({ message_id: messageId }) });
      toast.success('Forked into a new chat');
      onForked?.(r.id);
    } catch { toast.error('Could not fork the chat'); }
    finally { setForking(false); }
  };

  // Download an assistant-generated file (meta.file). Bearer-auth → blob → object-URL save, the same
  // pattern the docs/files views use (a plain <a href> can't carry the token cross-origin).
  const downloadChatFile = async (fileId: string, name: string) => {
    if (!slug || downloadingId) return;
    setDownloadingId(fileId);
    try {
      const token = getToken();
      const res = await fetch(`${API_URL}/api/v1/workspaces/${slug}/files/${fileId}/download`,
        { headers: token ? { Authorization: `Bearer ${token}` } : undefined });
      if (!res.ok) throw new Error(`Download failed (${res.status})`);
      const url = URL.createObjectURL(await res.blob());
      const a = document.createElement('a');
      a.href = url; a.download = name || 'document.md';
      document.body.appendChild(a); a.click(); a.remove();
      setTimeout(() => URL.revokeObjectURL(url), 10000);
    } catch (e) {
      toast.error(e instanceof Error ? e.message : 'Download failed');
    } finally { setDownloadingId(null); }
  };

  // Publish / discard a chat-staged spec draft, then refresh the Spec tab (atlas). Publish promotes the
  // draft to the live spec; discard drops it, leaving the live version untouched.
  const publishEdit = async (docId: string, draftRevId: string, summary?: string) => {
    setDraftActing(true);
    try {
      // A non-empty rationale becomes the published version's summary (the "why"); blank keeps the
      // draft's existing (AI) summary — the backend treats an absent `summary` as "keep it".
      await apiFetch(`/workspaces/${slug}/documents/${docId}/publish`,
        { method: 'POST', body: JSON.stringify(summary ? { summary } : {}) });
      setResolvedDrafts((p) => ({ ...p, [draftRevId]: 'published' }));
      toast.success('Published — the draft is now the live spec.');
      onSpecEdited?.();
    } catch { toast.error('Could not publish the draft.'); }
    finally { setDraftActing(false); }
  };
  const discardEdit = async (docId: string, draftRevId: string) => {
    setDraftActing(true);
    try {
      await apiFetch(`/workspaces/${slug}/documents/${docId}/draft`, { method: 'DELETE' });
      setResolvedDrafts((p) => ({ ...p, [draftRevId]: 'discarded' }));
      toast.success('Discarded the draft — the live spec is unchanged.');
      onSpecEdited?.();
    } catch { toast.error('Could not discard the draft.'); }
    finally { setDraftActing(false); }
  };

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const r = await apiFetch<{ messages: Msg[] }>(`/chat-sessions/${sessionId}/messages`);
      setMessages(r.messages ?? []);
    } catch { setMessages([]); } finally { setLoading(false); }
  }, [sessionId]);
  useEffect(() => { load(); }, [load]);
  // Reconcile chat-staged draft CTAs with each document's REAL draft state, so Publish/Discard sticks
  // across a refresh instead of reappearing (resolvedDrafts is in-memory only). A staged draft is
  // resolved once the doc no longer points at it as the open draft: promoted to current → "published",
  // else (dropped, or superseded by a re-stage that deleted it) → "discarded". Also self-heals when
  // the draft was published/discarded from the Spec tab. Pending drafts stay unset → CTA still shows.
  useEffect(() => {
    const docIds = Array.from(new Set(
      messages
        .filter((m) => m.meta?.spec_updated && m.meta?.document_id && m.meta?.draft_revision_id)
        .map((m) => m.meta!.document_id as string)
    ));
    if (!slug || docIds.length === 0) return;
    let cancelled = false;
    (async () => {
      const fetched = await Promise.all(docIds.map((id) =>
        apiFetch<{ draft_revision_id?: string | null; current_revision_id?: string | null }>(
          `/workspaces/${slug}/documents/${id}`)
          .then((d) => [id, d] as const)
          .catch(() => null)
      ));
      if (cancelled) return;
      const byId: Record<string, { draft: string | null; current: string | null }> = {};
      for (const entry of fetched) {
        if (!entry) continue;
        byId[entry[0]] = { draft: entry[1].draft_revision_id ?? null, current: entry[1].current_revision_id ?? null };
      }
      const derived: Record<string, 'published' | 'discarded'> = {};
      for (const m of messages) {
        const did = m.meta?.document_id as string | undefined;
        const rid = m.meta?.draft_revision_id as string | undefined;
        if (!m.meta?.spec_updated || !did || !rid) continue;
        const doc = byId[did];
        if (!doc || doc.draft === rid) continue; // no doc yet, or still the open draft → keep the CTA
        derived[rid] = doc.current === rid ? 'published' : 'discarded';
      }
      // Optimistic in-session resolutions win; server-derived fills the rest (incl. after a refresh).
      if (Object.keys(derived).length) setResolvedDrafts((prev) => ({ ...derived, ...prev }));
    })();
    return () => { cancelled = true; };
    // refreshSignal: re-derive when the spec is resolved elsewhere (Spec-pane merge) so this chat's
    // Publish/Discard/Review&merge CTA collapses in lockstep.
  }, [messages, slug, refreshSignal]);
  useEffect(() => { scrollRef.current?.scrollTo({ top: scrollRef.current.scrollHeight }); }, [messages, thinking]);
  // Deep-link anchor: once the target turn is loaded, scroll to it + flash a highlight (overriding the
  // scroll-to-bottom above, since this effect runs after it), then clear the anchor so it fires once.
  useEffect(() => {
    if (!focusMessageId || loading || !messages.some((m) => m.id === focusMessageId)) return;
    const el = scrollRef.current?.querySelector<HTMLElement>(`[data-mid="${focusMessageId}"]`);
    if (!el) return;
    el.scrollIntoView({ block: 'center', behavior: 'smooth' });
    setFlashId(focusMessageId);
    onFocusHandled?.();
    const t = setTimeout(() => setFlashId(null), 2600);
    return () => clearTimeout(t);
  }, [focusMessageId, loading, messages, onFocusHandled]);

  // Watch a /spec draft run to completion. The draft runs on the WORKER and /promote returns as soon
  // as it's DISPATCHED — so a worker failure (bad creds, LLM timeout, reaped run) used to leave a blank
  // spec with no feedback ("/spec sometimes doesn't work"). Poll GET /runs/{id} and turn the echoed
  // status line into a visible success or a retryable error (atlas). Best-effort; ~3 min ceiling.
  const watchSpecRun = async (runId: string, echoId: string, retry: { instruction: string; stage: boolean }) => {
    for (let i = 0; i < 90 && mountedRef.current; i++) {
      await new Promise((r) => setTimeout(r, 2000));
      if (!mountedRef.current) return;
      let run: { status?: string; outcome?: string } | null = null;
      try { run = await apiFetch<{ status?: string; outcome?: string }>(`/runs/${runId}`); }
      catch { continue; } // transient read error → keep polling
      const st = (run?.status || '').toLowerCase();
      if (st === 'failed' || st === 'error' || st === 'cancelled') {
        setMessages((cur) => cur.map((m) => (m.id === echoId
          ? { ...m, content: `Drafting failed${run?.outcome ? `: ${run.outcome}` : ''}. Your chat is intact — Retry to draft again.`,
              meta: { ...(m.meta || {}), spec_failed: true, spec_retry: retry } }
          : m)));
        toast.error('Spec drafting failed — Retry is available in the chat.');
        return;
      }
      if (st === 'completed' || st === 'succeeded' || st === 'success') {
        setMessages((cur) => cur.map((m) => (m.id === echoId
          ? { ...m, content: retry.stage
              ? 'Saved as a spec draft — open the Spec tab and “Review & merge” to pick which sections go live.'
              : 'Spec drafted — use “View spec” above to open it in the Spec tab.' }
          : m)));
        onSpecEdited?.();  // refresh the Spec tab so the freshly-drafted content shows
        return;
      }
      // running / waiting → keep polling
    }
  };

  // Turn this conversation into a spec, drafted from the transcript + the extra prompt (the `/spec`
  // command). The spec drafts in the BACKGROUND — we stay in the chat and surface an "open spec"
  // banner rather than navigating away (which would drop the conversation).
  const runSpecCommand = async (instruction: string, stage = false) => {
    if (converting) return;
    setConverting(true);
    const commandText = stage ? 'Save as draft' : (draft.trim() || '/spec');   // echo the action so it isn't silently cleared
    setDraft('');
    // /spec is a command (not a normal turn) so it wasn't shown anywhere → it looked like the message
    // vanished. Echo it + a status line into the transcript so the conversion is visible (atlas #630).
    const echoId = `local-spec-${Date.now()}`;
    setMessages((cur) => [
      ...cur,
      { id: `${echoId}-cmd`, role: 'user', content: commandText } as Msg,
      { id: echoId, role: 'system', content: stage
          ? 'Saving this chat as a spec draft — review & merge it into the spec.'
          : 'Creating a spec from this chat — drafting in the Spec tab…' } as Msg,
    ]);
    // Ground the draft on any files attached in this chat so /spec drafts FROM them (atlas #625),
    // and load any picked skills (atlas #634 P2).
    const refIds = attachments.map((a) => a.documentId).filter((x): x is string => !!x);
    const skillSlugs = selSkills.map((s) => s.slug);
    try {
      const r = await apiFetch<{ document_id: string; run_id?: string }>(`/chat-sessions/${sessionId}/promote`, {
        method: 'POST',
        body: JSON.stringify({ instruction: instruction || null, draft: true, stage, title: sessionTitle || null,
                               reference_document_ids: refIds, skill_slugs: skillSlugs }),
      });
      setDraftedDocId(r.document_id);
      setAttachments([]);
      setSelSkills([]);
      // In-progress: the draft runs on the worker. We watch the run below and finalize this line to a
      // success or a retryable error, so a silent worker failure no longer looks like a blank spec.
      setMessages((cur) => cur.map((m) => (m.id === echoId
        ? { ...m, content: stage
            ? 'Saving this chat as a spec draft — drafting…'
            : 'Creating a spec from this chat — drafting in the Spec tab…' }
        : m)));
      toast.success(stage ? 'Saving as a spec draft…' : 'Drafting the spec…');
      onPromoted?.(r.document_id);  // let the host refresh its lists (it does NOT navigate)
      if (r.run_id) void watchSpecRun(r.run_id, echoId, { instruction, stage });
    } catch {
      toast.error(stage ? 'Could not save the chat as a draft.' : 'Could not turn this chat into a spec.');
      setMessages((cur) => cur.filter((m) => m.id !== echoId && m.id !== `${echoId}-cmd`));  // roll back the echo
      if (!stage) setDraft(commandText);  // restore the command so it isn't lost (button has no composer text)
    } finally { setConverting(false); }
  };

  // The chat intent router (server-side) may return an ACTION signal instead of a chat turn: run the
  // spec draft (promote) or open the spec search — the action carries its own UI, so we don't append
  // the signal turn. Otherwise it's a normal reply (which may be a staged spec edit, or a clarify MCQ).
  const processAssistant = async (a: Msg) => {
    const action = (a?.meta as any)?.action as string | undefined;
    if (action === 'promote') { await runSpecCommand(''); return; }
    if (action === 'open_search') { setSearch({ q: ((a?.meta as any)?.query as string) || '' }); return; }
    setMessages((cur) => [...cur, a]);
    if (a?.meta?.spec_updated) onSpecEdited?.();
  };

  // A clarify MCQ chip → deterministic second pass: re-ask the assistant with the chosen intent.
  // Once picked, that clarify card's options lock (clarifyDone) so you can't pick a second answer.
  const runClarify = async (msgId: string, intent: string) => {
    if (sending || converting || thinking || clarifyDone[msgId]) return;
    setClarifyDone((p) => ({ ...p, [msgId]: intent }));
    setThinking(true);
    try {
      const a = await apiFetch<Msg>(`/chat-sessions/${sessionId}/assistant`,
        { method: 'POST', body: JSON.stringify({ force_intent: intent }) });
      await processAssistant(a);
    } catch {
      setClarifyDone((p) => { const n = { ...p }; delete n[msgId]; return n; });  // failed → allow retry
    } finally { setThinking(false); }
  };

  // `/preview [vN]`: send the active spec (a version, else current) to the prototyper agent, which
  // returns a self-contained HTML page rendered in the Preview pane. Echoes progress into the chat.
  const runPreviewCommand = async (revision?: number, instruction?: string) => {
    if (converting) return;
    const docId = activeSpecId;
    if (!docId) { toast.error('Open or generate a spec first, then run /preview.'); setDraft(''); return; }
    setConverting(true);
    setDraft('');
    const echoId = `local-preview-${Date.now()}`;
    const cmdEcho = `/preview${revision ? ` v${revision}` : ''}${instruction ? ` ${instruction}` : ''}`;
    setMessages((cur) => [
      ...cur,
      { id: `${echoId}-cmd`, role: 'user', content: cmdEcho } as Msg,
      { id: echoId, role: 'system', content: 'Building an interactive prototype from the spec — this can take a bit…' } as Msg,
    ]);
    try {
      await apiFetch(`/studio/documents/${docId}/preview`, {
        method: 'POST',
        body: JSON.stringify({
          ...(revision ? { revision_number: revision } : {}),
          ...(instruction ? { instruction } : {}),
        }),
      });
      setMessages((cur) => cur.map((m) => (m.id === echoId
        ? { ...m, content: 'Prototype ready — see the Preview tab.' } : m)));
      toast.success('Preview generated');
      onPreview?.(docId);
    } catch (e: any) {
      setMessages((cur) => cur.map((m) => (m.id === echoId
        ? { ...m, content: `Couldn't generate the preview${e?.message ? `: ${e.message}` : ''}.` } : m)));
      toast.error('Could not generate the preview');
    } finally { setConverting(false); }
  };

  // Load the workspace's runnable custom commands for the slash-menu (member-readable; empty on 403).
  useEffect(() => {
    let alive = true;
    apiFetch<{ slug: string; title: string; description: string | null; action_type: string }[]>(
      `/workspaces/${slug}/commands/available`)
      .then((rows) => { if (alive) setCustomCommands(rows ?? []); })
      .catch(() => { /* non-member / none → no custom commands in the menu */ });
    return () => { alive = false; };
  }, [slug]);

  // Run a custom command: echo it + a status line, POST /run, then show the result inline (prompt &
  // webhook return text; queue enqueues for a crew).
  const runCustomCommand = async (
    c: { slug: string; title: string; action_type: string }, argText: string,
  ) => {
    if (converting || sending) return;
    setDraft('');
    const echoId = `local-cmd-${Date.now()}`;
    setMessages((cur) => [
      ...cur,
      { id: `${echoId}-cmd`, role: 'user', content: `/${c.slug}${argText ? ` ${argText}` : ''}` } as Msg,
      { id: echoId, role: 'system', content: `Running /${c.slug}…` } as Msg,
    ]);
    try {
      const r = await apiFetch<{ slug: string; result: string | null; status: string }>(
        `/workspaces/${slug}/commands/${c.slug}/run`,
        { method: 'POST', body: JSON.stringify({ payload: { input: argText } }) });
      const isQueued = r.status === 'queued';
      setMessages((cur) => cur.map((m) => (m.id === echoId
        ? { ...m, role: isQueued ? 'system' : 'assistant',
            content: isQueued ? `Queued /${c.slug} for your crew.` : (r.result || `/${c.slug} ran.`) }
        : m)));
    } catch (e: any) {
      setMessages((cur) => cur.map((m) => (m.id === echoId
        ? { ...m, content: `Couldn't run /${c.slug}${e?.message ? `: ${e.message}` : ''}.` } : m)));
      toast.error(`Could not run /${c.slug}`);
    }
  };

  const escapeRe = (s: string) => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');

  // The slash-command registry — one entry per command drives autosuggest, the composer hint, the
  // send-button icon, and send() dispatch. Add a command here and all four stay in sync.
  const COMMANDS: SlashCommand[] = [
    { cmd: '/spec', icon: Sparkles,
      desc: 'Turn this chat into a spec (drafted from the conversation)',
      hint: 'Turns this conversation into a spec.',
      match: SPEC_CMD, run: (m) => runSpecCommand((m[1] ?? '').trim()) },
    { cmd: '/ask', icon: HelpCircle, needsSpec: true,
      desc: 'Ask about the spec + its decision trail (read-only)',
      hint: 'Answers from the attached spec and its decisions.',
      match: ASK_CMD, run: (m) => { const q = (m[1] ?? '').trim(); if (!q) { setDraft('/ask '); return; } void send(q); } },
    { cmd: '/refine', icon: PenLine, needsSpec: true,
      desc: 'Propose changes to the spec (review a diff before merging)',
      hint: 'Stages a reviewable edit to the attached spec.',
      match: REFINE_CMD, run: (m) => runSpecCommand((m[1] ?? '').trim(), true) },
    { cmd: '/invite', icon: UserPlus,
      desc: 'Invite a member / notify the team about this',
      hint: 'Opens the invite & notify dialog.',
      match: INVITE_CMD, run: () => { setAskNote(''); setAsking(true); setDraft(''); } },
    { cmd: '/preview', icon: Monitor, needsSpec: true,
      desc: 'Render an interactive prototype of the spec in the Preview pane',
      hint: 'Builds an interactive prototype of the spec, shown in the Preview pane.',
      match: PREVIEW_CMD, run: (m) => {
        const args = (m[1] ?? '').trim();
        const vm = args.match(/^v(\d+)\b\s*([\s\S]*)$/i);   // leading vN → version; rest = steer
        return runPreviewCommand(vm ? parseInt(vm[1], 10) : undefined, (vm ? vm[2] : args).trim() || undefined);
      } },
    { cmd: '/search', icon: Search,
      desc: 'Search across all specs in this workspace',
      hint: 'Searches across all specs in this workspace — opens the search browser.',
      match: SEARCH_CMD, run: (m) => { setSearch({ q: (m[1] ?? '').trim() }); setDraft(''); } },
  ];

  // Workspace custom commands → slash entries, appended after the built-ins (a built-in wins a slug
  // collision; the API also reserves the built-in slugs so this is belt-and-suspenders).
  const builtinCmds = new Set(COMMANDS.map((c) => c.cmd));
  const allCommands: SlashCommand[] = [
    ...COMMANDS,
    ...customCommands
      .filter((c) => !builtinCmds.has(`/${c.slug}`))
      .map((c): SlashCommand => ({
        cmd: `/${c.slug}`, icon: Puzzle,
        desc: c.description || c.title || `Run /${c.slug}`,
        hint: c.description || `Runs the "${c.title}" command.`,
        match: new RegExp(`^/${escapeRe(c.slug)}(?:\\s+([\\s\\S]*))?$`, 'i'),
        run: (m) => runCustomCommand(c, (m[1] ?? '').trim()),
      })),
  ];

  const send = async (override?: string) => {
    const content = (override ?? draft).trim();
    if (!content || sending || converting) return;

    // Slash commands are deterministic (not LLM-classified): dispatch the first whose grammar matches.
    // Skipped for a programmatic send (override) — that's already a plain message (e.g. /ask's question).
    if (override === undefined) {
      for (const c of allCommands) {
        const m = content.match(c.match);
        if (m) {
          if (c.needsSpec && !activeSpecId) { toast.error(`Attach or generate a spec first, then use ${c.cmd}.`); return; }
          await c.run(m);
          return;
        }
      }
    }

    setSending(true);
    setDraft('');
    try {
      const msg = await apiFetch<Msg>(`/chat-sessions/${sessionId}/messages`, {
        method: 'POST', body: JSON.stringify({ role: 'user', content }),
      });
      setMessages((cur) => [...cur, msg]);
      // Ground the assistant on any readable attached docs, then clear the chips.
      const refIds = attachments.map((a) => a.documentId).filter((x): x is string => !!x);
      setAttachments([]);
      setThinking(true);
      try {
        const a = await apiFetch<Msg>(`/chat-sessions/${sessionId}/assistant`,
          { method: 'POST', body: JSON.stringify({ reference_document_ids: refIds }) });
        await processAssistant(a);
      } catch { /* assistant is best-effort */ } finally { setThinking(false); }
    } catch {
      toast.error('Message failed to send.');
      setDraft(content);
    } finally { setSending(false); }
  };

  // Append a reference/skill line from the "+" menu into the composer (parity with the spec composer).
  const insertIntoDraft = (text: string) =>
    setDraft((d) => (d.trim() ? d.replace(/\s*$/, '') + '\n\n' : '') + text + ' ');

  // "Followup" on a double-clicked response line (Perplexity-style): quote the line into the composer
  // as a blockquote so the next turn carries it as context, then focus the composer to type the ask.
  const followupLine = (line: string) => {
    const quoted = line.trim();
    setLineSel(null);
    if (!quoted) return;
    setDraft((d) => (d.trim() ? d.replace(/\s*$/, '') + '\n\n' : '') + `> ${quoted}\n\n`);
    setTimeout(() => composerRef.current?.focus(), 0);
  };

  // "Add to chat" from the document: drop the selected text into the composer as a blockquote reference
  // (same shape as a followup) so the next turn carries it as grounding, then focus to type the ask.
  const lastSeedNonce = useRef<number | null>(null);
  useEffect(() => {
    if (!seedReference || seedReference.nonce === lastSeedNonce.current) return;
    lastSeedNonce.current = seedReference.nonce;
    const quoted = seedReference.text.trim().replace(/\n+/g, ' ');
    if (!quoted) return;
    setDraft((d) => (d.trim() ? d.replace(/\s*$/, '') + '\n\n' : '') + `> ${quoted}\n\n`);
    setTimeout(() => composerRef.current?.focus(), 0);
  }, [seedReference]);

  const lastPromptNonce = useRef<number | null>(null);
  useEffect(() => {
    if (!seedPrompt || seedPrompt.nonce === lastPromptNonce.current) return;
    lastPromptNonce.current = seedPrompt.nonce;
    setDraft(seedPrompt.text);
    setTimeout(() => composerRef.current?.focus(), 0);
  }, [seedPrompt]);

  // "Ask" on a double-clicked line behaves like an @mention: open the Ask dialog seeded with the line
  // so the recipient sees the quoted context (the shared mention pipeline notifies them + posts a turn).
  const askLine = (line: string) => {
    const quoted = line.trim();
    setLineSel(null);
    setAskNote(quoted ? `Re: “${quoted}”\n\n` : '');
    setAsking(true);
  };

  // The command whose full grammar the draft matches (drives the hint + send-button icon).
  const activeCommand = allCommands.find((c) => c.match.test(draft.trim())) || null;
  // Slash-command autosuggest: show while typing a command token ("/", "/s", "/spec") — hidden once a
  // space/argument is added, so it never blocks normal typing. Matched by prefix against the registry.
  const slashMatch = draft.match(/^\/([\w-]*)$/);
  const cmdSuggestions = slashMatch
    ? allCommands.filter((c) => c.cmd.slice(1).startsWith(slashMatch[1].toLowerCase()))
    : [];
  const activeCmdIdx = cmdSuggestions.length ? Math.min(slashIdx, cmdSuggestions.length - 1) : 0;
  const acceptCmd = (cmd: string) => {
    const c = allCommands.find((x) => x.cmd === cmd);
    if (c?.needsSpec && !activeSpecId) { toast.message(`Attach or generate a spec first, then use ${cmd}.`); return; }
    setDraft(cmd + ' '); setSlashIdx(0); composerRef.current?.focus();
  };

  return (
    <div className="flex h-full min-h-0 flex-col">
      <header className="flex items-center justify-between border-b border-border px-4 py-2.5">
        <div className="min-w-0">
          <h3 className="truncate text-sm font-semibold">{sessionTitle || 'New chat'}</h3>
          {(draftedDocId ?? boundDocId) ? (
            <p className="text-xs text-muted-foreground">
              This chat is a spec — edits stage a draft in the Spec tab.{' '}
              <button type="button" onClick={() => onOpenSpec?.((draftedDocId ?? boundDocId)!)}
                className="inline-flex items-center gap-0.5 font-medium text-primary hover:underline">
                View spec <ArrowUpRight className="h-3 w-3" />
              </button>
            </p>
          ) : (
            <p className="text-xs text-muted-foreground">
              Not a spec yet — type <code className="rounded bg-muted px-1 py-0.5">/spec</code> to turn it into one, or{' '}
              <button type="button" onClick={() => runSpecCommand('', true)} disabled={converting}
                className="font-medium text-primary hover:underline disabled:opacity-50">Save as draft</button>
            </p>
          )}
        </div>
        {converting && <Loader2 className="h-4 w-4 shrink-0 animate-spin text-muted-foreground" />}
      </header>

      <div ref={scrollRef} className="min-h-0 flex-1 space-y-3 overflow-y-auto px-4 py-4">
        {loading ? (
          <div className="flex justify-center py-8"><Loader2 className="h-5 w-5 animate-spin text-muted-foreground" /></div>
        ) : messages.length === 0 ? (
          <p className="py-8 text-center text-sm text-muted-foreground">
            Start the conversation. When it&apos;s ready, type <code className="rounded bg-muted px-1 py-0.5">/spec</code> to turn it into a spec.
          </p>
        ) : (
          messages.map((m) => (
            <div key={m.id} data-mid={m.id} className={`group/msg flex ${m.role === 'user' ? 'justify-end' : 'justify-start'}`}>
              <div className={`max-w-[80%] rounded-2xl px-3 py-2 text-sm transition-shadow ${
                m.role === 'user' ? 'bg-[hsl(var(--copper))] text-white'
                  : m.role === 'system' ? 'bg-muted text-muted-foreground italic' : 'bg-muted'
              } ${flashId === m.id ? 'ring-2 ring-primary ring-offset-2 ring-offset-background' : ''}`}>
                {m.role === 'assistant' ? (
                  // Per-line so double-clicking a line selects it and reveals the Followup/Ask CTAs
                  // under it (Perplexity-style). Plain text, same as before — this chat isn't markdown.
                  <div className="break-words">
                    {m.content.split('\n').map((ln, i) => {
                      const sel = lineSel?.msgId === m.id && lineSel.line === i;
                      return (
                        <div key={i}>
                          <span
                            onDoubleClick={() => { if (ln.trim()) setLineSel((cur) =>
                              cur && cur.msgId === m.id && cur.line === i ? null : { msgId: m.id, line: i, text: ln }); }}
                            className={`whitespace-pre-wrap ${sel ? 'rounded bg-primary/15 box-decoration-clone px-0.5' : ln.trim() ? 'cursor-text' : ''}`}
                          >
                            {ln || ' '}
                          </span>
                          {sel && (
                            <div className="my-1 flex items-center gap-1.5">
                              <button type="button" onClick={() => followupLine(ln)}
                                title="Quote this line into the composer as a follow-up"
                                className="inline-flex items-center gap-1 rounded-md border bg-background px-2 py-1 text-[11px] font-medium shadow-sm hover:bg-accent">
                                <Quote className="h-3 w-3" /> Followup
                              </button>
                              <button type="button" onClick={() => askLine(ln)}
                                title="Ask a teammate or team about this line — sends an inbox notification"
                                className="inline-flex items-center gap-1 rounded-md border bg-background px-2 py-1 text-[11px] font-medium shadow-sm hover:bg-accent">
                                <AtSign className="h-3 w-3" /> Ask
                              </button>
                            </div>
                          )}
                        </div>
                      );
                    })}
                  </div>
                ) : (
                  <div className="whitespace-pre-wrap break-words">{m.content}</div>
                )}
                {/* Assistant-generated file (create_file tool): a download card in the transcript. */}
                {m.meta?.file?.id ? (
                  <button type="button"
                    onClick={() => downloadChatFile(m.meta!.file.id, m.meta!.file.name)}
                    disabled={downloadingId === m.meta.file.id}
                    className="mt-2 flex w-full items-center gap-2 rounded-lg border bg-background/60 px-2.5 py-2 text-left text-foreground transition hover:bg-background disabled:opacity-70">
                    <FileText className="h-4 w-4 shrink-0 text-muted-foreground" />
                    <span className="min-w-0 flex-1 truncate text-xs font-medium">{m.meta.file.name}</span>
                    {typeof m.meta.file.size_bytes === 'number' && (
                      <span className="shrink-0 text-[10px] text-muted-foreground">{fmtBytes(m.meta.file.size_bytes)}</span>
                    )}
                    {downloadingId === m.meta.file.id
                      ? <Loader2 className="h-3.5 w-3.5 shrink-0 animate-spin" />
                      : <Download className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />}
                  </button>
                ) : null}
                {/* Chat-staged spec edit: Publish/Discard the draft right here (the Spec-tab banner is
                    status-only — "publish from the chat"). Collapses to a status line once you act. */}
                {m.meta?.spec_updated && m.meta?.document_id && m.meta?.draft_revision_id ? (
                  resolvedDrafts[m.meta.draft_revision_id] ? (
                    <div className="mt-2 text-xs text-muted-foreground">
                      {resolvedDrafts[m.meta.draft_revision_id] === 'published'
                        ? '✓ Published — now the live spec.' : 'Draft discarded — live spec unchanged.'}
                    </div>
                  ) : (
                    <>
                      {/* Governed capture (enhance flow): this change was recorded as a ChangeEvent
                          with impact analysis before the revision was staged (atlas — Flow 2). */}
                      {(m.meta as any)?.change_event?.ref ? (
                        <div className="mt-2 text-[11px] text-muted-foreground">
                          <span className="inline-flex items-center gap-1 rounded border border-primary/30 bg-primary/5 px-1.5 py-0.5 font-medium text-primary">
                            Captured as {(m.meta as any).change_event.ref}
                          </span>
                          <span className="ml-1.5">governed change — impact analyzed</span>
                        </div>
                      ) : null}
                      {/* Impact preview: what this edit changes vs the live spec (dropped/added
                          requirement ids + sections changed) — confirm the blast radius before publish. */}
                      {(m.meta as any)?.impact ? (
                        <div className="mt-2 rounded-md border border-amber-300 bg-amber-50 px-2 py-1.5 text-[11px] text-amber-800 dark:border-amber-900/60 dark:bg-amber-950/30 dark:text-amber-200">
                          <span className="font-medium">Impact of this edit:</span> {impactLine((m.meta as any).impact)}
                        </div>
                      ) : null}
                      <div className="mt-2 flex flex-wrap items-center gap-2">
                        <Button size="sm" className="h-7 gap-1 px-2 text-xs" disabled={draftActing}
                          onClick={() => setMergeDraft({ docId: m.meta!.document_id, draftRevId: m.meta!.draft_revision_id })}>
                          <GitMerge className="h-3.5 w-3.5" /> Review &amp; merge
                        </Button>
                        <Button size="sm" variant="outline" className="h-7 px-2 text-xs" disabled={draftActing}
                          onClick={() => setPublishFor({ docId: m.meta!.document_id, draftRevId: m.meta!.draft_revision_id })}>
                          Publish all
                        </Button>
                        <Button size="sm" variant="outline" className="h-7 px-2 text-xs" disabled={draftActing}
                          onClick={() => discardEdit(m.meta!.document_id, m.meta!.draft_revision_id)}>
                          Discard
                        </Button>
                        <button type="button" className="text-xs text-primary hover:underline"
                          onClick={() => onOpenSpec?.(m.meta!.document_id)}>
                          Review in Spec tab
                        </button>
                      </div>
                    </>
                  )
                ) : null}
                {/* /spec draft run failed on the worker — offer a one-click retry (re-runs /spec, which
                    recovers the blank doc). The error text is already in the message content. */}
                {(m.meta as any)?.spec_failed ? (
                  <div className="mt-2 flex flex-wrap items-center gap-2">
                    <Button size="sm" variant="outline" className="h-7 gap-1 px-2 text-xs" disabled={converting}
                      onClick={() => runSpecCommand((m.meta as any)?.spec_retry?.instruction || '', !!(m.meta as any)?.spec_retry?.stage)}>
                      <Sparkles className="h-3.5 w-3.5" /> Retry
                    </Button>
                  </div>
                ) : null}
                {/* Clarify MCQ (intent router): pick what you meant → deterministic second pass. */}
                {(m.meta as any)?.clarify?.options?.length ? (
                  <div className="mt-2 flex flex-wrap gap-1.5">
                    {((m.meta as any).clarify.options as { label: string; intent: string }[]).map((opt) => {
                      const chosen = clarifyDone[m.id];               // this card answered → lock options
                      const isChosen = chosen === opt.intent;
                      return (
                        <button key={opt.intent} type="button" disabled={thinking || !!chosen}
                          onClick={() => runClarify(m.id, opt.intent)}
                          className={cn(
                            'rounded-full border px-2.5 py-1 text-xs font-medium shadow-sm disabled:opacity-50',
                            isChosen ? 'border-primary bg-primary/10 text-primary'
                                     : 'bg-background hover:bg-accent',
                          )}>
                          {opt.label}{isChosen ? ' ✓' : ''}
                        </button>
                      );
                    })}
                  </div>
                ) : null}
                {/* Grounding citations: the sources the answer was actually grounded on (bound spec +
                    attached docs), so the user can trust/trace it. Click a chip to open that doc. */}
                {m.role === 'assistant' && (m.meta as any)?.grounding?.docs?.length ? (
                  <div className="mt-1.5 flex flex-wrap items-center gap-1 text-[11px] text-muted-foreground">
                    <span className="opacity-70">Grounded on</span>
                    {((m.meta as any).grounding.docs as { id: string; title: string; kind?: string }[]).map((d) => (
                      d.kind === 'product' ? (
                        // Legacy grounding entry (the retired Product Model) — not a doc → non-navigating chip.
                        <span key={d.id} title={d.title}
                          className="inline-flex items-center gap-1 rounded border bg-background px-1.5 py-0.5">
                          <Boxes className="h-3 w-3 shrink-0" /> <span className="max-w-[180px] truncate">{d.title}</span>
                        </span>
                      ) : (
                        <button key={d.id} type="button" onClick={() => onOpenSpec?.(d.id)}
                          title={`Open “${d.title}”`}
                          className="inline-flex items-center gap-1 rounded border bg-background px-1.5 py-0.5 hover:bg-accent">
                          <FileText className="h-3 w-3 shrink-0" /> <span className="max-w-[160px] truncate">{d.title}</span>
                        </button>
                      )
                    ))}
                  </div>
                ) : null}
                {/* Per-response CTAs (ChatGPT-style): copy, or fork the conversation from here into a
                    new chat. Subtle — revealed on hover over the message. */}
                {m.role === 'assistant' && m.content ? (
                  <div className="mt-1.5 flex items-center gap-1 text-muted-foreground opacity-0 transition group-hover/msg:opacity-100">
                    <button type="button" onClick={() => copyMsg(m.content)} title="Copy"
                      className="rounded p-1 hover:bg-background/60 hover:text-foreground">
                      <Copy className="h-3 w-3" />
                    </button>
                    <button type="button" onClick={() => forkFrom(m.id)} disabled={forking}
                      title="Fork the conversation from here into a new chat"
                      className="inline-flex items-center gap-1 rounded px-1.5 py-1 text-[11px] hover:bg-background/60 hover:text-foreground">
                      <GitFork className="h-3 w-3" /> Fork
                    </button>
                    <button type="button" onClick={() => { setAskNote(''); setAsking(true); }}
                      title="Ask a teammate or team about this chat — sends them an inbox notification"
                      className="inline-flex items-center gap-1 rounded px-1.5 py-1 text-[11px] hover:bg-background/60 hover:text-foreground">
                      <AtSign className="h-3 w-3" /> Ask
                    </button>
                  </div>
                ) : null}
              </div>
            </div>
          ))
        )}
        {thinking && (
          // Assistant-is-responding loader: left-aligned (where the reply lands), animation only — a
          // three-dot typing indicator, no text.
          <div className="flex justify-start">
            <div className="flex items-center gap-1 rounded-2xl bg-muted px-3 py-3" aria-label="Assistant is responding" role="status">
              <span className="h-1.5 w-1.5 animate-bounce rounded-full bg-muted-foreground/60 [animation-delay:-0.3s]" />
              <span className="h-1.5 w-1.5 animate-bounce rounded-full bg-muted-foreground/60 [animation-delay:-0.15s]" />
              <span className="h-1.5 w-1.5 animate-bounce rounded-full bg-muted-foreground/60" />
            </div>
          </div>
        )}
      </div>

      <div className="p-3">
        <div className="mx-auto w-full max-w-[820px]">
        {(attachments.length > 0 || selSkills.length > 0) && (
          <div className="mb-2 flex flex-wrap gap-1.5">
            {selSkills.map((s) => (
              <span key={`skill-${s.slug}`} className="inline-flex max-w-[220px] items-center gap-1 rounded-full border border-primary/40 bg-primary/10 px-2 py-0.5 text-xs text-primary">
                <Puzzle className="h-3 w-3 shrink-0" />
                <span className="truncate">{s.name}</span>
                <button onClick={() => setSelSkills((p) => p.filter((x) => x.slug !== s.slug))} aria-label={`Remove skill ${s.name}`} className="shrink-0 hover:opacity-70">
                  <X className="h-3 w-3" />
                </button>
              </span>
            ))}
            {attachments.map((a, i) => (
              <span key={a.id || `${a.name}-${i}`} className="inline-flex max-w-[220px] items-center gap-1 rounded-full border bg-muted px-2 py-0.5 text-xs">
                <FileText className="h-3 w-3 shrink-0" />
                <span className="truncate">{a.name}</span>
                <button onClick={() => setAttachments((p) => p.filter((x) => x !== a))} aria-label={`Remove ${a.name}`} className="shrink-0 text-muted-foreground hover:text-foreground">
                  <X className="h-3 w-3" />
                </button>
              </span>
            ))}
          </div>
        )}
        {/* Slash-command autosuggest — appears while typing "/…"; ↑/↓ to move, Tab/Enter to accept. */}
        {cmdSuggestions.length > 0 && (
          <div className="mb-1.5 overflow-hidden rounded-md border bg-popover shadow-md">
            {cmdSuggestions.map((c, i) => {
              const locked = !!c.needsSpec && !activeSpecId;
              return (
                <button key={c.cmd} type="button"
                  disabled={locked}
                  onMouseEnter={() => setSlashIdx(i)}
                  onClick={() => acceptCmd(c.cmd)}
                  className={cn('flex w-full items-baseline gap-2 px-3 py-1.5 text-left text-sm',
                    locked && 'opacity-50',
                    i === activeCmdIdx ? 'bg-accent' : 'hover:bg-accent/50')}>
                  <code className="shrink-0 font-medium text-primary">{c.cmd}</code>
                  <span className="truncate text-xs text-muted-foreground">
                    {c.desc}{locked ? ' · needs a spec' : ''}
                  </span>
                </button>
              );
            })}
          </div>
        )}
        <div className="rounded-[24px] border border-border bg-card px-4 pb-2.5 pt-3 shadow-panel">
          <Textarea
            ref={composerRef}
            value={draft}
            onChange={(e) => { setDraft(e.target.value); setSlashIdx(0); }}
            onKeyDown={(e) => {
              // Slash-command autosuggest: navigate + accept while typing a partial command. A fully
              // typed command (e.g. "/spec") lets Enter fall through to send/run.
              if (cmdSuggestions.length > 0) {
                if (e.key === 'ArrowDown') { e.preventDefault(); setSlashIdx((i) => Math.min(i + 1, cmdSuggestions.length - 1)); return; }
                if (e.key === 'ArrowUp') { e.preventDefault(); setSlashIdx((i) => Math.max(i - 1, 0)); return; }
                if (e.key === 'Tab') { e.preventDefault(); acceptCmd(cmdSuggestions[activeCmdIdx].cmd); return; }
                if (e.key === 'Escape') { e.preventDefault(); setSlashIdx(0); return; }
                if (e.key === 'Enter' && !e.shiftKey) {
                  const exact = COMMANDS.some((c) => c.cmd === draft.trim().toLowerCase());
                  if (!exact) { e.preventDefault(); acceptCmd(cmdSuggestions[activeCmdIdx].cmd); return; }
                }
              }
              if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); send(); }
            }}
            placeholder="Message…   ·   /spec to turn this chat into a spec   ·   /preview to prototype it   ·   /search to search all specs   ·   (Enter to send, Shift+Enter for newline)"
            className="mb-1 max-h-40 min-h-[44px] w-full resize-none border-0 bg-transparent px-0 py-0 shadow-none focus-visible:ring-0 focus-visible:ring-offset-0"
          />
          <div className="flex items-center gap-2">
            <ComposerPlusMenu workspaceSlug={slug} onInsert={insertIntoDraft}
                              onUploaded={(fs) => setAttachments((p) => [...p, ...fs])}
                              selectedSkillSlugs={selSkills.map((s) => s.slug)}
                              onToggleSkill={(s) => setSelSkills((p) => p.some((x) => x.slug === s.slug) ? p.filter((x) => x.slug !== s.slug) : [...p, s])}
                              onImportRepo={onImportRepo} disabled={sending || converting}
                              onSearchSpecs={() => setSearch({ q: '' })}
                              header={
                                <ComposerActionsHeader
                                  workspaceSlug={slug}
                                  onNewSpec={onNewSpec}
                                  onNewBlankSpec={onNewBlankSpec}
                                  specs={specs}
                                  onSelectSpec={onSelectSpec}
                                  activeSpecId={activeSpecId}
                                  onOpenScanPicker={onOpenScanPicker}
                                  onGenerateApp={onGenerateApp}
                                />
                              } />
            <Button className="ml-auto h-9 w-9 rounded-full p-0" disabled={sending || converting || !draft.trim()} onClick={() => send()}>
              {sending || converting ? <Loader2 className="h-4 w-4 animate-spin" />
                : activeCommand ? <activeCommand.icon className="h-4 w-4" /> : <Send className="h-4 w-4" />}
            </Button>
          </div>
        </div>
        {activeCommand && (
          <p className="mt-1.5 flex items-center gap-1 text-xs text-muted-foreground">
            <activeCommand.icon className="h-3 w-3" /> {activeCommand.hint}
          </p>
        )}
        </div>
      </div>
      {asking && (
        <AskDialog
          workspaceSlug={slug}
          sessionId={sessionId}
          sessionTitle={sessionTitle}
          initialNote={askNote}
          onClose={() => setAsking(false)}
        />
      )}
      {search && (
        <WorkspaceSearchDialog
          workspaceSlug={slug}
          initialQuery={search.q}
          onClose={() => setSearch(null)}
        />
      )}
      {mergeDraft && (
        <DraftMergeDialog
          workspaceSlug={slug}
          docId={mergeDraft.docId}
          onClose={() => setMergeDraft(null)}
          onMerged={() => {
            setResolvedDrafts((p) => ({ ...p, [mergeDraft.draftRevId]: 'published' }));
            onSpecEdited?.();
          }}
        />
      )}
      {publishFor && (
        <PublishRationaleDialog
          slug={slug}
          docId={publishFor.docId}
          draftRevId={publishFor.draftRevId}
          busy={draftActing}
          onClose={() => setPublishFor(null)}
          onConfirm={async (summary) => {
            await publishEdit(publishFor.docId, publishFor.draftRevId, summary);
            setPublishFor(null);
          }}
        />
      )}
    </div>
  );
}
