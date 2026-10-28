'use client';

/**
 * EditorTabs — the tab bar that IS the Documents header: a pinned home tab ("Documents", the list)
 * followed by one tab per open document. It fills the left of the header row; the page puts its own
 * controls on the right (the list's view switch + actions, or the document's Publish / Share).
 *
 * Chrome-style: the header row is a grey tab strip (TAB_STRIP_HEADER) and the open tab is a white tab
 * with rounded top corners whose bottom corners curve out into the page below it (`.tab-chrome-active`
 * in globals.css). Its icon turns primary. Thin dividers separate the other tabs; hovering one gives it
 * a soft highlight.
 *
 * WAI-ARIA tabs pattern, MANUAL activation: ←/→ move focus between tabs, Home/End jump to the first /
 * last, Enter or Space opens the focused tab (each switch loads a whole page, so arrowing across the
 * bar must not fire a navigation per keypress). Delete closes the focused document tab (the pinned
 * home tab can't be closed). Roving tabindex: the active tab is the bar's single Tab stop.
 *
 * The × (red on hover) is a 24px pointer target hidden from assistive tech (aria-hidden + tabIndex -1);
 * keyboard and screen-reader users close with Delete, which closable tabs announce via aria-keyshortcuts.
 * The active tab shows its state with more than colour: it is a raised white shape joined to the page.
 */

import { useEffect, useRef, type KeyboardEvent, type ReactNode } from 'react';
import { X } from 'lucide-react';
import { cn } from '@/lib/utils';

export interface EditorTab {
  id: string;
  title: string;
  icon?: ReactNode;
  /** Shown after the title (e.g. the document count on the home tab). */
  badge?: ReactNode;
  /** Pinned tabs (the home tab) have no close button and ignore Delete. */
  pinned?: boolean;
  /** Tooltip; defaults to the title. */
  hint?: string;
}

/** DOM id of a tab's button — the tab panel is labelled by it (`aria-labelledby`). */
export const editorTabDomId = (id: string) => `editor-tab-${id.replace(/[^a-zA-Z0-9_-]/g, '_')}`;

/** Classes for the header row that holds the bar: the grey tab strip, with its bottom line drawn as an
 *  overlay (not a border) so the active tab can sit on top of it and join the page below. */
export const TAB_STRIP_HEADER =
  'relative bg-[hsl(var(--tab-strip))] after:pointer-events-none after:absolute after:inset-x-0 after:bottom-0 after:h-px after:bg-border';

export function EditorTabs({
  tabs, activeId, onSelect, onClose, panelId, label = 'Documents and open documents', className,
}: {
  tabs: EditorTab[];
  activeId: string | null;
  onSelect: (id: string) => void;
  onClose: (id: string) => void;
  panelId?: string;
  label?: string;
  className?: string;
}) {
  const listRef = useRef<HTMLDivElement>(null);

  // Keep the active tab visible when the bar overflows sideways.
  useEffect(() => {
    if (!activeId) return;
    document.getElementById(editorTabDomId(activeId))?.scrollIntoView({ block: 'nearest', inline: 'nearest' });
  }, [activeId, tabs.length]);

  const onKeyDown = (e: KeyboardEvent<HTMLDivElement>) => {
    const btns = Array.from(listRef.current?.querySelectorAll<HTMLButtonElement>('[role="tab"]') ?? []);
    const i = btns.indexOf(e.target as HTMLButtonElement);
    if (i < 0) return;
    const focusAt = (j: number) => btns[(j + btns.length) % btns.length]?.focus();
    if (e.key === 'ArrowRight') { e.preventDefault(); focusAt(i + 1); }
    else if (e.key === 'ArrowLeft') { e.preventDefault(); focusAt(i - 1); }
    else if (e.key === 'Home') { e.preventDefault(); focusAt(0); }
    else if (e.key === 'End') { e.preventDefault(); focusAt(btns.length - 1); }
    else if (e.key === 'Delete' && !tabs[i]?.pinned) {
      e.preventDefault();
      const next = btns[i + 1] ?? btns[i - 1];
      onClose(tabs[i].id);
      requestAnimationFrame(() => next?.focus());
    }
  };

  return (
    // z-[1]: above the strip's bottom line (TAB_STRIP_HEADER's ::after), which the active tab covers.
    <div className={cn('relative z-[1] flex min-w-0 flex-1 self-stretch overflow-x-auto [scrollbar-width:none] [&::-webkit-scrollbar]:hidden', className)}>
      {/* pr-2.5 / pl-2.5 leave room for the active tab's curved bottom corners. A pinned first tab (the
          "Documents" home tab) instead sits flush against the left edge: open, its white reaches the edge. */}
      <div ref={listRef} role="tablist" aria-label={label} onKeyDown={onKeyDown}
        className={cn('flex h-full items-end pr-2.5', tabs[0]?.pinned ? 'pl-0' : 'pl-2.5')}>
        {tabs.map((t, idx) => {
          const active = t.id === activeId;
          // A divider on the left of a tab, unless it or its left neighbour is the open tab; it hides while
          // either of those two tabs is hovered.
          const divider = idx > 0 && !active && tabs[idx - 1].id !== activeId;
          return (
            <div
              key={t.id}
              className={cn(
                'group relative flex h-11 shrink-0 items-center rounded-t-[10px] px-1.5',
                active
                  ? cn('tab-chrome-active bg-card text-foreground', idx === 0 && t.pinned && 'tab-chrome-flush-left rounded-tl-none')
                  // foreground/70 (not muted-foreground): keeps 4.5:1 contrast on the grey strip.
                  : 'text-foreground/70 hover:text-foreground',
                divider && 'before:absolute before:left-0 before:top-1/2 before:h-[18px] before:w-px before:-translate-y-1/2 before:bg-foreground/15 hover:before:opacity-0 [.group:hover+&]:before:opacity-0',
              )}
              onAuxClick={(e) => { if (e.button === 1 && !t.pinned) { e.preventDefault(); onClose(t.id); } }}
            >
              <div className={cn(
                'flex h-[34px] max-w-[260px] items-center rounded-lg transition-colors duration-100 motion-reduce:transition-none',
                !active && 'group-hover:bg-card/45 dark:group-hover:bg-white/[0.06]',
              )}>
                <button
                  type="button"
                  role="tab"
                  id={editorTabDomId(t.id)}
                  aria-selected={active}
                  aria-controls={active ? panelId : undefined}
                  aria-keyshortcuts={t.pinned ? undefined : 'Delete'}
                  tabIndex={active || (!activeId && idx === 0) ? 0 : -1}
                  onClick={() => onSelect(t.id)}
                  title={t.hint ?? t.title}
                  className={cn(
                    'flex h-full min-w-0 items-center gap-2 rounded-lg outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring',
                    t.pinned ? 'px-2.5 text-[15px] font-semibold tracking-tight' : cn('pl-2.5 pr-1 text-[13px]', active ? 'font-semibold' : 'font-medium'),
                  )}
                >
                  {t.icon && <span className={cn('flex shrink-0', active && 'text-primary')}>{t.icon}</span>}
                  <span className="truncate">{t.title}</span>
                  {t.badge}
                </button>
                {!t.pinned && (
                  <button
                    type="button"
                    tabIndex={-1}
                    aria-hidden
                    onClick={() => onClose(t.id)}
                    title={`Close ${t.title} (Delete)`}
                    className={cn(
                      'mr-1 grid h-6 w-6 shrink-0 place-items-center rounded-full text-muted-foreground transition-colors motion-reduce:transition-none',
                      'hover:bg-destructive/15 hover:text-destructive dark:hover:bg-destructive/25 dark:hover:text-red-400',
                      active ? 'opacity-100' : 'opacity-0 group-hover:opacity-100',
                    )}
                  >
                    <X aria-hidden className="h-3.5 w-3.5" />
                  </button>
                )}
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}
