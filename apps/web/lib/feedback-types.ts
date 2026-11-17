/*
 * Feedback types (docs/agent-loop-plan.md, step 5 follow-up): the kinds of feedback a workspace gives and
 * what each one does. A note stores only its type's key, so these definitions are shared by the issue's
 * Feedback card, the Add feedback form and Settings › Feedback types.
 */

export type TypeColor = 'red' | 'amber' | 'grey' | 'blue' | 'green' | 'purple';
export const TYPE_COLORS: TypeColor[] = ['red', 'amber', 'grey', 'blue', 'green', 'purple'];

export type Behaviour = 'sends_back' | 'blocks_closing' | 'person_only_drop' | 'counts_in_live';

export interface FeedbackType {
  key: string;
  label: string;
  color: TypeColor | string;
  position?: number;
  is_builtin?: boolean;
  hidden?: boolean;
  sends_back: boolean;
  blocks_closing: boolean;
  person_only_drop: boolean;
  counts_in_live?: boolean;
  /** Settings only: how many notes use it, and whether it can be deleted (a custom type nobody has used). */
  used?: number;
  can_delete?: boolean;
}

/** The four things a type can do, in the words the Settings page and the tooltips use. */
export const BEHAVIOURS: { key: Behaviour; label: string; help: string }[] = [
  { key: 'sends_back', label: 'Sends the work back',
    help: 'When a person adds a note of this type while the round is waiting for review, the work goes back to the agent and the next round opens. It always blocks closing too.' },
  { key: 'blocks_closing', label: 'Blocks closing',
    help: 'While a note of this type is open, the issue can’t be accepted and closed.' },
  { key: 'person_only_drop', label: 'Only a person can drop it',
    help: 'An agent can’t mark a note of this type “won’t fix”; a person has to.' },
  { key: 'counts_in_live', label: 'Counts in Agents live',
    help: 'Open notes of this type are counted in Agents live and the daily digest.' },
];

const TONE: Record<string, string> = {
  red: 'bg-red-50 text-red-800 ring-red-200 dark:bg-red-950/50 dark:text-red-300 dark:ring-red-900',
  amber: 'bg-amber-50 text-amber-900 ring-amber-200 dark:bg-amber-950/40 dark:text-amber-300 dark:ring-amber-900',
  grey: 'bg-muted text-foreground/75 ring-border',
  blue: 'bg-sky-50 text-sky-900 ring-sky-200 dark:bg-sky-950/40 dark:text-sky-300 dark:ring-sky-900',
  green: 'bg-emerald-50 text-emerald-900 ring-emerald-200 dark:bg-emerald-950/40 dark:text-emerald-300 dark:ring-emerald-900',
  purple: 'bg-violet-50 text-violet-900 ring-violet-200 dark:bg-violet-950/40 dark:text-violet-300 dark:ring-violet-900',
};
/** Chip classes for a colour (an unknown colour reads as grey). */
export const typeTone = (color: string | undefined) => TONE[color ?? 'grey'] ?? TONE.grey;

/** A short, plain line on what a type does: "Sends the work back · only a person can drop it". `sentence: false`
 *  keeps it lower case for use after a name ("Blocker — sends the work back · …"). */
export function behaviourSummary(t: Pick<FeedbackType, Behaviour>, sentence = true): string {
  const parts: string[] = [];
  if (t.sends_back) parts.push('sends the work back');
  else if (t.blocks_closing) parts.push('blocks closing');
  if (t.person_only_drop) parts.push('only a person can drop it');
  if (t.counts_in_live) parts.push('counts in Agents live');
  const s = parts.length ? parts.join(' · ') : 'just a note';
  return sentence ? s.charAt(0).toUpperCase() + s.slice(1) : s;
}

/** The key a new type gets from its name: "Design review" → "design_review" (at most 16 characters). */
export function keyFromLabel(label: string): string {
  const k = label.trim().toLowerCase().replace(/[^a-z0-9]+/g, '_').replace(/^_+|_+$/g, '').replace(/^[^a-z]+/, '').slice(0, 16).replace(/_+$/, '');
  return k;
}
