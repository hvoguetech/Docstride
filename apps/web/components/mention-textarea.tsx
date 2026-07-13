'use client';

import { useCallback, useEffect, useRef, useState } from 'react';
import { Textarea } from '@/components/ui/textarea';
import { apiFetch } from '@/lib/use-api';
import { cn } from '@/lib/utils';

// Drop-in replacement for <Textarea> that adds @mention autocomplete (atlas #150). Typing
// "@" opens a dropdown of the repo's workspace members (from /mentions/suggest); picking one
// inserts "@username ". The notify pipeline already turns those handles into inbox mentions
// on save (#149/#154) — this is just the discovery/typeahead layer.

type MUser = { username: string; avatar_url?: string | null; user_type?: string | null };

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
  const [items, setItems] = useState<MUser[]>([]);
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
    apiFetch<{ users: MUser[] }>(
      `/repos/${owner}/${repo}/mentions/suggest?q=${encodeURIComponent(m.query)}`,
    )
      .then((res) => {
        if (id !== reqId.current) return; // stale response
        const users = res.users || [];
        setItems(users);
        setActive(0);
        setOpen(users.length > 0);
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

  const insert = (u: MUser) => {
    const el = ref.current;
    const start = startRef.current;
    if (!el || start < 0) return;
    const caret = el.selectionStart ?? value.length;
    const newVal = value.slice(0, start) + '@' + u.username + ' ' + value.slice(caret);
    pendingCaret.current = start + u.username.length + 2; // just past "@username "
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
        <div className="absolute left-0 top-full z-50 mt-1 max-h-56 w-64 overflow-y-auto rounded-md border bg-popover shadow-md">
          {items.map((u, i) => (
            <button
              type="button"
              key={u.username}
              onMouseDown={(e) => { e.preventDefault(); insert(u); }}
              onMouseEnter={() => setActive(i)}
              className={cn(
                'flex w-full items-center gap-2 px-3 py-1.5 text-left text-sm',
                i === active ? 'bg-accent' : 'hover:bg-accent/50',
              )}
            >
              <span className="flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-muted text-[10px] font-medium uppercase">
                {u.username.charAt(0)}
              </span>
              <span className="truncate">@{u.username}</span>
              {u.user_type === 'agent' && (
                <span className="ml-auto text-[10px] text-muted-foreground">agent</span>
              )}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}
