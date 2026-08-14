'use client';

import { useCallback, useEffect, useRef, useState } from 'react';
import * as Y from 'yjs';
import { HocuspocusProvider } from '@hocuspocus/provider';
import type { Editor } from '@tiptap/react';
import { RichTextEditor, type CollabConfig } from '@/components/rich-text-editor';
import { apiFetch } from '@/lib/use-api';
import { Loader2, Radio, WifiOff } from 'lucide-react';
import { cn } from '@/lib/utils';

// Real-time co-editing wrapper (atlas #602, epic #597 Phase 1). Owns the Yjs document + Hocuspocus
// provider for one PRD: it mints a collab token from the API, connects, renders the shared editor
// (live cursors), seeds the doc's markdown into the CRDT on the first client, and debounce-snapshots
// the content back to a DocumentRevision (single durable history) — with the connected clients
// electing ONE snapshotter (lowest awareness id) so a burst of edits yields one revision, not N.

type TokenResp = {
  token: string;
  url: string;
  room: string;
  user: { id: string; name: string };
  collaboration_mode: string;
};

const CURSOR_COLORS = ['#ef4444', '#f59e0b', '#10b981', '#3b82f6', '#8b5cf6', '#ec4899', '#14b8a6', '#f97316'];
function colorFor(id: string): string {
  let h = 0;
  for (const ch of id) h = (h * 31 + ch.charCodeAt(0)) >>> 0;
  return CURSOR_COLORS[h % CURSOR_COLORS.length];
}

const SNAPSHOT_IDLE_MS = 4000; // debounce: snapshot 4s after the last keystroke

export function CollaborativeEditor({
  owner,
  repo,
  docId,
  initialContent,
  editable = true,
  minHeight,
  onContentChange,
}: {
  owner: string;
  repo: string;
  docId: string;
  initialContent: string;
  editable?: boolean;
  minHeight?: string;
  // Mirror markdown up to the parent (so its Save/comment/anchor flows keep working off `content`).
  onContentChange?: (markdown: string) => void;
}) {
  const [collab, setCollab] = useState<CollabConfig | null>(null);
  const [status, setStatus] = useState<'connecting' | 'connected' | 'disconnected' | 'error'>('connecting');
  const [peers, setPeers] = useState(1);

  const editorRef = useRef<Editor | null>(null);
  const providerRef = useRef<HocuspocusProvider | null>(null);
  const seededRef = useRef(false);
  const syncedRef = useRef(false);
  const contentRef = useRef(initialContent);
  const lastSavedRef = useRef(initialContent);
  const saveTimer = useRef<ReturnType<typeof setTimeout> | null>(null);

  // Only the client with the lowest awareness id snapshots — so concurrent editors don't each mint a
  // revision for the same burst. Everyone still edits; one persists.
  const isElectedSnapshotter = useCallback((): boolean => {
    const p = providerRef.current;
    if (!p?.awareness) return true;
    const ids = Array.from(p.awareness.getStates().keys());
    if (ids.length === 0) return true;
    return p.awareness.clientID === Math.min(...ids);
  }, []);

  const snapshot = useCallback(async () => {
    const md = contentRef.current;
    if (md === lastSavedRef.current || !isElectedSnapshotter()) return;
    const pending = md;
    try {
      await apiFetch(`/repos/${owner}/${repo}/documents/${docId}/collab-snapshot`, {
        method: 'POST',
        body: JSON.stringify({ content_text: pending }),
      });
      lastSavedRef.current = pending;
    } catch {
      // best-effort; the next idle tick retries
    }
  }, [owner, repo, docId, isElectedSnapshotter]);

  // Seed the doc's existing markdown into the CRDT — exactly once, only when we're the first client
  // and the shared doc is still empty (so we don't duplicate content that a peer already loaded).
  const trySeed = useCallback(() => {
    const editor = editorRef.current;
    const provider = providerRef.current;
    if (!editor || !provider || seededRef.current || !syncedRef.current) return;
    const frag = provider.document.getXmlFragment('default');
    const alone = (provider.awareness?.getStates().size ?? 1) <= 1;
    if (frag.length === 0 && alone && initialContent.trim()) {
      editor.commands.setContent(initialContent, false);
    }
    seededRef.current = true; // whether we seeded or a peer already had content, don't try again
  }, [initialContent]);

  useEffect(() => {
    let cancelled = false;
    let provider: HocuspocusProvider | null = null;
    let ydoc: Y.Doc | null = null;

    (async () => {
      let tok: TokenResp;
      try {
        tok = await apiFetch<TokenResp>(`/repos/${owner}/${repo}/documents/${docId}/collab-token`, { method: 'POST' });
      } catch {
        if (!cancelled) setStatus('error');
        return;
      }
      if (cancelled) return;

      ydoc = new Y.Doc();
      provider = new HocuspocusProvider({
        url: tok.url,
        name: tok.room,
        token: tok.token,
        document: ydoc,
        onStatus: ({ status: s }) => { if (!cancelled) setStatus(s === 'connected' ? 'connected' : 'connecting'); },
        onSynced: () => { syncedRef.current = true; trySeed(); },
        onDisconnect: () => { if (!cancelled) setStatus('disconnected'); },
      });
      providerRef.current = provider;

      const updatePeers = () => setPeers(provider?.awareness?.getStates().size ?? 1);
      provider.awareness?.on('change', updatePeers);

      setCollab({ ydoc, provider, user: { name: tok.user.name, color: colorFor(tok.user.id) } });
    })();

    return () => {
      cancelled = true;
      if (saveTimer.current) clearTimeout(saveTimer.current);
      // flush a final snapshot on unmount (best-effort), then tear down
      void snapshot();
      provider?.destroy();
      ydoc?.destroy();
      providerRef.current = null;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [owner, repo, docId]);

  const handleChange = useCallback((md: string) => {
    contentRef.current = md;
    onContentChange?.(md);
    if (saveTimer.current) clearTimeout(saveTimer.current);
    saveTimer.current = setTimeout(() => { void snapshot(); }, SNAPSHOT_IDLE_MS);
  }, [onContentChange, snapshot]);

  const onEditorReady = useCallback((e: Editor | null) => {
    editorRef.current = e;
    trySeed();
  }, [trySeed]);

  return (
    <div className="flex h-full flex-col">
      <div className="flex items-center gap-2 border-b bg-muted/20 px-3 py-1 text-[11px] text-muted-foreground">
        {status === 'connected' ? (
          <span className="flex items-center gap-1 text-green-600 dark:text-green-500"><Radio className="h-3 w-3" /> Live</span>
        ) : status === 'error' ? (
          <span className="flex items-center gap-1 text-amber-600"><WifiOff className="h-3 w-3" /> Real-time unavailable</span>
        ) : status === 'disconnected' ? (
          <span className="flex items-center gap-1 text-amber-600"><WifiOff className="h-3 w-3" /> Reconnecting…</span>
        ) : (
          <span className="flex items-center gap-1"><Loader2 className="h-3 w-3 animate-spin" /> Connecting…</span>
        )}
        {status === 'connected' && <span>· {peers} editing</span>}
        <span className="ml-auto">Real-time co-editing · changes auto-save to revisions</span>
      </div>
      {status === 'error' ? (
        // Hocuspocus unreachable — fall back to the plain single-writer editor so editing still works.
        <RichTextEditor value={initialContent} editable={editable} minHeight={minHeight} onChange={onContentChange} />
      ) : collab ? (
        <div className={cn('flex-1 overflow-hidden', status !== 'connected' && 'opacity-70')}>
          <RichTextEditor
            value={initialContent}
            editable={editable}
            minHeight={minHeight}
            collab={collab}
            onChange={handleChange}
            onEditorReady={onEditorReady}
          />
        </div>
      ) : (
        <div className="flex flex-1 items-center justify-center text-sm text-muted-foreground">
          <Loader2 className="mr-2 h-4 w-4 animate-spin" /> Connecting to the live session…
        </div>
      )}
    </div>
  );
}
