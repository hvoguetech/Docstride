/**
 * Docstride brand: the "Spec-line D" mark — a D drawn only with the lines of a spec, so it reads as
 * a document and as the initial — on the brand navy tile, plus the product name.
 * The mark keeps its own brand colours whatever accent palette or light/dark theme is active, and
 * its strokes stay crisp down to a 16px favicon. No hooks, so it works in server and client components.
 */
import { cn } from '@/lib/utils';

export const APP_NAME = 'Docstride';
export const APP_TAGLINE = 'Spec-driven project management for humans and agents';

/** The mark's strokes (48×48 box): the D's spine and five spec lines whose ends trace its curve. */
export const DOCSTRIDE_MARK_PATH = 'M11.5 8v32M17.5 8h9M17.5 16h16M17.5 24h19M17.5 32h16M17.5 40h9';

/** The bare mark in currentColor (no tile), e.g. for icons inside other UI. */
export function DocstrideGlyph({ size = 20, className, strokeWidth = 3.6 }: { size?: number; className?: string; strokeWidth?: number }) {
  return (
    <svg viewBox="0 0 48 48" width={size} height={size} aria-hidden className={className}>
      <path d={DOCSTRIDE_MARK_PATH} fill="none" stroke="currentColor" strokeWidth={strokeWidth} strokeLinecap="round" />
    </svg>
  );
}

/** The logo mark on its navy tile. Decorative by default (the name usually sits next to it);
 *  pass `label` when it stands alone so screen readers still hear the product name. */
export function DocstrideMark({ size = 28, className, label }: { size?: number; className?: string; label?: string }) {
  return (
    <span
      className={cn('inline-grid shrink-0 place-items-center bg-[#1E2D35] text-[#80C9D0] ring-1 ring-inset ring-white/10', className)}
      style={{ width: size, height: size, borderRadius: Math.round(size * 0.26) }}
      {...(label ? { role: 'img', 'aria-label': label } : { 'aria-hidden': true })}
    >
      <DocstrideGlyph size={Math.round(size * 0.72)} strokeWidth={size <= 24 ? 4.2 : 3.6} />
    </span>
  );
}
