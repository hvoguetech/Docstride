'use client';

/**
 * <SideMenu> — renders any menu from config/menus.tsx as a collapsible left sidebar (the wiom-hub
 * Dashboard drawer pattern, as a reusable component). Both sidebars use it:
 *   • AppNav  — variant "app"     (roomier rows, 20px icons, w-56 ↔ w-14)
 *   • RepoNav — variant "project" (compact rows, 16px icons, counts, w-48 ↔ w-14)
 *
 * What it handles, so callers only supply data:
 *   • expanded / collapsed (icons only, names as tooltips), remembered per sidebar in localStorage
 *   • section headings (expanded) or thin dividers (collapsed)
 *   • collapsible sections ("More (n)"), remembered, opened automatically on one of their pages
 *   • footer sections (above Collapse), live counts beside items, badges on icons
 *   • the active item (see isMenuItemActive), external links (full page load)
 *
 * It's ONE in-flow flex child (sticky under the h-12 header), so its width pushes the page content.
 */

import { useEffect, useState, type ReactElement, type ReactNode } from 'react';
import Link from 'next/link';
import { usePathname } from 'next/navigation';
import { ChevronUp, MoreHorizontal, PanelLeftClose, PanelLeftOpen } from 'lucide-react';
import { cn } from '@/lib/utils';
import { IconTooltip } from '@/components/ui/icon-tooltip';
import { isMenuItemActive } from '@/lib/menu-utils';
import type { MenuItem, MenuSection } from '@/config/menus';

type Variant = 'app' | 'project';

// Look of each sidebar — kept here so both stay consistent with themselves.
const STYLES: Record<Variant, {
  width: { open: string; collapsed: string };
  body: string;
  section: (index: number) => string;
  heading: (index: number) => string;
  divider: string;
  row: string;
  rowActive: string;
  rowIdle: string;
  icon: string;
  iconActive: string;
  label: string;
  footer: string;
}> = {
  // The app rail is the navy chrome (see .chrome-scope in globals.css): muted = hover, accent = active.
  app: {
    width: { open: 'w-56', collapsed: 'w-16' },
    body: 'flex flex-1 flex-col overflow-y-auto py-2 [scrollbar-width:thin]',
    section: (i) => cn('flex flex-col gap-1', i > 0 && 'mt-3 border-t pt-3'),
    heading: () => 'mx-4 mb-1 text-[10.5px] font-semibold uppercase tracking-wider text-muted-foreground',
    divider: '',
    row: 'mx-2 flex items-center gap-3 rounded-lg px-[0.875rem] py-2 text-sm font-medium outline-none transition-colors hover:bg-muted focus-visible:ring-2 focus-visible:ring-ring motion-reduce:transition-none',
    rowActive: 'bg-accent text-accent-foreground hover:bg-accent',
    rowIdle: 'text-muted-foreground hover:text-foreground',
    icon: 'h-5 w-5',
    iconActive: '',
    label: 'whitespace-nowrap',
    footer: 'shrink-0 border-t p-2',
  },
  project: {
    width: { open: 'w-48', collapsed: 'w-14' },
    body: 'flex flex-1 flex-col overflow-y-auto overflow-x-hidden px-2 pb-2',
    section: () => 'flex flex-col gap-0.5',
    heading: (i) => cn('px-3 pb-1 text-[11px] font-semibold uppercase tracking-wider text-muted-foreground', i === 0 ? 'pt-2' : 'pt-4'),
    divider: 'mx-1 my-2 border-t',
    row: 'flex h-8 w-full items-center gap-2.5 rounded-md px-3 text-left text-sm transition-colors outline-none focus-visible:ring-2 focus-visible:ring-ring',
    rowActive: 'bg-accent font-medium text-foreground',
    rowIdle: 'text-muted-foreground hover:bg-muted hover:text-foreground',
    icon: 'h-4 w-4',
    iconActive: 'text-primary',
    label: 'min-w-0 flex-1 truncate',
    footer: 'flex shrink-0 flex-col gap-0.5 border-t p-2',
  },
};

export interface SideMenuProps {
  /** Sections from config/menus.tsx, already filtered with useVisibleMenu(). */
  sections: MenuSection[];
  variant: Variant;
  ariaLabel: string;
  /** Rendered above the items (workspace switcher, project switcher…); gets the collapsed state. */
  header?: (collapsed: boolean) => ReactNode;
  /** localStorage key for expanded / collapsed, and the state when nothing is saved yet. */
  collapsedStorageKey: string;
  defaultCollapsed?: boolean;
  /** localStorage key for a collapsible section's open state. */
  sectionStorageKey?: (sectionKey: string) => string;
  /** Live counts shown at the right of an item (by item key); `countTitles` words them in tooltips. */
  counts?: Record<string, number | undefined>;
  countTitles?: Record<string, string>;
  /** A small number badge on an item's icon (e.g. unread mentions), by item key. */
  badges?: Record<string, { count: number; title: string } | undefined>;
}

export function SideMenu({
  sections,
  variant,
  ariaLabel,
  header,
  collapsedStorageKey,
  defaultCollapsed = false,
  sectionStorageKey,
  counts = {},
  countTitles = {},
  badges = {},
}: SideMenuProps) {
  const pathname = usePathname() || '';
  const s = STYLES[variant];

  // Expanded / collapsed: start from the default, then hydrate the saved choice after mount
  // (SSR has no localStorage).
  const [collapsed, setCollapsed] = useState(defaultCollapsed);
  useEffect(() => {
    try {
      const saved = window.localStorage.getItem(collapsedStorageKey);
      setCollapsed(saved === null ? defaultCollapsed : saved === '1');
    } catch { /* ignore */ }
  }, [collapsedStorageKey, defaultCollapsed]);
  const toggleCollapsed = () =>
    setCollapsed((prev) => {
      const next = !prev;
      try { window.localStorage.setItem(collapsedStorageKey, next ? '1' : '0'); } catch { /* ignore */ }
      return next;
    });

  // Collapsible sections ("More"): open state per section, remembered; opens itself on one of its pages.
  const [openSections, setOpenSections] = useState<Record<string, boolean>>({});
  useEffect(() => {
    if (!sectionStorageKey) return;
    const saved: Record<string, boolean> = {};
    for (const sec of sections) {
      if (!sec.collapsible) continue;
      try { if (window.localStorage.getItem(sectionStorageKey(sec.key)) === '1') saved[sec.key] = true; } catch { /* ignore */ }
    }
    setOpenSections((prev) => ({ ...saved, ...prev }));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  const activeCollapsible = sections
    .filter((sec) => sec.collapsible && sec.items.some((i) => isMenuItemActive(pathname, i)))
    .map((sec) => sec.key)
    .join(',');
  useEffect(() => {
    if (!activeCollapsible) return;
    setOpenSections((prev) => {
      const next = { ...prev };
      activeCollapsible.split(',').forEach((k) => { next[k] = true; });
      return next;
    });
  }, [activeCollapsible]);
  const toggleSection = (key: string) =>
    setOpenSections((prev) => {
      const next = { ...prev, [key]: !prev[key] };
      if (sectionStorageKey) {
        try { window.localStorage.setItem(sectionStorageKey(key), next[key] ? '1' : '0'); } catch { /* ignore */ }
      }
      return next;
    });

  // Names show as tooltips only when the sidebar is collapsed (they're visible when expanded).
  const tip = (label: string, el: ReactElement, key?: string) =>
    collapsed ? <IconTooltip key={key} side="right" label={label}>{el}</IconTooltip> : el;

  const renderItem = (item: MenuItem) => {
    const Icon = item.icon;
    const active = isMenuItemActive(pathname, item);
    const count = counts[item.key];
    const badge = badges[item.key];
    const tooltip = badge && badge.count > 0
      ? `${item.label} · ${badge.count} ${badge.title}`
      : count != null
        ? `${item.label} · ${count} ${countTitles[item.key] ?? ''}`.trim()
        : item.label;
    const inner = (
      <>
        <span className="relative inline-flex shrink-0">
          <Icon className={cn(s.icon, 'shrink-0', active && s.iconActive)} />
          {badge && badge.count > 0 && (
            <span className="absolute -right-2 -top-2 flex h-4 min-w-4 items-center justify-center rounded-full bg-primary px-1 text-[10px] font-semibold leading-none text-primary-foreground">
              {badge.count > 9 ? '9+' : badge.count}
            </span>
          )}
        </span>
        {!collapsed && (
          <>
            <span className={s.label}>{item.label}</span>
            {count != null && (
              <span className="shrink-0 text-xs tabular-nums text-muted-foreground">{count}</span>
            )}
          </>
        )}
      </>
    );
    const props = {
      'aria-label': collapsed ? tooltip : undefined,
      'aria-current': active ? ('page' as const) : undefined,
      className: cn(s.row, active ? s.rowActive : s.rowIdle),
    };
    // External: a separate app behind a rewrite — full navigation, no client transition.
    const link = item.external
      ? <a key={item.key} href={item.href} {...props}>{inner}</a>
      : <Link key={item.key} href={item.href} {...props}>{inner}</Link>;
    return tip(tooltip, link, item.key);
  };

  const renderCollapsible = (section: MenuSection) => {
    const open = !!openSections[section.key];
    const label = section.label ?? 'More';
    const tipText = open ? 'Show fewer' : `${label} (${section.items.length})`;
    const listId = `side-menu-${section.key}`;
    return (
      <div key={section.key} className="mt-0.5 flex flex-col gap-0.5">
        {tip(tipText, (
          <button
            type="button"
            onClick={() => toggleSection(section.key)}
            aria-expanded={open}
            aria-controls={listId}
            aria-label={tipText}
            className={cn(s.row, s.rowIdle)}
          >
            <MoreHorizontal className={cn(s.icon, 'shrink-0')} />
            {!collapsed && (
              <>
                <span className={s.label}>{label}</span>
                {open ? (
                  <ChevronUp className="h-3.5 w-3.5 shrink-0" />
                ) : (
                  <span className="shrink-0 text-xs tabular-nums text-muted-foreground">{section.items.length}</span>
                )}
              </>
            )}
          </button>
        ))}
        {open && (
          <div id={listId} className={cn('flex flex-col gap-0.5', !collapsed && 'ml-[1.25rem] border-l pl-1.5')}>
            {section.items.map(renderItem)}
          </div>
        )}
      </div>
    );
  };

  const bodySections = sections.filter((sec) => sec.placement !== 'footer' && !sec.collapsible);
  const collapsibleSections = sections.filter((sec) => sec.placement !== 'footer' && sec.collapsible);
  const footerItems = sections.filter((sec) => sec.placement === 'footer').flatMap((sec) => sec.items);

  return (
    <nav
      aria-label={ariaLabel}
      className={cn(
        'sticky top-12 flex h-[calc(100vh-3rem)] shrink-0 flex-col overflow-hidden border-r transition-[width] duration-200 ease-out motion-reduce:transition-none',
        variant === 'app' ? 'chrome-scope' : 'bg-background',
        collapsed ? s.width.collapsed : s.width.open,
      )}
    >
      {header?.(collapsed)}

      <div className={s.body}>
        {bodySections.map((section, i) => (
          <div
            key={section.key}
            role={section.label ? 'group' : undefined}
            aria-label={section.label}
            className={s.section(i)}
          >
            {collapsed
              ? i > 0 && s.divider && <div className={s.divider} />
              : section.label && <div className={s.heading(i)}>{section.label}</div>}
            {section.items.map(renderItem)}
          </div>
        ))}
        {collapsibleSections.map(renderCollapsible)}
      </div>

      <div className={s.footer}>
        {footerItems.map(renderItem)}
        {tip('Expand sidebar', (
          <button
            type="button"
            onClick={toggleCollapsed}
            aria-label={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}
            aria-pressed={!collapsed}
            className={cn(s.row, s.rowIdle, variant === 'app' && 'mx-0 w-full')}
          >
            {collapsed
              ? <PanelLeftOpen className={cn(s.icon, 'shrink-0')} />
              : <PanelLeftClose className={cn(s.icon, 'shrink-0')} />}
            {!collapsed && <span className={variant === 'app' ? 'whitespace-nowrap' : 'truncate'}>Collapse</span>}
          </button>
        ))}
      </div>
    </nav>
  );
}
