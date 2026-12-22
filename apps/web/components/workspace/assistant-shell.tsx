'use client';

import { ReactNode, createContext, useContext, useEffect, useRef, useState } from 'react';

import { useRoutePath } from '@/lib/route-path';
import { Sparkles } from 'lucide-react';
import { AssistantPane } from './assistant-pane';
import { cn } from '@/lib/utils';

const OPEN_KEY = 'atlas:assistantOpen';
const WIDTH_KEY = 'atlas:assistantWidth';
const MIN_W = 300;
const MAX_W = 720;
const DEFAULT_W = 400;

// Repo tabs that own their full-bleed workspace + their own agent pane (the docs editor has
// the Spec Agent). Wrapping them again would double the chat, so the shell passes through.
const SELF_MANAGED_TABS = new Set(['docs']);

// Pages that draw their own edge-to-edge layout (no floating card, no container padding), like the
// Documents section, and place the Assistant themselves (<AssistantSlot/>) — the closed strip, or the
// open pane in the same spot — so it sits under their header rather than running the full page
// height. The Issues list and an issue's own page (/issues/<number>); "New issue" keeps the card.
// Notes follow the same layout: the list (/notes) and a note's own page (/notes/<id>). So do the
// other repo sections' main pages (components/shell/repo-page.tsx): Board, Groups, Releases,
// Milestones and Automations.
const FULL_BLEED_SECTIONS = new Set(['board', 'groups', 'releases', 'milestones', 'automations']);
const isFullBleed = (seg: string[]) =>
  (seg[2] === 'issues' && (seg.length === 3 || (seg.length === 4 && /^\d+$/.test(seg[3]))))
  || (seg[2] === 'notes' && (seg.length === 3 || seg.length === 4))
  || (FULL_BLEED_SECTIONS.has(seg[2]) && seg.length === 3);

interface AssistantControl {
  open: boolean;
  setOpen: (open: boolean) => void;
  width: number;
  startDrag: (e: React.MouseEvent) => void;
  owner: string;
  repo: string;
  pathname: string;
}
const AssistantContext = createContext<AssistantControl | null>(null);

/**
 * The Assistant inside a full-bleed page: closed, a slim strip on the right edge (icon + vertical
 * label) — the same side bar as on a document page; open, the pane in that same spot (with a drag
 * handle on its left border), as tall as the page's content area. The pane's own button closes it.
 */
export function AssistantSlot({ className }: { className?: string }) {
  const ctl = useContext(AssistantContext);
  if (!ctl) return null;
  if (!ctl.open) {
    return (
      <nav aria-label="Side panels" className={cn('hidden w-5 shrink-0 flex-col border-l border-border bg-card pt-1 lg:flex', className)}>
        <button
          type="button"
          onClick={() => ctl.setOpen(true)}
          aria-label="Assistant"
          aria-expanded={false}
          title="Assistant"
          className="flex w-full flex-col items-center gap-1.5 py-2.5 text-muted-foreground outline-none transition-colors hover:bg-muted hover:text-foreground focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring"
        >
          <Sparkles aria-hidden className="h-3 w-3" />
          <span aria-hidden className="text-[10.5px] font-medium tracking-wide [writing-mode:vertical-rl]">Assistant</span>
        </button>
      </nav>
    );
  }
  return (
    <>
      <div
        onMouseDown={ctl.startDrag}
        title="Drag to resize"
        aria-hidden
        className="hidden w-1 shrink-0 cursor-col-resize border-l border-border transition-colors hover:bg-primary/40 lg:block"
      />
      <aside style={{ width: ctl.width }} className={cn('hidden min-h-0 shrink-0 flex-col overflow-hidden bg-card lg:flex', className)}>
        <AssistantPane owner={ctl.owner} repo={ctl.repo} pathname={ctl.pathname} onClose={() => ctl.setOpen(false)} />
      </aside>
    </>
  );
}

/**
 * Shared workspace shell for every repo tab: renders the page content in the main column and
 * a collapsible + drag-resizable Assistant pane on the right, with a show/hide toggle — the
 * same layout the docs workspace uses. The pane starts closed; once opened (or closed again) that
 * choice and its width persist in localStorage.
 *
 * Mounted once in the repo layout, so all tabs get the pane without per-page edits. The docs
 * subtree opts out (it has its own shell); this shell then reproduces the original main column
 * exactly so that route is visually unchanged.
 */
export function AssistantShell({
  owner,
  repo,
  children,
}: {
  owner: string;
  repo: string;
  children: ReactNode;
}) {
  const pathname = useRoutePath() || '';
  const seg = pathname.split('/').filter(Boolean); // [owner, repo, tab, ...]
  const tab = seg[2];
  const selfManaged = tab ? SELF_MANAGED_TABS.has(tab) : false;
  const fullBleed = isFullBleed(seg);

  // Closed until the user opens it (their choice persists): the content column — issue Work / Team
  // cards in particular — needs the width more than an idle assistant does.
  const [open, setOpen] = useState(false);
  const [width, setWidth] = useState(DEFAULT_W);
  const [hydrated, setHydrated] = useState(false);
  const dragging = useRef(false);

  useEffect(() => {
    try {
      const o = localStorage.getItem(OPEN_KEY);
      if (o !== null) setOpen(o === '1');
      const w = parseInt(localStorage.getItem(WIDTH_KEY) || '', 10);
      if (!Number.isNaN(w)) setWidth(Math.min(MAX_W, Math.max(MIN_W, w)));
    } catch {
      /* localStorage unavailable — keep defaults */
    }
    setHydrated(true);
  }, []);

  useEffect(() => {
    if (!hydrated) return;
    try { localStorage.setItem(OPEN_KEY, open ? '1' : '0'); } catch { /* ignore */ }
  }, [open, hydrated]);

  useEffect(() => {
    if (!hydrated) return;
    try { localStorage.setItem(WIDTH_KEY, String(width)); } catch { /* ignore */ }
  }, [width, hydrated]);

  const startDrag = (e: React.MouseEvent) => {
    e.preventDefault();
    dragging.current = true;
    const startX = e.clientX;
    const startW = width;
    const onMove = (ev: MouseEvent) => {
      // Pane is on the right, so dragging left (negative dx) widens it.
      setWidth(Math.min(MAX_W, Math.max(MIN_W, startW - (ev.clientX - startX))));
    };
    const onUp = () => {
      dragging.current = false;
      window.removeEventListener('mousemove', onMove);
      window.removeEventListener('mouseup', onUp);
      window.document.body.style.userSelect = '';
    };
    window.addEventListener('mousemove', onMove);
    window.addEventListener('mouseup', onUp);
    window.document.body.style.userSelect = 'none';
  };

  // Docs (and any self-managed tab): reproduce the original layout main column verbatim.
  if (selfManaged) {
    return (
      <main className="min-w-0 flex-1">
        <div className="container mx-auto px-4 py-6">{children}</div>
      </main>
    );
  }

  const control: AssistantControl = { open, setOpen, width, startDrag, owner, repo, pathname };

  // Full-bleed pages (the Issues list): one white surface, edge to edge. The page scrolls its own list
  // and places the Assistant itself (<AssistantSlot/>) — strip or pane — below its header.
  if (fullBleed) {
    return (
      <AssistantContext.Provider value={control}>
        <main className="flex h-full min-w-0 flex-1 overflow-hidden bg-card">
          <div className="flex min-w-0 flex-1 flex-col overflow-hidden">{children}</div>
        </main>
      </AssistantContext.Provider>
    );
  }

  return (
    <AssistantContext.Provider value={control}>
    {/* ROS P3: content + assistant are separate floating panels on the tinted canvas; the
        resize handle lives in the gutter between them. py-2 gives the top/bottom canvas gutter
        (matches the rails); repo tabs already scroll inside the content column, so behavior is
        unchanged — this is styling only. */}
    <main className="flex h-full min-w-0 flex-1 overflow-hidden py-2">
      <div className="panel min-w-0 flex-1 overflow-y-auto">
        <div className="container mx-auto px-4 py-6">{children}</div>
      </div>

      {open ? (
        <>
          <div
            onMouseDown={startDrag}
            className="group hidden w-2 shrink-0 cursor-col-resize items-center justify-center lg:flex"
            title="Drag to resize"
          >
            <div className="h-10 w-1 rounded-full bg-border transition-colors group-hover:bg-primary/50" />
          </div>
          <aside
            style={{ width }}
            className="panel hidden shrink-0 flex-col overflow-hidden lg:flex"
          >
            <AssistantPane owner={owner} repo={repo} pathname={pathname} onClose={() => setOpen(false)} />
          </aside>
        </>
      ) : (
        <button
          onClick={() => setOpen(true)}
          title="Show assistant"
          className="panel ml-2 hidden w-5 shrink-0 flex-col items-center gap-1.5 py-2.5 text-muted-foreground transition-colors hover:text-foreground lg:flex"
        >
          <Sparkles className="h-3 w-3" />
          <span className="text-[10.5px] [writing-mode:vertical-rl]">Assistant</span>
        </button>
      )}
    </main>
    </AssistantContext.Provider>
  );
}
