'use client';

/**
 * CommandPalette — ⌘K. Finds issues, runs actions and jumps to the main pages.
 *
 * Actions work on the project you are in (or were last in). Assign, status and priority apply to the
 * issue on screen, or the row or card under the pointer. Single keys open them directly:
 * C create · A assign · S status · P priority · / search.
 */

import { useEffect, useMemo, useRef, useState } from 'react';
import { useParams, usePathname, useRouter } from 'next/navigation';
import { toast } from 'sonner';
import {
  CircleDot, CornerDownLeft, FileText, FolderGit2, Inbox as InboxIcon, Plus, Search, Settings, SignalHigh, User,
  type LucideIcon,
} from 'lucide-react';
import { cn } from '@/lib/utils';
import { apiFetch } from '@/lib/use-api';
import { useCurrentUser } from '@/lib/use-current-user';
import { issueHref, issueKey, projectPath, useRepoIdentifier } from '@/lib/issue-key';
import {
  announceIssuesChanged, isTypingOrBusy, paletteTarget, requestNewIssue, SINGLE_KEYS, type PaletteTarget,
} from '@/lib/palette-bridge';

type Mode = 'root' | 'assign' | 'status' | 'priority';
interface Cmd { id: string; label: string; hint?: string; Icon: LucideIcon; keys?: string; run: () => void }
type Project = { owner: string; repo: string };

const LAST_PROJECT = 'settings.paletteLastProject';
const PAGES = [
  { label: 'Documents', hint: 'Open the library', href: '/documents', Icon: FileText },
  { label: 'Inbox', hint: 'Mentions & reviews', href: '/inbox', Icon: InboxIcon },
  { label: 'Repositories', hint: 'Issues, boards & releases', href: '/repositories', Icon: FolderGit2 },
  { label: 'Settings', hint: 'Preferences & workspace', href: '/settings', Icon: Settings },
];
const PRIORITIES = [['critical', 'Critical'], ['high', 'High'], ['normal', 'Normal'], ['low', 'Low']] as const;

export function CommandPalette({ open, onOpenChange }: { open: boolean; onOpenChange: (v: boolean) => void }) {
  const router = useRouter();
  const { user } = useCurrentUser();
  const params = useParams<{ owner?: string; repo?: string }>();
  const [last, setLast] = useState<Project | null>(null);
  const project = useMemo<Project | null>(
    () => (params?.owner && params?.repo ? { owner: decodeURIComponent(params.owner), repo: decodeURIComponent(params.repo) } : last),
    [params?.owner, params?.repo, last],
  );
  useEffect(() => {
    try {
      if (params?.owner && params?.repo) {
        window.localStorage.setItem(LAST_PROJECT, JSON.stringify({ owner: decodeURIComponent(params.owner), repo: decodeURIComponent(params.repo) }));
      }
      const saved = window.localStorage.getItem(LAST_PROJECT);
      if (saved) setLast(JSON.parse(saved));
    } catch { /* ignore */ }
  }, [params?.owner, params?.repo]);

  const [mode, setMode] = useState<Mode>('root');
  const [target, setTarget] = useState<PaletteTarget | null>(null);
  const [q, setQ] = useState('');
  const [i, setI] = useState(0);
  const [found, setFound] = useState<{ q: string; issues: { number: number; title: string; state: string }[] }>({ q: '', issues: [] });
  const [members, setMembers] = useState<{ id: string; username: string }[] | null>(null);
  const [statuses, setStatuses] = useState<{ key: string; label: string; hidden?: boolean }[] | null>(null);
  const inputRef = useRef<HTMLInputElement>(null);
  const listRef = useRef<HTMLDivElement>(null);
  const preset = useRef<{ mode: Mode; target: PaletteTarget } | null>(null);
  const ident = useRepoIdentifier(project?.owner, project?.repo);
  const targetIdent = useRepoIdentifier(target?.owner, target?.repo);

  // On opening, remember which issue was on screen or under the pointer (the pointer may move after).
  useEffect(() => {
    if (!open) return;
    const p = preset.current;
    preset.current = null;
    setMode(p?.mode ?? 'root');
    setTarget(p?.target ?? paletteTarget());
    setQ(''); setI(0); setMembers(null); setStatuses(null);
    setTimeout(() => inputRef.current?.focus(), 0);
  }, [open]);
  useEffect(() => { setI(0); }, [q, mode]);

  const newIssue = () => {
    if (!project) return;
    if (!requestNewIssue(project.owner, project.repo)) router.push(`${projectPath(project.owner, project.repo, '/issues')}?new=1`);
  };

  // Single keys work on a project's own pages only, and not where typing or drawing is the point.
  const pathname = usePathname() || '';
  const singleKeys = !!(params?.owner && params?.repo) && !/\/(docs|notes|builder|preview)(\/|$)/.test(pathname);

  // Single keys. Handled a tick later so a page's own handler (bulk bar, status card) wins.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (open || e.metaKey || e.ctrlKey || e.altKey || e.repeat || !singleKeys) return;
      const action = SINGLE_KEYS[e.key?.toLowerCase()];
      if (!action || isTypingOrBusy(e.target)) return;
      setTimeout(() => {
        if (e.defaultPrevented || document.querySelector('[role="dialog"], [role="menu"]')) return;
        if (action === 'search') { onOpenChange(true); return; }
        if (action === 'create') { newIssue(); return; }
        const t = paletteTarget();
        if (!t) return;
        preset.current = { mode: action, target: t };
        onOpenChange(true);
      }, 0);
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  });

  // Issue search, after a short pause in typing.
  const term = q.trim();
  useEffect(() => {
    if (!open || mode !== 'root' || !project || !term) return;
    let cancelled = false;
    const t = setTimeout(() => {
      apiFetch<{ issues: { number: number; title: string; state: string }[] }>(
        `/repos/${project.owner}/${project.repo}/issues?limit=8&search=${encodeURIComponent(term)}`)
        .then((r) => { if (!cancelled) setFound({ q: term, issues: r?.issues ?? [] }); })
        .catch(() => { if (!cancelled) setFound({ q: term, issues: [] }); });
    }, 180);
    return () => { cancelled = true; clearTimeout(t); };
  }, [open, mode, project, term]);

  useEffect(() => {
    if (!open || !target) return;
    const base = `/repos/${target.owner}/${target.repo}`;
    if (mode === 'assign') {
      apiFetch<{ id: string; username: string; user_type?: string | null }[]>(`${base}/members`)
        .then((m) => setMembers((m || []).filter((u) => u.user_type !== 'agent')))
        .catch(() => setMembers([]));
    }
    if (mode === 'status') {
      apiFetch<{ statuses: { key: string; label: string; hidden?: boolean }[] }>(`${base}/statuses`)
        .then((r) => setStatuses(r?.statuses ?? []))
        .catch(() => setStatuses([]));
    }
  }, [open, mode, target]);

  const key = target ? issueKey(targetIdent, target.number) : '';
  const close = () => onOpenChange(false);
  const change = async (body: Record<string, unknown>, done: string) => {
    if (!target) return;
    close();
    try {
      await apiFetch(`/repos/${target.owner}/${target.repo}/issues/${target.number}`, { method: 'PATCH', body: JSON.stringify(body) });
      announceIssuesChanged();
      toast.success(`${key} ${done}`);
    } catch (e: any) {
      toast.error(e?.message || `Could not change ${key}`);
    }
  };
  const pick = (m: Mode) => { setMode(m); setQ(''); inputRef.current?.focus(); };
  const matches = (...text: string[]) => !term || text.some((t) => t.toLowerCase().includes(term.toLowerCase()));

  let groups: { title: string; items: Cmd[] }[] = [];
  let loading = false;
  if (mode === 'root') {
    const actions: Cmd[] = [];
    if (project) actions.push({ id: 'new', label: 'Create issue', hint: project.repo, Icon: Plus, keys: 'C', run: () => { close(); newIssue(); } });
    if (target) {
      actions.push(
        { id: 'assign', label: `Assign ${key}…`, Icon: User, keys: 'A', run: () => pick('assign') },
        { id: 'status', label: `Set status of ${key}…`, Icon: CircleDot, keys: 'S', run: () => pick('status') },
        { id: 'priority', label: `Set priority of ${key}…`, Icon: SignalHigh, keys: 'P', run: () => pick('priority') },
      );
    }
    const issues: Cmd[] = term && project && found.q === term
      ? found.issues.map((x) => ({
          id: `issue-${x.number}`, label: x.title, hint: `${issueKey(ident, x.number)}${x.state === 'closed' ? ' · closed' : ''}`, Icon: CircleDot,
          run: () => { close(); router.push(issueHref(project.owner, project.repo, x.number, x.title)); },
        }))
      : [];
    loading = !!term && !!project && found.q !== term;
    groups = [
      { title: 'Issues', items: issues },
      { title: 'Actions', items: actions.filter((c) => matches(c.label)) },
      { title: 'Go to', items: PAGES.filter((c) => matches(c.label, c.hint)).map((c) => ({
        id: c.href, label: c.label, hint: c.hint, Icon: c.Icon, run: () => { close(); router.push(c.href); } })) },
    ];
  } else if (mode === 'assign') {
    loading = members === null;
    const list = [...(members ?? [])].sort((a, b) => Number(b.id === user?.id) - Number(a.id === user?.id));
    groups = [{ title: `Assign ${key}`, items: [
      ...list.filter((m) => matches(m.username)).map((m) => ({
        id: m.id, label: m.username, hint: m.id === user?.id ? 'you' : undefined, Icon: User,
        run: () => void change({ assignee_ids: [m.id] }, `assigned to ${m.username}`) })),
      ...(members && matches('Unassigned') ? [{ id: 'none', label: 'Unassigned', Icon: User, run: () => void change({ assignee_ids: [] }, 'unassigned') }] : []),
    ] }];
  } else if (mode === 'status') {
    loading = statuses === null;
    groups = [{ title: `Status of ${key}`, items: (statuses ?? []).filter((s) => !s.hidden && matches(s.label)).map((s) => ({
      id: s.key, label: s.label, Icon: CircleDot, run: () => void change({ status: s.key }, `moved to ${s.label}`) })) }];
  } else {
    groups = [{ title: `Priority of ${key}`, items: PRIORITIES.filter(([, l]) => matches(l)).map(([k, l]) => ({
      id: k, label: l, Icon: SignalHigh, run: () => void change({ priority: k }, `set to ${l} priority`) })) }];
  }
  const flat = groups.flatMap((g) => g.items);
  const active = Math.min(i, Math.max(flat.length - 1, 0));
  useEffect(() => {
    listRef.current?.querySelector('[data-active="true"]')?.scrollIntoView?.({ block: 'nearest' });
  }, [active, open]);

  if (!open) return null;

  const onKey = (e: React.KeyboardEvent) => {
    if (e.key === 'Escape') { e.preventDefault(); if (mode !== 'root') pick('root'); else close(); }
    else if (e.key === 'Backspace' && !q && mode !== 'root') { e.preventDefault(); pick('root'); }
    else if (e.key === 'ArrowDown') { e.preventDefault(); setI(Math.min(active + 1, flat.length - 1)); }
    else if (e.key === 'ArrowUp') { e.preventDefault(); setI(Math.max(active - 1, 0)); }
    else if (e.key === 'Enter') { e.preventDefault(); flat[active]?.run(); }
  };

  let index = -1;
  return (
    <div className="fixed inset-0 z-[100] flex items-start justify-center bg-black/30 p-4 pt-[14vh]" onClick={close}>
      <div
        role="dialog" aria-modal="true" aria-label="Command palette"
        className="w-full max-w-[560px] overflow-hidden rounded-2xl border border-border bg-popover text-popover-foreground shadow-2xl"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-center gap-2.5 border-b border-border px-4">
          <Search className="h-4 w-4 shrink-0 text-muted-foreground" />
          <input
            ref={inputRef}
            value={q}
            onChange={(e) => setQ(e.target.value)}
            onKeyDown={onKey}
            aria-label="Search or run a command"
            placeholder={mode === 'root' ? 'Search issues or type a command…' : 'Filter…'}
            className="h-12 flex-1 bg-transparent text-[15px] outline-none placeholder:text-muted-foreground"
          />
          <span className="kbd">Esc</span>
        </div>
        <div ref={listRef} className="max-h-[52vh] overflow-y-auto p-1.5">
          {loading && <p className="px-3 py-2 text-[12.5px] text-muted-foreground">Loading…</p>}
          {!loading && flat.length === 0 && <p className="px-3 py-8 text-center text-sm text-muted-foreground">No matches.</p>}
          {groups.filter((g) => g.items.length).map((g) => (
            <div key={g.title} role="group" aria-label={g.title}>
              <p className="px-3 pb-1 pt-2 text-[11px] font-semibold uppercase tracking-[0.06em] text-muted-foreground">{g.title}</p>
              {g.items.map((c) => {
                index += 1;
                const idx = index;
                const on = idx === active;
                return (
                  <button
                    key={c.id}
                    data-active={on}
                    onMouseMove={() => setI(idx)}
                    onClick={c.run}
                    className={cn('flex w-full items-center gap-3 rounded-[10px] px-3 py-2 text-left', on && 'bg-accent')}
                  >
                    <c.Icon className={cn('h-4 w-4 shrink-0', on ? 'text-primary' : 'text-muted-foreground')} />
                    <span className="min-w-0 flex-1 truncate text-[13.5px] font-medium">{c.label}</span>
                    {c.hint && <span className="shrink-0 text-[11.5px] text-muted-foreground">{c.hint}</span>}
                    {c.keys && <span className="kbd">{c.keys}</span>}
                    {on && <CornerDownLeft className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />}
                  </button>
                );
              })}
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
