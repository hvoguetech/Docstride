'use client';

import { useCallback, useEffect, useRef, useState } from 'react';
import { Textarea } from '@/components/ui/textarea';
import { apiFetch } from '@/lib/use-api';
import { cn } from '@/lib/utils';

// Drop-in <Textarea> with a unified "@" typeahead over the artifacts we own — PEOPLE, ISSUES, and
// DOCS (from /mentions/suggest). Typing "@" opens a categorized dropdown; picking one drops the
// server-built reference at the caret: a person → "@username " (→ inbox + Slack notify on save);
// an issue/doc → a Markdown link that renders clickable. This is the frictionless inline reference
// Slack/Jira can't do (they don't own the artifacts) — no leaving the box to copy a URL.

type RefItem = {
  type: 'user' | 'issue' | 'doc' | string;
  label: string;
  sublabel?: string | null;
  insert: string;      // exact text to drop at the caret (people include a leading "@")
  href?: string | null;
};

// Mirrors the backend handle grammar: a handle char run ending at the caret, preceded by "@",
// which itself must not follow a word char or another "@" (so emails like a@b.com don't trigger).
const HANDLE_CHAR = /[A-Za-z0-9._-]/;

function activeMention(value: string, caret: number): { start: number; query: string } | null {
  let i = caret - 1;
  while (i >= 0 && HANDLE_CHAR.test(value[i])) i--;
  if (i < 0 || value[i] !== '@') return null;
  const before = i === 0 ? '' : value[i - 1];
  if (before && (/\w/.test(before) || before === '@')) return null;
  return { start: i, query: value.slice(i + 1, caret) };
}

type Props = Omit<React.ComponentProps<'textarea'>, 'onChange'> & {
  owner: string;
  repo: string;
  value: string;
  // Matches the existing call sites' `onChange={(e) => setX(e.target.value)}`.
  onChange: (e: { target: { value: string } }) => void;
};

export function MentionTextarea({ owner, repo, value, onChange, onKeyDown, ...rest }: Props) {
  const ref = useRef<HTMLTextAreaElement>(null);
  const [open, setOpen] = useState(false);
  const [items, setItems] = useState<RefItem[]>([]);
  const [active, setActive] = useState(0);
  const startRef = useRef(-1);          // index of the '@' being edited
  const pendingCaret = useRef<number | null>(null);
  const reqId = useRef(0);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);

  const close = useCallback(() => {
    setOpen(false);
    setItems([]);
    startRef.current = -1;
  }, []);

  const refresh = useCallback((val: string, caret: number) => {
    const m = activeMention(val, caret);
    if (!m) { close(); return; }
    startRef.current = m.start;
    const id = ++reqId.current;
    apiFetch<{ items: RefItem[] }>(
      `/repos/${owner}/${repo}/mentions/suggest?q=${encodeURIComponent(m.query)}`,
    )
      .then((res) => {
        if (id !== reqId.current) return; // stale response
        const list = res.items || [];
        setItems(list);
        setActive(0);
        setOpen(list.length > 0);
      })
      .catch(() => { if (id === reqId.current) close(); });
  }, [owner, repo, close]);

  const debouncedRefresh = (val: string, caret: number) => {
    if (timer.current) clearTimeout(timer.current);
    timer.current = setTimeout(() => refresh(val, caret), 120);
  };

  // Restore the caret after a programmatic insert (parent re-renders with the new value first).
  useEffect(() => {
    if (pendingCaret.current != null && ref.current) {
      const pos = pendingCaret.current;
      pendingCaret.current = null;
      ref.current.focus();
      ref.current.setSelectionRange(pos, pos);
    }
  }, [value]);

  const insert = (item: RefItem) => {
    const el = ref.current;
    const start = startRef.current;
    if (!el || start < 0) return;
    const caret = el.selectionStart ?? value.length;
    // Replace the "@query" (from the '@' at start through the caret) with the server-built insert.
    const newVal = value.slice(0, start) + item.insert + value.slice(caret);
    pendingCaret.current = start + item.insert.length;
    onChange({ target: { value: newVal } });
    close();
  };

  const handleChange = (e: React.ChangeEvent<HTMLTextAreaElement>) => {
    const val = e.target.value;
    onChange({ target: { value: val } });
    debouncedRefresh(val, e.target.selectionStart ?? val.length);
  };

  const handleKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (open && items.length) {
      if (e.key === 'ArrowDown') { e.preventDefault(); setActive((a) => (a + 1) % items.length); return; }
      if (e.key === 'ArrowUp') { e.preventDefault(); setActive((a) => (a - 1 + items.length) % items.length); return; }
      if (e.key === 'Enter' || e.key === 'Tab') { e.preventDefault(); e.stopPropagation(); insert(items[active]); return; }
      if (e.key === 'Escape') { e.preventDefault(); close(); return; }
    }
    onKeyDown?.(e);
  };

  return (
    <div className="relative">
      <Textarea
        ref={ref}
        value={value}
        onChange={handleChange}
        onKeyDown={handleKeyDown}
        onClick={(e) => refresh(value, (e.target as HTMLTextAreaElement).selectionStart ?? value.length)}
        onBlur={() => setTimeout(close, 150)} // let an item mousedown land first
        {...rest}
      />
      {open && items.length > 0 && (
        <div className="absolute left-0 top-full z-50 mt-1 max-h-56 w-80 overflow-y-auto rounded-md border bg-popover shadow-md">
          {items.map((it, i) => {
            const glyph = it.type === 'issue' ? '#' : it.type === 'doc' ? '¶' : it.label.charAt(0);
            return (
              <button
                type="button"
                key={`${it.type}:${it.label}:${i}`}
                onMouseDown={(e) => { e.preventDefault(); insert(it); }}
                onMouseEnter={() => setActive(i)}
                className={cn(
                  'flex w-full items-center gap-2 px-3 py-1.5 text-left text-sm',
                  i === active ? 'bg-accent' : 'hover:bg-accent/50',
                )}
              >
                <span className="flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-muted text-[10px] font-medium uppercase">
                  {glyph}
                </span>
                <span className="truncate">{it.type === 'user' ? `@${it.label}` : it.label}</span>
                {it.sublabel && <span className="ml-auto shrink-0 text-[10px] text-muted-foreground">{it.sublabel}</span>}
              </button>
            );
          })}
        </div>
      )}
    </div>
  );
}
