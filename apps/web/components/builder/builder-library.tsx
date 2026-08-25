'use client';

/**
 * BuilderLibrary (atlas #604/#675) — the Builder's left rail of CHATS + DOCUMENTS, driven by a
 * Notion-style "view" menu: Filter (All · Chats · Documents), Group by (Type · Folder · Product · None),
 * Sort, Compact. Documents carry the PRODUCT they belong to, so you can group the rail by product.
 *
 * Chats + specs are passed in by the Builder (it already loads them). View state persists per-workspace.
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
  ArrowUpDown, Rows, Check, MoreHorizontal, Pencil, Trash2, Folder as FolderIcon, Link2, Sparkles,
  ListFilter, Boxes, Eye,
} from 'lucide-react';
import { WorkspaceSearchDialog } from './workspace-search-dialog';

type ProductRef = { id: string; name: string };
type SpecRow = { id: string; title: string; readiness?: string; category?: { name: string } | null; product?: ProductRef | null; scaffold_generated?: boolean; updated_at?: string | null };
type Session = { id: string; title: string | null; folder?: string | null; product?: ProductRef | null; updated_at?: string | null; last_message?: string | null };

type Kind = 'chat' | 'doc';
type Item = { kind: Kind; id: string; title: string; updated_at?: string | null; active: boolean; folder?: string | null; product?: ProductRef | null; hidden?: boolean };

type Filter = 'all' | Kind;
type GroupBy = 'type' | 'folder' | 'product' | 'none';
type Sort = 'updated' | 'name';
interface View { filter: Filter; groupBy: GroupBy; sort: Sort; compact: boolean; showHidden: boolean }
const DEFAULT_VIEW: View = { filter: 'all', groupBy: 'type', sort: 'updated', compact: false, showHidden: false };
const GROUP_BYS: GroupBy[] = ['type', 'folder', 'product', 'none'];

const GROUP_LABEL: Record<GroupBy, string> = { type: 'Type', folder: 'Folder', product: 'Product', none: 'None' };
const FILTER_LABEL: Record<Filter, string> = { all: 'All', chat: 'Chats', doc: 'Documents' };
const SORT_LABEL: Record<Sort, string> = { updated: 'Last updated', name: 'Name' };
const KIND_ICON: Record<Kind, typeof FileText> = { chat: MessageSquare, doc: FileText };
const NO_PRODUCT = 'No product';

export function BuilderLibrary({
  workspaceSlug, specs, sessions, activeSpecId, activeSessionId,
  onSelectSpec, onSelectChat, onNewChat,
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
  const [query, setQuery] = useState('');
  const [view, setView] = useState<View>(DEFAULT_VIEW);
  // Workspace-wide semantic search over spec CONTENT (distinct from the title filter above).
  const [searchOpen, setSearchOpen] = useState(false);

  // Persist the view per workspace.
  useEffect(() => {
    if (typeof window === 'undefined' || !workspaceSlug) return;
    try {
      const raw = localStorage.getItem(`builder.library.view.${workspaceSlug}`);
      if (raw) {
        const v: View = { ...DEFAULT_VIEW, ...JSON.parse(raw) };
        if (!GROUP_BYS.includes(v.groupBy)) v.groupBy = 'type';        // migrate old 'category' value
        if (!['all', 'chat', 'doc'].includes(v.filter)) v.filter = 'all';
        setView(v);
      } else setView(DEFAULT_VIEW);
    } catch { /* ignore */ }
  }, [workspaceSlug]);
  const setV = (patch: Partial<View>) => setView((v) => {
    const next = { ...v, ...patch };
    try { localStorage.setItem(`builder.library.view.${workspaceSlug}`, JSON.stringify(next)); } catch { /* ignore */ }
    return next;
  });

  const items = useMemo<Item[]>(() => {
    const chats: Item[] = sessions.map((s) => ({
      kind: 'chat', id: s.id, title: s.title || 'New chat', updated_at: s.updated_at,
      active: activeSessionId === s.id, folder: s.folder ?? null, product: s.product ?? null,
    }));
    const docs: Item[] = (specs || []).map((s) => ({
      kind: 'doc', id: s.id, title: s.title || 'Untitled', updated_at: s.updated_at,
      active: activeSpecId === s.id, folder: s.category?.name ?? null, product: s.product ?? null,
      hidden: !!s.scaffold_generated,   // product-scaffold docs (README/CLAUDE/AGENTS/…) — hidden unless "Show hidden"
    }));
    let all = [...chats, ...docs];
    if (!view.showHidden) all = all.filter((i) => !i.hidden);   // hide scaffold docs by default
    if (view.filter !== 'all') all = all.filter((i) => i.kind === view.filter);
    const q = query.trim().toLowerCase();
    if (q) all = all.filter((i) => i.title.toLowerCase().includes(q) || (i.product?.name || '').toLowerCase().includes(q));
    all.sort((a, b) => view.sort === 'name'
      ? a.title.localeCompare(b.title)
      : (new Date(b.updated_at || 0).getTime() - new Date(a.updated_at || 0).getTime()));
    return all;
  }, [sessions, specs, view.sort, view.filter, view.showHidden, query, activeSessionId, activeSpecId]);

  const groupName = (i: Item): string => {
    if (view.groupBy === 'product') return i.product?.name || NO_PRODUCT;
    if (view.groupBy === 'folder') return i.folder || (i.kind === 'chat' ? 'Chats' : 'Documents');
    if (view.groupBy === 'type') return i.kind === 'chat' ? 'Chats' : 'Documents';
    return '';
  };
  const groups = useMemo<{ name: string; items: Item[] }[]>(() => {
    if (view.groupBy === 'none') return [{ name: '', items }];
    const out: { name: string; items: Item[] }[] = [];
    for (const i of items) {
      const name = groupName(i);
      let g = out.find((x) => x.name === name);
      if (!g) { g = { name, items: [] }; out.push(g); }
      g.items.push(i);
    }
    return out;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [items, view.groupBy]);

  // Existing folder names across chats — the "Folder" submenu offers them for one-click filing.
  const folders = useMemo(
    () => (Array.from(new Set(sessions.map((s) => s.folder).filter(Boolean))) as string[]).sort(),
    [sessions],
  );

  const select = (i: Item) => { if (i.kind === 'chat') onSelectChat(i.id); else onSelectSpec(i.id); };

  const rowPad = view.compact ? 'py-1' : 'py-1.5';

  return (
    <aside className="panel hidden w-64 shrink-0 flex-col overflow-hidden md:flex">
      {/* Toolbar: search · view menu · new chat */}
      <div className="flex items-center gap-1 border-b px-2 py-1.5">
        <div className="relative flex-1">
          <Search className="pointer-events-none absolute left-2 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted-foreground" />
          <input
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Search chats & docs"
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
              <DropdownMenuSubTrigger className="gap-2"><ListFilter className="h-4 w-4" /> Filter
                <span className="ml-auto text-xs text-muted-foreground">{FILTER_LABEL[view.filter]}</span>
              </DropdownMenuSubTrigger>
              <DropdownMenuSubContent>
                {(['all', 'chat', 'doc'] as Filter[]).map((f) => (
                  <DropdownMenuItem key={f} onClick={() => setV({ filter: f })} className="gap-2">
                    {FILTER_LABEL[f]}{view.filter === f && <Check className="ml-auto h-3.5 w-3.5" />}
                  </DropdownMenuItem>
                ))}
              </DropdownMenuSubContent>
            </DropdownMenuSub>
            <DropdownMenuSub>
              <DropdownMenuSubTrigger className="gap-2"><Rows className="h-4 w-4" /> Group by
                <span className="ml-auto text-xs text-muted-foreground">{GROUP_LABEL[view.groupBy]}</span>
              </DropdownMenuSubTrigger>
              <DropdownMenuSubContent>
                {GROUP_BYS.map((g) => (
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
            <DropdownMenuItem onSelect={(e) => e.preventDefault()} onClick={() => setV({ showHidden: !view.showHidden })} className="gap-2">
              <Eye className="h-4 w-4" /> Show hidden
              <span className={`ml-auto inline-flex h-4 w-7 items-center rounded-full px-0.5 transition-colors ${view.showHidden ? 'bg-primary' : 'bg-muted'}`}>
                <span className={`h-3 w-3 rounded-full bg-white shadow transition-transform ${view.showHidden ? 'translate-x-3' : ''}`} />
              </span>
            </DropdownMenuItem>
          </DropdownMenuContent>
        </DropdownMenu>
        <Button size="icon" variant="ghost" className="h-7 w-7" onClick={() => setSearchOpen(true)}
          title="Search all specs (semantic)">
          <Sparkles className="h-4 w-4" />
        </Button>
        <Button size="icon" variant="ghost" className="h-7 w-7" onClick={onNewChat} title="New chat">
          <Plus className="h-4 w-4" />
        </Button>
      </div>
      {searchOpen && workspaceSlug && (
        <WorkspaceSearchDialog
          workspaceSlug={workspaceSlug}
          onClose={() => setSearchOpen(false)}
        />
      )}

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
                    <span className="min-w-0 flex-1 truncate">{i.title}</span>
                    {i.kind === 'doc' && i.product && view.groupBy !== 'product' && (
                      <span className="ml-auto inline-flex shrink-0 items-center gap-1 rounded bg-muted px-1.5 py-0.5 text-[10px] text-muted-foreground"
                        title={`Product: ${i.product.name}`}>
                        <Boxes className="h-3 w-3" /><span className="max-w-[84px] truncate">{i.product.name}</span>
                      </span>
                    )}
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
