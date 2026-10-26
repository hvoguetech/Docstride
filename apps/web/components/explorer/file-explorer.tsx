'use client';

/**
 * <FileExplorer> — an editor-style file tree panel (project name with the header icons under it, a
 * "FILES" section, folders that expand in place, items that open). Data-driven: pass ExplorerNode[] built
 * from any source (project specs + files, workspace documents…).
 */

import { useState, type ReactNode } from 'react';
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

  const renderNode = (node: ExplorerNode, depth: number): ReactNode => {
    const isFolder = node.type === 'folder';
    const open = isFolder && expanded.has(node.id);
    const active = !isFolder && node.id === activeId;
    const renaming = renamingId === node.id;
    const lead = (
      <>
        {isFolder ? (
          <ChevronRight className={cn('h-3.5 w-3.5 shrink-0 text-muted-foreground transition-transform', open && 'rotate-90')} />
        ) : (
          <span className="w-3.5 shrink-0" />
        )}
        {isFolder ? (
          open
            ? <FolderOpen className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />
            : <Folder className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />
        ) : (
          node.icon
        )}
      </>
    );
    return (
      <div key={node.id} role="treeitem" aria-expanded={isFolder ? open : undefined} aria-selected={active}>
        <div
          className="group relative"
          // Right-click opens the row's menu (Rename).
          onContextMenu={hasMenu && !renaming ? (e) => { e.preventDefault(); setMenuFor(node.id); } : undefined}
        >
          {renaming && onRename ? (
            <div style={{ paddingLeft: 8 + depth * 14 }} className="flex h-7 items-center gap-1.5 rounded-md bg-muted pr-1 text-xs">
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
              onClick={() => (isFolder ? onToggle(node.id) : onOpen(node))}
              onKeyDown={hasMenu ? (e) => {
                if (e.key === 'F2' && onRename) { e.preventDefault(); setRenamingId(node.id); }
                else if (e.key === 'Delete' && onDelete) { e.preventDefault(); onDelete(node); }
              } : undefined}
              style={{ paddingLeft: 8 + depth * 14 }}
              className={cn(
                'flex h-7 w-full items-center gap-1.5 rounded-md text-left text-xs outline-none transition-colors focus-visible:ring-2 focus-visible:ring-ring',
                hasMenu ? 'pr-7' : 'pr-2',
                active ? 'bg-accent font-medium text-foreground' : 'text-foreground/90 hover:bg-muted',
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
                    'absolute right-1 top-1/2 grid h-5 w-5 -translate-y-1/2 place-items-center rounded text-muted-foreground hover:bg-background hover:text-foreground focus-visible:opacity-100',
                    menuFor === node.id ? 'opacity-100' : 'opacity-0 group-hover:opacity-100',
                  )}
                >
                  <MoreHorizontal className="h-3.5 w-3.5" />
                </button>
              </DropdownMenuTrigger>
              <DropdownMenuContent align="start" className="w-40" onCloseAutoFocus={(e) => e.preventDefault()}>
                {onRename && (
                  <DropdownMenuItem onSelect={() => setRenamingId(node.id)} className="text-xs">
                    <Pencil className="mr-2 h-3.5 w-3.5" /> Rename
                    <span className="ml-auto text-[10px] text-muted-foreground">F2</span>
                  </DropdownMenuItem>
                )}
                {onRename && onDelete && <DropdownMenuSeparator />}
                {onDelete && (
                  <DropdownMenuItem
                    onSelect={() => onDelete(node)}
                    className="text-xs text-red-600 focus:bg-red-500/10 focus:text-red-600 dark:text-red-400 dark:focus:text-red-400"
                  >
                    <Trash2 className="mr-2 h-3.5 w-3.5" /> Delete
                    <span className="ml-auto text-[10px] text-muted-foreground">Del</span>
                  </DropdownMenuItem>
                )}
              </DropdownMenuContent>
            </DropdownMenu>
          )}
        </div>
        {open && node.children && node.children.length > 0 && (
          <div role="group">{node.children.map((c) => renderNode(c, depth + 1))}</div>
        )}
        {open && (!node.children || node.children.length === 0) && (
          <div style={{ paddingLeft: 8 + (depth + 1) * 14 + 20 }} className="py-1 text-[11px] italic text-muted-foreground">
            Empty folder
          </div>
        )}
      </div>
    );
  };

  return (
    <div className="flex h-full min-h-0 flex-col border-t-2 border-t-primary">
      {/* Header: name (+ optional subtitle), then the actions in a row under it */}
      {/* Padding sized so its bottom border lines up with the tab strip + path bar on the right. */}
      <div className="shrink-0 border-b px-4 pb-2 pt-3">
        <h2 className="min-w-0 truncate text-sm font-semibold">{title}</h2>
        {subtitle && <p className="mt-0.5 truncate text-xs text-muted-foreground">{subtitle}</p>}
        {/* -ml-2 lines the first icon up with the title text (the buttons have their own padding). */}
        {actions && <div className="-ml-1.5 mt-0.5 flex items-center gap-0.5">{actions}</div>}
      </div>
      {toolbar}
      <div className="shrink-0 border-b px-4 py-2 text-[11px] font-semibold uppercase tracking-wider text-muted-foreground">
        {sectionLabel}
      </div>
      <div role="tree" aria-label={sectionLabel} className="min-h-0 flex-1 overflow-y-auto px-2 py-2">
        {loading ? (
          <div className="space-y-2 px-2 py-1">
            {[0, 1, 2, 3, 4].map((i) => <div key={i} className="h-5 animate-pulse rounded bg-muted" style={{ width: `${85 - i * 9}%` }} />)}
          </div>
        ) : nodes.length === 0 ? (
          <p className="px-2 py-6 text-center text-xs text-muted-foreground">{emptyText}</p>
        ) : (
          nodes.map((n) => renderNode(n, 0))
        )}
      </div>
    </div>
  );
}
