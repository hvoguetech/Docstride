'use client';

/**
 * Drag the left edge of the document's side panel (Comments or Assistant) to make it wider or
 * narrower — like resizing a pane in an editor.
 *
 *   • drag the edge; the width is kept per panel and remembered on this browser;
 *   • double-click the edge to go back to the default width;
 *   • keyboard: focus the edge, then ←/→ (Shift for bigger steps), Home = narrowest, End = widest.
 *
 * The width always stays between a minimum and a maximum that leaves the document readable (at most
 * MAX px, and never more than 60% of the window). The page can pass its own minimum: the document page
 * uses the width that puts the panel's left edge under a divider in its header (useAlignedPanelWidth),
 * and that is also the default width there.
 */

import { useCallback, useEffect, useLayoutEffect, useRef, useState, type KeyboardEvent, type PointerEvent } from 'react';
import { cn } from '@/lib/utils';

export const PANEL_DEFAULT_WIDTH = 352;
export const PANEL_MIN_WIDTH = 300;
export const PANEL_MAX_WIDTH = 760;
const STEP = 16, BIG_STEP = 64;

const storageKey = (panel: string) => `docstride:doc-side-panel-width:${panel}`;

/** The widest the panel may be right now. */
export function maxPanelWidth(viewport = typeof window !== 'undefined' ? window.innerWidth : 1440, min = PANEL_MIN_WIDTH): number {
  return Math.max(min, Math.min(PANEL_MAX_WIDTH, Math.floor(viewport * 0.6)));
}

export function clampPanelWidth(w: number, viewport?: number, min = PANEL_MIN_WIDTH, fallback = PANEL_DEFAULT_WIDTH): number {
  if (!Number.isFinite(w)) return fallback;
  return Math.round(Math.min(maxPanelWidth(viewport, min), Math.max(min, w)));
}

function readStored(panel: string): number | null {
  try {
    const raw = window.localStorage.getItem(storageKey(panel));
    const n = raw == null ? NaN : Number(raw);
    return Number.isFinite(n) ? n : null;
  } catch { return null; }
}
function writeStored(panel: string, w: number | null) {
  try {
    if (w == null) window.localStorage.removeItem(storageKey(panel));
    else window.localStorage.setItem(storageKey(panel), String(w));
  } catch { /* private mode / storage off: the width just isn't remembered */ }
}

/**
 * The width of one side panel (`panel` = 'comments' | 'ai' …), remembered per panel. `minWidth`, when
 * given, is both the narrowest it may go and its default width (null/undefined = the standard ones).
 */
export function usePanelWidth(panel: string, minWidth?: number | null) {
  const min = minWidth ?? PANEL_MIN_WIDTH;
  const def = minWidth ?? PANEL_DEFAULT_WIDTH;
  const [stored, setStored] = useState<number | null>(null);
  // Read the remembered width after mount (no localStorage during server render).
  useEffect(() => { setStored(readStored(panel)); }, [panel]);
  // Re-clamp when the window changes size (a remembered width can be too wide for a smaller window).
  const [, setTick] = useState(0);
  useEffect(() => {
    const onResize = () => setTick((n) => n + 1);
    window.addEventListener('resize', onResize);
    return () => window.removeEventListener('resize', onResize);
  }, []);
  const width = clampPanelWidth(stored ?? def, undefined, min, def);
  const setWidth = useCallback((w: number) => {
    const next = clampPanelWidth(w, undefined, min, def);
    setStored(next);
    writeStored(panel, next);
  }, [panel, min, def]);
  const reset = useCallback(() => { setStored(null); writeStored(panel, null); }, [panel]);
  return { width, setWidth, reset, min };
}

/** Never narrower than this, however the header is laid out. */
export const ALIGNED_FLOOR = 240;

/**
 * The panel width that puts its left edge exactly under the header divider marked `data-people-divider`
 * (between the people avatars and the version). Measured while the panel is open, and again whenever
 * the window or the header changes size. Null until it can be measured.
 */
export function useAlignedPanelWidth(open: boolean): number | null {
  const [w, setW] = useState<number | null>(null);
  useLayoutEffect(() => {
    if (!open) return;
    let raf = 0;
    const measure = () => {
      const divider = document.querySelector<HTMLElement>('[data-people-divider]');
      const panel = document.getElementById('doc-side-panel');
      if (!divider || !panel) return;
      const next = Math.max(ALIGNED_FLOOR, Math.round(panel.getBoundingClientRect().right - divider.getBoundingClientRect().left));
      setW((cur) => (cur === next ? cur : next));
    };
    const schedule = () => { cancelAnimationFrame(raf); raf = requestAnimationFrame(measure); };
    measure();
    schedule();
    const ro = typeof ResizeObserver !== 'undefined' ? new ResizeObserver(schedule) : null;
    const divider = document.querySelector<HTMLElement>('[data-people-divider]');
    if (ro && divider?.parentElement) ro.observe(divider.parentElement);
    window.addEventListener('resize', schedule);
    return () => { cancelAnimationFrame(raf); ro?.disconnect(); window.removeEventListener('resize', schedule); };
  }, [open]);
  return w;
}

/**
 * The draggable left edge of a right-hand panel. Put it as the first child of the panel, which must be
 * `relative` (it sits just inside the edge, so the panel may keep `overflow-hidden`). Dragging left widens the panel, dragging right narrows it.
 */
export function PanelResizeHandle({ width, onWidth, onReset, label, className, min = PANEL_MIN_WIDTH }: {
  width: number; onWidth: (w: number) => void; onReset: () => void; label: string; className?: string;
  /** The narrowest width (Home goes here). */
  min?: number;
}) {
  const drag = useRef<{ startX: number; startW: number } | null>(null);
  const [dragging, setDragging] = useState(false);

  const onPointerDown = (e: PointerEvent<HTMLDivElement>) => {
    if (e.button !== 0) return;
    e.preventDefault();
    drag.current = { startX: e.clientX, startW: width };
    e.currentTarget.setPointerCapture?.(e.pointerId);
    setDragging(true);
  };
  const onPointerMove = (e: PointerEvent<HTMLDivElement>) => {
    if (!drag.current) return;
    onWidth(drag.current.startW + (drag.current.startX - e.clientX));
  };
  const end = (e: PointerEvent<HTMLDivElement>) => {
    if (!drag.current) return;
    drag.current = null;
    e.currentTarget.releasePointerCapture?.(e.pointerId);
    setDragging(false);
  };
  // While dragging, keep the resize cursor everywhere and stop text from being selected.
  useEffect(() => {
    if (!dragging) return;
    const { cursor, userSelect } = document.body.style;
    document.body.style.cursor = 'col-resize';
    document.body.style.userSelect = 'none';
    return () => { document.body.style.cursor = cursor; document.body.style.userSelect = userSelect; };
  }, [dragging]);

  const onKeyDown = (e: KeyboardEvent<HTMLDivElement>) => {
    const step = e.shiftKey ? BIG_STEP : STEP;
    if (e.key === 'ArrowLeft') { e.preventDefault(); onWidth(width + step); }
    else if (e.key === 'ArrowRight') { e.preventDefault(); onWidth(width - step); }
    else if (e.key === 'Home') { e.preventDefault(); onWidth(min); }
    else if (e.key === 'End') { e.preventDefault(); onWidth(maxPanelWidth(undefined, min)); }
  };

  return (
    <div role="separator" aria-orientation="vertical" aria-label={label} tabIndex={0}
      aria-valuenow={width} aria-valuemin={min} aria-valuemax={maxPanelWidth(undefined, min)}
      title="Drag to resize · double-click to reset"
      onPointerDown={onPointerDown} onPointerMove={onPointerMove} onPointerUp={end} onPointerCancel={end}
      onDoubleClick={onReset} onKeyDown={onKeyDown}
      className={cn('group absolute inset-y-0 left-0 z-20 w-2 cursor-col-resize touch-none outline-none', className)}>
      <span aria-hidden className={cn(
        'absolute inset-y-0 left-0 w-[2px] transition-colors',
        dragging ? 'bg-primary' : 'bg-transparent group-hover:bg-primary/50 group-focus-visible:bg-primary',
      )} />
    </div>
  );
}
