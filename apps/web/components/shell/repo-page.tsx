'use client';

/**
 * The edge-to-edge layout every repo section shares with the Issues list: a 52px headline (title,
 * project switcher, the section's main action), an optional search + filters row, optional tabs,
 * then the content (scrolling on its own) with the Assistant strip on the right.
 *
 * The route must also be listed in assistant-shell's `isFullBleed`, so the shell doesn't wrap it in
 * the padded floating card.
 */

import type { ReactNode } from 'react';
import Link from '@/components/app-link';
import { Plus, Search, type LucideIcon } from 'lucide-react';
import { cn } from '@/lib/utils';
import { Input } from '@/components/ui/input';
import { ProjectSwitcher } from '@/components/navigation/project-switcher';
import { AssistantSlot } from '@/components/workspace/assistant-shell';

type IconType = LucideIcon;

export function RepoPage({
  owner,
  repo,
  tab,
  icon: Icon,
  iconClassName,
  title,
  actions,
  toolbar,
  tabs,
  children,
  bodyClassName,
}: {
  owner: string;
  repo: string;
  /** This section's path segment ('board', 'groups', …) — the project switcher stays on it. */
  tab: string;
  icon: IconType;
  iconClassName?: string;
  title: string;
  /** Right side of the headline (e.g. <RepoPrimaryButton/>). */
  actions?: ReactNode;
  /** Search + filters row under the headline. */
  toolbar?: ReactNode;
  /** Underlined tabs row (<RepoTab/>s). */
  tabs?: ReactNode;
  children: ReactNode;
  /** Extra classes for the scrolling content area (e.g. 'overflow-hidden flex flex-col' for a board). */
  bodyClassName?: string;
}) {
  return (
    <div className="flex min-h-0 flex-1 flex-col bg-card">
      <header className="flex h-[52px] shrink-0 items-center gap-3 border-b border-border px-4">
        <h1 className="flex shrink-0 items-center gap-2 text-[18px] font-bold leading-none tracking-tight">
          <Icon aria-hidden className={cn('h-[18px] w-[18px] text-primary', iconClassName)} />
          {title}
        </h1>
        <ProjectSwitcher owner={owner} repo={repo} tab={tab} />
        {actions && <div className="ml-auto flex items-center gap-2.5">{actions}</div>}
      </header>

      {toolbar && (
        <div className={cn('flex shrink-0 flex-wrap items-center gap-2 px-4 pt-3', tabs ? 'pb-2.5' : 'border-b border-border pb-3')}>
          {toolbar}
        </div>
      )}

      {tabs && (
        <div role="group" className="flex h-[42px] shrink-0 items-stretch gap-0.5 overflow-x-auto border-b border-border px-3">
          {tabs}
        </div>
      )}

      <div className="flex min-h-0 flex-1">
        <div className={cn('relative min-w-0 flex-1 overflow-y-auto px-4 pb-6 pt-3', bodyClassName)}>
          {children}
        </div>
        <AssistantSlot />
      </div>
    </div>
  );
}

const primaryBtn =
  'inline-flex h-[26px] items-center gap-1.5 rounded-[7px] bg-primary px-3 text-[12.5px] font-semibold text-primary-foreground shadow-[0_1px_2px_rgba(16,18,29,0.18)] outline-none transition-colors hover:bg-primary/90 focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-60';

/** The headline's main action ("New …"): a small indigo button in a pressed-in well, as on Issues. */
export function RepoPrimaryButton({
  children,
  onClick,
  href,
  disabled,
}: {
  children: ReactNode;
  onClick?: () => void;
  href?: string;
  disabled?: boolean;
}) {
  return (
    <div className="inset-well inline-flex h-8 items-center rounded-[10px] p-0.5">
      {href ? (
        <Link href={href} className={primaryBtn}>
          <Plus aria-hidden className="h-4 w-4" />
          {children}
        </Link>
      ) : (
        <button type="button" onClick={onClick} disabled={disabled} className={primaryBtn}>
          <Plus aria-hidden className="h-4 w-4" />
          {children}
        </button>
      )}
    </div>
  );
}
/** The class list of the primary button, for a trigger rendered by another component. */
export const repoPrimaryButtonClass = primaryBtn;

/** Search box sized and styled like the Issues search (Esc clears). */
export function RepoSearch({
  value,
  onChange,
  placeholder,
}: {
  value: string;
  onChange: (v: string) => void;
  placeholder: string;
}) {
  return (
    <div className="relative w-full min-w-[220px] max-w-[560px] flex-1">
      <Search aria-hidden className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted-foreground" />
      <Input
        value={value}
        onChange={(e) => onChange(e.target.value)}
        onKeyDown={(e) => { if (e.key === 'Escape' && value) { e.preventDefault(); onChange(''); } }}
        placeholder={placeholder}
        aria-label={placeholder}
        className={cn('h-8 w-full pl-8 text-[13px]', value && 'pr-[86px]')}
      />
      {value && (
        <button
          type="button"
          onClick={() => onChange('')}
          aria-label="Clear search"
          className="absolute right-1.5 top-1/2 inline-flex -translate-y-1/2 items-center gap-1.5 rounded-md px-1.5 py-0.5 text-[11.5px] text-muted-foreground outline-none hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring"
        >
          clear
          <kbd className="rounded-[5px] border border-b-2 border-border bg-card px-1.5 font-sans text-[10.5px] leading-[16px]">Esc</kbd>
        </button>
      )}
    </div>
  );
}

/** One underlined tab with an optional count, like Open / Closed / All on Issues. */
export function RepoTab({
  active,
  onClick,
  icon: Icon,
  iconClassName,
  label,
  count,
}: {
  active: boolean;
  onClick: () => void;
  icon?: IconType;
  iconClassName?: string;
  label: string;
  count?: number | null;
}) {
  return (
    <button
      type="button"
      aria-pressed={active}
      onClick={onClick}
      className={cn(
        'relative flex shrink-0 items-center gap-1.5 whitespace-nowrap px-2.5 text-[13px] outline-none transition-colors focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring',
        active
          ? 'font-semibold text-foreground after:absolute after:inset-x-2 after:-bottom-px after:h-0.5 after:rounded-full after:bg-primary'
          : 'font-medium text-foreground/70 hover:text-foreground',
      )}
    >
      {Icon && <Icon aria-hidden className={cn('h-4 w-4', iconClassName, active && !iconClassName && 'text-primary')} />}
      {label}
      {count != null && (
        <span
          className={cn(
            'inline-flex h-5 min-w-[20px] items-center justify-center rounded-full px-1.5 text-[11px] font-semibold tabular-nums',
            active ? 'bg-primary/10 text-primary' : 'bg-foreground/[0.07] text-foreground/70',
          )}
        >
          {count}
        </span>
      )}
    </button>
  );
}

/** A thin divider between tab groups. */
export const RepoTabDivider = () => <span aria-hidden className="mx-1.5 h-[18px] w-px shrink-0 self-center bg-foreground/15" />;

/** A compact row of figures in one bordered strip (replaces the big stat cards). */
export function RepoStats({
  items,
}: {
  items: { label: string; value: ReactNode; hint?: ReactNode; icon?: IconType; tone?: string }[];
}) {
  return (
    <div
      className="mb-4 grid overflow-hidden rounded-xl border border-border"
      style={{ gridTemplateColumns: `repeat(${items.length}, minmax(0, 1fr))` }}
    >
      {items.map(({ label, value, hint, icon: Icon, tone }, i) => (
        <div key={label} className={cn('min-w-0 px-4 py-3', i > 0 && 'border-l border-border/70')}>
          <div className="flex items-center gap-1.5 text-[10.5px] font-semibold uppercase tracking-wide text-muted-foreground">
            {Icon && <Icon aria-hidden className={cn('h-3.5 w-3.5', tone)} />}
            <span className="truncate">{label}</span>
          </div>
          <div className="mt-1 flex items-baseline gap-2">
            <span className={cn('text-[20px] font-bold leading-none tabular-nums', tone)}>{value}</span>
            {hint && <span className="truncate text-[12px] text-muted-foreground">{hint}</span>}
          </div>
        </div>
      ))}
    </div>
  );
}

/** A section heading inside the content area (e.g. "Active releases"), in the table-header style. */
export function RepoSectionTitle({ children, aside }: { children: ReactNode; aside?: ReactNode }) {
  return (
    <div className="mb-2 mt-1 flex items-center gap-2 px-1 text-[10.5px] font-semibold uppercase tracking-wide text-muted-foreground">
      <span className="flex items-center gap-1.5">{children}</span>
      {aside && <span className="ml-auto normal-case tracking-normal">{aside}</span>}
    </div>
  );
}

/** Empty state, as on Issues. */
export function RepoEmpty({
  icon: Icon,
  title,
  children,
  action,
}: {
  icon: IconType;
  title: string;
  children?: ReactNode;
  action?: ReactNode;
}) {
  return (
    <div className="rounded-xl border border-border py-16 text-center">
      <Icon aria-hidden className="mx-auto mb-4 h-12 w-12 text-muted-foreground" />
      <h2 className="mb-1 text-lg font-semibold">{title}</h2>
      {children && <p className="mx-auto mb-4 max-w-md text-sm text-muted-foreground">{children}</p>}
      {action}
    </div>
  );
}
