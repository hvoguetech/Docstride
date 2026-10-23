'use client';

import type { ReactNode } from 'react';
import type { LucideIcon } from 'lucide-react';
import { cn } from '@/lib/utils';

export interface PageTab<K extends string = string> {
  key: K;
  label: string;
  icon: LucideIcon;
  /** Shown in a small pill beside the label (hidden while `showCounts` is false). */
  count?: number;
}

/**
 * Tab bar under a PageHeader (Specs / Files / Folders, Documents / Folders…). The bar's bottom
 * rule doubles as the top edge of the content below (see ExplorerLayout); the right side holds the
 * page's search and actions on the same line.
 *
 * Wire the panel below with id `${idPrefix}-tabpanel` and aria-labelledby `${idPrefix}-tab-${key}`.
 */
export function PageTabs<K extends string>({
  tabs,
  value,
  onSelect,
  ariaLabel,
  idPrefix,
  showCounts = true,
  actions,
}: {
  tabs: PageTab<K>[];
  value: K;
  /** Called on every click, including on the open tab (pages use that to go back to the overview). */
  onSelect: (key: K) => void;
  ariaLabel: string;
  idPrefix: string;
  showCounts?: boolean;
  actions?: ReactNode;
}) {
  return (
    <div className="flex flex-wrap items-end gap-x-4 gap-y-2 border-b">
      <div role="tablist" aria-label={ariaLabel} className="-mb-px flex items-center gap-1">
        {tabs.map((t) => {
          const Icon = t.icon;
          const active = value === t.key;
          return (
            <button
              key={t.key}
              type="button"
              role="tab"
              id={`${idPrefix}-tab-${t.key}`}
              aria-selected={active}
              aria-controls={`${idPrefix}-tabpanel`}
              onClick={() => onSelect(t.key)}
              className={cn(
                'inline-flex h-10 items-center gap-2 border-b-2 px-3 text-sm outline-none transition-colors focus-visible:ring-2 focus-visible:ring-ring',
                active
                  ? 'border-primary font-medium text-foreground'
                  : 'border-transparent text-muted-foreground hover:text-foreground',
              )}
            >
              <Icon className="h-4 w-4" />
              {t.label}
              {showCounts && t.count != null && (
                <span className="rounded-full bg-muted px-2 text-xs tabular-nums text-muted-foreground">
                  {t.count}
                </span>
              )}
            </button>
          );
        })}
      </div>
      {actions && <div className="ml-auto flex flex-wrap items-center gap-2 pb-2">{actions}</div>}
    </div>
  );
}
