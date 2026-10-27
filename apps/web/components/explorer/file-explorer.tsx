'use client';

/**
 * <FileExplorer> — an editor-style file tree panel (project name with the header icons under it, a
 * "FILES" section, folders that expand in place, items that open). Data-driven: pass ExplorerNode[] built
 * from any source (project specs + files, workspace documents…).
 *
 * Accessibility: a nested list of buttons (folders carry aria-expanded, the open item
 * aria-current), with editor-style keys on top of Tab — ↑/↓ move between rows, Home/End jump,
 * → opens a folder (or steps into it), ← closes it (or steps out to its folder), F2 renames,
 * Delete deletes. Every row and its ⋯ menu are at least 24px tall (WCAG 2.5.8).
 */

import { useRef, useState, type KeyboardEvent, type ReactNode } from 'react';
import { ChevronRight, Folder, FolderOpen, MoreHorizontal, Pencil, Trash2 } from 'lucide-react';
import { cn } from '@/lib/utils';
import { IconTooltip } from '@/components/ui/icon-tooltip';
import { Button } from '@/components/ui/button';
import {
  DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuSeparator, DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu';
import { RenameInput } from './rename-input';

export interface ExplorerNode {
  id: string;
  name: string;
  /** Folders expand / collapse; items open (onOpen). */
  type: 'folder' | 'item';
  /** Icon for items (folders get a folder icon). */
  icon?: ReactNode;
  children?: ExplorerNode[];
}

/** Square icon button for the explorer header, with a tooltip. */
export function ExplorerIconButton({
  label,
  onClick,
  active,
  disabled,
  children,
}: {
  label: string;
  onClick?: () => void;
  active?: boolean;
  disabled?: boolean;
  children: ReactNode;
}) {
  return (
    <IconTooltip label={label}>
      <Button
        variant="ghost"
        size="sm"
        className={cn('h-7 w-7 p-0 text-muted-foreground hover:text-foreground', active && 'bg-muted text-foreground')}
        onClick={onClick}
        disabled={disabled}
        aria-label={label}
        aria-pressed={active}
      >
        {children}
      </Button>
    </IconTooltip>
  );
}

export function FileExplorer({
  title,
  subtitle,
  actions,
  toolbar,
  sectionLabel = 'Files',
  nodes,
  expanded,
  onToggle,
  activeId,
  onOpen,
  loading,
  emptyText = 'Nothing here yet.',
  onRename,
  onDelete,
}: {
  title: ReactNode;
  subtitle?: ReactNode;
  /** Header icons in a row under the title (new, refresh, search, filter…). */
  actions?: ReactNode;
  /** Extra row under the header (e.g. the search box while searching). */
  toolbar?: ReactNode;
  sectionLabel?: string;
  nodes: ExplorerNode[];
  expanded: Set<string>;
  onToggle: (folderId: string) => void;
  activeId?: string | null;
  onOpen: (node: ExplorerNode) => void;
  loading?: boolean;
  emptyText?: string;
  /** Turns on Rename for files and folders (row ⋯ menu, right-click, F2). Throw to keep editing. */
  onRename?: (node: ExplorerNode, name: string) => Promise<void>;
  /** Turns on Delete in the same menu (and the Delete key); the caller confirms and deletes. */
  onDelete?: (node: ExplorerNode) => void;
}) {
  const hasMenu = !!(onRename || onDelete);
  const [renamingId, setRenamingId] = useState<string | null>(null);
  const [menuFor, setMenuFor] = useState<string | null>(null);

  // ↑/↓/Home/End/←/→ between the visible rows (document order = visible order).
  const listRef = useRef<HTMLDivElement>(null);
  const onListKeyDown = (e: KeyboardEvent<HTMLDivElement>) => {
    const el = e.target as HTMLElement;
    if (!el.dataset.row) return; // typing in the rename box etc.
    const rows = Array.from(listRef.current?.querySelectorAll<HTMLElement>('[data-row]') ?? []);
    const i = rows.indexOf(el);
    const focusAt = (j: number) => { const r = rows[Math.max(0, Math.min(rows.length - 1, j))]; r?.focus(); };
    switch (e.key) {
      case 'ArrowDown': e.preventDefault(); focusAt(i + 1); break;
      case 'ArrowUp': e.preventDefault(); focusAt(i - 1); break;
      case 'Home': e.preventDefault(); focusAt(0); break;
      case 'End': e.preventDefault(); focusAt(rows.length - 1); break;
      case 'ArrowRight':
        if (el.dataset.folder) {
          e.preventDefault();
          if (el.dataset.open) focusAt(i + 1); else onToggle(el.dataset.row);
        }
        break;
      case 'ArrowLeft': {
        e.preventDefault();
        if (el.dataset.folder && el.dataset.open) onToggle(el.dataset.row);
        else if (el.dataset.parent) rows.find((r) => r.dataset.row === el.dataset.parent)?.focus();
        break;
      }
    }
  };

  const renderNode = (node: ExplorerNode, depth: number, parentId?: string): ReactNode => {
    const isFolder = node.type === 'folder';
    const open = isFolder && expanded.has(node.id);
    const active = !isFolder && node.id === activeId;
    const renaming = renamingId === node.id;
    const lead = (
      <>
        {isFolder ? (
          <ChevronRight aria-hidden className={cn('h-3.5 w-3.5 shrink-0 text-muted-foreground transition-transform duration-150 motion-reduce:transition-none', open && 'rotate-90')} />
        ) : (
          <span className="w-3.5 shrink-0" />
        )}
        {isFolder ? (
          open
            ? <FolderOpen aria-hidden className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />
            : <Folder aria-hidden className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />
        ) : (
          node.icon
        )}
      </>
    );
    return (
      <li key={node.id}>
        <div
          className="group relative"
          // Right-click opens the row's menu (Rename).
          onContextMenu={hasMenu && !renaming ? (e) => { e.preventDefault(); setMenuFor(node.id); } : undefined}
        >
          {renaming && onRename ? (
            <div style={{ paddingLeft: 8 + depth * 14 }} className="flex h-[30px] items-center gap-1.5 rounded-lg bg-muted pr-1 text-[12.5px]">
              {lead}
              <RenameInput
                value={node.name}
                onSubmit={async (name) => { await onRename(node, name); setRenamingId(null); }}
                onCancel={() => setRenamingId(null)}
              />
            </div>
          ) : (
            <button
              type="button"
              data-row={node.id}
              data-folder={isFolder ? '1' : undefined}
              data-open={open ? '1' : undefined}
              data-parent={parentId}
              aria-expanded={isFolder ? open : undefined}
              aria-current={active ? 'true' : undefined}
              aria-keyshortcuts={hasMenu ? [onRename && 'F2', onDelete && 'Delete'].filter(Boolean).join(' ') : undefined}
              onClick={() => (isFolder ? onToggle(node.id) : onOpen(node))}
              onKeyDown={hasMenu ? (e) => {
                if (e.key === 'F2' && onRename) { e.preventDefault(); setRenamingId(node.id); }
                else if (e.key === 'Delete' && onDelete) { e.preventDefault(); onDelete(node); }
              } : undefined}
              style={{ paddingLeft: 8 + depth * 14 }}
              className={cn(
                'relative flex h-[30px] w-full items-center gap-2 rounded-lg text-left text-[12.5px] outline-none transition-colors duration-100 focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring motion-reduce:transition-none',
                hasMenu ? 'pr-8' : 'pr-2',
                // The open item: accent tint + a bar on the left (not colour alone).
                active
                  ? 'bg-accent font-semibold text-accent-foreground before:absolute before:inset-y-[7px] before:left-0 before:w-[3px] before:rounded-full before:bg-primary'
                  : 'text-foreground hover:bg-muted',
              )}
              title={node.name}
            >
              {lead}
              <span className="truncate">{node.name}</span>
            </button>
          )}
          {hasMenu && !renaming && (
            <DropdownMenu open={menuFor === node.id} onOpenChange={(o) => setMenuFor(o ? node.id : null)}>
              <DropdownMenuTrigger asChild>
                <button
                  type="button"
                  aria-label={`More actions for ${node.name}`}
                  className={cn(
                    'absolute right-0.5 top-1/2 grid h-6 w-6 -translate-y-1/2 place-items-center rounded text-muted-foreground outline-none hover:bg-background hover:text-foreground focus-visible:opacity-100 focus-visible:ring-2 focus-visible:ring-ring',
                    menuFor === node.id ? 'opacity-100' : 'opacity-0 group-focus-within:opacity-100 group-hover:opacity-100',
                  )}
                >
                  <MoreHorizontal aria-hidden className="h-3.5 w-3.5" />
                </button>
              </DropdownMenuTrigger>
              <DropdownMenuContent align="start" className="w-40" onCloseAutoFocus={(e) => e.preventDefault()}>
                {onRename && (
                  <DropdownMenuItem onSelect={() => setRenamingId(node.id)} className="text-xs">
                    <Pencil aria-hidden className="mr-2 h-3.5 w-3.5" /> Rename
                    <kbd className="ml-auto font-sans text-[10px] text-muted-foreground">F2</kbd>
                  </DropdownMenuItem>
                )}
                {onRename && onDelete && <DropdownMenuSeparator />}
                {onDelete && (
                  <DropdownMenuItem
                    onSelect={() => onDelete(node)}
                    className="text-xs text-red-600 focus:bg-red-500/10 focus:text-red-600 dark:text-red-400 dark:focus:text-red-400"
                  >
                    <Trash2 aria-hidden className="mr-2 h-3.5 w-3.5" /> Delete
                    <kbd className="ml-auto font-sans text-[10px] text-muted-foreground">Del</kbd>
                  </DropdownMenuItem>
                )}
              </DropdownMenuContent>
            </DropdownMenu>
          )}
        </div>
        {open && node.children && node.children.length > 0 && (
          <ul role="list">{node.children.map((c) => renderNode(c, depth + 1, node.id))}</ul>
        )}
        {open && (!node.children || node.children.length === 0) && (
          <p style={{ paddingLeft: 8 + (depth + 1) * 14 + 20 }} className="py-1 text-[11px] italic text-muted-foreground">
            Empty folder
          </p>
        )}
      </li>
    );
  };

  return (
    <div className="flex h-full min-h-0 flex-col">
      {/* Header: name (+ optional subtitle), then the actions in a row under it */}
      {/* Padding sized so its bottom border lines up with the tab strip + path bar on the right. */}
      <div className="shrink-0 px-3.5 pb-3 pt-3.5">
        <div className="flex items-center gap-1">
          <h2 className="min-w-0 flex-1 truncate text-[15px] font-bold tracking-tight">{title}</h2>
          {actions && <div className="-mr-1 flex shrink-0 items-center gap-0.5">{actions}</div>}
        </div>
        {subtitle && <p className="mt-0.5 truncate text-xs text-muted-foreground">{subtitle}</p>}
        {toolbar && <div className="mt-3">{toolbar}</div>}
      </div>
      <div aria-hidden className="shrink-0 border-t px-4 pb-1 pt-3 text-[11px] font-semibold uppercase tracking-wider text-muted-foreground">
        {sectionLabel}
      </div>
      <div ref={listRef} onKeyDown={onListKeyDown} className="min-h-0 flex-1 overflow-y-auto px-2 py-2">
        {loading ? (
          <div role="status" className="space-y-2 px-2 py-1">
            <span className="sr-only">Loading…</span>
            {[0, 1, 2, 3, 4].map((i) => <div key={i} aria-hidden className="h-5 animate-pulse rounded bg-muted motion-reduce:animate-none" style={{ width: `${85 - i * 9}%` }} />)}
          </div>
        ) : nodes.length === 0 ? (
          <p className="px-2 py-6 text-center text-xs text-muted-foreground">{emptyText}</p>
        ) : (
          <ul role="list" aria-label={sectionLabel} className="space-y-px">{nodes.map((n) => renderNode(n, 0))}</ul>
        )}
      </div>
    </div>
  );
}
