'use client';

/**
 * <EditorTabs> — one tab per open item (like an editor): the active tab has an accent line on top
 * and the page background; every tab has a close button (shown on hover for inactive tabs).
 */

import type { ReactNode } from 'react';
import { Plus, X } from 'lucide-react';
import { cn } from '@/lib/utils';
import { IconTooltip } from '@/components/ui/icon-tooltip';

export interface EditorTab {
  id: string;
  title: string;
  icon?: ReactNode;
}

export function EditorTabs({
  tabs,
  activeId,
  onSelect,
  onClose,
  actions,
  onNew,
}: {
  tabs: EditorTab[];
  activeId: string | null;
  onSelect: (id: string) => void;
  onClose: (id: string) => void;
  /** Buttons at the right end of the strip (e.g. the assistant toggle). */
  actions?: ReactNode;
  /** Shows a + right after the last tab that opens a new (empty) tab. */
  onNew?: () => void;
}) {
  // Tabs (and the +) scroll sideways when there are many; the actions sit outside that scroll,
  // pinned at the right end, so nothing overlaps them.
  return (
    <div className="flex h-9 shrink-0 items-end border-b bg-muted/30">
    <div
      role="tablist"
      aria-label="Open items"
      className="flex h-full min-w-0 flex-1 items-end gap-1 overflow-x-auto px-2 [scrollbar-width:none] [&::-webkit-scrollbar]:hidden"
    >
      {tabs.map((t) => {
        const active = t.id === activeId;
        return (
          <div
            key={t.id}
            role="tab"
            aria-selected={active}
            className={cn(
              'group flex h-7 min-w-0 max-w-[220px] shrink-0 items-center gap-1 rounded-t-md border border-b-0 pl-2.5 pr-1 text-xs',
              active
                ? 'border-t-2 border-t-primary bg-background text-foreground'
                : 'border-transparent text-muted-foreground hover:bg-muted hover:text-foreground',
            )}
            // Middle-click closes, like an editor.
            onAuxClick={(e) => { if (e.button === 1) { e.preventDefault(); onClose(t.id); } }}
          >
            <button
              type="button"
              onClick={() => onSelect(t.id)}
              className="flex min-w-0 items-center gap-1.5 py-1 outline-none"
              title={t.title}
            >
              {t.icon}
              <span className="truncate">{t.title}</span>
            </button>
            <button
              type="button"
              onClick={() => onClose(t.id)}
              aria-label={`Close ${t.title}`}
              className={cn(
                'ml-0.5 shrink-0 rounded p-0.5 text-muted-foreground hover:bg-muted hover:text-foreground',
                active ? 'opacity-100' : 'opacity-0 group-hover:opacity-100 focus-visible:opacity-100',
              )}
            >
              <X className="h-3 w-3" />
            </button>
          </div>
        );
      })}
      {onNew && (
        <IconTooltip label="New tab">
          <button
            type="button"
            onClick={onNew}
            aria-label="New tab"
            className="mb-1 ml-0.5 grid h-6 w-6 shrink-0 place-items-center self-end rounded text-muted-foreground hover:bg-muted hover:text-foreground"
          >
            <Plus className="h-3.5 w-3.5" />
          </button>
        </IconTooltip>
      )}
    </div>
      {actions && <div className="flex shrink-0 items-center gap-1 self-center pl-2 pr-2">{actions}</div>}
    </div>
  );
}
