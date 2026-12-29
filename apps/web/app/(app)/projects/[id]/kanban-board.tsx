'use client';

import { useState, useCallback, useMemo } from 'react';
import { apiFetch } from '@/lib/use-api';
import {
  DndContext,
  DragOverlay,
  closestCorners,
  KeyboardSensor,
  PointerSensor,
  useSensor,
  useSensors,
  type DragStartEvent,
  type DragOverEvent,
  type DragEndEvent,
  type UniqueIdentifier,
} from '@dnd-kit/core';
import {
  SortableContext,
  verticalListSortingStrategy,
  useSortable,
  arrayMove,
} from '@dnd-kit/sortable';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Badge } from '@/components/ui/badge';
import { IssueTypeBadge } from '@/components/issue-type-badge';
import { Avatar, AvatarFallback } from '@/components/ui/avatar';
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger
} from '@/components/ui/dropdown-menu';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
import { Input } from '@/components/ui/input';
import { Textarea } from '@/components/ui/textarea';
import {
  Plus,
  MoreHorizontal,
  Calendar,
  GitBranch,
  FileText,
  Trash2,
  GripVertical,
  BarChart3,
  Kanban,
} from 'lucide-react';
import Link from '@/components/app-link';
import { issueHref, useIssueLinkUpdates } from '@/lib/issue-key';

interface User {
  username: string;
  avatarUrl?: string | null;
}

interface Label {
  name: string;
  color: string;
}

interface Issue {
  number: number;
  title: string;
  type?: string;
  labels: Label[];
  assignees: User[];
  repository: {
    owner: string;
    name: string;
  };
}

interface ProjectCard {
  id: string;
  position: number;
  issue?: Issue | null;
  note?: string | null;
}

interface Column {
  id: string;
  name: string;
  position: number;
  cards: ProjectCard[];
}

interface Project {
  id: string;
  title: string;
  description: string;
  state: string;
  owner: User;
  collaborators: User[];
  columns: Column[];
  createdAt: string;
  updatedAt: string;
}

interface KanbanBoardProps {
  project: Project;
  user: User;
  // Repo context for backend writes. Optional so legacy mock-only consumers (e.g. the
  // /[owner]/[repo]/board demo page) still compile; when absent we derive it from a
  // card's issue repository as a best-effort fallback.
  owner?: string;
  repo?: string;
  /** Inside a repo section page (components/shell/repo-page.tsx): that page shows the title, view
   *  switch and progress in its own headline, so the board drops its header and fills the space. */
  embedded?: boolean;
}

// Backend response shapes (subset).
interface ApiColumnResponse {
  id: string;
  name: string;
  position: number;
}

interface ApiCardResponse {
  id: string;
  position: number;
  note?: string | null;
}

// ---- Card content renderer (shared between inline card and drag overlay) ----

function CardInner({ card }: { card: ProjectCard }) {
  useIssueLinkUpdates();   // links switch to /issue/DP-9 once the project's ID has loaded
  return (
    <div className="flex-1 space-y-2">
      {card.issue ? (
        <>
          <div className="flex items-center space-x-2">
            <GitBranch className="h-4 w-4 text-muted-foreground" />
            <Link
              href={issueHref(card.issue.repository.owner, card.issue.repository.name, card.issue.number)}
              className="text-sm font-medium hover:underline"
            >
              {card.issue.repository.owner}/{card.issue.repository.name}#{card.issue.number}
            </Link>
            <IssueTypeBadge type={card.issue.type} hideTask />
          </div>
          <h4 className="font-medium text-sm leading-tight">
            {card.issue.title}
          </h4>
          {card.issue.labels.length > 0 && (
            <div className="flex flex-wrap gap-1">
              {card.issue.labels.map((label) => (
                <Badge
                  key={label.name}
                  variant="outline"
                  style={{
                    backgroundColor: `${label.color}20`,
                    borderColor: label.color,
                    color: label.color
                  }}
                  className="text-xs"
                >
                  {label.name}
                </Badge>
              ))}
            </div>
          )}
          {card.issue.assignees.length > 0 && (
            <div className="flex -space-x-1">
              {card.issue.assignees.map((assignee, index) => (
                <Avatar key={index} className="h-6 w-6 border-2 border-background">
                  <AvatarFallback className="text-xs">
                    {assignee.username.charAt(0).toUpperCase()}
                  </AvatarFallback>
                </Avatar>
              ))}
            </div>
          )}
        </>
      ) : (
        <>
          <div className="flex items-center space-x-2">
            <FileText className="h-4 w-4 text-muted-foreground" />
            <span className="text-sm text-muted-foreground">Note</span>
          </div>
          <p className="text-sm leading-tight">{card.note}</p>
        </>
      )}
    </div>
  );
}

// ---- Sortable card wrapper ----

interface SortableCardProps {
  card: ProjectCard;
  columnId: string;
  onDeleteCard: (columnId: string, cardId: string) => void;
  compact?: boolean;
}

function SortableCard({ card, columnId, onDeleteCard, compact = false }: SortableCardProps) {
  const {
    attributes,
    listeners,
    setNodeRef,
    transform,
    transition,
    isDragging,
  } = useSortable({
    id: card.id,
    data: {
      type: 'card',
      card,
      columnId,
    },
  });

  const style: React.CSSProperties = {
    transform: transform
      ? `translate3d(${transform.x}px, ${transform.y}px, 0)`
      : undefined,
    transition,
    opacity: isDragging ? 0.4 : 1,
  };

  return (
    <Card
      ref={setNodeRef}
      style={style}
      className={compact ? 'group cursor-move rounded-[13px] shadow-none transition-shadow hover:shadow-md' : 'cursor-move hover:shadow-md transition-shadow group'}
    >
      <CardContent className={compact ? 'p-3' : 'p-4'}>
        <div className="flex items-start justify-between">
          <CardInner card={card} />
          <div className="flex items-start space-x-1 opacity-0 group-hover:opacity-100 transition-opacity">
            <Button
              variant="ghost"
              size="sm"
              className="h-6 w-6 p-0 cursor-grab active:cursor-grabbing"
              {...attributes}
              {...listeners}
            >
              <GripVertical className="h-3 w-3" />
            </Button>
            <DropdownMenu>
              <DropdownMenuTrigger asChild>
                <Button variant="ghost" size="sm" className="h-6 w-6 p-0">
                  <MoreHorizontal className="h-3 w-3" />
                </Button>
              </DropdownMenuTrigger>
              <DropdownMenuContent align="end">
                <DropdownMenuItem
                  className="text-red-600"
                  onClick={() => onDeleteCard(columnId, card.id)}
                >
                  <Trash2 className="h-4 w-4 mr-2" />
                  Remove
                </DropdownMenuItem>
              </DropdownMenuContent>
            </DropdownMenu>
          </div>
        </div>
      </CardContent>
    </Card>
  );
}

// ---- Droppable column wrapper ----

interface DroppableColumnProps {
  column: Column;
  onDeleteColumn: (columnId: string) => void;
  onDeleteCard: (columnId: string, cardId: string) => void;
  isAddingCard: string | null;
  setIsAddingCard: (id: string | null) => void;
  newCardContent: string;
  setNewCardContent: (content: string) => void;
  onAddCard: (columnId: string) => void;
  /** The repo Board page's look: a tinted lane with a small uppercase header (as on the Issues board). */
  compact?: boolean;
}

function DroppableColumn({
  column,
  onDeleteColumn,
  onDeleteCard,
  isAddingCard,
  setIsAddingCard,
  newCardContent,
  setNewCardContent,
  onAddCard,
  compact = false,
}: DroppableColumnProps) {
  const cardIds = useMemo(
    () => column.cards.map((card) => card.id),
    [column.cards]
  );

  // Make the column itself a droppable via useSortable so we can detect
  // drops on empty columns (the column id acts as a container identifier).
  const { setNodeRef } = useSortable({
    id: column.id,
    data: {
      type: 'column',
      column,
    },
    // The column itself is not draggable, only acts as a drop target.
    disabled: true,
  });

  return (
    <div className={compact ? 'flex w-72 shrink-0 flex-col rounded-xl bg-foreground/[0.035] p-2' : 'flex flex-col w-80'}>
      {/* Column Header */}
      <div className={compact ? 'flex items-center justify-between px-1 pb-2 pt-0.5' : 'flex items-center justify-between mb-4'}>
        {compact ? (
          <h3 className="flex items-center gap-1.5 text-[10.5px] font-semibold uppercase tracking-wide text-muted-foreground">
            {column.name}
            <span className="text-[11px] font-medium normal-case tracking-normal tabular-nums">{column.cards.length}</span>
          </h3>
        ) : (
        <div className="flex items-center space-x-2">
          <h3 className="font-semibold">{column.name}</h3>
          <Badge variant="secondary" className="h-5">
            {column.cards.length}
          </Badge>
        </div>
        )}
        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <Button variant="ghost" size="sm" className={compact ? 'h-6 w-6 p-0 text-muted-foreground' : 'h-8 w-8 p-0'}>
              <MoreHorizontal className="h-4 w-4" />
            </Button>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="end">
            <DropdownMenuItem onClick={() => setIsAddingCard(column.id)}>
              <Plus className="h-4 w-4 mr-2" />
              Add card
            </DropdownMenuItem>
            <DropdownMenuSeparator />
            <DropdownMenuItem
              className="text-red-600"
              onClick={() => onDeleteColumn(column.id)}
            >
              <Trash2 className="h-4 w-4 mr-2" />
              Delete column
            </DropdownMenuItem>
          </DropdownMenuContent>
        </DropdownMenu>
      </div>

      {/* Cards - droppable area */}
      <div ref={setNodeRef} className={compact ? 'min-h-[80px] flex-1 space-y-2' : 'flex-1 space-y-3 min-h-[80px]'}>
        <SortableContext items={cardIds} strategy={verticalListSortingStrategy}>
          <div className={compact ? 'space-y-2' : 'space-y-3 pb-3'}>
            {column.cards.map((card) => (
              <SortableCard
                key={card.id}
                card={card}
                columnId={column.id}
                onDeleteCard={onDeleteCard}
                compact={compact}
              />
            ))}
          </div>
        </SortableContext>

        {/* Add Card Form */}
        {isAddingCard === column.id && (
          <Card className="border-dashed">
            <CardContent className="p-4 space-y-3">
              <Textarea
                placeholder="Enter a note for this card..."
                value={newCardContent}
                onChange={(e) => setNewCardContent(e.target.value)}
                rows={3}
              />
              <div className="flex items-center space-x-2">
                <Button size="sm" onClick={() => onAddCard(column.id)}>
                  Add card
                </Button>
                <Button
                  variant="outline"
                  size="sm"
                  onClick={() => setIsAddingCard(null)}
                >
                  Cancel
                </Button>
              </div>
            </CardContent>
          </Card>
        )}

        {/* Add Card Button */}
        {isAddingCard !== column.id && (
          <Button
            variant="ghost"
            className={compact ? 'h-8 w-full justify-start px-2 text-[12.5px] text-muted-foreground' : 'w-full justify-start text-muted-foreground'}
            onClick={() => setIsAddingCard(column.id)}
          >
            <Plus className="h-4 w-4 mr-2" />
            Add a card
          </Button>
        )}
      </div>
    </div>
  );
}

// ---- Main board component ----

export function KanbanBoard({ project, user, owner, repo, embedded = false }: KanbanBoardProps) {
  const [columns, setColumns] = useState(project.columns);
  const [isAddingColumn, setIsAddingColumn] = useState(false);
  const [isAddingCard, setIsAddingCard] = useState<string | null>(null);
  const [newColumnName, setNewColumnName] = useState('');
  const [newCardContent, setNewCardContent] = useState('');
  const [activeCard, setActiveCard] = useState<ProjectCard | null>(null);
  const [error, setError] = useState<string | null>(null);

  // Resolve repo context: prefer explicit props, else derive from a card's issue repo.
  const derivedRepo = useMemo(() => {
    for (const col of project.columns) {
      for (const card of col.cards) {
        if (card.issue?.repository?.owner && card.issue.repository.name) {
          return { owner: card.issue.repository.owner, name: card.issue.repository.name };
        }
      }
    }
    return null;
  }, [project.columns]);

  const resolvedOwner = owner ?? derivedRepo?.owner;
  const resolvedRepo = repo ?? derivedRepo?.name;
  const projectBase = `/repos/${resolvedOwner}/${resolvedRepo}/projects`;

  const totalCards = columns.reduce((sum, col) => sum + col.cards.length, 0);
  const doneCards = columns.find(col => col.name.toLowerCase() === 'done')?.cards.length || 0;

  // ---- Sensors ----
  const sensors = useSensors(
    useSensor(PointerSensor, {
      activationConstraint: {
        distance: 5,
      },
    }),
    useSensor(KeyboardSensor)
  );

  // ---- Helpers ----

  const findColumnByCardId = useCallback(
    (cardId: UniqueIdentifier): Column | undefined => {
      return columns.find((col) =>
        col.cards.some((card) => card.id === cardId)
      );
    },
    [columns]
  );

  const findColumnById = useCallback(
    (id: UniqueIdentifier): Column | undefined => {
      return columns.find((col) => col.id === id);
    },
    [columns]
  );

  // ---- Drag handlers ----

  const handleDragStart = useCallback(
    (event: DragStartEvent) => {
      const { active } = event;
      const activeData = active.data.current;

      if (activeData?.type === 'card') {
        setActiveCard(activeData.card as ProjectCard);
      }
    },
    []
  );

  const handleDragOver = useCallback(
    (event: DragOverEvent) => {
      const { active, over } = event;
      if (!over) return;

      const activeId = active.id;
      const overId = over.id;

      if (activeId === overId) return;

      const activeData = active.data.current;
      const overData = over.data.current;

      // Only handle card drags
      if (activeData?.type !== 'card') return;

      const activeColumnId = activeData.columnId as string;

      // Determine the target column:
      // If dropping over another card, find its column.
      // If dropping over a column itself, use that column.
      let overColumnId: string | undefined;

      if (overData?.type === 'card') {
        overColumnId = overData.columnId as string;
      } else if (overData?.type === 'column') {
        overColumnId = over.id as string;
      } else {
        // The over element might be a column id directly
        const col = findColumnById(overId);
        if (col) {
          overColumnId = col.id;
        }
      }

      if (!overColumnId) return;

      // Moving between different columns
      if (activeColumnId !== overColumnId) {
        setColumns((prev) => {
          const sourceCol = prev.find((col) => col.id === activeColumnId);
          const destCol = prev.find((col) => col.id === overColumnId);
          if (!sourceCol || !destCol) return prev;

          const sourceCards = [...sourceCol.cards];
          const destCards = [...destCol.cards];

          const activeIndex = sourceCards.findIndex(
            (card) => card.id === activeId
          );
          if (activeIndex === -1) return prev;

          const [movedCard] = sourceCards.splice(activeIndex, 1);

          // Find the insertion index in the destination
          let destIndex = destCards.length; // default: append
          if (overData?.type === 'card') {
            const overIndex = destCards.findIndex(
              (card) => card.id === overId
            );
            if (overIndex !== -1) {
              destIndex = overIndex;
            }
          }

          destCards.splice(destIndex, 0, movedCard);

          return prev.map((col) => {
            if (col.id === activeColumnId) {
              return {
                ...col,
                cards: sourceCards.map((c, i) => ({ ...c, position: i })),
              };
            }
            if (col.id === overColumnId) {
              return {
                ...col,
                cards: destCards.map((c, i) => ({ ...c, position: i })),
              };
            }
            return col;
          });
        });

        // Update active data's columnId so subsequent events know the new column
        if (active.data.current) {
          active.data.current.columnId = overColumnId;
        }
      }
    },
    [findColumnById]
  );

  // Persist a card move to the backend. Failures are surfaced but the optimistic
  // local state is left in place (a refresh would reconcile).
  const persistMove = useCallback(
    async (cardId: string, columnId: string, position: number) => {
      try {
        await apiFetch(`${projectBase}/cards/${cardId}/move`, {
          method: 'PATCH',
          body: JSON.stringify({ column_id: columnId, position }),
        });
      } catch (err: any) {
        setError(err.message || 'Failed to move card');
      }
    },
    [projectBase]
  );

  const handleDragEnd = useCallback(
    (event: DragEndEvent) => {
      const { active, over } = event;
      setActiveCard(null);

      if (!over) return;

      const activeId = active.id;
      const overId = over.id;

      const activeData = active.data.current;
      const overData = over.data.current;

      if (activeData?.type !== 'card') return;

      // activeData.columnId is kept current by handleDragOver (it is updated when a
      // card crosses into a new column), so it reflects the destination column here.
      const activeColumnId = activeData.columnId as string;

      // Same-column reorder
      let overColumnId: string | undefined;

      if (overData?.type === 'card') {
        overColumnId = overData.columnId as string;
      } else if (overData?.type === 'column') {
        overColumnId = over.id as string;
      } else {
        const col = findColumnById(overId);
        if (col) {
          overColumnId = col.id;
        }
      }

      if (!overColumnId) overColumnId = activeColumnId;

      if (activeColumnId === overColumnId && activeId !== overId) {
        setColumns((prev) => {
          const col = prev.find((c) => c.id === activeColumnId);
          if (!col) return prev;

          const oldIndex = col.cards.findIndex((c) => c.id === activeId);
          const newIndex = col.cards.findIndex((c) => c.id === overId);

          if (oldIndex === -1 || newIndex === -1) return prev;

          const reordered = arrayMove(col.cards, oldIndex, newIndex).map(
            (c, i) => ({ ...c, position: i })
          );

          // Persist the new position of the dragged card.
          const finalIndex = reordered.findIndex((c) => c.id === activeId);
          persistMove(String(activeId), activeColumnId, finalIndex);

          return prev.map((c) =>
            c.id === activeColumnId ? { ...c, cards: reordered } : c
          );
        });
        return;
      }

      // Cross-column moves: local reordering was handled in onDragOver. Read the
      // settled position of the card in its destination column and persist it.
      setColumns((prev) => {
        const destCol = prev.find((c) => c.id === overColumnId);
        const finalIndex = destCol
          ? destCol.cards.findIndex((c) => c.id === activeId)
          : -1;
        if (finalIndex !== -1) {
          persistMove(String(activeId), overColumnId!, finalIndex);
        }
        return prev;
      });
    },
    [findColumnById, persistMove]
  );

  // ---- CRUD handlers ----

  const handleAddColumn = async () => {
    const name = newColumnName.trim();
    if (!name) return;
    setError(null);
    try {
      // POST /repos/{owner}/{repo}/projects/{project_id}/columns — use the returned id.
      const created = await apiFetch<ApiColumnResponse>(
        `${projectBase}/${project.id}/columns`,
        {
          method: 'POST',
          body: JSON.stringify({ name, position: columns.length }),
        }
      );
      setColumns((prev) => [
        ...prev,
        { id: created.id, name: created.name, position: created.position, cards: [] },
      ]);
      setNewColumnName('');
      setIsAddingColumn(false);
    } catch (err: any) {
      setError(err.message || 'Failed to create column');
    }
  };

  const handleAddCard = async (columnId: string) => {
    const note = newCardContent.trim();
    if (!note) return;
    setError(null);
    const position = columns.find((col) => col.id === columnId)?.cards.length || 0;
    try {
      // POST /repos/{owner}/{repo}/projects/columns/{column_id}/cards — use the returned id.
      const created = await apiFetch<ApiCardResponse>(
        `${projectBase}/columns/${columnId}/cards`,
        {
          method: 'POST',
          body: JSON.stringify({ note, position }),
        }
      );
      const newCard: ProjectCard = {
        id: created.id,
        position: created.position,
        issue: null,
        note: created.note ?? note,
      };
      setColumns((prev) =>
        prev.map((col) =>
          col.id === columnId ? { ...col, cards: [...col.cards, newCard] } : col
        )
      );
      setNewCardContent('');
      setIsAddingCard(null);
    } catch (err: any) {
      setError(err.message || 'Failed to create card');
    }
  };

  const handleDeleteCard = async (columnId: string, cardId: string) => {
    setError(null);
    // Optimistic removal; restore on failure.
    const snapshot = columns;
    setColumns((prev) =>
      prev.map((col) =>
        col.id === columnId
          ? { ...col, cards: col.cards.filter((card) => card.id !== cardId) }
          : col
      )
    );
    try {
      // DELETE /repos/{owner}/{repo}/projects/cards/{card_id}
      await apiFetch(`${projectBase}/cards/${cardId}`, { method: 'DELETE' });
    } catch (err: any) {
      setError(err.message || 'Failed to delete card');
      setColumns(snapshot);
    }
  };

  const handleDeleteColumn = async (columnId: string) => {
    setError(null);
    const snapshot = columns;
    setColumns((prev) => prev.filter((col) => col.id !== columnId));
    try {
      // DELETE /repos/{owner}/{repo}/projects/columns/{column_id}
      await apiFetch(`${projectBase}/columns/${columnId}`, { method: 'DELETE' });
    } catch (err: any) {
      setError(err.message || 'Failed to delete column');
      setColumns(snapshot);
    }
  };

  // Collect all item ids (cards + columns) for the DndContext
  const allItemIds = useMemo(
    () => columns.map((col) => col.id),
    [columns]
  );

  return (
    <div className={embedded ? 'flex min-h-0 flex-1 flex-col' : 'h-screen flex flex-col'}>
      {/* Header (the repo Board page shows its own) */}
      {!embedded && (
      <div className="border-b bg-background/95 backdrop-blur supports-[backdrop-filter]:bg-background/60">
        <div className="container mx-auto px-4 py-4">
          <div className="flex items-center justify-between">
            <div className="space-y-1">
              <div className="flex items-center space-x-3">
                <h1 className="t-h1">{project.title}</h1>
                <Badge variant={project.state === 'open' ? 'default' : 'secondary'}>
                  {project.state}
                </Badge>
              </div>
              {project.description && (
                <p className="text-muted-foreground">{project.description}</p>
              )}
            </div>
            <div className="flex items-center space-x-3">
              {/* View toggle */}
              <div className="flex border rounded-lg overflow-hidden">
                <span className="flex items-center gap-1.5 px-3 py-1.5 text-sm font-medium bg-primary text-primary-foreground">
                  <Kanban className="h-4 w-4" />
                  Board
                </span>
                <Link
                  href={`/projects/${project.id}/gantt`}
                  className="flex items-center gap-1.5 px-3 py-1.5 text-sm font-medium hover:bg-muted text-muted-foreground transition-colors border-l"
                >
                  <BarChart3 className="h-4 w-4" />
                  Gantt
                </Link>
              </div>
              <div className="text-sm text-muted-foreground">
                {doneCards} / {totalCards} cards completed
              </div>
              <div className="flex -space-x-1">
                {[project.owner, ...project.collaborators].slice(0, 4).map((collaborator, index) => (
                  <Avatar key={index} className="h-8 w-8 border-2 border-background">
                    <AvatarFallback className="text-xs">
                      {collaborator.username.charAt(0).toUpperCase()}
                    </AvatarFallback>
                  </Avatar>
                ))}
              </div>
            </div>
          </div>
        </div>
      </div>
      )}

      {/* Error banner */}
      {error && (
        <div className={embedded ? 'pb-3' : 'container mx-auto px-4 pt-3'}>
          <div className="rounded-md border border-red-200 bg-red-50 p-3 flex items-center justify-between">
            <p className="text-sm text-red-700">{error}</p>
            <Button variant="ghost" size="sm" className="h-6 px-2" onClick={() => setError(null)}>
              Dismiss
            </Button>
          </div>
        </div>
      )}

      {/* Kanban Board */}
      <div className={embedded ? 'min-h-0 flex-1 overflow-x-auto' : 'flex-1 overflow-x-auto'}>
        <div className="min-w-max h-full">
          <DndContext
            sensors={sensors}
            collisionDetection={closestCorners}
            onDragStart={handleDragStart}
            onDragOver={handleDragOver}
            onDragEnd={handleDragEnd}
          >
            <div className={embedded ? 'flex h-full items-start gap-3 pb-1' : 'flex gap-6 p-6 h-full'}>
              {/* Columns */}
              <SortableContext items={allItemIds} strategy={verticalListSortingStrategy}>
                {columns.map((column) => (
                  <DroppableColumn
                    key={column.id}
                    column={column}
                    onDeleteColumn={handleDeleteColumn}
                    onDeleteCard={handleDeleteCard}
                    isAddingCard={isAddingCard}
                    setIsAddingCard={setIsAddingCard}
                    newCardContent={newCardContent}
                    setNewCardContent={setNewCardContent}
                    onAddCard={handleAddCard}
                    compact={embedded}
                  />
                ))}
              </SortableContext>

              {/* Add Column */}
              {isAddingColumn ? (
                <div className={embedded ? 'flex w-72 flex-col' : 'flex flex-col w-80'}>
                  <Card className="border-dashed">
                    <CardContent className="p-4 space-y-3">
                      <Input
                        placeholder="Enter column name..."
                        value={newColumnName}
                        onChange={(e) => setNewColumnName(e.target.value)}
                        onKeyDown={(e) => e.key === 'Enter' && handleAddColumn()}
                      />
                      <div className="flex items-center space-x-2">
                        <Button size="sm" onClick={handleAddColumn}>
                          Add column
                        </Button>
                        <Button
                          variant="outline"
                          size="sm"
                          onClick={() => setIsAddingColumn(false)}
                        >
                          Cancel
                        </Button>
                      </div>
                    </CardContent>
                  </Card>
                </div>
              ) : (
                <div className={embedded ? 'flex items-start' : 'flex items-start pt-12'}>
                  <Button
                    variant="outline"
                    className={embedded ? 'h-10 w-72 border-dashed text-[13px] text-muted-foreground' : 'w-80 h-12 border-dashed'}
                    onClick={() => setIsAddingColumn(true)}
                  >
                    <Plus className="h-4 w-4 mr-2" />
                    Add another column
                  </Button>
                </div>
              )}
            </div>

            {/* Drag Overlay - visual feedback while dragging */}
            <DragOverlay>
              {activeCard ? (
                <Card className="cursor-grabbing shadow-xl rotate-2 w-80 opacity-90">
                  <CardContent className="p-4">
                    <div className="flex items-start">
                      <CardInner card={activeCard} />
                    </div>
                  </CardContent>
                </Card>
              ) : null}
            </DragOverlay>
          </DndContext>
        </div>
      </div>
    </div>
  );
}
