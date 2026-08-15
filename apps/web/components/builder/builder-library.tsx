'use client';

/**
 * BuilderLibrary (atlas #604) — the Builder's unified left rail: Chats + Specs + Docs in one list,
 * driven by a Notion-style "view" menu (Filter · Group by · Sort · Compact). Additive P1 of the
 * consolidation (#603) that folds the standalone Documents surface into the Builder; the reader +
 * folder/upload parity (#605) and retiring Documents (#606) come next.
 *
 * Chats + specs are passed in by the Builder (it already loads them); documents are fetched here.
 * Specs ARE documents, so docs are de-duped against spec ids. Selecting an item is dispatched by kind.
 * View state persists per-workspace in localStorage.
 */

import { useEffect, useMemo, useState } from 'react';
import { apiFetch } from '@/lib/use-api';
import { toast } from 'sonner';
import { Button } from '@/components/ui/button';
import {
  DropdownMenu, DropdownMenuTrigger, DropdownMenuContent, DropdownMenuItem,
  DropdownMenuSub, DropdownMenuSubTrigger, DropdownMenuSubContent, DropdownMenuSeparator,
} from '@/components/ui/dropdown-menu';
import {
  SlidersHorizontal, Search, Plus, MessageSquare, FileText, ScrollText,
  ArrowUpDown, Filter as FilterIcon, Rows, Check, MoreHorizontal, Pencil, Trash2, Folder as FolderIcon, Link2,
} from 'lucide-react';

type SpecRow = { id: string; title: string; readiness?: string; category?: { name: string } | null; updated_at?: string | null };
type Session = { id: string; title: string | null; folder?: string | null; updated_at?: string | null; last_message?: string | null };
type Doc = { id: string; title: string; updated_at?: string | null; category?: { name: string } | string | null };

type Kind = 'chat' | 'spec' | 'doc';
// `kind` drives DISPLAY (icon + Type group + Filter); `source` drives the OPEN path — a workspace-level
// spec displays as a spec (kind='spec') but opens in place like a doc (source='doc'), since it isn't in
// the project-bound /builder/specs list that onSelectSpec/pickSpec needs owner/repo for.
type Item = { source: Kind; kind: Kind; id: string; title: string; updated_at?: string | null; group: string; active: boolean; folder?: string | null };

type Filter = 'all' | Kind;
type GroupBy = 'type' | 'category' | 'none';
type Sort = 'updated' | 'name';
interface View { filter: Filter; groupBy: GroupBy; sort: Sort; compact: boolean }
const DEFAULT_VIEW: View = { filter: 'all', groupBy: 'type', sort: 'updated', compact: false };

const KIND_LABEL: Record<Filter, string> = { all: 'All', chat: 'Chats', spec: 'Specs', doc: 'Docs' };
const GROUP_LABEL: Record<GroupBy, string> = { type: 'Type', category: 'Category', none: 'None' };
const SORT_LABEL: Record<Sort, string> = { updated: 'Last updated', name: 'Name' };
const KIND_ICON: Record<Kind, typeof FileText> = { chat: MessageSquare, spec: ScrollText, doc: FileText };

function catName(c: Doc['category']): string {
  if (!c) return 'Documents';
  return typeof c === 'string' ? c : (c.name || 'Documents');
}

export function BuilderLibrary({
  workspaceSlug, specs, sessions, activeSpecId, activeSessionId,
  onSelectSpec, onSelectChat, onSelectDoc, onNewChat,
  onRenameChat, onDeleteChat, onPromoteChat, onSetChatFolder, refreshTick,
}: {
  workspaceSlug: string;
  specs: SpecRow[];
  sessions: Session[];
  activeSpecId?: string | null;
  activeSessionId?: string | null;
  onSelectSpec: (id: string) => void;
  onSelectChat: (id: string) => void;
  onSelectDoc: (id: string) => void;
  onNewChat: () => void;
  onRenameChat?: (id: string, current: string | null) => void;
  onDeleteChat?: (id: string) => void;
  onPromoteChat?: (id: string) => void;
  onSetChatFolder?: (id: string, folder: string | null) => void;
  refreshTick?: number;
}) {
  const [docs, setDocs] = useState<Doc[]>([]);
  // Workspace-level specs (repo-less docs) per the app's own definition — GET /workspaces/{slug}/specs.
  const [wsSpecs, setWsSpecs] = useState<{ id: string; title: string; updated_at?: string | null }[]>([]);
  const [query, setQuery] = useState('');
  const [view, setView] = useState<View>(DEFAULT_VIEW);

  // Persist the view per workspace.
  useEffect(() => {
    if (typeof window === 'undefined' || !workspaceSlug) return;
    try {
      const raw = localStorage.getItem(`builder.library.view.${workspaceSlug}`);
      if (raw) setView({ ...DEFAULT_VIEW, ...JSON.parse(raw) });
      else setView(DEFAULT_VIEW);
    } catch { /* ignore */ }
  }, [workspaceSlug]);
  const setV = (patch: Partial<View>) => setView((v) => {
    const next = { ...v, ...patch };
    try { localStorage.setItem(`builder.library.view.${workspaceSlug}`, JSON.stringify(next)); } catch { /* ignore */ }
    return next;
  });

  // Fetch workspace documents + the authoritative workspace-spec list (repo-less docs). Specs are
  // documents too, so docs get de-duped against both spec sets below.
  useEffect(() => {
    if (!workspaceSlug) { setDocs([]); setWsSpecs([]); return; }
    let cancelled = false;
    apiFetch<{ documents?: Doc[] }>(`/workspaces/${workspaceSlug}/documents`)
      .then((r) => { if (!cancelled) setDocs(Array.isArray(r?.documents) ? r.documents : []); })
      .catch(() => { if (!cancelled) setDocs([]); });
    apiFetch<{ id: string; title: string; updated_at?: string | null }[]>(`/workspaces/${workspaceSlug}/specs`)
      .then((r) => { if (!cancelled) setWsSpecs(Array.isArray(r) ? r : []); })
      .catch(() => { if (!cancelled) setWsSpecs([]); });
    return () => { cancelled = true; };
  }, [workspaceSlug, refreshTick]);

  const items = useMemo<Item[]>(() => {
    const specIds = new Set<string>([...specs.map((s) => s.id), ...wsSpecs.map((s) => s.id)]);
    const chatItems: Item[] = sessions.map((s) => ({
      source: 'chat', kind: 'chat', id: s.id, title: s.title || 'New chat', updated_at: s.updated_at,
      // A chat's group IS its folder (a flat named bucket) — ungrouped chats fall under "Chats".
      group: s.folder || 'Chats', active: activeSessionId === s.id, folder: s.folder ?? null,
    }));
    // Project-bound specs (/builder/specs) open via pickSpec (they carry owner/repo).
    const projSpecItems: Item[] = specs.map((s) => ({
      source: 'spec', kind: 'spec', id: s.id, title: s.title || 'Untitled', updated_at: s.updated_at,
      group: s.category?.name || 'Specs', active: activeSpecId === s.id,
    }));
    // Workspace-level specs display as specs but open in place (repo-less → source='doc').
    const wsSpecItems: Item[] = wsSpecs.map((s) => ({
      source: 'doc', kind: 'spec', id: s.id, title: s.title || 'Untitled', updated_at: s.updated_at,
      group: 'Specs', active: activeSpecId === s.id,
    }));
    const docItems: Item[] = docs
      .filter((d) => !specIds.has(d.id))   // a spec is a document — don't list it twice
      .map((d) => ({
        source: 'doc', kind: 'doc', id: d.id, title: d.title || 'Untitled', updated_at: d.updated_at,
        group: catName(d.category), active: activeSpecId === d.id,   // activeSpecId is the active doc id
      }));
    let all = [...chatItems, ...projSpecItems, ...wsSpecItems, ...docItems];
    if (view.filter !== 'all') all = all.filter((i) => i.kind === view.filter);
    const q = query.trim().toLowerCase();
    if (q) all = all.filter((i) => i.title.toLowerCase().includes(q));
    all.sort((a, b) => view.sort === 'name'
      ? a.title.localeCompare(b.title)
      : (new Date(b.updated_at || 0).getTime() - new Date(a.updated_at || 0).getTime()));
    return all;
  }, [sessions, specs, wsSpecs, docs, view.filter, view.sort, query, activeSessionId, activeSpecId]);

  // Group for rendering.
  const groups = useMemo<{ name: string; items: Item[] }[]>(() => {
    if (view.groupBy === 'none') return [{ name: '', items }];
    // 'type' view: chats group by their FOLDER (i.group = folder|'Chats'), specs/docs by kind — so
    // folders read as sections in the rail. 'category' view groups everything by i.group.
    const by = (i: Item) => view.groupBy === 'category'
      ? i.group
      : (i.kind === 'chat' ? i.group : KIND_LABEL[i.kind]);
    const out: { name: string; items: Item[] }[] = [];
    for (const i of items) {
      const name = by(i);
      let g = out.find((x) => x.name === name);
      if (!g) { g = { name, items: [] }; out.push(g); }
      g.items.push(i);
    }
    return out;
  }, [items, view.groupBy]);

  // Existing folder names across chats — the "Folder" submenu offers them for one-click filing.
  const folders = useMemo(
    () => (Array.from(new Set(sessions.map((s) => s.folder).filter(Boolean))) as string[]).sort(),
    [sessions],
  );

  const select = (i: Item) =>
    i.source === 'chat' ? onSelectChat(i.id) : i.source === 'spec' ? onSelectSpec(i.id) : onSelectDoc(i.id);

  const rowPad = view.compact ? 'py-1' : 'py-1.5';

  return (
    <aside className="hidden w-64 shrink-0 flex-col overflow-hidden border-r md:flex">
      {/* Toolbar: search · view menu · new chat */}
      <div className="flex items-center gap-1 border-b px-2 py-1.5">
        <div className="relative flex-1">
          <Search className="pointer-events-none absolute left-2 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted-foreground" />
          <input
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Search library"
            className="w-full rounded-md border bg-transparent py-1 pl-7 pr-2 text-xs outline-none focus:ring-1 focus:ring-ring"
          />
        </div>
        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <Button size="icon" variant="ghost" className="h-7 w-7" title="View options">
              <SlidersHorizontal className="h-4 w-4" />
            </Button>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="end" className="w-56">
            <DropdownMenuSub>
              <DropdownMenuSubTrigger className="gap-2"><FilterIcon className="h-4 w-4" /> Filter
                <span className="ml-auto text-xs text-muted-foreground">{KIND_LABEL[view.filter]}</span>
              </DropdownMenuSubTrigger>
              <DropdownMenuSubContent>
                {(['all', 'chat', 'spec', 'doc'] as Filter[]).map((f) => (
                  <DropdownMenuItem key={f} onClick={() => setV({ filter: f })} className="gap-2">
                    {KIND_LABEL[f]}{view.filter === f && <Check className="ml-auto h-3.5 w-3.5" />}
                  </DropdownMenuItem>
                ))}
              </DropdownMenuSubContent>
            </DropdownMenuSub>
            <DropdownMenuSub>
              <DropdownMenuSubTrigger className="gap-2"><Rows className="h-4 w-4" /> Group by
                <span className="ml-auto text-xs text-muted-foreground">{GROUP_LABEL[view.groupBy]}</span>
              </DropdownMenuSubTrigger>
              <DropdownMenuSubContent>
                {(['type', 'category', 'none'] as GroupBy[]).map((g) => (
                  <DropdownMenuItem key={g} onClick={() => setV({ groupBy: g })} className="gap-2">
                    {GROUP_LABEL[g]}{view.groupBy === g && <Check className="ml-auto h-3.5 w-3.5" />}
                  </DropdownMenuItem>
                ))}
              </DropdownMenuSubContent>
            </DropdownMenuSub>
            <DropdownMenuSub>
              <DropdownMenuSubTrigger className="gap-2"><ArrowUpDown className="h-4 w-4" /> Sort
                <span className="ml-auto text-xs text-muted-foreground">{SORT_LABEL[view.sort]}</span>
              </DropdownMenuSubTrigger>
              <DropdownMenuSubContent>
                {(['updated', 'name'] as Sort[]).map((s) => (
                  <DropdownMenuItem key={s} onClick={() => setV({ sort: s })} className="gap-2">
                    {SORT_LABEL[s]}{view.sort === s && <Check className="ml-auto h-3.5 w-3.5" />}
                  </DropdownMenuItem>
                ))}
              </DropdownMenuSubContent>
            </DropdownMenuSub>
            <DropdownMenuSeparator />
            <DropdownMenuItem onSelect={(e) => e.preventDefault()} onClick={() => setV({ compact: !view.compact })} className="gap-2">
              <Rows className="h-4 w-4" /> Compact view
              <span className={`ml-auto inline-flex h-4 w-7 items-center rounded-full px-0.5 transition-colors ${view.compact ? 'bg-primary' : 'bg-muted'}`}>
                <span className={`h-3 w-3 rounded-full bg-white shadow transition-transform ${view.compact ? 'translate-x-3' : ''}`} />
              </span>
            </DropdownMenuItem>
          </DropdownMenuContent>
        </DropdownMenu>
        <Button size="icon" variant="ghost" className="h-7 w-7" onClick={onNewChat} title="New chat">
          <Plus className="h-4 w-4" />
        </Button>
      </div>

      {/* List */}
      <div className="min-h-0 flex-1 overflow-y-auto py-1">
        {items.length === 0 ? (
          <p className="px-3 py-6 text-center text-xs text-muted-foreground">Nothing here yet.</p>
        ) : (
          groups.map((g) => (
            <div key={g.name || '_'} className="mb-1">
              {g.name && (
                <div className="px-3 pb-0.5 pt-2 text-[10px] font-medium uppercase tracking-wide text-muted-foreground">{g.name}</div>
              )}
              {g.items.map((i) => {
                const Icon = KIND_ICON[i.kind];
                return (
                  <div key={`${i.kind}:${i.id}`}
                    className={`group mx-1 flex items-center gap-2 rounded-md px-2 ${rowPad} text-sm cursor-pointer ${
                      i.active ? 'bg-[hsl(var(--copper-soft))] text-[hsl(var(--copper))]' : 'hover:bg-accent'}`}
                    onClick={() => select(i)}>
                    <Icon className={`h-3.5 w-3.5 shrink-0 ${i.active ? 'text-[hsl(var(--copper))]' : 'text-muted-foreground'}`} />
                    <span className="truncate">{i.title}</span>
                    {i.kind === 'chat' && (onRenameChat || onDeleteChat || onPromoteChat || onSetChatFolder) && (
                      <DropdownMenu>
                        <DropdownMenuTrigger asChild onClick={(e) => e.stopPropagation()}>
                          <button className="ml-auto opacity-0 group-hover:opacity-100" aria-label="Chat actions">
                            <MoreHorizontal className="h-3.5 w-3.5" />
                          </button>
                        </DropdownMenuTrigger>
                        <DropdownMenuContent align="end" onClick={(e) => e.stopPropagation()} className="w-52">
                          {onSetChatFolder && (
                            <>
                              <DropdownMenuSub>
                                <DropdownMenuSubTrigger className="gap-2"><FolderIcon className="h-4 w-4" /> Folder</DropdownMenuSubTrigger>
                                <DropdownMenuSubContent>
                                  {folders.map((f) => (
                                    <DropdownMenuItem key={f} onClick={() => onSetChatFolder(i.id, f)} className="gap-2">
                                      <FolderIcon className="h-4 w-4" /> <span className="truncate">{f}</span>
                                      {i.folder === f && <Check className="ml-auto h-3.5 w-3.5" />}
                                    </DropdownMenuItem>
                                  ))}
                                  <DropdownMenuItem
                                    onClick={() => { const name = window.prompt('New folder name')?.trim(); if (name) onSetChatFolder(i.id, name); }}
                                    className="gap-2">
                                    <Plus className="h-4 w-4" /> New folder
                                  </DropdownMenuItem>
                                  {i.folder && (
                                    <>
                                      <DropdownMenuSeparator />
                                      <DropdownMenuItem onClick={() => onSetChatFolder(i.id, null)} className="gap-2">
                                        Remove from folder
                                      </DropdownMenuItem>
                                    </>
                                  )}
                                </DropdownMenuSubContent>
                              </DropdownMenuSub>
                              <DropdownMenuSeparator />
                            </>
                          )}
                          {onPromoteChat && (
                            <DropdownMenuItem onClick={() => onPromoteChat(i.id)} className="gap-2">
                              <ScrollText className="h-4 w-4" /> Turn into spec
                            </DropdownMenuItem>
                          )}
                          {onRenameChat && (
                            <DropdownMenuItem onClick={() => onRenameChat(i.id, i.title)} className="gap-2">
                              <Pencil className="h-4 w-4" /> Rename
                            </DropdownMenuItem>
                          )}
                          <DropdownMenuItem
                            onClick={() => {
                              const url = `${window.location.origin}/builder?chat=${i.id}`;
                              navigator.clipboard?.writeText(url)
                                .then(() => toast.success('Session link copied'))
                                .catch(() => toast.error('Could not copy the link'));
                            }}
                            className="gap-2">
                            <Link2 className="h-4 w-4" /> Copy session link
                          </DropdownMenuItem>
                          {onDeleteChat && (
                            <DropdownMenuItem onClick={() => onDeleteChat(i.id)} className="gap-2 text-destructive focus:text-destructive">
                              <Trash2 className="h-4 w-4" /> Delete
                            </DropdownMenuItem>
                          )}
                        </DropdownMenuContent>
                      </DropdownMenu>
                    )}
                  </div>
                );
              })}
            </div>
          ))
        )}
      </div>
    </aside>
  );
}
