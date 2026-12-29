'use client';

/**
 * The layout of the Agent runs sub-pages (Analytics, Tools, Activity), in the same style as the
 * other sections (components/shell/repo-page.tsx): a 52px title bar with an "Agent runs ›" crumb back
 * to Inbox › Agent runs and the page's controls on the right, a tabs row to move between the three
 * pages, then the content edge to edge on one white surface.
 */

import type { ReactNode } from 'react';
import Link from '@/components/app-link';
import { usePathname } from 'next/navigation';
import { Activity, BarChart3, Bot, ChevronRight, Wrench, type LucideIcon } from 'lucide-react';
import { cn } from '@/lib/utils';

const PAGES: { href: string; label: string; Icon: LucideIcon }[] = [
  { href: '/fleet/analytics', label: 'Analytics', Icon: BarChart3 },
  { href: '/fleet/tools', label: 'Tools', Icon: Wrench },
  { href: '/fleet/activity', label: 'Activity', Icon: Activity },
];

export function FleetPage({
  icon: Icon,
  title,
  description,
  actions,
  toolbar,
  children,
}: {
  icon: LucideIcon;
  title: string;
  /** One line under the tabs saying what the page shows. */
  description?: ReactNode;
  /** Right side of the title bar (window pickers…). */
  actions?: ReactNode;
  /** Filters row above the content. */
  toolbar?: ReactNode;
  children: ReactNode;
}) {
  const pathname = usePathname() || '';
  return (
    <div className="flex min-h-full flex-col bg-card">
      <header className="flex h-[52px] shrink-0 items-center gap-2 border-b border-border px-4">
        <Link
          href="/inbox?view=agents"
          className="inline-flex shrink-0 items-center gap-1.5 rounded-md px-1 py-0.5 text-[13px] font-medium text-muted-foreground outline-none transition-colors hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring"
        >
          <Bot aria-hidden className="h-4 w-4" />
          Agent runs
        </Link>
        <ChevronRight aria-hidden className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />
        <h1 className="flex min-w-0 items-center gap-2 text-[18px] font-bold leading-none tracking-tight">
          <Icon aria-hidden className="h-[18px] w-[18px] shrink-0 text-primary" />
          <span className="truncate">{title}</span>
        </h1>
        {actions && <div className="ml-auto flex shrink-0 items-center gap-2">{actions}</div>}
      </header>

      <nav aria-label="Agent runs pages" className="flex h-[42px] shrink-0 items-stretch gap-0.5 overflow-x-auto border-b border-border px-3">
        {PAGES.map(({ href, label, Icon: TabIcon }) => {
          const active = pathname === href;
          return (
            <Link
              key={href}
              href={href}
              aria-current={active ? 'page' : undefined}
              className={cn(
                'relative flex shrink-0 items-center gap-1.5 whitespace-nowrap px-2.5 text-[13px] outline-none transition-colors focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring',
                active
                  ? 'font-semibold text-foreground after:absolute after:inset-x-2 after:-bottom-px after:h-0.5 after:rounded-full after:bg-primary'
                  : 'font-medium text-foreground/70 hover:text-foreground',
              )}
            >
              <TabIcon aria-hidden className={cn('h-4 w-4', active && 'text-primary')} />
              {label}
            </Link>
          );
        })}
      </nav>

      <div className="flex-1 px-4 pb-6 pt-3">
        {(description || toolbar) && (
          <div className="mb-3 flex flex-wrap items-center gap-2">
            {description && <p className="text-[12.5px] text-muted-foreground">{description}</p>}
            {toolbar && <div className="ml-auto flex items-center gap-2">{toolbar}</div>}
          </div>
        )}
        {children}
      </div>
    </div>
  );
}

/** A small segmented control in a pressed-in well (1d · 7d · 30d, All · Decisions …). */
export function FleetSegmented<T extends string | number>({
  label,
  options,
  value,
  onChange,
}: {
  label: string;
  options: { value: T; label: string }[];
  value: T;
  onChange: (v: T) => void;
}) {
  return (
    <div role="group" aria-label={label} className="inset-well inline-flex h-8 items-center gap-0.5 rounded-[10px] p-0.5">
      {options.map((o) => {
        const on = o.value === value;
        return (
          <button
            key={String(o.value)}
            type="button"
            aria-pressed={on}
            onClick={() => onChange(o.value)}
            className={cn(
              'inline-flex h-[26px] items-center rounded-[7px] px-2.5 text-[12.5px] font-medium outline-none transition-colors focus-visible:ring-2 focus-visible:ring-ring',
              on
                ? 'bg-card text-foreground shadow-[var(--thumb-shadow),0_0_0_1px_var(--well-edge)]'
                : 'text-foreground/70 hover:text-foreground',
            )}
          >
            {o.label}
          </button>
        );
      })}
    </div>
  );
}

/** A bordered panel for a chart or list, in the Issues style (no shadow). */
export function FleetPanel({
  title,
  hint,
  right,
  children,
  className,
}: {
  title?: string;
  hint?: string;
  right?: ReactNode;
  children: ReactNode;
  className?: string;
}) {
  return (
    <section className={cn('rounded-xl border border-border bg-card', className)}>
      {title && (
        <div className="flex h-10 items-center justify-between gap-2 border-b border-border/70 px-4">
          <h2 className="text-[13px] font-semibold">{title}</h2>
          <div className="flex items-center gap-2">
            {hint && <span className="text-[11.5px] text-muted-foreground">{hint}</span>}
            {right}
          </div>
        </div>
      )}
      <div className="px-4 py-3">{children}</div>
    </section>
  );
}
