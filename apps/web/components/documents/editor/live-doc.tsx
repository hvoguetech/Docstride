'use client';

/**
 * Live co-editing for the Documents editor — like Word or Excel online: everyone in a document types at
 * the same time, sees each other's cursors (with names) and selections, and nobody blocks or overwrites
 * anyone. Built on the Yjs live-editing server (hocuspocus/) the API already issues passes for.
 *
 *   const live = useLiveDoc(editing ? '/repos/o/r/documents/<id>' : null);
 *   <RichDocumentEditor live={live.ready ? live : undefined} … />
 *   <LivePresence live={live} />                     // "AL BO CH · 3 editing" + who's where + Go to
 *
 * If live editing is switched off (the API answers 403) or the server can't be reached, `ready` stays
 * false and the editor works as before — one person at a time with autosave.
 */
import { useCallback, useEffect, useRef, useState } from 'react';
import * as Y from 'yjs';
import { HocuspocusProvider } from '@hocuspocus/provider';
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover';
import { apiFetch } from '@/lib/use-api';
import { cn } from '@/lib/utils';

export type LiveUser = { id: string; name: string; color: string; typing?: boolean };
export type LivePeer = LiveUser & { clientId: number; isMe: boolean };
/** off = live editing not available (single-person editing); offline = was live, connection dropped. */
export type LiveStatus = 'off' | 'connecting' | 'live' | 'offline';

export interface LiveDoc {
  ydoc: Y.Doc;
  provider: HocuspocusProvider;
  user: LiveUser;
  status: LiveStatus;
  /** The shared document has loaded from the server (safe to show the editor). */
  ready: boolean;
  peers: LivePeer[];
  /** One client — the one with the lowest id — saves for everyone, so N editors don't save N times. */
  isLeader: () => boolean;
}

// Twelve distinct colours; each person always gets the same one (from their id), on everyone's screen.
const COLORS = ['#7c3aed', '#ea580c', '#0d9488', '#db2777', '#2563eb', '#ca8a04',
  '#16a34a', '#dc2626', '#0891b2', '#9333ea', '#c2410c', '#4f46e5'];
export function colorFor(id: string): string {
  let h = 0x811c9dc5;                                   // FNV-1a: spreads similar ids apart
  for (let i = 0; i < id.length; i++) { h ^= id.charCodeAt(i); h = Math.imul(h, 0x01000193) >>> 0; }
  return COLORS[h % COLORS.length];
}
export const initialsOf = (name: string) => (name || '?').replace(/[^A-Za-z0-9]/g, '').slice(0, 2).toUpperCase() || '?';

type TokenResp = { token: string; url: string; room: string; user: { id: string; name: string } };

/** How long to wait for the live server before falling back to single-person editing. */
const CONNECT_TIMEOUT_MS = 5000;

export function useLiveDoc(basePath: string | null): LiveDoc | { status: LiveStatus; ready: false; peers: LivePeer[] } {
  const [conn, setConn] = useState<{ ydoc: Y.Doc; provider: HocuspocusProvider; user: LiveUser } | null>(null);
  const [status, setStatus] = useState<LiveStatus>(basePath ? 'connecting' : 'off');
  const [synced, setSynced] = useState(false);
  const [peers, setPeers] = useState<LivePeer[]>([]);
  const everSynced = useRef(false);

  useEffect(() => {
    setConn(null); setSynced(false); setPeers([]); everSynced.current = false;
    if (!basePath) { setStatus('off'); return; }
    setStatus('connecting');
    let cancelled = false;
    let provider: HocuspocusProvider | null = null;
    let ydoc: Y.Doc | null = null;
    let timer: ReturnType<typeof setTimeout> | null = null;
    let removeListeners: (() => void) | null = null;
    const giveUp = () => {
      if (cancelled || everSynced.current) return;
      provider?.destroy(); ydoc?.destroy(); provider = null; ydoc = null;
      setConn(null); setStatus('off');
    };

    (async () => {
      let tok: TokenResp;
      try {
        tok = await apiFetch<TokenResp>(`${basePath}/collab-token`, { method: 'POST' });
      } catch {
        if (!cancelled) setStatus('off');   // switched off, or no edit access → single-person editing
        return;
      }
      if (cancelled) return;
      const user: LiveUser = { id: tok.user.id, name: tok.user.name, color: colorFor(tok.user.id) };
      ydoc = new Y.Doc();
      const p = new HocuspocusProvider({
        url: tok.url,
        name: tok.room,
        token: tok.token,
        document: ydoc,
        onStatus: ({ status: s }) => {
          if (cancelled) return;
          if (s === 'connected') setStatus(everSynced.current ? 'live' : 'connecting');
          else if (everSynced.current) setStatus('offline');
        },
        onSynced: () => {
          if (cancelled) return;
          everSynced.current = true;
          if (timer) clearTimeout(timer);
          setSynced(true); setStatus('live');
        },
        onDisconnect: () => { if (!cancelled && everSynced.current) setStatus('offline'); },
        onAuthenticationFailed: () => giveUp(),
      });
      provider = p;
      const readPeers = () => {
        const me = p.awareness?.clientID;
        const list: LivePeer[] = [];
        p.awareness?.getStates().forEach((st, clientId) => {
          const u = (st as { user?: LiveUser }).user;
          if (u?.name) list.push({ ...u, clientId, isMe: clientId === me });
        });
        list.sort((a, b) => (a.isMe ? -1 : b.isMe ? 1 : a.name.localeCompare(b.name)));
        if (!cancelled) setPeers(list);
      };
      p.awareness?.on('change', readPeers);
      // The connection itself notices a drop only after a while; the browser knows at once.
      const onOffline = () => { if (!cancelled && everSynced.current) setStatus('offline'); };
      const onOnline = () => { if (!cancelled && everSynced.current) { setStatus('connecting'); void p.connect(); } };
      window.addEventListener('offline', onOffline);
      window.addEventListener('online', onOnline);
      removeListeners = () => { window.removeEventListener('offline', onOffline); window.removeEventListener('online', onOnline); };
      timer = setTimeout(giveUp, CONNECT_TIMEOUT_MS);
      setConn({ ydoc, provider: p, user });
    })();

    return () => {
      cancelled = true;
      if (timer) clearTimeout(timer);
      removeListeners?.();
      provider?.destroy();
      ydoc?.destroy();
    };
  }, [basePath]);

  const isLeader = useCallback(() => {
    const a = conn?.provider.awareness;
    if (!a) return true;
    const ids = Array.from(a.getStates().keys());
    return ids.length === 0 || a.clientID === Math.min(...ids);
  }, [conn]);

  if (!conn || !synced) return { status, ready: false, peers };
  return { ...conn, status, ready: true, peers, isLeader };
}

// ── where people are (read from their cursors in the page) ────────────────────────────────────────────────

const caretOf = (clientOrUserId: string) =>
  document.querySelector<HTMLElement>(`.collaboration-cursor__caret[data-user-id="${CSS.escape(clientOrUserId)}"]`);

/** The heading of the section someone's cursor is in ("Payment step"), or null. */
export function sectionOf(userId: string): string | null {
  const caret = caretOf(userId);
  let block = caret?.closest('.ProseMirror > *') as HTMLElement | null;
  while (block) {
    if (/^H[1-4]$/.test(block.tagName)) return block.textContent?.trim() || null;
    block = block.previousElementSibling as HTMLElement | null;
  }
  return null;
}

/** Scroll someone's cursor into view and flash it. */
export function goToPeer(userId: string) {
  const caret = caretOf(userId);
  if (!caret) return;
  caret.scrollIntoView({ block: 'center', behavior: 'smooth' });
  caret.classList.add('collab-caret--flash');
  setTimeout(() => caret.classList.remove('collab-caret--flash'), 1400);
}

// ── header control: avatars · "N editing" · who's where ──────────────────────────────────────────────────

export function LivePresence({ live }: { live: { status: LiveStatus; ready: boolean; peers: LivePeer[] } }) {
  const [open, setOpen] = useState(false);
  const [, tick] = useState(0);
  // Sections come from cursor positions in the page; refresh them while the list is open.
  useEffect(() => {
    if (!open) return;
    const t = setInterval(() => tick((x) => x + 1), 1000);
    return () => clearInterval(t);
  }, [open]);
  if (!live.ready || live.peers.length === 0) return null;
  const others = live.peers.filter((p) => !p.isMe);
  const shown = live.peers.slice(0, 4);
  const offline = live.status === 'offline';
  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <button type="button"
          className={cn('flex items-center gap-2 rounded-full py-0.5 pl-0.5 pr-2 outline-none transition-colors hover:bg-muted focus-visible:ring-2 focus-visible:ring-ring', offline && 'opacity-50')}
          aria-label={`${live.peers.length} ${live.peers.length === 1 ? 'person' : 'people'} in this document`}>
          <span className="flex">
            {shown.map((p, i) => (
              <span key={p.clientId} title={p.isMe ? `${p.name} (you)` : p.name}
                className={cn('relative grid h-6 w-6 place-items-center rounded-full border-2 border-card text-[9.5px] font-semibold text-white', i > 0 && '-ml-1.5')}
                style={{ background: p.color }}>
                {initialsOf(p.name)}
                <span aria-hidden className="absolute -bottom-px -right-px h-2 w-2 rounded-full border-[1.5px] border-card bg-green-500" />
              </span>
            ))}
            {live.peers.length > shown.length && (
              <span className="-ml-1.5 grid h-6 w-6 place-items-center rounded-full border-2 border-card bg-muted text-[9.5px] font-semibold">+{live.peers.length - shown.length}</span>
            )}
          </span>
          <span className="text-[12px] font-medium text-foreground">
            {others.length === 0 ? 'Only you' : `${live.peers.length} editing`}
          </span>
        </button>
      </PopoverTrigger>
      <PopoverContent align="start" className="w-[290px] p-1.5">
        <div className="border-b border-border px-2 pb-2 pt-1.5 text-[12px] text-muted-foreground">In this document now</div>
        <ul className="mt-1">
          {live.peers.map((p) => {
            const section = p.isMe ? null : sectionOf(p.id);
            return (
              <li key={p.clientId} className="flex items-center gap-2.5 rounded-md px-2 py-1.5 hover:bg-muted/60">
                <span className="grid h-6 w-6 shrink-0 place-items-center rounded-full text-[9.5px] font-semibold text-white" style={{ background: p.color }}>
                  {initialsOf(p.name)}
                </span>
                <span className="min-w-0 flex-1 text-[13px]">
                  <span className="font-semibold">{p.name}</span>{p.isMe && <span className="text-muted-foreground"> (you)</span>}
                  <span className="block truncate text-[11.5px] text-muted-foreground">
                    {p.isMe ? 'Editing' : p.typing ? `Typing${section ? ` in ${section}` : ''}` : section ? `In ${section}` : 'Editing'}
                  </span>
                </span>
                {!p.isMe && (
                  <button type="button" className="shrink-0 rounded px-1.5 py-0.5 text-[11.5px] font-medium text-primary hover:bg-primary/10"
                    onClick={() => { setOpen(false); goToPeer(p.id); }}>Go to</button>
                )}
              </li>
            );
          })}
        </ul>
      </PopoverContent>
    </Popover>
  );
}
