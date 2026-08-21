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

// Per-type presentation for the popup: a group header + a color-coded badge, so a mixed list of
// people / issues / docs is easy to scan at a glance.
const TYPE_META: Record<string, { label: string; badge: string; glyph?: string }> = {
  user: { label: 'People', badge: 'bg-blue-100 text-blue-700 dark:bg-blue-950/50 dark:text-blue-300' },
  issue: { label: 'Issues', badge: 'bg-emerald-100 text-emerald-700 dark:bg-emerald-950/50 dark:text-emerald-300', glyph: '#' },
  doc: { label: 'Docs', badge: 'bg-violet-100 text-violet-700 dark:bg-violet-950/50 dark:text-violet-300', glyph: '¶' },
};
const DEFAULT_META = { label: 'Other', badge: 'bg-muted text-muted-foreground' };

// Mirrors the backend handle grammar: a handle char run ending at the caret, preceded by a trigger
// ('@' = everything, '#' = issues-only fast path), which itself must not follow a word char or
// another trigger (so emails like a@b.com don't fire). Returns the trigger so refresh can scope.
const HANDLE_CHAR = /[A-Za-z0-9._-]/;
const TRIGGERS = new Set(['@', '#']);

function activeTrigger(value: string, caret: number): { start: number; query: string; sigil: string } | null {
  let i = caret - 1;
  while (i >= 0 && HANDLE_CHAR.test(value[i])) i--;
  if (i < 0 || !TRIGGERS.has(value[i])) return null;
  const before = i === 0 ? '' : value[i - 1];
  if (before && (/\w/.test(before) || TRIGGERS.has(before))) return null;
  return { start: i, query: value.slice(i + 1, caret), sigil: value[i] };
}

type Props = Omit<React.ComponentProps<'textarea'>, 'onChange'> & {
  owner?: string;
  repo?: string;
  // Repo-less workspace spec: typeahead comes from /workspaces/{slug}/mentions/suggest (people only).
  slug?: string;
  value: string;
  // Matches the existing call sites' `onChange={(e) => setX(e.target.value)}`.
  onChange: (e: { target: { value: string } }) => void;
};

export function MentionTextarea({ owner, repo, slug, value, onChange, onKeyDown, ...rest }: Props) {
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
    const m = activeTrigger(val, caret);
    if (!m) { close(); return; }
    startRef.current = m.start;
    const id = ++reqId.current;
    // '#' scopes to issues (the fast path); '@' searches everything.
    const typesParam = m.sigil === '#' ? '&types=issue' : '';
    // Repo-less workspace spec → the workspace people typeahead (no repo issues/docs to reference).
    const url = slug && (!owner || !repo)
      ? `/workspaces/${slug}/mentions/suggest?q=${encodeURIComponent(m.query)}`
      : `/repos/${owner}/${repo}/mentions/suggest?q=${encodeURIComponent(m.query)}${typesParam}`;
    apiFetch<{ items: RefItem[] }>(url)
      .then((res) => {
        if (id !== reqId.current) return; // stale response
        const list = res.items || [];
        setItems(list);
        setActive(0);
        setOpen(list.length > 0);
      })
      .catch(() => { if (id === reqId.current) close(); });
  }, [owner, repo, slug, close]);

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
        <div className="absolute left-0 top-full z-50 mt-1 max-h-64 w-80 overflow-y-auto rounded-md border bg-popover py-1 shadow-md">
          {items.map((it, i) => {
            const meta = TYPE_META[it.type] ?? DEFAULT_META;
            // Group header when the type changes (items arrive grouped: people → issues → docs).
            const showHeader = i === 0 || items[i - 1].type !== it.type;
            const glyph = meta.glyph ?? it.label.charAt(0);
            return (
              <div key={`${it.type}:${it.label}:${i}`}>
                {showHeader && (
                  <div className="px-3 pb-0.5 pt-1.5 text-[10px] font-semibold uppercase tracking-wide text-muted-foreground">
                    {meta.label}
                  </div>
                )}
                <button
                  type="button"
                  onMouseDown={(e) => { e.preventDefault(); insert(it); }}
                  onMouseEnter={() => setActive(i)}
                  className={cn(
                    'flex w-full items-center gap-2 px-3 py-1.5 text-left text-sm',
                    i === active ? 'bg-accent' : 'hover:bg-accent/50',
                  )}
                >
                  <span className={cn('flex h-5 w-5 shrink-0 items-center justify-center rounded-full text-[10px] font-medium uppercase', meta.badge)}>
                    {glyph}
                  </span>
                  <span className="truncate">{it.type === 'user' ? `@${it.label}` : it.label}</span>
                  {it.sublabel && <span className="ml-auto shrink-0 text-[10px] text-muted-foreground">{it.sublabel}</span>}
                </button>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
