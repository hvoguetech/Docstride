'use client';

/**
 * <EditorTabs> — one tab per open item (like an editor): the active tab has an accent line on top
 * and the page background; every tab has a close button (shown on hover for inactive tabs).
 *
 * Accessibility (WAI-ARIA tabs pattern): the tabs are the only Tab stop in the strip (roving
 * tabindex on the active tab); ←/→ move between tabs, Home/End jump, Delete closes the focused
 * tab. Close buttons are pointer targets (24px), hidden from the Tab order and assistive tech since
 * Delete does the same.
 */

import { useRef, type KeyboardEvent, type ReactNode } from 'react';
import { Plus, X } from 'lucide-react';
import { cn } from '@/lib/utils';
import { IconTooltip } from '@/components/ui/icon-tooltip';

export interface EditorTab {
  id: string;
  title: string;
  icon?: ReactNode;
}

/** DOM id of a tab button, so the panel can point back at it (aria-labelledby). */
export const editorTabDomId = (id: string) => `editor-tab-${id.replace(/[^a-zA-Z0-9_-]/g, '_')}`;

export function EditorTabs({
  tabs,
  activeId,
  onSelect,
  onClose,
  actions,
  onNew,
  panelId,
}: {
  tabs: EditorTab[];
  activeId: string | null;
  onSelect: (id: string) => void;
  onClose: (id: string) => void;
  /** Buttons at the right end of the strip (e.g. the assistant toggle). */
  actions?: ReactNode;
  /** Shows a + right after the last tab that opens a new (empty) tab. */
  onNew?: () => void;
  /** id of the element showing the active tab's content (role="tabpanel"). */
  panelId?: string;
}) {
  const listRef = useRef<HTMLDivElement>(null);

  const onKeyDown = (e: KeyboardEvent<HTMLDivElement>) => {
    const btns = Array.from(listRef.current?.querySelectorAll<HTMLButtonElement>('[role="tab"]') ?? []);
    const i = btns.indexOf(e.target as HTMLButtonElement);
    if (i < 0) return;
    const go = (j: number) => {
      const b = btns[(j + btns.length) % btns.length];
      if (!b) return;
      b.focus();
      onSelect(tabs[(j + btns.length) % btns.length].id);
    };
    if (e.key === 'ArrowRight') { e.preventDefault(); go(i + 1); }
    else if (e.key === 'ArrowLeft') { e.preventDefault(); go(i - 1); }
    else if (e.key === 'Home') { e.preventDefault(); go(0); }
    else if (e.key === 'End') { e.preventDefault(); go(btns.length - 1); }
    else if (e.key === 'Delete') {
      e.preventDefault();
      const next = btns[i + 1] ?? btns[i - 1];
      onClose(tabs[i].id);
      requestAnimationFrame(() => next?.focus());
    }
  };

  // Tabs (and the +) scroll sideways when there are many; the actions sit outside that scroll,
  // pinned at the right end, so nothing overlaps them.
  return (
    <div className="flex h-[42px] shrink-0 items-center border-b bg-muted/50">
      <div className="flex h-full min-w-0 flex-1 items-center gap-1 overflow-x-auto px-2.5 [scrollbar-width:none] [&::-webkit-scrollbar]:hidden">
        <div ref={listRef} role="tablist" aria-label="Open items" onKeyDown={onKeyDown} className="flex items-center gap-1">
          {tabs.map((t) => {
            const active = t.id === activeId;
            return (
              <div
                key={t.id}
                className={cn(
                  'group relative flex h-[30px] min-w-0 max-w-[240px] shrink-0 items-center rounded-lg border text-[12.5px] transition-colors duration-100 motion-reduce:transition-none',
                  active
                    // A raised chip with a teal underline (the state isn't shown by shading alone).
                    ? 'border-border bg-card font-semibold text-foreground shadow-sm after:absolute after:inset-x-2.5 after:bottom-0 after:h-0.5 after:rounded-full after:bg-primary'
                    : 'border-transparent text-muted-foreground hover:bg-card/70 hover:text-foreground',
                )}
                // Middle-click closes, like an editor.
                onAuxClick={(e) => { if (e.button === 1) { e.preventDefault(); onClose(t.id); } }}
              >
                <button
                  type="button"
                  role="tab"
                  id={editorTabDomId(t.id)}
                  aria-selected={active}
                  aria-controls={active ? panelId : undefined}
                  aria-keyshortcuts="Delete"
                  tabIndex={active || (!activeId && t === tabs[0]) ? 0 : -1}
                  onClick={() => onSelect(t.id)}
                  className="flex h-full min-w-0 items-center gap-1.5 rounded-lg pl-2.5 pr-1 outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring"
                  title={t.title}
                >
                  {t.icon}
                  <span className="truncate">{t.title}</span>
                </button>
                {/* Pointer shortcut only: hidden from assistive tech, which closes with Delete
                    (announced via aria-keyshortcuts) — a tablist may hold only tabs. */}
                <button
                  type="button"
                  tabIndex={-1}
                  aria-hidden
                  onClick={() => onClose(t.id)}
                  title={`Close ${t.title} (Delete)`}
                  className={cn(
                    'mr-0.5 grid h-6 w-6 shrink-0 place-items-center rounded text-muted-foreground hover:bg-muted hover:text-foreground',
                    active ? 'opacity-100' : 'opacity-0 group-hover:opacity-100',
                  )}
                >
                  <X aria-hidden className="h-3.5 w-3.5" />
                </button>
              </div>
            );
          })}
        </div>
        {onNew && (
          <IconTooltip label="New tab">
            <button
              type="button"
              onClick={onNew}
              aria-label="New tab"
              className="ml-0.5 grid h-7 w-7 shrink-0 place-items-center rounded-lg text-muted-foreground outline-none hover:bg-card hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring"
            >
              <Plus aria-hidden className="h-3.5 w-3.5" />
            </button>
          </IconTooltip>
        )}
      </div>
      {actions && <div className="flex shrink-0 items-center gap-1 px-2.5">{actions}</div>}
    </div>
  );
}
