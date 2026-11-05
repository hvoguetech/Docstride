'use client';

/*
 * PhaseEditor — edit a list of phases (docs/agent-loop-plan.md, step 1). Used by Settings › Tracks & phases
 * (a track's phases, with the command each runs on hand-off) and by the issue page's Customize phases dialog
 * (one issue's phases, with named people and agents as owners). Each row: move up / down, name, owner,
 * what it produces, and (settings) the auto command. The API validates; this keeps the list tidy.
 *
 * With `origin` (a track that extends another, §2.3) each row says where it comes from — from the parent,
 * changed (with a reset), or added here — phases from the parent keep the parent's order, and the parent's
 * phases removed here are listed with Restore.
 */

import { useRef } from 'react';
import { ArrowDown, ArrowUp, CornerDownRight, EyeOff, Plus, RotateCcw, Trash2 } from 'lucide-react';
import { cn } from '@/lib/utils';
import {
  AGENT_ROLES, DEFAULT_SUGGESTIONS, ownerFromValue, ownerValue, phaseKey, producesFromValue, producesValue,
  type Phase, type PhaseSuggestions,
} from '@/lib/phases';

export interface EditablePhase extends Phase {
  /** A phase added in this editor: its key follows its name until saved. */
  isNew?: boolean;
  /** Editor-only row id for a new phase, so its row keeps focus while the key follows the name. */
  tempId?: string;
}

const field = 'h-8 w-full min-w-0 rounded-md border border-input bg-background px-2 text-[13px] outline-none placeholder:text-muted-foreground focus-visible:ring-2 focus-visible:ring-ring';
const iconBtn = 'grid h-7 w-7 shrink-0 place-items-center rounded-md text-muted-foreground outline-none hover:bg-muted hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-30';

/** Same phase, ignoring editor-only fields and the order of `requires`. */
export function samePhase(a: Phase, b: Phase): boolean {
  const norm = (p: Phase) => JSON.stringify([p.key, p.label.trim(), ownerValue(p.owner), producesValue(p.produces),
    [...(p.requires ?? [])].sort(), p.auto?.command?.trim() || '']);
  return norm(a) === norm(b);
}

export function PhaseEditor({ value, onChange, showAuto = false, people = [], agents = [], suggestions = DEFAULT_SUGGESTIONS, origin }: {
  value: EditablePhase[];
  onChange: (next: EditablePhase[]) => void;
  /** Show the "runs on hand-off" command column (settings). */
  showAuto?: boolean;
  /** Named owners offered besides the roles and the accountable person (the issue dialog). */
  people?: string[];
  agents?: string[];
  suggestions?: PhaseSuggestions;
  /** The parent track's name and phases, when this track extends one. */
  origin?: { label: string; phases: Phase[] };
}) {
  const listRef = useRef<HTMLOListElement>(null);
  const fromParent = new Map((origin?.phases ?? []).map((p) => [p.key, p]));
  const sourceOf = (p: Phase): 'inherited' | 'changed' | 'added' | null => {
    if (!origin) return null;
    const base = fromParent.get(p.key);
    return !base ? 'added' : samePhase(p, base) ? 'inherited' : 'changed';
  };
  // Phases from the parent keep its order; phases added here move freely.
  const locked = (i: number) => !!origin && fromParent.has(value[i].key);
  const removed = (origin?.phases ?? []).filter((b) => !value.some((p) => p.key === b.key));
  const restore = (b: Phase) => {
    const order = origin!.phases.map((x) => x.key);
    const before = order.slice(0, order.indexOf(b.key)).reverse().find((k) => value.some((p) => p.key === k));
    const at = before ? value.findIndex((p) => p.key === before) + 1 : 0;
    onChange([...value.slice(0, at), { ...b }, ...value.slice(at)]);
  };
  const set = (i: number, patch: Partial<EditablePhase>) => onChange(value.map((p, j) => (j === i ? { ...p, ...patch } : p)));
  const move = (i: number, d: -1 | 1) => {
    const next = value.slice();
    [next[i], next[i + d]] = [next[i + d], next[i]];
    onChange(next);
    // Keep the keyboard on the moved row; at either end its button in that direction is disabled, so use the other.
    requestAnimationFrame(() => {
      const btns = listRef.current?.children[i + d]?.querySelectorAll<HTMLButtonElement>('button[data-move]');
      if (!btns || btns.length < 2) return;
      const want = d === -1 ? btns[0] : btns[1];
      (want.disabled ? (d === -1 ? btns[1] : btns[0]) : want).focus();
    });
  };
  const add = () => {
    const key = phaseKey('phase', value.map((p) => p.key));
    const tempId = `new-${Date.now().toString(36)}-${value.length}`;
    onChange([...value, { key, label: '', owner: { kind: 'agent_role', role: 'developer' }, isNew: true, tempId }]);
    requestAnimationFrame(() => listRef.current?.lastElementChild?.querySelector<HTMLInputElement>('input')?.focus());
  };
  const rename = (i: number, label: string) => {
    const p = value[i];
    set(i, p.isNew ? { label, key: phaseKey(label || 'phase', value.filter((_, j) => j !== i).map((x) => x.key)) } : { label });
  };

  // Owner options: the roles, the accountable person, then named people / agents — plus whatever is set already.
  const ownerOptions = (current: string) => {
    const opts: { value: string; label: string; group: string }[] = [
      ...AGENT_ROLES.map((r) => ({ value: `role:${r.role}`, label: r.label, group: 'Any agent with the role' })),
      { value: 'person:', label: 'Accountable person', group: 'People' },
      ...people.map((u) => ({ value: `person:${u}`, label: u, group: 'People' })),
      ...agents.map((u) => ({ value: `agent:${u}`, label: u, group: 'A named agent' })),
    ];
    if (!opts.some((o) => o.value === current)) {
      const o = ownerFromValue(current);
      opts.push({ value: current, label: o.kind === 'agent_role' ? `${o.role} agent` : current.split(':')[1] || current, group: 'Current' });
    }
    return opts;
  };
  const producesOptions = (current: string) => {
    const opts = [
      ...suggestions.artifact.map((k) => ({ value: `artifact:${k}`, label: `Artifact · ${k}`, group: 'Artifact' })),
      ...suggestions.check.map((k) => ({ value: `check:${k}`, label: `Check · ${k}`, group: 'Check' })),
    ];
    if (current && !opts.some((o) => o.value === current)) opts.push({ value: current, label: current.replace(':', ' · '), group: 'Current' });
    return opts;
  };
  const groups = <T extends { group: string }>(opts: T[]) => Array.from(new Set(opts.map((o) => o.group))).map((g) => ({ g, items: opts.filter((o) => o.group === g) }));

  // Whole class names (Tailwind only generates classes it finds written out).
  const cols = showAuto
    ? (origin ? 'grid-cols-[56px_minmax(0,1.2fr)_minmax(0,1.2fr)_minmax(0,1fr)_minmax(0,0.9fr)_minmax(104px,0.8fr)_28px]'
      : 'grid-cols-[56px_minmax(0,1.2fr)_minmax(0,1.2fr)_minmax(0,1fr)_minmax(0,0.9fr)_28px]')
    : (origin ? 'grid-cols-[56px_minmax(0,1.2fr)_minmax(0,1.2fr)_minmax(0,1fr)_minmax(104px,0.8fr)_28px]'
      : 'grid-cols-[56px_minmax(0,1.2fr)_minmax(0,1.2fr)_minmax(0,1fr)_28px]');

  return (
    <div>
      <div className={cn('grid items-center gap-2 border-b px-3 py-2 text-[11px] font-semibold uppercase tracking-[0.05em] text-muted-foreground', cols)}>
        <span>#</span><span>Phase</span><span>Owner</span><span>Produces</span>{showAuto && <span>Runs on hand-off</span>}{origin && <span>From</span>}<span />
      </div>
      <ol ref={listRef}>
        {value.map((p, i) => {
          const n = i + 1;
          const own = ownerValue(p.owner);
          const prod = producesValue(p.produces);
          const src = sourceOf(p);
          const keep = locked(i) ? `Keeps ${origin?.label}’s order` : undefined;
          return (
            <li key={p.tempId ?? p.key} className={cn('grid items-center gap-2 border-b px-3 py-2 last:border-b-0', cols)}>
              <span className="flex items-center gap-0.5">
                <span className="grid h-6 w-6 place-items-center rounded-full bg-muted text-[11px] font-semibold text-foreground">{n}</span>
                <span className="flex flex-col">
                  <button type="button" data-move="up" className={cn(iconBtn, 'h-6 w-6')} aria-label={`Move phase ${n} up`} title={keep ?? 'Move up'} disabled={i === 0 || locked(i)} onClick={() => move(i, -1)}>
                    <ArrowUp aria-hidden className="h-3 w-3" />
                  </button>
                  <button type="button" data-move="down" className={cn(iconBtn, 'h-6 w-6')} aria-label={`Move phase ${n} down`} title={keep ?? 'Move down'} disabled={i === value.length - 1 || locked(i)} onClick={() => move(i, 1)}>
                    <ArrowDown aria-hidden className="h-3 w-3" />
                  </button>
                </span>
              </span>
              <span className="min-w-0">
                <input className={field} value={p.label} placeholder="Phase name, e.g. Build APK" aria-label={`Phase ${n} name`}
                  onChange={(e) => rename(i, e.target.value)} />
                <span className="mt-0.5 block truncate font-mono text-[11px] text-muted-foreground" title="Phase key">{p.key}</span>
              </span>
              <select className={field} value={own} aria-label={`Phase ${n} owner`} onChange={(e) => set(i, { owner: ownerFromValue(e.target.value) })}>
                {groups(ownerOptions(own)).map(({ g, items }) => (
                  <optgroup key={g} label={g}>{items.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}</optgroup>
                ))}
              </select>
              <select className={field} value={prod} aria-label={`What phase ${n} produces`} onChange={(e) => set(i, { produces: producesFromValue(e.target.value) })}>
                <option value="">Nothing</option>
                {groups(producesOptions(prod)).map(({ g, items }) => (
                  <optgroup key={g} label={g}>{items.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}</optgroup>
                ))}
              </select>
              {showAuto && (
                <input className={cn(field, 'font-mono text-[12px]')} value={p.auto?.command ?? ''} placeholder="command slug" aria-label={`Command phase ${n} runs on hand-off`}
                  onChange={(e) => set(i, { auto: e.target.value ? { command: e.target.value } : undefined })} />
              )}
              {origin && (
                <span className="flex min-w-0 flex-col items-start gap-1">
                  {src === 'inherited' && (
                    <span className="inline-flex h-5 items-center gap-1 rounded-full bg-muted px-2 text-[11px] font-medium text-foreground/75">
                      <CornerDownRight aria-hidden className="h-3 w-3" />from {origin.label}
                    </span>
                  )}
                  {src === 'changed' && (
                    <>
                      <span className="inline-flex h-5 items-center rounded-full bg-amber-50 px-2 text-[11px] font-semibold text-amber-900 dark:bg-amber-950/50 dark:text-amber-300">changed</span>
                      <button type="button" onClick={() => onChange(value.map((x, j) => (j === i ? { ...fromParent.get(p.key)! } : x)))}
                        aria-label={`Reset ${p.label || p.key} to ${origin.label}’s`} title={`Reset to ${origin.label}’s`}
                        className="inline-flex items-center gap-1 whitespace-nowrap rounded text-[11.5px] font-medium text-primary outline-none dark:text-indigo-300 hover:underline focus-visible:ring-2 focus-visible:ring-ring">
                        <RotateCcw aria-hidden className="h-3 w-3" />Reset
                      </button>
                    </>
                  )}
                  {src === 'added' && (
                    <span className="inline-flex h-5 items-center gap-1 rounded-full bg-primary/10 px-2 text-[11px] font-semibold text-primary dark:text-indigo-300">
                      <Plus aria-hidden className="h-3 w-3" />added here
                    </span>
                  )}
                </span>
              )}
              <button type="button" className={iconBtn} aria-label={`Remove phase ${n}`} title="Remove phase" disabled={value.length <= 1}
                onClick={() => onChange(value.filter((_, j) => j !== i))}>
                <Trash2 aria-hidden className="h-3.5 w-3.5" />
              </button>
            </li>
          );
        })}
      </ol>
      {origin && removed.length > 0 && (
        <div className="flex flex-wrap items-center gap-x-2 gap-y-1 border-t border-dashed bg-muted/30 px-3 py-2 text-[12.5px] text-muted-foreground">
          <EyeOff aria-hidden className="h-3.5 w-3.5" />
          <span>Removed from {origin.label}:</span>
          {removed.map((b) => (
            <span key={b.key} className="inline-flex items-center gap-1.5">
              <s className="text-foreground/75">{b.label}</s>
              <button type="button" onClick={() => restore(b)}
                className="rounded text-[12px] font-medium text-primary outline-none hover:underline focus-visible:ring-2 focus-visible:ring-ring dark:text-indigo-300">
                Restore<span className="sr-only"> {b.label}</span>
              </button>
            </span>
          ))}
        </div>
      )}
      <div className="px-3 py-2">
        <button type="button" onClick={add} className="inline-flex h-8 items-center gap-1.5 rounded-md px-2 text-[13px] font-medium text-foreground/80 outline-none hover:bg-muted focus-visible:ring-2 focus-visible:ring-ring">
          <Plus aria-hidden className="h-4 w-4" /> Add phase
        </button>
      </div>
    </div>
  );
}

/** Phases ready to send: no editor-only fields, names trimmed, `requires` kept only when still earlier. */
export function phasesForSave(list: EditablePhase[]): Phase[] {
  return list.map((p, i) => {
    const earlier = list.slice(0, i).map((x) => x.key);
    const out: Phase = { key: p.key, label: p.label.trim(), owner: p.owner };
    if (p.produces) out.produces = p.produces;
    const req = (p.requires ?? []).filter((r) => earlier.includes(r));
    if (req.length) out.requires = req;
    if (p.auto?.command?.trim()) out.auto = { command: p.auto.command.trim() };
    return out;
  });
}

export function phasesProblem(list: EditablePhase[]): string | null {
  if (list.length === 0) return 'Add at least one phase';
  const blank = list.findIndex((p) => !p.label.trim());
  if (blank >= 0) return `Phase ${blank + 1} needs a name`;
  return null;
}
