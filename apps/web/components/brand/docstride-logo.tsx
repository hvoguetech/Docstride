/**
 * Docstride brand: the "Spec-line D" mark — a D drawn only with the lines of a spec, so it reads as a
 * document and as the initial — plus the product name.
 *
 * In the app the mark sits on the active palette's primary tile (bg-primary + text-primary-foreground),
 * exactly where the old "R" tile was, so it follows Settings → Appearance and light / dark mode.
 * The lines are drawn bold to match the bold wordmark beside them. No hooks, so it works in server and
 * client components.
 */
import { cn } from '@/lib/utils';

export const APP_NAME = 'Docstride';
export const APP_TAGLINE = 'Spec-driven project management for humans and agents';

/** The mark's strokes (48×48 box): the D's spine and five spec lines whose ends trace its curve. */
export const DOCSTRIDE_MARK_PATH = 'M11.5 8v32M17.5 8h9M17.5 16h16M17.5 24h19M17.5 32h16M17.5 40h9';

/** The bare mark in currentColor (no tile) — e.g. inside an existing coloured tile. */
export function DocstrideGlyph({ size = 20, className, strokeWidth }: { size?: number; className?: string; strokeWidth?: number }) {
  return (
    <svg viewBox="0 0 48 48" width={size} height={size} aria-hidden className={cn('shrink-0', className)}>
      <path d={DOCSTRIDE_MARK_PATH} fill="none" stroke="currentColor" strokeWidth={strokeWidth ?? (size <= 14 ? 5 : 4.4)} strokeLinecap="round" />
    </svg>
  );
}

/** The mark on its primary-coloured tile. Decorative by default (the name usually sits next to it);
 *  pass `label` when it stands alone so screen readers still hear the product name. */
export function DocstrideMark({ size = 30, className, label }: { size?: number; className?: string; label?: string }) {
  return (
    <span
      className={cn('inline-grid shrink-0 place-items-center bg-primary text-primary-foreground', className)}
      style={{ width: size, height: size, borderRadius: Math.round(size * 0.3) }}
      {...(label ? { role: 'img', 'aria-label': label } : { 'aria-hidden': true })}
    >
      <DocstrideGlyph size={Math.round(size * 0.74)} />
    </span>
  );
}
