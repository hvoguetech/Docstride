'use client';

/**
 * Settings › Feedback types (docs/agent-loop-plan.md, step 5 follow-up).
 *
 * The kinds of feedback people give on an issue, and what each one does: whether it sends the work back,
 * keeps the issue from being closed, can only be dropped by a person, and counts in Agents live. Blocker,
 * Should and Nit come built in (they can be renamed, recoloured, changed and hidden, never deleted); the
 * workspace owner or an admin adds more. A note stores only its type, so a change here reaches every open
 * note at once. Everyone in the workspace can read this page; the API enforces who can change it.
 */

import { useId, useRef, useState } from 'react';
import { useParams } from 'next/navigation';
import { toast } from 'sonner';
import { Eye, EyeOff, Pencil, Plus, Trash2 } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { apiFetch, useApi } from '@/lib/use-api';
import { cn } from '@/lib/utils';
import {
  BEHAVIOURS, TYPE_COLORS, behaviourSummary, keyFromLabel, typeTone, type Behaviour, type FeedbackType, type TypeColor,
} from '@/lib/feedback-types';

interface Payload { types: FeedbackType[]; can_manage: boolean }
type Draft = { label: string; color: string } & Record<Behaviour, boolean>;

const errText = (e: unknown) => (e instanceof Error ? e.message : 'Something went wrong');
const COLOR_NAME: Record<TypeColor, string> = { red: 'Red', amber: 'Amber', grey: 'Grey', blue: 'Blue', green: 'Green', purple: 'Purple' };

const toDraft = (t?: FeedbackType): Draft => ({
  label: t?.label ?? '', color: t?.color ?? 'grey',
  sends_back: !!t?.sends_back, blocks_closing: !!t?.blocks_closing, person_only_drop: !!t?.person_only_drop, counts_in_live: !!t?.counts_in_live,
});

/** A key for a new type from its name, not already taken ("Design review" → design_review, then design_review2…). */
function uniqueKey(label: string, taken: Set<string>) {
  const base = keyFromLabel(label) || 'type';
  let key = base;
  for (let n = 2; taken.has(key); n++) key = base.slice(0, 16 - String(n).length) + n;
  return key;
}

function Chip({ label, color }: { label: string; color: string }) {
  return (
    <span className={cn('inline-flex h-5 max-w-[160px] items-center truncate rounded px-1.5 text-[10.5px] font-bold uppercase tracking-wide ring-1 ring-inset', typeTone(color))}>
      {label || 'New type'}
    </span>
  );
}

/** Name, colour and the four behaviours — the same fields to add a type and to change one. */
function TypeFields({ draft, onChange, idPrefix, nameLabel }: {
  draft: Draft; onChange: (d: Draft) => void; idPrefix: string; nameLabel: string;
}) {
  const set = (patch: Partial<Draft>) => onChange({ ...draft, ...patch });
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-end gap-x-6 gap-y-3">
        <div className="space-y-1">
          <label htmlFor={`${idPrefix}-name`} className="text-[12px] font-medium text-foreground/80">{nameLabel}</label>
          <Input id={`${idPrefix}-name`} value={draft.label} maxLength={40} onChange={(e) => set({ label: e.target.value })}
            placeholder="e.g. Design review" className="h-8 w-60" />
        </div>
        <div className="space-y-1">
          <span id={`${idPrefix}-colour`} className="text-[12px] font-medium text-foreground/80">Colour</span>
          <div role="radiogroup" aria-labelledby={`${idPrefix}-colour`} className="flex items-center gap-1.5">
            {TYPE_COLORS.map((c) => (
              <button key={c} type="button" role="radio" aria-checked={draft.color === c} aria-label={COLOR_NAME[c]} title={COLOR_NAME[c]}
                onClick={() => set({ color: c })}
                className={cn('h-6 w-9 rounded ring-1 ring-inset outline-none focus-visible:ring-2 focus-visible:ring-ring', typeTone(c),
                  draft.color === c && 'ring-2 ring-primary ring-offset-1 ring-offset-background')}>
                <span aria-hidden className="text-[10px] font-bold">{draft.color === c ? '✓' : ''}</span>
              </button>
            ))}
          </div>
        </div>
      </div>
      <fieldset className="space-y-1.5">
        <legend className="text-[12px] font-medium text-foreground/80">What it does</legend>
        {BEHAVIOURS.map((b) => {
          const forced = b.key === 'blocks_closing' && draft.sends_back;     // sending back always blocks closing
          const id = `${idPrefix}-${b.key}`;
          return (
            <div key={b.key} className="flex items-start gap-2">
              <input id={id} type="checkbox" checked={draft[b.key] || forced} disabled={forced}
                onChange={(e) => set(b.key === 'sends_back' && e.target.checked
                  ? { sends_back: true, blocks_closing: true } : { [b.key]: e.target.checked } as Partial<Draft>)}
                className="mt-0.5 h-4 w-4 shrink-0 accent-[hsl(var(--primary))]" />
              <label htmlFor={id} className="min-w-0 text-[13px]">
                <span className="font-medium">{b.label}</span>
                <span className="block text-[12px] leading-[17px] text-muted-foreground">
                  {b.help}{forced && ' (On, because it sends the work back.)'}
                </span>
              </label>
            </div>
          );
        })}
      </fieldset>
    </div>
  );
}

export default function FeedbackTypesPage() {
  const { slug } = useParams<{ slug: string }>();
  const { data, loading, error, refetch } = useApi<Payload>(`/workspaces/${slug}/feedback-types`);
  const types = data?.types ?? [];
  const canManage = !!data?.can_manage;
  const base = `/workspaces/${slug}/feedback-types`;

  const [editing, setEditing] = useState<string | null>(null);
  const [draft, setDraft] = useState<Draft>(toDraft());
  const [creating, setCreating] = useState(false);
  const [fresh, setFresh] = useState<Draft>(toDraft());
  const [confirmDelete, setConfirmDelete] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const newBtn = useRef<HTMLButtonElement>(null);
  const ids = useId();

  const act = async (fn: () => Promise<unknown>, ok: string) => {
    setBusy(true);
    try { await fn(); toast.success(ok); await refetch(); return true; } catch (e) { toast.error(errText(e)); return false; } finally { setBusy(false); }
  };

  const open = (t: FeedbackType) => { setEditing(t.key); setDraft(toDraft(t)); setConfirmDelete(null); setCreating(false); };
  const closeEditor = () => { setEditing(null); setConfirmDelete(null); };

  const saveChanges = (t: FeedbackType) => act(async () => {
    await apiFetch(`${base}/${t.key}`, { method: 'PATCH', body: JSON.stringify({ ...draft, label: draft.label.trim() }) });
    closeEditor();
  }, `Saved ${draft.label.trim() || t.label}`);

  const create = async () => {
    const label = fresh.label.trim();
    if (!label) return;
    const key = uniqueKey(label, new Set(types.map((t) => t.key)));
    const ok = await act(() => apiFetch(base, { method: 'POST', body: JSON.stringify({ key, ...fresh, label }) }), `Added ${label}`);
    if (ok) { setCreating(false); setFresh(toDraft()); requestAnimationFrame(() => newBtn.current?.focus()); }
  };

  const visible = types.filter((t) => !t.hidden).length;

  return (
    <div className="space-y-4">
      <div className="flex items-start gap-4">
        <div className="min-w-0 flex-1">
          <h2 className="text-[15px] font-semibold">Feedback types</h2>
          <p className="text-[13px] text-foreground/70">
            The kinds of feedback people give on an issue, and what each one does — whether it sends the work back, keeps the issue
            from being closed, or can only be dropped by a person. Blocker, Should and Nit come built in; add your own.
            A change applies to every note already given.
          </p>
        </div>
        {canManage && !creating && (
          <Button ref={newBtn} size="sm" variant="outline" className="h-8 gap-1" onClick={() => { setCreating(true); closeEditor(); }}>
            <Plus aria-hidden className="h-3.5 w-3.5" /> New type
          </Button>
        )}
      </div>

      {data && !canManage && (
        <p className="rounded-md bg-muted px-3 py-2 text-[13px] text-foreground/80" role="note">
          Only the workspace owner or an admin can change feedback types.
        </p>
      )}
      {error && !data && <p role="alert" className="text-[13px] text-destructive">Couldn’t load the feedback types: {error}</p>}
      {loading && !data && <p className="text-[13px] text-muted-foreground">Loading…</p>}

      {creating && (
        <form aria-label="New feedback type" className="space-y-3 rounded-lg border bg-card p-4"
          onSubmit={(e) => { e.preventDefault(); void create(); }}
          onKeyDown={(e) => { if (e.key === 'Escape') { setCreating(false); setFresh(toDraft()); requestAnimationFrame(() => newBtn.current?.focus()); } }}>
          <TypeFields draft={fresh} onChange={setFresh} idPrefix={`${ids}-new`} nameLabel="Name" />
          <div className="flex items-center gap-2">
            <Chip label={fresh.label} color={fresh.color} />
            <span className="text-[12px] text-muted-foreground">{behaviourSummary(fresh)}</span>
            <Button type="button" size="sm" variant="ghost" className="ml-auto h-8" onClick={() => { setCreating(false); setFresh(toDraft()); }}>Cancel</Button>
            <Button type="submit" size="sm" className="h-8" disabled={!fresh.label.trim() || busy}>Add type</Button>
          </div>
        </form>
      )}

      {data && (
        <ul aria-label="Feedback types" className="divide-y overflow-hidden rounded-lg border bg-card">
          {types.map((t) => {
            const on = editing === t.key;
            return (
              <li key={t.key} className={cn(on && 'bg-primary/[0.04]')}>
                <div className="flex flex-wrap items-center gap-x-3 gap-y-1 px-3 py-2.5">
                  <span className="w-[132px] shrink-0"><Chip label={t.label} color={t.color} /></span>
                  <span className={cn('min-w-0 flex-1 text-[13px]', t.hidden && 'text-muted-foreground')}>
                    {behaviourSummary(t)}
                    {t.is_builtin && <span className="ml-2 rounded-full bg-accent px-2 py-0.5 text-[11px] font-semibold text-accent-foreground">Built in</span>}
                    {t.hidden && <span className="ml-2 rounded-full bg-muted px-2 py-0.5 text-[11px] font-semibold text-muted-foreground">Hidden</span>}
                  </span>
                  <span className="text-[12px] text-muted-foreground">{t.used ?? 0} note{t.used === 1 ? '' : 's'}</span>
                  {canManage && (
                    <span className="flex items-center gap-1">
                      <Button type="button" size="sm" variant="ghost" className="h-7 gap-1 px-2" aria-expanded={on}
                        aria-label={`${on ? 'Close' : 'Edit'} ${t.label}`} onClick={() => (on ? closeEditor() : open(t))}>
                        <Pencil aria-hidden className="h-3.5 w-3.5" /> {on ? 'Close' : 'Edit'}
                      </Button>
                      <Button type="button" size="sm" variant="ghost" className="h-7 gap-1 px-2" disabled={busy || (!t.hidden && visible <= 1)}
                        aria-label={`${t.hidden ? 'Show' : 'Hide'} ${t.label}`}
                        title={!t.hidden && visible <= 1 ? 'Keep at least one type visible' : undefined}
                        onClick={() => act(() => apiFetch(`${base}/${t.key}`, { method: 'PATCH', body: JSON.stringify({ hidden: !t.hidden }) }),
                          t.hidden ? `${t.label} is back in the list` : `${t.label} is hidden from new feedback`)}>
                        {t.hidden ? <Eye aria-hidden className="h-3.5 w-3.5" /> : <EyeOff aria-hidden className="h-3.5 w-3.5" />}
                        {t.hidden ? 'Show' : 'Hide'}
                      </Button>
                    </span>
                  )}
                </div>

                {on && canManage && (
                  <div className="space-y-3 border-t bg-muted/30 px-4 py-3">
                    <TypeFields draft={draft} onChange={setDraft} idPrefix={`${ids}-${t.key}`} nameLabel="Name" />
                    <div className="flex flex-wrap items-center gap-2">
                      <Button type="button" size="sm" className="h-8" disabled={!draft.label.trim() || busy} onClick={() => void saveChanges(t)}>Save changes</Button>
                      <Button type="button" size="sm" variant="ghost" className="h-8" onClick={closeEditor}>Cancel</Button>
                      {!t.is_builtin && (
                        confirmDelete === t.key ? (
                          <span className="ml-auto flex items-center gap-2 text-[13px]">
                            Delete {t.label}?
                            <Button type="button" size="sm" variant="destructive" className="h-8" disabled={busy}
                              onClick={() => act(async () => { await apiFetch(`${base}/${t.key}`, { method: 'DELETE' }); closeEditor(); }, `Deleted ${t.label}`)}>Yes, delete</Button>
                            <Button type="button" size="sm" variant="ghost" className="h-8" onClick={() => setConfirmDelete(null)}>Keep it</Button>
                          </span>
                        ) : (
                          <span className="ml-auto flex items-center gap-2">
                            {!t.can_delete && <span className="text-[12px] text-muted-foreground">{t.used} note{t.used === 1 ? '' : 's'} use it — hide it instead of deleting.</span>}
                            <Button type="button" size="sm" variant="ghost" className="h-8 gap-1 text-destructive hover:text-destructive" disabled={!t.can_delete || busy}
                              onClick={() => setConfirmDelete(t.key)}>
                              <Trash2 aria-hidden className="h-3.5 w-3.5" /> Delete
                            </Button>
                          </span>
                        )
                      )}
                    </div>
                  </div>
                )}
              </li>
            );
          })}
        </ul>
      )}
      {data && <p className="text-[12px] text-muted-foreground">Hidden types stay on the notes that already have them; they just aren’t offered for new feedback.</p>}
    </div>
  );
}
