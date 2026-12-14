'use client';
/**
 * Subscribers — the right end of the issue's Activity header, like Linear: Subscribe / Unsubscribe for yourself,
 * and the subscribers' avatars, which open a searchable list of the repository's people to add or remove.
 * Subscribers get a notification for comments, status changes, assignee changes and other edits.
 * People are also subscribed automatically when they create, are assigned to, are @mentioned in or comment on
 * the issue (services/issue_subscribers.py).
 */
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { toast } from 'sonner';
import { Check, Search, Users } from 'lucide-react';
import { apiFetch } from '@/lib/use-api';
import { cn } from '@/lib/utils';
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover';

type Subscriber = {
  user_id: string; username: string | null; avatar_url: string | null;
  reason: string; added_by: string | null; created_at: string | null;
};
type Payload = { subscribers: Subscriber[]; subscribed: boolean };
type Member = { id: string; username: string; avatar_url: string | null; user_type?: string };

const REASON: Record<string, string> = {
  creator: 'Created the issue', assignee: 'Assigned', mention: 'Mentioned', commenter: 'Commented', manual: 'Subscribed',
};

// A steady colour per person, so the same person looks the same everywhere in the list.
const TONES = [
  'bg-sky-600', 'bg-violet-600', 'bg-emerald-600', 'bg-rose-600', 'bg-amber-600', 'bg-teal-600', 'bg-indigo-600', 'bg-pink-600',
];
const tone = (name: string) => TONES[[...name].reduce((a, c) => a + c.charCodeAt(0), 0) % TONES.length];

function Avatar({ name, className }: { name: string; className?: string }) {
  return (
    <span aria-hidden className={cn('grid h-6 w-6 shrink-0 place-items-center rounded-full text-[10px] font-semibold text-white', tone(name), className)}>
      {name.slice(0, 2).toUpperCase()}
    </span>
  );
}

export function IssueSubscribers({ owner, repo, issueNumber, me, refreshKey }: {
  owner: string; repo: string; issueNumber: number | string; me: string | null; refreshKey?: unknown;
}) {
  const base = `/repos/${owner}/${repo}/issues/${issueNumber}/subscribers`;
  const [data, setData] = useState<Payload | null>(null);
  const [members, setMembers] = useState<Member[] | null>(null);
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState('');
  const [busy, setBusy] = useState<string | null>(null);
  const inputRef = useRef<HTMLInputElement>(null);

  const load = useCallback(() => {
    apiFetch<Payload>(base).then(setData).catch(() => {});
  }, [base]);
  useEffect(() => { load(); }, [load, refreshKey]);
  useEffect(() => {
    if (!open || members) return;
    apiFetch<Member[]>(`/repos/${owner}/${repo}/members`)
      .then((m) => setMembers((m || []).filter((x) => x.user_type !== 'agent')))
      .catch(() => setMembers([]));
  }, [open, members, owner, repo]);

  const subs = data?.subscribers ?? [];
  const subIds = useMemo(() => new Set(subs.map((s) => s.user_id)), [subs]);
  const byId = useMemo(() => new Map(subs.map((s) => [s.user_id, s])), [subs]);

  // Everyone who can be subscribed: subscribers first, then the rest A–Z; filtered by the search.
  const people = useMemo(() => {
    const all = new Map<string, { id: string; username: string }>();
    for (const s of subs) if (s.username) all.set(s.user_id, { id: s.user_id, username: s.username });
    for (const m of members ?? []) all.set(m.id, { id: m.id, username: m.username });
    const q = query.trim().toLowerCase();
    return [...all.values()]
      .filter((p) => !q || p.username.toLowerCase().includes(q))
      .sort((a, b) => (Number(subIds.has(b.id)) - Number(subIds.has(a.id))) || a.username.localeCompare(b.username));
  }, [subs, members, query, subIds]);

  const change = async (fn: () => Promise<Payload>, key: string) => {
    setBusy(key);
    try {
      setData(await fn());
    } catch (e: any) {
      toast.error(e?.message || 'Could not change the subscribers');
    } finally {
      setBusy(null);
    }
  };
  const toggle = (id: string, username: string) => {
    const self = username === me;
    if (subIds.has(id)) {
      return change(() => apiFetch(`${base}/${self ? 'me' : id}`, { method: 'DELETE' }), id);
    }
    return change(() => apiFetch(base, { method: 'POST', body: JSON.stringify(self ? {} : { user_id: id }) }), id);
  };
  const toggleMe = () => change(
    () => (data?.subscribed
      ? apiFetch(`${base}/me`, { method: 'DELETE' })
      : apiFetch(base, { method: 'POST', body: JSON.stringify({}) })),
    'me',
  );

  const shown = subs.slice(0, 3);
  return (
    <div className="ml-auto flex items-center gap-2">
      <button
        type="button"
        onClick={toggleMe}
        disabled={!data || busy === 'me'}
        className="h-7 rounded-md px-2 text-[12.5px] font-medium text-muted-foreground outline-none transition-colors hover:bg-muted hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-50"
      >
        {data?.subscribed ? 'Unsubscribe' : 'Subscribe'}
      </button>
      <Popover open={open} onOpenChange={(o) => { setOpen(o); if (!o) setQuery(''); }}>
        <PopoverTrigger
          aria-label={`Subscribers: ${subs.length}. Add or remove subscribers`}
          title={subs.length ? `Subscribers: ${subs.map((s) => s.username).join(', ')}` : 'Add subscribers'}
          className="flex h-8 items-center gap-1 rounded-full px-1 outline-none transition-colors hover:bg-muted focus-visible:ring-2 focus-visible:ring-ring data-[state=open]:bg-muted"
        >
          {shown.length ? (
            <span className="flex -space-x-1.5">
              {shown.map((s) => <Avatar key={s.user_id} name={s.username || '?'} className="ring-2 ring-background" />)}
            </span>
          ) : (
            <span className="grid h-6 w-6 place-items-center rounded-full border border-dashed border-muted-foreground/50 text-muted-foreground">
              <Users aria-hidden className="h-3.5 w-3.5" />
            </span>
          )}
          {subs.length > 3 && <span className="pr-1 text-[11.5px] font-medium tabular-nums text-muted-foreground">+{subs.length - 3}</span>}
        </PopoverTrigger>
        <PopoverContent align="end" className="w-[300px] p-0" onOpenAutoFocus={(e) => { e.preventDefault(); inputRef.current?.focus(); }}>
          <div className="flex items-center gap-2 border-b px-3">
            <Search aria-hidden className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />
            <input
              ref={inputRef}
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              onKeyDown={(e) => { if (e.key === 'Enter' && people[0]) { e.preventDefault(); toggle(people[0].id, people[0].username); } }}
              placeholder="Add or remove subscribers…"
              aria-label="Search people"
              className="h-10 min-w-0 flex-1 bg-transparent text-[13px] outline-none placeholder:text-muted-foreground"
            />
          </div>
          <div role="listbox" aria-label="Subscribers" aria-multiselectable className="max-h-[280px] overflow-y-auto p-1">
            {members === null && !subs.length ? (
              <p className="px-3 py-4 text-center text-[12.5px] text-muted-foreground">Loading…</p>
            ) : people.length === 0 ? (
              <p className="px-3 py-4 text-center text-[12.5px] text-muted-foreground">No one matches</p>
            ) : people.map((p) => {
              const on = subIds.has(p.id);
              const s = byId.get(p.id);
              return (
                <button
                  key={p.id}
                  type="button"
                  role="option"
                  aria-selected={on}
                  disabled={busy === p.id}
                  onClick={() => toggle(p.id, p.username)}
                  className="flex w-full items-center gap-2.5 rounded-md px-2 py-1.5 text-left outline-none transition-colors hover:bg-muted focus-visible:bg-muted disabled:opacity-60"
                >
                  <span aria-hidden className={cn('grid h-4 w-4 shrink-0 place-items-center rounded border',
                    on ? 'border-primary bg-primary text-primary-foreground' : 'border-muted-foreground/40')}>
                    {on && <Check className="h-3 w-3" strokeWidth={3} />}
                  </span>
                  <Avatar name={p.username} />
                  <span className="min-w-0 flex-1">
                    <span className="block truncate text-[13px] font-medium">{p.username}{p.username === me && <span className="font-normal text-muted-foreground"> (you)</span>}</span>
                    {s && (
                      <span className="block truncate text-[11px] text-muted-foreground">
                        {s.reason === 'manual' && s.added_by && s.added_by !== s.username ? `Added by ${s.added_by}` : REASON[s.reason] ?? 'Subscribed'}
                      </span>
                    )}
                  </span>
                </button>
              );
            })}
          </div>
          <p className="border-t px-3 py-2 text-[11px] leading-snug text-muted-foreground">
            Subscribers are notified about comments, status changes, assignees and other edits.
          </p>
        </PopoverContent>
      </Popover>
    </div>
  );
}
