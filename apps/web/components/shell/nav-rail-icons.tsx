'use client';

/**
 * Animated nav-rail icons.
 *
 * Hand-authored SVGs that match lucide's geometry (24×24 viewBox, stroke-width 2,
 * round caps/joins, currentColor) so they sit seamlessly beside the rail's other
 * lucide icons — but with their inner parts split into targetable groups so each
 * icon can play a small, meaning-bearing motion on row hover (the gear spins,
 * the book turns a page, the pulse line draws itself, …).
 *
 * The motion lives entirely in CSS (see the "Nav rail icon micro-animations"
 * block in globals.css) and is driven by the `.nav-row` hover state on the
 * enclosing Link/button — nothing here is JS-animated, and everything is disabled
 * under prefers-reduced-motion. `<NavIcon>` maps a rail row key to its animated
 * icon and falls back to the plain lucide icon for any key without one.
 */

import type { LucideIcon } from 'lucide-react';
import { cn } from '@/lib/utils';

type IconProps = { className?: string };

// Shared lucide-matching stroke attributes. `nav-anim` gives the svg overflow:visible
// (so a lifted/rotated icon isn't clipped) and scopes the animation CSS.
const base = {
  viewBox: '0 0 24 24',
  fill: 'none',
  stroke: 'currentColor',
  strokeWidth: 2,
  strokeLinecap: 'round' as const,
  strokeLinejoin: 'round' as const,
  'aria-hidden': true,
};

// Dashboard — the house hops up and its roof pops ("arrive home").
export function HomeAnimIcon({ className }: IconProps) {
  return (
    <svg {...base} className={cn('nav-anim', className)}>
      <g className="na-home">
        <path className="na-roof" d="m3 9 9-7 9 7" />
        <path d="M5 9v11a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V9" />
        <path d="M9 22V12h6v10" />
      </g>
    </svg>
  );
}

// Inbox — a letter drops into the tray, then sinks in and fades.
export function InboxAnimIcon({ className }: IconProps) {
  return (
    <svg {...base} className={cn('nav-anim', className)}>
      <path d="M22 12h-6l-2 3h-4l-2-3H2" />
      <path d="M5.45 5.11 2 12v6a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2v-6l-3.45-6.89A2 2 0 0 0 16.76 4H7.24a2 2 0 0 0-1.79 1.11z" />
      <g className="na-drop">
        <path d="M12 3v5" />
        <path d="m9.5 6 2.5 2.5L14.5 6" />
      </g>
    </svg>
  );
}

// Documents — the page lifts and tilts, its dog-ear corner flicks.
export function FileAnimIcon({ className }: IconProps) {
  return (
    <svg {...base} className={cn('nav-anim', className)}>
      <g className="na-file">
        <path d="M15 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7Z" />
        <path className="na-fold" d="M14 2v4a2 2 0 0 0 2 2h4" />
        <path d="M16 13H8" />
        <path d="M16 17H8" />
        <path d="M10 9H8" />
      </g>
    </svg>
  );
}

// Types — the two lower blocks slide up into the template (staggered).
export function TemplateAnimIcon({ className }: IconProps) {
  return (
    <svg {...base} className={cn('nav-anim', className)}>
      <rect width="18" height="7" x="3" y="3" rx="1" />
      <rect className="na-bl" width="9" height="7" x="3" y="14" rx="1" />
      <rect className="na-br" width="5" height="7" x="16" y="14" rx="1" />
    </svg>
  );
}

// Overview — the four tiles pop in one-by-one.
export function GridAnimIcon({ className }: IconProps) {
  return (
    <svg {...base} className={cn('nav-anim na-grid', className)}>
      <rect className="na-g1" width="7" height="7" x="3" y="3" rx="1" />
      <rect className="na-g2" width="7" height="7" x="14" y="3" rx="1" />
      <rect className="na-g4" width="7" height="7" x="3" y="14" rx="1" />
      <rect className="na-g3" width="7" height="7" x="14" y="14" rx="1" />
    </svg>
  );
}

// Specs — the scroll's two text lines write themselves in.
export function ScrollAnimIcon({ className }: IconProps) {
  return (
    <svg {...base} className={cn('nav-anim', className)}>
      <path d="M19 17V5a2 2 0 0 0-2-2H4" />
      <path d="M8 21h12a2 2 0 0 0 2-2v-1a1 1 0 0 0-1-1H11a1 1 0 0 0-1 1v1a2 2 0 1 1-4 0V5a2 2 0 1 0-4 0v2a1 1 0 0 0 1 1h3" />
      <path className="na-line na-line1" d="M15 8h-5" />
      <path className="na-line na-line2" d="M15 12h-5" />
    </svg>
  );
}

// Knowledge — the right page turns across the spine.
export function BookAnimIcon({ className }: IconProps) {
  return (
    <svg {...base} className={cn('nav-anim', className)}>
      <path d="M2 4a1 1 0 0 1 1-1h5a4 4 0 0 1 4 4v13a3 3 0 0 0-3-3H3a1 1 0 0 1-1-1z" />
      <path className="na-page" d="M12 7a4 4 0 0 1 4-4h5a1 1 0 0 1 1 1v12a1 1 0 0 1-1 1h-6a3 3 0 0 0-3 3z" />
    </svg>
  );
}

// Activity — the pulse line draws itself.
export function ActivityAnimIcon({ className }: IconProps) {
  return (
    <svg {...base} className={cn('nav-anim', className)}>
      <path className="na-pulse" d="M22 12h-4l-3 9L9 3l-3 9H2" />
    </svg>
  );
}

// Settings — the gear spins.
export function GearAnimIcon({ className }: IconProps) {
  return (
    <svg {...base} className={cn('nav-anim na-gear', className)}>
      <path d="M12.22 2h-.44a2 2 0 0 0-2 2v.18a2 2 0 0 1-1 1.73l-.43.25a2 2 0 0 1-2 0l-.15-.08a2 2 0 0 0-2.73.73l-.22.38a2 2 0 0 0 .73 2.73l.15.1a2 2 0 0 1 1 1.72v.51a2 2 0 0 1-1 1.74l-.15.09a2 2 0 0 0-.73 2.73l.22.38a2 2 0 0 0 2.73.73l.15-.08a2 2 0 0 1 2 0l.43.25a2 2 0 0 1 1 1.73V20a2 2 0 0 0 2 2h.44a2 2 0 0 0 2-2v-.18a2 2 0 0 1 1-1.73l.43-.25a2 2 0 0 1 2 0l.15.08a2 2 0 0 0 2.73-.73l.22-.39a2 2 0 0 0-.73-2.73l-.15-.08a2 2 0 0 1-1-1.74v-.5a2 2 0 0 1 1-1.74l.15-.09a2 2 0 0 0 .73-2.73l-.22-.38a2 2 0 0 0-2.73-.73l-.15.08a2 2 0 0 1-2 0l-.43-.25a2 2 0 0 1-1-1.73V4a2 2 0 0 0-2-2z" />
      <circle cx="12" cy="12" r="3" />
    </svg>
  );
}

// Rail row key → animated icon. Keys match WORKSPACE_NAV / PRODUCT_TABS in app-rail.tsx.
const NAV_ANIM_ICONS: Record<string, (p: IconProps) => JSX.Element> = {
  dashboard: HomeAnimIcon,
  inbox: InboxAnimIcon,
  documents: FileAnimIcon,
  types: TemplateAnimIcon,
  overview: GridAnimIcon,
  specs: ScrollAnimIcon,
  knowledge: BookAnimIcon,
  activity: ActivityAnimIcon,
  psettings: GearAnimIcon,
};

/**
 * Renders the animated icon for a rail row `nav` key, falling back to the plain
 * lucide `Fallback` icon for any key we haven't given a custom animation.
 */
export function NavIcon({
  nav, Fallback, className,
}: { nav: string; Fallback: LucideIcon; className?: string }) {
  const Anim = NAV_ANIM_ICONS[nav];
  return Anim ? <Anim className={className} /> : <Fallback className={className} />;
}
