'use client';

import { useEffect, useMemo, useRef, useState } from 'react';
import { apiFetch } from '@/lib/use-api';
import { Input } from '@/components/ui/input';

// Typeahead over a workspace's members for the share/grant dialogs (atlas #437). Suggests members
// as you type but stays a free-text field — you can still type any username/email (e.g. to invite
// someone who isn't a member yet). Keyboard: ↑/↓ to move, Enter to pick the highlighted suggestion
// (or, with none highlighted, submit via `onEnter`), Esc to dismiss.

type Member = { username: string; email?: string | null; role?: string };

export function MemberCombobox({
  slug, value, onChange, onEnter, id, placeholder = 'username or email',
}: {
  slug: string; value: string; onChange: (v: string) => void; onEnter?: () => void;
  id?: string; placeholder?: string;
}) {
  const [members, setMembers] = useState<Member[]>([]);
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(0);

  useEffect(() => {
    let cancelled = false;
    apiFetch<Member[]>(`/workspaces/${slug}/members`)
      .then((m) => { if (!cancelled) setMembers(Array.isArray(m) ? m : []); })
      .catch(() => { if (!cancelled) setMembers([]); });
    return () => { cancelled = true; };
  }, [slug]);

  const q = value.trim().toLowerCase();
  const suggestions = useMemo(() => {
    return members
      .filter((m) => !q || m.username.toLowerCase().includes(q) || (m.email || '').toLowerCase().includes(q))
      .filter((m) => m.username.toLowerCase() !== q) // already fully typed → nothing to suggest
      .slice(0, 8);
  }, [members, q]);

  const choose = (m: Member) => { onChange(m.username); setOpen(false); };

  return (
    <div className="relative">
      <Input
        id={id}
        value={value}
        placeholder={placeholder}
        autoComplete="off"
        onChange={(e) => { onChange(e.target.value); setOpen(true); setActive(0); }}
        onFocus={() => setOpen(true)}
        onBlur={() => setTimeout(() => setOpen(false), 120)}
        onKeyDown={(e) => {
          if (open && suggestions.length) {
            if (e.key === 'ArrowDown') { e.preventDefault(); setActive((a) => Math.min(a + 1, suggestions.length - 1)); return; }
            if (e.key === 'ArrowUp') { e.preventDefault(); setActive((a) => Math.max(a - 1, 0)); return; }
            if (e.key === 'Enter' && suggestions[active]) { e.preventDefault(); choose(suggestions[active]); return; }
            if (e.key === 'Escape') { e.preventDefault(); setOpen(false); return; }
          }
          if (e.key === 'Enter') onEnter?.();
        }}
      />
      {open && suggestions.length > 0 && (
        <div className="absolute z-50 mt-1 max-h-56 w-full overflow-auto rounded-md border bg-popover p-1 shadow-md">
          {suggestions.map((m, i) => (
            <button
              key={m.username}
              type="button"
              onMouseDown={(e) => e.preventDefault()}   // keep focus so onClick fires before blur closes it
              onClick={() => choose(m)}
              onMouseEnter={() => setActive(i)}
              className={`flex w-full items-center gap-2 rounded px-2 py-1.5 text-left text-sm ${
                i === active ? 'bg-accent text-accent-foreground' : 'hover:bg-muted'
              }`}
            >
              <span className="truncate font-medium">{m.username}</span>
              {m.email && <span className="min-w-0 truncate text-xs text-muted-foreground">{m.email}</span>}
              {m.role && (
                <span className="ml-auto shrink-0 rounded bg-muted px-1.5 py-0.5 text-[10px] capitalize text-muted-foreground">
                  {m.role}
                </span>
              )}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}
