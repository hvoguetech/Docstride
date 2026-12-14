'use client';
/**
 * Emoji picker, Linear-style: a search box, "Frequently used", then the categories in a scrolling grid.
 * Arrow keys move through the grid, Enter picks. Used for reactions on an issue.
 */
import { useEffect, useMemo, useRef, useState } from 'react';
import { cn } from '@/lib/utils';
import { EMOJI_CATEGORIES, frequentEmoji, noteEmojiUsed, searchEmoji } from '@/lib/emoji-data';

const COLS = 9;

export function EmojiPicker({ onPick, className }: { onPick: (emoji: string) => void; className?: string }) {
  const [query, setQuery] = useState('');
  const [active, setActive] = useState(0);
  const inputRef = useRef<HTMLInputElement>(null);
  const gridRef = useRef<HTMLDivElement>(null);
  useEffect(() => { inputRef.current?.focus(); }, []);

  const sections = useMemo(() => {
    if (query.trim()) return [{ id: 'results', label: 'Results', emojis: searchEmoji(query) }];
    return [
      { id: 'frequent', label: 'Frequently used', emojis: frequentEmoji() },
      ...EMOJI_CATEGORIES.map((c) => ({ id: c.id, label: c.label, emojis: c.emojis.map(([e]) => e) })),
    ];
  }, [query]);
  const flat = useMemo(() => sections.flatMap((s) => s.emojis), [sections]);
  useEffect(() => { setActive(0); }, [query]);
  useEffect(() => {
    gridRef.current?.querySelector<HTMLElement>(`[data-i="${active}"]`)?.scrollIntoView({ block: 'nearest' });
  }, [active]);

  const pick = (e: string) => { noteEmojiUsed(e); onPick(e); };
  const onKeyDown = (ev: React.KeyboardEvent) => {
    if (!flat.length) return;
    const move = { ArrowRight: 1, ArrowLeft: -1, ArrowDown: COLS, ArrowUp: -COLS }[ev.key as string];
    if (move) { ev.preventDefault(); setActive((a) => Math.min(flat.length - 1, Math.max(0, a + move))); }
    if (ev.key === 'Enter') { ev.preventDefault(); pick(flat[active]); }
  };

  let index = 0;
  return (
    <div className={cn('w-[352px] text-popover-foreground', className)} onKeyDown={onKeyDown}>
      <div className="border-b px-3">
        <input
          ref={inputRef}
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="Search emoji…"
          aria-label="Search emoji"
          className="h-10 w-full bg-transparent text-[13px] outline-none placeholder:text-muted-foreground"
        />
      </div>
      <div ref={gridRef} role="listbox" aria-label="Emoji" className="max-h-[300px] overflow-y-auto px-2 pb-2">
        {flat.length === 0 && <p className="px-2 py-6 text-center text-[12.5px] text-muted-foreground">No emoji match</p>}
        {sections.map((s) => s.emojis.length > 0 && (
          <div key={s.id}>
            <div className="sticky top-0 z-10 bg-popover px-1.5 pb-1 pt-2.5 text-[11.5px] font-semibold text-muted-foreground">{s.label}</div>
            <div className="grid grid-cols-9 gap-0.5">
              {s.emojis.map((e) => {
                const i = index++;
                return (
                  <button
                    key={`${s.id}-${e}`}
                    type="button"
                    role="option"
                    aria-selected={i === active}
                    aria-label={e}
                    data-i={i}
                    onMouseEnter={() => setActive(i)}
                    onClick={() => pick(e)}
                    className={cn('grid h-9 w-9 place-items-center rounded-md text-[20px] leading-none outline-none transition-colors',
                      i === active ? 'bg-muted' : 'hover:bg-muted/60')}
                  >
                    {e}
                  </button>
                );
              })}
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}
