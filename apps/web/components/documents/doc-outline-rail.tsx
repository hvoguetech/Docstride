'use client';

/**
 * DocOutlineRail — the left "mini-map" of a document: one short dash per section, in reading order,
 * with the citations/references marker rendered last in the accent colour (it points at the documents
 * this one was produced from). A section that carries unresolved activity (comments) gets a small
 * amber dot. The active section — whichever sits at the centre of the scroll viewport — is drawn wider
 * and solid; hovering any dash reveals its label.
 *
 * The rail is presentation-only and generic: callers hand it a scroll container and an ordered list of
 * items whose `id` matches a `[data-outline="<id>"]` element (or a DOM `id`) inside that container.
 * The demo builds the list from its section model; the real editor derives it from the rendered
 * headings. Clicking a dash scrolls its section into view.
 */

import { useEffect, useState } from 'react';
import { cn } from '@/lib/utils';

export interface OutlineItem {
  id: string;
  label: string;
  kind?: 'section' | 'citations';
  hasActivity?: boolean;
}

const CITATION_RE = /(reference|citation|source|bibliograph|works cited|see also|appendix)/i;

/** Stable, de-duplicated dom id for a heading (`sec-<slug>`). The reading surface injects the same
 * id onto the rendered heading, so the two agree without any DOM timing. */
export function slugifyHeading(text: string, used: Set<string>): string {
  const base = 'sec-' + (text.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '').slice(0, 40) || 'section');
  let id = base;
  for (let i = 2; used.has(id); i++) id = `${base}-${i}`;
  used.add(id);
  return id;
}

export interface ParsedSection { id: string; label: string; kind: 'section' | 'citations'; text: string }

/** Parse a markdown document's `#`/`##` headings into ordered sections (with each section's body text,
 * used to decide whether a section carries comment activity). */
export function parseSections(md: string): ParsedSection[] {
  const used = new Set<string>();
  const sections: ParsedSection[] = [];
  let cur: ParsedSection | null = null;
  for (const line of (md || '').split('\n')) {
    const m = /^(#{1,2})\s+(.+?)\s*$/.exec(line);
    if (m) {
      const label = m[2].trim();
      cur = { id: slugifyHeading(label, used), label, kind: CITATION_RE.test(label) ? 'citations' : 'section', text: '' };
      sections.push(cur);
    } else if (cur) {
      cur.text += line + '\n';
    }
  }
  return sections;
}

function elementFor(container: HTMLElement | null, id: string): HTMLElement | null {
  if (!container) return null;
  return container.querySelector<HTMLElement>(`[data-outline="${CSS.escape(id)}"]`)
    ?? container.querySelector<HTMLElement>(`#${CSS.escape(id)}`);
}

export function DocOutlineRail({
  containerRef, items, className,
}: {
  containerRef: React.RefObject<HTMLElement>;
  items: OutlineItem[];
  className?: string;
}) {
  const [activeId, setActiveId] = useState<string | null>(items[0]?.id ?? null);

  useEffect(() => {
    const container = containerRef.current;
    if (!container || items.length === 0) return;

    const recompute = () => {
      // Scrollspy on the viewport CENTRE: the section is active while its heading sits at the middle
      // of the reading area — i.e. the last section whose top has scrolled above the centre line.
      const rect = container.getBoundingClientRect();
      const probe = rect.top + rect.height / 2;
      let current = items[0].id;
      for (const it of items) {
        const el = elementFor(container, it.id);
        if (el && el.getBoundingClientRect().top <= probe) current = it.id;
      }
      // Bottom guard: the final (often short) sections can never push their heading up to the centre,
      // so once scrolled to the very end, activate the last section explicitly — otherwise its dash
      // would never light and an earlier one would stay stuck highlighted.
      if (container.scrollTop + container.clientHeight >= container.scrollHeight - 4) {
        current = items[items.length - 1].id;
      }
      setActiveId(current);
    };

    recompute();
    container.addEventListener('scroll', recompute, { passive: true });
    window.addEventListener('resize', recompute);
    return () => {
      container.removeEventListener('scroll', recompute);
      window.removeEventListener('resize', recompute);
    };
  }, [containerRef, items]);

  if (items.length === 0) return null;

  const jump = (id: string) => elementFor(containerRef.current, id)?.scrollIntoView({ behavior: 'smooth', block: 'start' });

  return (
    <nav aria-label="Document sections" className={cn('flex flex-col items-start gap-3.5', className)}>
      {items.map((it) => {
        const active = it.id === activeId;
        const isCite = it.kind === 'citations';
        return (
          <button
            key={it.id}
            onClick={() => jump(it.id)}
            title={it.label}
            aria-label={it.label}
            aria-current={active ? 'true' : undefined}
            className="group relative flex items-center gap-2 py-0.5"
          >
            {/* Activity marker — an amber dot when the section has open comments. */}
            <span className={cn('h-1.5 w-1.5 shrink-0 rounded-full transition-colors', it.hasActivity ? 'bg-warning' : 'bg-transparent')} />
            {/* The dash. Citations dash uses the accent colour; the active dash is wider + solid. */}
            <span
              className={cn(
                'block rounded-full transition-all duration-150',
                isCite
                  ? active ? 'h-[3px] w-9 bg-primary' : 'h-[3px] w-7 bg-primary/70 group-hover:bg-primary'
                  : active ? 'h-[3px] w-9 bg-foreground' : 'h-[2px] w-5 bg-muted-foreground/40 group-hover:w-7 group-hover:bg-muted-foreground/80',
              )}
            />
            {/* Hover label. */}
            <span className="pointer-events-none absolute left-full top-1/2 ml-2.5 -translate-y-1/2 whitespace-nowrap rounded-md border border-border bg-popover px-2 py-0.5 text-[11px] font-medium text-popover-foreground opacity-0 shadow-sm transition-opacity duration-150 group-hover:opacity-100">
              {it.label}
              {isCite && <span className="ml-1 text-muted-foreground">· citations</span>}
            </span>
          </button>
        );
      })}
    </nav>
  );
}
