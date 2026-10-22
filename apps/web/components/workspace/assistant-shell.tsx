'use client';

import { ReactNode, useEffect, useRef, useState } from 'react';
import { usePathname } from 'next/navigation';
import { Sparkles } from 'lucide-react';
import { AssistantPane } from './assistant-pane';

// v2: the pane now starts collapsed; a new key so the old auto-saved "open" value doesn't override that.
const OPEN_KEY = 'atlas:assistantOpen-v2';
const WIDTH_KEY = 'atlas:assistantWidth';
const MIN_W = 300;
const MAX_W = 720;
const DEFAULT_W = 400;

// Repo tabs that own their full-bleed workspace + their own agent pane (the docs editor has
// the Spec Agent). Wrapping them again would double the chat, so the shell passes through.
const SELF_MANAGED_TABS = new Set(['docs']);

/**
 * Shared workspace shell for every repo tab: renders the page content in the main column and
 * a collapsible + drag-resizable Assistant pane on the right, with a show/hide toggle — the
 * same layout the docs workspace uses. Collapsed by default; open state and width persist in localStorage.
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
  const pathname = usePathname() || '';
  const seg = pathname.split('/').filter(Boolean); // [owner, repo, tab, ...]
  const tab = seg[2];
  const selfManaged = tab ? SELF_MANAGED_TABS.has(tab) : false;

  const [open, setOpen] = useState(false); // collapsed by default; the user's choice is remembered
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
      <main className="min-w-0 flex-1 [container-type:inline-size]">
        {/* Size container: full-bleed pages (the doc editor) span exactly this column via 100cqw. */}
        <div className="container mx-auto px-4 py-6">{children}</div>
      </main>
    );
  }

  return (
    <main className="flex h-[calc(100vh-4rem)] min-w-0 flex-1 overflow-hidden">
      <div className="min-w-0 flex-1 overflow-y-auto [container-type:inline-size]">
        <div className="container mx-auto px-4 py-6">{children}</div>
      </div>

      {open ? (
        <>
          <div
            onMouseDown={startDrag}
            className="hidden w-1 shrink-0 cursor-col-resize bg-border transition-colors hover:bg-primary/40 lg:block"
            title="Drag to resize"
          />
          <aside
            style={{ width }}
            className="hidden shrink-0 flex-col overflow-hidden border-l bg-background lg:flex"
          >
            <AssistantPane owner={owner} repo={repo} pathname={pathname} onClose={() => setOpen(false)} />
          </aside>
        </>
      ) : (
        <button
          onClick={() => setOpen(true)}
          title="Show assistant"
          className="hidden w-9 shrink-0 flex-col items-center gap-2 border-l bg-muted/20 py-3 text-muted-foreground transition-colors hover:bg-muted hover:text-foreground lg:flex"
        >
          <Sparkles className="h-4 w-4" />
          <span className="text-xs [writing-mode:vertical-rl]">Assistant</span>
        </button>
      )}
    </main>
  );
}
