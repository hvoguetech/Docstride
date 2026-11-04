'use client';

/*
 * PhaseEditor — edit a list of phases (docs/agent-loop-plan.md, step 1). Used by Settings › Tracks & phases
 * (a track's phases, with the command each runs on hand-off) and by the issue page's Customize phases dialog
 * (one issue's phases, with named people and agents as owners). Each row: move up / down, name, owner,
 * what it produces, and (settings) the auto command. The API validates; this keeps the list tidy.
 */

import { useRef } from 'react';
import { ArrowDown, ArrowUp, Plus, Trash2 } from 'lucide-react';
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

export function PhaseEditor({ value, onChange, showAuto = false, people = [], agents = [], suggestions = DEFAULT_SUGGESTIONS }: {
  value: EditablePhase[];
  onChange: (next: EditablePhase[]) => void;
  /** Show the "runs on hand-off" command column (settings). */
  showAuto?: boolean;
  /** Named owners offered besides the roles and the accountable person (the issue dialog). */
  people?: string[];
  agents?: string[];
  suggestions?: PhaseSuggestions;
}) {
  const listRef = useRef<HTMLOListElement>(null);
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

  const cols = showAuto
    ? 'grid-cols-[56px_minmax(0,1.2fr)_minmax(0,1.2fr)_minmax(0,1fr)_minmax(0,0.9fr)_28px]'
    : 'grid-cols-[56px_minmax(0,1.2fr)_minmax(0,1.2fr)_minmax(0,1fr)_28px]';

  return (
    <div>
      <div className={cn('grid items-center gap-2 border-b px-3 py-2 text-[11px] font-semibold uppercase tracking-[0.05em] text-muted-foreground', cols)}>
        <span>#</span><span>Phase</span><span>Owner</span><span>Produces</span>{showAuto && <span>Runs on hand-off</span>}<span />
      </div>
      <ol ref={listRef}>
        {value.map((p, i) => {
          const n = i + 1;
          const own = ownerValue(p.owner);
          const prod = producesValue(p.produces);
          return (
            <li key={p.tempId ?? p.key} className={cn('grid items-center gap-2 border-b px-3 py-2 last:border-b-0', cols)}>
              <span className="flex items-center gap-0.5">
                <span className="grid h-6 w-6 place-items-center rounded-full bg-muted text-[11px] font-semibold text-foreground">{n}</span>
                <span className="flex flex-col">
                  <button type="button" data-move="up" className={cn(iconBtn, 'h-3.5 w-5')} aria-label={`Move phase ${n} up`} title="Move up" disabled={i === 0} onClick={() => move(i, -1)}>
                    <ArrowUp aria-hidden className="h-3 w-3" />
                  </button>
                  <button type="button" data-move="down" className={cn(iconBtn, 'h-3.5 w-5')} aria-label={`Move phase ${n} down`} title="Move down" disabled={i === value.length - 1} onClick={() => move(i, 1)}>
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
              <button type="button" className={iconBtn} aria-label={`Remove phase ${n}`} title="Remove phase" disabled={value.length <= 1}
                onClick={() => onChange(value.filter((_, j) => j !== i))}>
                <Trash2 aria-hidden className="h-3.5 w-3.5" />
              </button>
            </li>
          );
        })}
      </ol>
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
