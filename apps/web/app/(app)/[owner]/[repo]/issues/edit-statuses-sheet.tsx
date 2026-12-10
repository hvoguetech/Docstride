'use client';
/**
 * Edit statuses — the side panel the board's "Edit statuses" button opens (workspace owner / admin only).
 *
 * Predefined statuses (To do, In progress, Waiting, Blocked, Dev done, Closed) can't be renamed, recoloured or
 * deleted; To do and Closed can't be hidden, To do stays first and Closed last. Custom statuses go before
 * Closed and can be renamed, recoloured, hidden, reordered and deleted — deleting one that issues are in asks
 * where to move them.
 */
import { useEffect, useState } from 'react';
import { toast } from 'sonner';
import {
  DndContext, KeyboardSensor, PointerSensor, closestCenter, useSensor, useSensors, type DragEndEvent,
} from '@dnd-kit/core';
import {
  SortableContext, arrayMove, sortableKeyboardCoordinates, useSortable, verticalListSortingStrategy,
} from '@dnd-kit/sortable';
import { CSS } from '@dnd-kit/utilities';
import { Check, GripVertical, Lock, Pencil, Plus, Trash2, X } from 'lucide-react';
import { apiFetch } from '@/lib/use-api';
import { cn } from '@/lib/utils';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from '@/components/ui/sheet';
import {
  STATUS_COLORS, STATUS_COLOR_NAME, STATUS_DOT, type RepoStatus, type StatusesPayload,
} from '@/lib/repo-statuses';

const FIXED = new Set(['open', 'closed']);

type Props = {
  owner: string;
  repo: string;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  statuses: RepoStatus[];
  /** Called with the new list after every change; `issuesMoved` when a delete moved issues. */
  onChanged: (payload: StatusesPayload, issuesMoved?: boolean) => void;
};

function Dot({ color, className }: { color: string; className?: string }) {
  return <span aria-hidden className={cn('h-2.5 w-2.5 shrink-0 rounded-full', STATUS_DOT[color] ?? STATUS_DOT.grey, className)} />;
}

function ColourPicker({ value, onChange, idPrefix }: { value: string; onChange: (c: string) => void; idPrefix: string }) {
  return (
    <div role="radiogroup" aria-labelledby={`${idPrefix}-colour`} className="flex flex-wrap items-center gap-1.5">
      {STATUS_COLORS.map((c) => (
        <button
          key={c}
          type="button"
          role="radio"
          aria-checked={value === c}
          aria-label={STATUS_COLOR_NAME[c]}
          title={STATUS_COLOR_NAME[c]}
          onClick={() => onChange(c)}
          className={cn(
            'grid h-6 w-6 place-items-center rounded-full outline-none focus-visible:ring-2 focus-visible:ring-ring',
            value === c && 'ring-2 ring-primary ring-offset-2 ring-offset-background',
          )}
        >
          <Dot color={c} className="h-4 w-4" />
        </button>
      ))}
    </div>
  );
}

function Switch({ checked, disabled, onChange, label, title }: {
  checked: boolean; disabled?: boolean; onChange: (v: boolean) => void; label: string; title?: string;
}) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      aria-label={label}
      title={title}
      disabled={disabled}
      onClick={() => onChange(!checked)}
      className={cn(
        'relative inline-flex h-[18px] w-8 shrink-0 items-center rounded-full transition-colors outline-none',
        'focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-1 focus-visible:ring-offset-background',
        checked ? 'bg-primary' : 'bg-muted-foreground/30',
        disabled && 'cursor-not-allowed opacity-50',
      )}
    >
      <span className={cn('inline-block h-3.5 w-3.5 rounded-full bg-background shadow transition-transform',
        checked ? 'translate-x-[16px]' : 'translate-x-[2px]')} />
    </button>
  );
}

function Row({ s, statuses, busy, act, url }: {
  s: RepoStatus;
  statuses: RepoStatus[];
  busy: boolean;
  act: (fn: () => Promise<StatusesPayload>, done?: string, moved?: boolean) => Promise<boolean>;
  /** This status's URL: /repos/{owner}/{repo}/statuses/{key}. */
  url: string;
}) {
  const fixed = FIXED.has(s.key);
  const { attributes, listeners, setNodeRef, setActivatorNodeRef, transform, transition, isDragging } =
    useSortable({ id: s.key, disabled: fixed });
  const [mode, setMode] = useState<'view' | 'edit' | 'delete'>('view');
  const [label, setLabel] = useState(s.label);
  const [color, setColor] = useState(s.color);
  const targets = statuses.filter((t) => t.key !== s.key && !t.hidden);
  const [moveTo, setMoveTo] = useState(targets.find((t) => t.key === 'open')?.key ?? targets[0]?.key ?? '');

  useEffect(() => { if (mode === 'edit') { setLabel(s.label); setColor(s.color); } }, [mode, s.label, s.color]);

  const save = async () => {
    const ok = await act(() => apiFetch(url, { method: 'PATCH', body: JSON.stringify({ label: label.trim(), color }) }),
      `Saved ${label.trim()}`);
    if (ok) setMode('view');
  };
  const remove = async () => {
    const q = s.issue_count > 0 ? `?move_to=${encodeURIComponent(moveTo)}` : '';
    await act(() => apiFetch(`${url}${q}`, { method: 'DELETE' }), `Deleted ${s.label}`, s.issue_count > 0);
  };

  return (
    <li
      ref={setNodeRef}
      style={{ transform: CSS.Transform.toString(transform), transition }}
      className={cn('bg-card', isDragging && 'relative z-10 shadow-lg ring-1 ring-border')}
    >
      <div className="flex min-h-11 items-center gap-2 px-2.5 py-1.5">
        <button
          ref={setActivatorNodeRef}
          type="button"
          {...attributes}
          {...listeners}
          aria-label={fixed ? `${s.label} stays ${s.key === 'open' ? 'first' : 'last'}` : `Reorder ${s.label}`}
          disabled={fixed || busy}
          className={cn('grid h-6 w-5 shrink-0 place-items-center rounded text-muted-foreground outline-none focus-visible:ring-2 focus-visible:ring-ring',
            fixed ? 'cursor-default opacity-30' : 'cursor-grab hover:text-foreground active:cursor-grabbing')}
        >
          <GripVertical aria-hidden className="h-3.5 w-3.5" />
        </button>
        <Dot color={s.color} />
        <span className={cn('min-w-0 flex-1 truncate text-[13px] font-medium', s.hidden && 'text-muted-foreground')}>
          {s.label}
          {s.hidden && <span className="ml-2 rounded-full bg-muted px-1.5 py-0.5 text-[10.5px] font-semibold text-muted-foreground">Hidden</span>}
        </span>
        <span className="w-14 shrink-0 text-right text-[11.5px] tabular-nums text-muted-foreground" title="Issues in this status">
          {s.issue_count} {s.issue_count === 1 ? 'issue' : 'issues'}
        </span>
        <span className="flex w-[60px] shrink-0 items-center justify-end gap-0.5">
          {s.predefined ? (
            <span className="grid h-7 w-7 place-items-center text-muted-foreground/70" title="Predefined: can't be renamed, recoloured or deleted">
              <Lock aria-label="Predefined" className="h-3.5 w-3.5" />
            </span>
          ) : (
            <>
              <Button type="button" size="icon" variant="ghost" className="h-7 w-7" disabled={busy}
                aria-label={`Edit ${s.label}`} aria-expanded={mode === 'edit'}
                onClick={() => setMode(mode === 'edit' ? 'view' : 'edit')}>
                <Pencil aria-hidden className="h-3.5 w-3.5" />
              </Button>
              <Button type="button" size="icon" variant="ghost" className="h-7 w-7 text-muted-foreground hover:text-red-600" disabled={busy}
                aria-label={`Delete ${s.label}`} aria-expanded={mode === 'delete'}
                onClick={() => setMode(mode === 'delete' ? 'view' : 'delete')}>
                <Trash2 aria-hidden className="h-3.5 w-3.5" />
              </Button>
            </>
          )}
        </span>
        <Switch
          checked={!s.hidden}
          disabled={fixed || busy}
          label={`Show ${s.label} on the board`}
          title={fixed ? `${s.label} is always shown` : s.hidden ? 'Hidden — click to show' : 'Shown — click to hide'}
          onChange={(v) => act(() => apiFetch(url, { method: 'PATCH', body: JSON.stringify({ hidden: !v }) }),
            v ? `${s.label} is shown` : `${s.label} is hidden`)}
        />
      </div>

      {mode === 'edit' && (
        <div className="space-y-3 border-t bg-muted/30 px-3 py-3">
          <div className="space-y-1">
            <label htmlFor={`st-${s.key}-name`} className="text-[12px] font-medium text-foreground/80">Name</label>
            <Input id={`st-${s.key}-name`} value={label} maxLength={40} onChange={(e) => setLabel(e.target.value)} className="h-8"
              onKeyDown={(e) => { if (e.key === 'Enter' && label.trim()) save(); }} />
          </div>
          <div className="space-y-1">
            <span id={`st-${s.key}-colour`} className="text-[12px] font-medium text-foreground/80">Colour</span>
            <ColourPicker value={color} onChange={setColor} idPrefix={`st-${s.key}`} />
          </div>
          <div className="flex justify-end gap-2">
            <Button type="button" size="sm" variant="ghost" className="h-7" onClick={() => setMode('view')}>Cancel</Button>
            <Button type="button" size="sm" className="h-7 gap-1" disabled={busy || !label.trim()} onClick={save}>
              <Check aria-hidden className="h-3.5 w-3.5" /> Save
            </Button>
          </div>
        </div>
      )}

      {mode === 'delete' && (
        <div className="space-y-2.5 border-t bg-red-50/60 px-3 py-3 dark:bg-red-950/20">
          {s.issue_count > 0 ? (
            <>
              <p className="text-[12.5px]">
                {s.issue_count} open issue{s.issue_count === 1 ? ' is' : 's are'} in <strong>{s.label}</strong>. Move {s.issue_count === 1 ? 'it' : 'them'} to:
              </p>
              <select
                aria-label="Move issues to"
                value={moveTo}
                onChange={(e) => setMoveTo(e.target.value)}
                className="h-8 w-full rounded-md border border-input bg-background px-2 text-[13px] outline-none focus-visible:ring-2 focus-visible:ring-ring"
              >
                {targets.map((t) => <option key={t.key} value={t.key}>{t.label}</option>)}
              </select>
            </>
          ) : (
            <p className="text-[12.5px]">Delete <strong>{s.label}</strong>? No open issues are in it.</p>
          )}
          <div className="flex justify-end gap-2">
            <Button type="button" size="sm" variant="ghost" className="h-7" onClick={() => setMode('view')}>Cancel</Button>
            <Button type="button" size="sm" variant="destructive" className="h-7 gap-1" disabled={busy || (s.issue_count > 0 && !moveTo)} onClick={remove}>
              <Trash2 aria-hidden className="h-3.5 w-3.5" /> {s.issue_count > 0 ? 'Move and delete' : 'Delete'}
            </Button>
          </div>
        </div>
      )}
    </li>
  );
}

export function EditStatusesSheet({ owner, repo, open, onOpenChange, statuses, onChanged }: Props) {
  const base = `/repos/${owner}/${repo}/statuses`;
  const [order, setOrder] = useState<RepoStatus[]>(statuses);
  const [busy, setBusy] = useState(false);
  const [adding, setAdding] = useState(false);
  const [newLabel, setNewLabel] = useState('');
  const [newColor, setNewColor] = useState<string>('teal');
  useEffect(() => { setOrder(statuses); }, [statuses]);

  const sensors = useSensors(
    useSensor(PointerSensor, { activationConstraint: { distance: 4 } }),
    useSensor(KeyboardSensor, { coordinateGetter: sortableKeyboardCoordinates }),
  );

  // Every change goes through here: it returns the new list, which the board takes over.
  const act = async (fn: () => Promise<StatusesPayload>, done?: string, moved?: boolean): Promise<boolean> => {
    setBusy(true);
    try {
      const payload = await fn();
      onChanged(payload, moved);
      if (done) toast.success(done);
      return true;
    } catch (e: any) {
      toast.error(e?.message || 'Could not save the change');
      return false;
    } finally {
      setBusy(false);
    }
  };
  const onDragEnd = async ({ active, over }: DragEndEvent) => {
    if (!over || active.id === over.id) return;
    const from = order.findIndex((s) => s.key === active.id);
    let to = order.findIndex((s) => s.key === over.id);
    to = Math.min(Math.max(to, 1), order.length - 2);   // To do stays first, Closed last
    if (from === to) return;
    const prev = order;
    const next = arrayMove(order, from, to);
    setOrder(next);
    const ok = await act(() => apiFetch(`${base}/order`, { method: 'PUT', body: JSON.stringify({ keys: next.map((s) => s.key) }) }));
    if (!ok) setOrder(prev);
  };

  const add = async () => {
    const ok = await act(() => apiFetch(base, { method: 'POST', body: JSON.stringify({ label: newLabel.trim(), color: newColor }) }),
      `Added ${newLabel.trim()}`);
    if (ok) { setNewLabel(''); setAdding(false); }
  };

  return (
    <Sheet open={open} onOpenChange={onOpenChange}>
      <SheetContent side="right" className="flex w-full flex-col gap-0 p-0 sm:max-w-[440px]">
        <SheetHeader className="space-y-1 border-b px-5 pb-4 pt-5 text-left">
          <SheetTitle className="text-[16px]">Edit statuses</SheetTitle>
          <SheetDescription className="text-[12.5px]">
            The statuses issues in {repo} can be in, and the board&apos;s columns in order. Hidden statuses get no
            column and can&apos;t be picked; issues already in them stay.
          </SheetDescription>
        </SheetHeader>

        <div className="min-h-0 flex-1 space-y-4 overflow-y-auto px-5 py-4">
          <DndContext sensors={sensors} collisionDetection={closestCenter} onDragEnd={onDragEnd}>
            <SortableContext items={order.map((s) => s.key)} strategy={verticalListSortingStrategy}>
              <ul aria-label="Statuses" className="divide-y overflow-hidden rounded-lg border">
                {order.map((s) => (
                  <Row
                    key={s.key}
                    s={s}
                    statuses={order}
                    busy={busy}
                    act={act}
                    url={`${base}/${encodeURIComponent(s.key)}`}
                  />
                ))}
              </ul>
            </SortableContext>
          </DndContext>

          {adding ? (
            <div className="space-y-3 rounded-lg border bg-muted/30 p-3">
              <div className="space-y-1">
                <label htmlFor="st-new-name" className="text-[12px] font-medium text-foreground/80">Name</label>
                <Input id="st-new-name" autoFocus value={newLabel} maxLength={40} placeholder="e.g. In review"
                  onChange={(e) => setNewLabel(e.target.value)} className="h-8"
                  onKeyDown={(e) => { if (e.key === 'Enter' && newLabel.trim()) add(); }} />
              </div>
              <div className="space-y-1">
                <span id="st-new-colour" className="text-[12px] font-medium text-foreground/80">Colour</span>
                <ColourPicker value={newColor} onChange={setNewColor} idPrefix="st-new" />
              </div>
              <p className="text-[11.5px] text-muted-foreground">It goes just before Closed and keeps issues open.</p>
              <div className="flex justify-end gap-2">
                <Button type="button" size="sm" variant="ghost" className="h-7 gap-1" onClick={() => { setAdding(false); setNewLabel(''); }}>
                  <X aria-hidden className="h-3.5 w-3.5" /> Cancel
                </Button>
                <Button type="button" size="sm" className="h-7 gap-1" disabled={busy || !newLabel.trim()} onClick={add}>
                  <Plus aria-hidden className="h-3.5 w-3.5" /> Add status
                </Button>
              </div>
            </div>
          ) : (
            <Button type="button" variant="outline" size="sm" className="h-8 gap-1.5" onClick={() => setAdding(true)} disabled={busy}>
              <Plus aria-hidden className="h-3.5 w-3.5" /> Add status
            </Button>
          )}

          <p className="text-[11.5px] leading-relaxed text-muted-foreground">
            <Lock aria-hidden className="mr-1 inline h-3 w-3 align-[-2px]" />
            Predefined statuses can&apos;t be renamed, recoloured or deleted. To do and Closed are always shown; To do
            stays first and Closed last. Only Closed closes an issue.
          </p>
        </div>
      </SheetContent>
    </Sheet>
  );
}

