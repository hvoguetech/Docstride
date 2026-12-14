'use client';

/**
 * A team's look: an icon from a small set and a colour from a small palette, both stored as keys
 * on the team (teams.icon / teams.color). A team without an icon shows its initials in its colour.
 * Also the picker used when creating or editing a team.
 */

import {
  Rocket, Cloud, Code, Palette, Bug, Sparkles, Smartphone, Apple, Database, Server, Shield, BarChart3,
  PieChart, Users, Briefcase, Megaphone, Leaf, Home, Zap, Globe, Bot, Heart, Wallet, Wrench, FlaskConical,
  BookOpen, Headphones, Truck, Target, Layers, Compass, Flag, Gem, Lightbulb, Package, CreditCard,
  type LucideIcon,
} from 'lucide-react';
import { cn } from '@/lib/utils';

export const TEAM_ICONS: Record<string, LucideIcon> = {
  rocket: Rocket, cloud: Cloud, code: Code, palette: Palette, bug: Bug, sparkles: Sparkles,
  smartphone: Smartphone, apple: Apple, database: Database, server: Server, shield: Shield, chart: BarChart3,
  pie: PieChart, users: Users, briefcase: Briefcase, megaphone: Megaphone, leaf: Leaf, home: Home,
  zap: Zap, globe: Globe, bot: Bot, heart: Heart, wallet: Wallet, wrench: Wrench,
  flask: FlaskConical, book: BookOpen, headphones: Headphones, truck: Truck, target: Target, layers: Layers,
  compass: Compass, flag: Flag, gem: Gem, lightbulb: Lightbulb, package: Package, card: CreditCard,
};

/** Palette keys → the icon colour and a soft tile behind initials. Full class strings (Tailwind JIT). */
export const TEAM_COLORS: Record<string, { text: string; tile: string; swatch: string }> = {
  indigo: { text: 'text-indigo-500', tile: 'bg-indigo-500/15 text-indigo-600 dark:text-indigo-300', swatch: 'bg-indigo-500' },
  blue: { text: 'text-blue-500', tile: 'bg-blue-500/15 text-blue-600 dark:text-blue-300', swatch: 'bg-blue-500' },
  sky: { text: 'text-sky-500', tile: 'bg-sky-500/15 text-sky-600 dark:text-sky-300', swatch: 'bg-sky-500' },
  teal: { text: 'text-teal-500', tile: 'bg-teal-500/15 text-teal-600 dark:text-teal-300', swatch: 'bg-teal-500' },
  green: { text: 'text-green-500', tile: 'bg-green-500/15 text-green-600 dark:text-green-300', swatch: 'bg-green-500' },
  lime: { text: 'text-lime-600', tile: 'bg-lime-500/15 text-lime-700 dark:text-lime-300', swatch: 'bg-lime-500' },
  amber: { text: 'text-amber-500', tile: 'bg-amber-500/15 text-amber-600 dark:text-amber-300', swatch: 'bg-amber-500' },
  orange: { text: 'text-orange-500', tile: 'bg-orange-500/15 text-orange-600 dark:text-orange-300', swatch: 'bg-orange-500' },
  red: { text: 'text-red-500', tile: 'bg-red-500/15 text-red-600 dark:text-red-300', swatch: 'bg-red-500' },
  pink: { text: 'text-pink-500', tile: 'bg-pink-500/15 text-pink-600 dark:text-pink-300', swatch: 'bg-pink-500' },
  fuchsia: { text: 'text-fuchsia-500', tile: 'bg-fuchsia-500/15 text-fuchsia-600 dark:text-fuchsia-300', swatch: 'bg-fuchsia-500' },
  slate: { text: 'text-slate-500', tile: 'bg-slate-500/15 text-slate-600 dark:text-slate-300', swatch: 'bg-slate-500' },
};
const COLOR_KEYS = Object.keys(TEAM_COLORS);

/** A steady colour for a team without one, from its name. */
export function defaultTeamColor(name: string): string {
  return COLOR_KEYS[[...name].reduce((a, c) => a + c.charCodeAt(0), 0) % COLOR_KEYS.length];
}

function initials(name: string): string {
  const words = name.trim().split(/[\s_-]+/).filter(Boolean);
  if (words.length > 1) return (words[0][0] + words[1][0]).toUpperCase();
  return name.trim().slice(0, 2).toUpperCase();
}

export function TeamIcon({
  name, icon, color, size = 'md', className,
}: { name: string; icon?: string | null; color?: string | null; size?: 'sm' | 'md' | 'lg'; className?: string }) {
  const palette = TEAM_COLORS[color || ''] ?? TEAM_COLORS[defaultTeamColor(name)];
  const Icon = icon ? TEAM_ICONS[icon] : undefined;
  const box = size === 'lg' ? 'h-8 w-8' : size === 'sm' ? 'h-5 w-5' : 'h-6 w-6';
  if (Icon) {
    return (
      <span aria-hidden className={cn('grid shrink-0 place-items-center', box, className)}>
        <Icon className={cn(size === 'lg' ? 'h-5 w-5' : size === 'sm' ? 'h-3.5 w-3.5' : 'h-[17px] w-[17px]', palette.text)} />
      </span>
    );
  }
  return (
    <span aria-hidden className={cn('grid shrink-0 place-items-center rounded-md font-semibold',
      size === 'lg' ? 'text-[12px]' : 'text-[9.5px]', box, palette.tile, className)}>
      {initials(name)}
    </span>
  );
}

/** The picker: a colour row, then the icon grid (with "No icon" to fall back to initials). */
export function TeamIconPicker({
  name, icon, color, onChange,
}: {
  name: string; icon: string | null; color: string | null;
  onChange: (next: { icon: string | null; color: string | null }) => void;
}) {
  const current = color || defaultTeamColor(name || 'Team');
  return (
    <div className="w-[264px] space-y-2.5">
      <div role="radiogroup" aria-label="Colour" className="flex flex-wrap gap-1.5">
        {COLOR_KEYS.map((k) => (
          <button key={k} type="button" role="radio" aria-checked={current === k} aria-label={k}
            onClick={() => onChange({ icon, color: k })}
            className={cn('h-5 w-5 rounded-full outline-none ring-offset-2 ring-offset-popover transition focus-visible:ring-2 focus-visible:ring-ring',
              TEAM_COLORS[k].swatch, current === k && 'ring-2 ring-foreground/60')} />
        ))}
      </div>
      <div role="radiogroup" aria-label="Icon" className="grid grid-cols-8 gap-1">
        <button type="button" role="radio" aria-checked={!icon} aria-label="No icon (initials)" title="Initials"
          onClick={() => onChange({ icon: null, color: current })}
          className={cn('grid h-7 w-7 place-items-center rounded-md outline-none hover:bg-muted focus-visible:ring-2 focus-visible:ring-ring', !icon && 'bg-muted ring-1 ring-border')}>
          <TeamIcon name={name || 'Team'} color={current} size="sm" />
        </button>
        {Object.entries(TEAM_ICONS).map(([k, Icon]) => (
          <button key={k} type="button" role="radio" aria-checked={icon === k} aria-label={k} title={k}
            onClick={() => onChange({ icon: k, color: current })}
            className={cn('grid h-7 w-7 place-items-center rounded-md outline-none hover:bg-muted focus-visible:ring-2 focus-visible:ring-ring', icon === k && 'bg-muted ring-1 ring-border')}>
            <Icon className={cn('h-4 w-4', TEAM_COLORS[current].text)} />
          </button>
        ))}
      </div>
    </div>
  );
}
