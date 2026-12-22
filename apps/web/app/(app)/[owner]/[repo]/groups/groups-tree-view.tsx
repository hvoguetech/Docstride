'use client';

import { useState } from 'react';
import { apiFetch } from '@/lib/use-api';
import { Button } from '@/components/ui/button';
import { RepoPrimaryButton } from '@/components/shell/repo-page';
import { Badge } from '@/components/ui/badge';
import { Input } from '@/components/ui/input';
import { Textarea } from '@/components/ui/textarea';
import { Label } from '@/components/ui/label';
import { Progress } from '@/components/ui/progress';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select';
import {
  ChevronRight,
  ChevronDown,
  MoreHorizontal,
  Target,
  Plus,
  Edit,
  Trash2,
  GitBranch,
  GripVertical,
  ChevronsUpDown,
  ChevronsDownUp,
  FolderTree,
  ArrowRight,
  Filter,
  MoveVertical,
  Loader2,
} from 'lucide-react';
import Link from '@/components/app-link';

interface Group {
  id: string;
  name: string;
  description?: string;
  kind?: string;
  color: string;
  state: string;
  position: number;
  path: string;
  parentId?: string | null;
  issueCount: number;
  openIssueCount: number;
  children: Group[];
}

interface GroupsTreeViewProps {
  groups: Group[];
  owner: string;
  repo: string;
}

interface GroupNodeProps {
  group: Group;
  owner: string;
  repo: string;
  level: number;
  expandedGroups: Set<string>;
  onToggle: (groupId: string) => void;
  draggedOver: string | null;
  onDragStart: (groupId: string) => void;
  onDragOver: (groupId: string) => void;
  onDragEnd: () => void;
  onEditGroup: (group: Group) => void;
  onAddChild: (parentId: string) => void;
}

function getKindBadgeStyle(kind: string) {
  switch (kind) {
    case 'epic':
      return 'bg-purple-100 text-purple-800 border-purple-200 dark:bg-purple-900/30 dark:text-purple-300 dark:border-purple-800';
    case 'feature':
      return 'bg-blue-100 text-blue-800 border-blue-200 dark:bg-blue-900/30 dark:text-blue-300 dark:border-blue-800';
    case 'theme':
      return 'bg-amber-100 text-amber-800 border-amber-200 dark:bg-amber-900/30 dark:text-amber-300 dark:border-amber-800';
    case 'service':
      return 'bg-sky-100 text-sky-800 border-sky-200 dark:bg-sky-900/30 dark:text-sky-300 dark:border-sky-800';
    case 'component':
      return 'bg-emerald-100 text-emerald-800 border-emerald-200 dark:bg-emerald-900/30 dark:text-emerald-300 dark:border-emerald-800';
    case 'scheduler':
      return 'bg-orange-100 text-orange-800 border-orange-200 dark:bg-orange-900/30 dark:text-orange-300 dark:border-orange-800';
    case 'mobile app':
      return 'bg-violet-100 text-violet-800 border-violet-200 dark:bg-violet-900/30 dark:text-violet-300 dark:border-violet-800';
    case 'ui':
      return 'bg-pink-100 text-pink-800 border-pink-200 dark:bg-pink-900/30 dark:text-pink-300 dark:border-pink-800';
    default:
      return 'bg-muted text-muted-foreground border-border';
  }
}

// Default group types shipped out of the box. `kind` is a free-form String(50) server-side,
// so users can also create their own (see KindPicker). Exported so the page's filter chips
// stay in sync with the dialog options.
export const DEFAULT_GROUP_KINDS = ['service', 'component', 'scheduler', 'mobile app', 'ui'];

// Types to offer: the defaults first, then any custom kinds already used in this repo's
// groups — so a type someone created earlier keeps appearing as a preset.
export function collectGroupKinds(tree: Group[]): string[] {
  const seen = new Set<string>(DEFAULT_GROUP_KINDS);
  const extra: string[] = [];
  const walk = (items: Group[]) => {
    for (const g of items || []) {
      const k = (g.kind || '').trim();
      if (k && !seen.has(k)) { seen.add(k); extra.push(k); }
      if (g.children) walk(g.children);
    }
  };
  walk(tree);
  return [...DEFAULT_GROUP_KINDS, ...extra];
}

// Pick a known type OR create a new one inline via "+ Add new type…". The chosen/typed
// value becomes the group's free-form `kind`.
function KindPicker({
  value,
  onChange,
  options,
}: {
  value: string;
  onChange: (v: string) => void;
  options: string[];
}) {
  const [custom, setCustom] = useState(value !== '' && !options.includes(value));
  return (
    <div className="space-y-2">
      <Select
        value={custom ? '__custom__' : value}
        onValueChange={(v) => {
          if (v === '__custom__') {
            setCustom(true);
            onChange('');
          } else {
            setCustom(false);
            onChange(v);
          }
        }}
      >
        <SelectTrigger>
          <SelectValue placeholder="Select or add a type" />
        </SelectTrigger>
        <SelectContent>
          {options.map((k) => (
            <SelectItem key={k} value={k} className="capitalize">
              {k}
            </SelectItem>
          ))}
          <SelectItem value="__custom__">+ Add new type…</SelectItem>
        </SelectContent>
      </Select>
      {custom && (
        <Input
          autoFocus
          placeholder="New type name"
          value={value}
          maxLength={50}
          onChange={(e) => onChange(e.target.value)}
        />
      )}
    </div>
  );
}

function getStateBadgeVariant(state: string): 'default' | 'secondary' | 'outline' {
  switch (state) {
    case 'open':
      return 'default';
    case 'closed':
      return 'secondary';
    default:
      return 'outline';
  }
}

function GroupNode({
  group,
  owner,
  repo,
  level,
  expandedGroups,
  onToggle,
  draggedOver,
  onDragStart,
  onDragOver,
  onDragEnd,
  onEditGroup,
  onAddChild,
}: GroupNodeProps) {
  const hasChildren = group.children.length > 0;
  const isExpanded = expandedGroups.has(group.id);
  const closedCount = group.issueCount - group.openIssueCount;
  const progress =
    group.issueCount > 0
      ? Math.round((closedCount / group.issueCount) * 100)
      : 0;
  const isDragTarget = draggedOver === group.id;

  return (
    <div className="select-none">
      <div
        className={`flex items-center space-x-2 py-2.5 px-3 rounded-md transition-colors group cursor-default ${
          isDragTarget
            ? 'bg-blue-50 border border-blue-200 border-dashed dark:bg-blue-950/30 dark:border-blue-800'
            : 'hover:bg-muted/50'
        } ${group.state === 'closed' ? 'opacity-60' : ''}`}
        style={{ paddingLeft: `${level * 28 + 12}px` }}
        draggable
        onDragStart={(e) => {
          e.dataTransfer.effectAllowed = 'move';
          onDragStart(group.id);
        }}
        onDragOver={(e) => {
          e.preventDefault();
          onDragOver(group.id);
        }}
        onDragEnd={onDragEnd}
      >
        {/* Drag Handle */}
        <div className="opacity-0 group-hover:opacity-100 transition-opacity cursor-grab active:cursor-grabbing flex-shrink-0">
          <GripVertical className="h-3.5 w-3.5 text-muted-foreground" />
        </div>

        {/* Expand/Collapse Button */}
        <button
          className="flex-shrink-0 h-5 w-5 flex items-center justify-center rounded hover:bg-muted transition-colors"
          onClick={() => onToggle(group.id)}
        >
          {hasChildren ? (
            isExpanded ? (
              <ChevronDown className="h-3.5 w-3.5 text-muted-foreground" />
            ) : (
              <ChevronRight className="h-3.5 w-3.5 text-muted-foreground" />
            )
          ) : (
            <div className="w-3.5" />
          )}
        </button>

        {/* Group Color Indicator */}
        <div
          className="w-3 h-3 rounded-full flex-shrink-0 ring-1 ring-inset ring-black/10"
          style={{ backgroundColor: group.color }}
        />

        {/* Group Info */}
        <div className="flex-1 min-w-0 flex items-center space-x-2">
          <Link
            href={`/${owner}/${repo}/groups/${group.id}`}
            className="font-medium hover:underline truncate text-sm"
          >
            {group.name}
          </Link>
          {group.kind && (
            <span
              className={`inline-flex items-center rounded-md border px-1.5 py-0.5 text-[10px] font-semibold uppercase tracking-wide ${getKindBadgeStyle(
                group.kind
              )}`}
            >
              {group.kind}
            </span>
          )}
          <Badge
            variant={getStateBadgeVariant(group.state)}
            className="text-[10px] px-1.5"
          >
            {group.state}
          </Badge>
        </div>

        {/* Breadcrumb Path (shown inline, truncated) */}
        {group.path && level === 0 && group.children.length > 0 && (
          <span className="hidden lg:inline-flex items-center text-[10px] text-muted-foreground font-mono truncate max-w-[160px]">
            <FolderTree className="h-3 w-3 mr-1 flex-shrink-0" />
            {group.path}
          </span>
        )}

        {/* Mini Progress Bar */}
        <div className="hidden sm:flex items-center space-x-2 flex-shrink-0 w-28">
          <Progress value={progress} className="h-1.5 flex-1" />
          <span className="text-[11px] text-muted-foreground font-medium w-8 text-right">
            {progress}%
          </span>
        </div>

        {/* Issue Stats */}
        <div className="flex items-center space-x-1 text-xs text-muted-foreground flex-shrink-0">
          <GitBranch className="h-3.5 w-3.5" />
          <span>
            {group.openIssueCount}/{group.issueCount}
          </span>
        </div>

        {/* Filter Link */}
        <Link
          href={`/${owner}/${repo}/issues?group=${group.id}`}
          className="opacity-0 group-hover:opacity-100 transition-opacity flex-shrink-0"
          title="Filter issues by this group"
        >
          <Filter className="h-3.5 w-3.5 text-muted-foreground hover:text-foreground" />
        </Link>

        {/* Actions Menu */}
        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <Button
              variant="ghost"
              size="sm"
              className="h-6 w-6 p-0 opacity-0 group-hover:opacity-100 flex-shrink-0"
            >
              <MoreHorizontal className="h-4 w-4" />
            </Button>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="end">
            <DropdownMenuItem asChild>
              <Link href={`/${owner}/${repo}/groups/${group.id}`}>
                <Target className="h-4 w-4 mr-2" />
                View Details
              </Link>
            </DropdownMenuItem>
            <DropdownMenuItem onClick={() => onEditGroup(group)}>
              <Edit className="h-4 w-4 mr-2" />
              Edit Group
            </DropdownMenuItem>
            <DropdownMenuSeparator />
            <DropdownMenuItem onClick={() => onAddChild(group.id)}>
              <Plus className="h-4 w-4 mr-2" />
              Add Child Group
            </DropdownMenuItem>
            <DropdownMenuItem>
              <MoveVertical className="h-4 w-4 mr-2" />
              Move Group
            </DropdownMenuItem>
            <DropdownMenuItem asChild>
              <Link href={`/${owner}/${repo}/issues?group=${group.id}`}>
                <Filter className="h-4 w-4 mr-2" />
                Filter Issues by Group
              </Link>
            </DropdownMenuItem>
            <DropdownMenuSeparator />
            <DropdownMenuItem className="text-red-600">
              <Trash2 className="h-4 w-4 mr-2" />
              Delete Group
            </DropdownMenuItem>
          </DropdownMenuContent>
        </DropdownMenu>
      </div>

      {/* Children */}
      {hasChildren && isExpanded && (
        <div className="relative">
          {/* Tree line indicator */}
          <div
            className="absolute top-0 bottom-3 border-l border-muted-foreground/15"
            style={{ left: `${level * 28 + 30}px` }}
          />
          {group.children.map((child) => (
            <GroupNode
              key={child.id}
              group={child}
              owner={owner}
              repo={repo}
              level={level + 1}
              expandedGroups={expandedGroups}
              onToggle={onToggle}
              draggedOver={draggedOver}
              onDragStart={onDragStart}
              onDragOver={onDragOver}
              onDragEnd={onDragEnd}
              onEditGroup={onEditGroup}
              onAddChild={onAddChild}
            />
          ))}
        </div>
      )}
    </div>
  );
}

// --- Create Group Dialog (client component) ---

function CreateGroupDialog({
  owner,
  repo,
  groups,
  inHeader = false,
}: {
  owner: string;
  repo: string;
  groups: Group[];
  /** Render the trigger as the page headline's "New group" button (RepoPrimaryButton). */
  inHeader?: boolean;
}) {
  const [open, setOpen] = useState(false);
  const [name, setName] = useState('');
  const [kind, setKind] = useState('service');
  const [color, setColor] = useState('#3B82F6');
  const [parentId, setParentId] = useState('');
  const [description, setDescription] = useState('');
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Flatten groups for parent selector
  function flattenGroups(items: Group[], depth = 0): { id: string; name: string; depth: number }[] {
    const result: { id: string; name: string; depth: number }[] = [];
    for (const g of items) {
      result.push({ id: g.id, name: g.name, depth });
      result.push(...flattenGroups(g.children, depth + 1));
    }
    return result;
  }

  const flatGroups = flattenGroups(groups);

  const colorPresets = [
    '#3B82F6',
    '#10B981',
    '#EF4444',
    '#F59E0B',
    '#8B5CF6',
    '#EC4899',
    '#06B6D4',
    '#F97316',
    '#84CC16',
    '#64748B',
  ];

  const handleSubmit = async () => {
    if (!name.trim() || saving) return;
    setSaving(true);
    setError(null);
    try {
      await apiFetch(`/repos/${owner}/${repo}/groups`, {
        method: 'POST',
        body: JSON.stringify({
          name: name.trim(),
          kind,
          color,
          description: description.trim() || null,
          parent_id: parentId || null,
        }),
      });
      // Match the rest of this view: hard refresh so the new group appears in the tree.
      window.location.reload();
    } catch (err: any) {
      console.error('Failed to create group:', err);
      setError(err?.message || 'Failed to create group');
      setSaving(false);
    }
  };

  return (
    <>
      {inHeader ? (
        <RepoPrimaryButton onClick={() => setOpen(true)}>New group</RepoPrimaryButton>
      ) : (
        <Button onClick={() => setOpen(true)}>
          <Plus className="h-4 w-4 mr-2" />
          Create Group
        </Button>
      )}

      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Create New Group</DialogTitle>
            <DialogDescription>
              Create a group to organize related issues together.
            </DialogDescription>
          </DialogHeader>
          <div className="space-y-4 py-4">
            {/* Name */}
            <div className="space-y-2">
              <Label htmlFor="group-name">Name</Label>
              <Input
                id="group-name"
                placeholder="e.g., User Authentication"
                value={name}
                onChange={(e) => setName(e.target.value)}
              />
            </div>

            {/* Kind */}
            <div className="space-y-2">
              <Label>Kind</Label>
              <KindPicker value={kind} onChange={setKind} options={collectGroupKinds(groups)} />
            </div>

            {/* Color */}
            <div className="space-y-2">
              <Label>Color</Label>
              <div className="flex items-center space-x-2 flex-wrap gap-y-2">
                {colorPresets.map((c) => (
                  <button
                    key={c}
                    className={`w-7 h-7 rounded-full border-2 transition-all ${
                      color === c
                        ? 'border-foreground scale-110 ring-2 ring-offset-2 ring-foreground/20'
                        : 'border-transparent hover:scale-105'
                    }`}
                    style={{ backgroundColor: c }}
                    onClick={() => setColor(c)}
                  />
                ))}
                <Input
                  type="color"
                  value={color}
                  onChange={(e) => setColor(e.target.value)}
                  className="w-9 h-7 p-0.5 cursor-pointer"
                />
              </div>
            </div>

            {/* Parent */}
            <div className="space-y-2">
              <Label>Parent Group (optional)</Label>
              <Select value={parentId || '__root__'} onValueChange={(v) => setParentId(v === '__root__' ? '' : v)}>
                <SelectTrigger>
                  <SelectValue placeholder="None (top-level)" />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="__root__">None (top-level)</SelectItem>
                  {flatGroups.map((g) => (
                    <SelectItem key={g.id} value={g.id}>
                      {'  '.repeat(g.depth) + g.name}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>

            {/* Description */}
            <div className="space-y-2">
              <Label htmlFor="group-desc">Description</Label>
              <Textarea
                id="group-desc"
                placeholder="Describe the purpose of this group..."
                value={description}
                onChange={(e) => setDescription(e.target.value)}
                rows={3}
              />
            </div>
          </div>
          <DialogFooter>
            {error && <p className="mr-auto self-center text-sm text-red-600">{error}</p>}
            <Button variant="outline" onClick={() => setOpen(false)} disabled={saving}>
              Cancel
            </Button>
            <Button onClick={handleSubmit} disabled={!name.trim() || saving}>
              {saving ? 'Creating…' : 'Create Group'}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  );
}

// --- Main Tree View ---

export function GroupsTreeView({ groups, owner, repo }: GroupsTreeViewProps) {
  const [expandedGroups, setExpandedGroups] = useState<Set<string>>(
    new Set(['1', '2', '10', '12', '15'])
  );
  const [draggedId, setDraggedId] = useState<string | null>(null);
  const [draggedOver, setDraggedOver] = useState<string | null>(null);

  // Edit group dialog state
  const [showEditDialog, setShowEditDialog] = useState(false);
  const [editingGroup, setEditingGroup] = useState<Group | null>(null);
  const [editName, setEditName] = useState('');
  const [editDescription, setEditDescription] = useState('');
  const [editKind, setEditKind] = useState('');
  const [editColor, setEditColor] = useState('');
  const [editSaving, setEditSaving] = useState(false);

  const handleEditGroup = (group: Group) => {
    setEditingGroup(group);
    setEditName(group.name);
    setEditDescription(group.description || '');
    setEditKind(group.kind || 'service');
    setEditColor(group.color || '#3B82F6');
    setShowEditDialog(true);
  };

  const handleSaveEdit = async () => {
    if (!editingGroup) return;
    setEditSaving(true);
    try {
      await apiFetch(`/repos/${owner}/${repo}/groups/${editingGroup.id}`, {
        method: 'PATCH',
        body: JSON.stringify({
          name: editName.trim(),
          description: editDescription.trim(),
          kind: editKind,
          color: editColor,
        }),
      });
      setShowEditDialog(false);
      setEditingGroup(null);
      window.location.reload();
    } catch (err) {
      console.error('Failed to update group:', err);
    } finally {
      setEditSaving(false);
    }
  };

  const handleAddChild = async (parentId: string) => {
    const name = prompt('Enter name for the new child group:');
    if (!name || !name.trim()) return;
    try {
      await apiFetch(`/repos/${owner}/${repo}/groups`, {
        method: 'POST',
        body: JSON.stringify({ name: name.trim(), parent_id: parentId }),
      });
      window.location.reload();
    } catch (err) {
      console.error('Failed to create child group:', err);
    }
  };

  const handleToggle = (groupId: string) => {
    const newExpanded = new Set(expandedGroups);
    if (newExpanded.has(groupId)) {
      newExpanded.delete(groupId);
    } else {
      newExpanded.add(groupId);
    }
    setExpandedGroups(newExpanded);
  };

  const collectAllIds = (items: Group[]): string[] => {
    const ids: string[] = [];
    for (const g of items) {
      ids.push(g.id);
      ids.push(...collectAllIds(g.children));
    }
    return ids;
  };

  const expandAll = () => {
    setExpandedGroups(new Set(collectAllIds(groups)));
  };

  const collapseAll = () => {
    setExpandedGroups(new Set());
  };

  const handleDragStart = (id: string) => setDraggedId(id);
  const handleDragOver = (id: string) => {
    if (id !== draggedId) {
      setDraggedOver(id);
    }
  };
  const handleDragEnd = () => {
    // In a real app, this would reorder via API
    setDraggedId(null);
    setDraggedOver(null);
  };

  return (
    <div className="space-y-4">
      {/* Tree Controls — the hierarchy's title on the left, expand / collapse in a pressed-in group. */}
      <div className="flex items-center justify-between gap-3 px-1">
        <div className="text-[10.5px] font-semibold uppercase tracking-wide text-muted-foreground">
          Group hierarchy · {groups.length} top-level
          <span className="ml-2 normal-case tracking-normal font-normal">Drag to reorder.</span>
        </div>
        <div role="group" aria-label="Tree" className="inset-well inline-flex h-8 items-center gap-0.5 rounded-[10px] p-0.5">
          <button type="button" onClick={expandAll} className="inset-well-item inline-flex h-[26px] items-center gap-1.5 rounded-[7px] px-2.5 text-[12.5px] font-medium text-foreground/75 outline-none transition-colors focus-visible:ring-2 focus-visible:ring-ring">
            <ChevronsUpDown aria-hidden className="h-3.5 w-3.5" />
            Expand all
          </button>
          <span aria-hidden className="h-4 w-px shrink-0 bg-foreground/15" />
          <button type="button" onClick={collapseAll} className="inset-well-item inline-flex h-[26px] items-center gap-1.5 rounded-[7px] px-2.5 text-[12.5px] font-medium text-foreground/75 outline-none transition-colors focus-visible:ring-2 focus-visible:ring-ring">
            <ChevronsDownUp aria-hidden className="h-3.5 w-3.5" />
            Collapse all
          </button>
        </div>
      </div>

      {/* Tree */}
      <div className="overflow-hidden rounded-xl border border-border divide-y divide-border/70">
        {groups.map((group) => (
          <GroupNode
            key={group.id}
            group={group}
            owner={owner}
            repo={repo}
            level={0}
            expandedGroups={expandedGroups}
            onToggle={handleToggle}
            draggedOver={draggedOver}
            onDragStart={handleDragStart}
            onDragOver={handleDragOver}
            onDragEnd={handleDragEnd}
            onEditGroup={handleEditGroup}
            onAddChild={handleAddChild}
          />
        ))}
      </div>

      {/* Instructions */}
      <div className="rounded-xl border border-dashed border-border bg-muted/30 p-4 text-sm text-muted-foreground">
        <h4 className="font-medium mb-2 text-foreground">Using Groups</h4>
        <ul className="space-y-1 list-disc list-inside text-xs">
          <li>Groups organize issues into logical hierarchies by type (services, components, features, …)</li>
          <li>Drag the grip handle to reorder groups or change their parent</li>
          <li>Click the filter icon to view issues belonging to a specific group</li>
          <li>Issues can belong to multiple groups for flexible cross-cutting organization</li>
        </ul>
      </div>

      {/* Edit Group Dialog */}
      <Dialog open={showEditDialog} onOpenChange={setShowEditDialog}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Edit Group</DialogTitle>
            <DialogDescription>Update group details.</DialogDescription>
          </DialogHeader>
          <div className="space-y-4 py-2">
            <div className="space-y-2">
              <Label>Name</Label>
              <Input value={editName} onChange={(e) => setEditName(e.target.value)} />
            </div>
            <div className="space-y-2">
              <Label>Description</Label>
              <Textarea
                value={editDescription}
                onChange={(e) => setEditDescription(e.target.value)}
                rows={3}
              />
            </div>
            <div className="space-y-2">
              <Label>Kind</Label>
              <KindPicker value={editKind} onChange={setEditKind} options={collectGroupKinds(groups)} />
            </div>
            <div className="space-y-2">
              <Label>Color</Label>
              <div className="flex items-center space-x-2 flex-wrap gap-y-2">
                {['#3B82F6', '#10B981', '#EF4444', '#F59E0B', '#8B5CF6', '#EC4899', '#06B6D4', '#F97316', '#84CC16', '#64748B'].map((c) => (
                  <button
                    key={c}
                    className={`w-7 h-7 rounded-full border-2 transition-all ${
                      editColor === c
                        ? 'border-foreground scale-110 ring-2 ring-offset-2 ring-foreground/20'
                        : 'border-transparent hover:scale-105'
                    }`}
                    style={{ backgroundColor: c }}
                    onClick={() => setEditColor(c)}
                  />
                ))}
                <Input
                  type="color"
                  value={editColor}
                  onChange={(e) => setEditColor(e.target.value)}
                  className="w-9 h-7 p-0.5 cursor-pointer"
                />
              </div>
            </div>
          </div>
          <DialogFooter>
            <Button variant="outline" onClick={() => setShowEditDialog(false)}>Cancel</Button>
            <Button onClick={handleSaveEdit} disabled={!editName.trim() || editSaving}>
              {editSaving ? <Loader2 className="h-4 w-4 mr-2 animate-spin" /> : null}
              Save Changes
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}

// Export CreateGroupDialog separately for use in the page
export { CreateGroupDialog };
