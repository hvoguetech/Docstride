// Tracks and phases (docs/agent-loop-plan.md, step 1): shared types and labels for the settings page and
// the issue page. The API is the source of truth for validation; these helpers only shape the UI.

export type PhaseOwner =
  | { kind: 'agent_role'; role: string }
  | { kind: 'agent'; username: string }
  | { kind: 'person'; username?: string };

export interface Phase {
  key: string;
  label: string;
  owner: PhaseOwner;
  produces?: { artifact: string } | { check: string };
  requires?: string[];
  auto?: { command: string };
}

/** A track; `parent` is the track it extends (docs/agent-loop-plan.md §2.3 — one level). */
export interface TrackRef { id: string; key: string; label: string; parent?: { id: string; key: string; label: string } | null }
export type PhaseSource = 'own' | 'inherited' | 'changed' | 'added';
export interface Track extends TrackRef {
  is_default: boolean; sort: number; parent_track_id: string | null; phases: Phase[];
  /** Version stamp: sent back with a phase save as `expected_updated_at` so an old copy can't overwrite a newer one. */
  updated_at?: string | null;
  /** Per phase: its own (no parent), or inherited from / changed from / added to the parent's. */
  phase_sources?: PhaseSource[];
  /** The parent's phases this track removed. */
  removed_phases?: { key: string; label: string }[];
  /** Tracks that extend this one. */
  children?: { id: string; key: string; label: string }[];
}

/** "Mobile › iOS" for a track that extends another. */
export const trackName = (t: TrackRef) => (t.parent ? `${t.parent.label} › ${t.label}` : t.label);

export interface PhaseSuggestions { artifact: string[]; check: string[]; owner_kinds: string[] }

/** Built-in agent roles a phase can be owned by (models/agent_role.py). */
export const AGENT_ROLES: { role: string; label: string }[] = [
  { role: 'developer', label: 'Developer agent' },
  { role: 'builder', label: 'Builder agent' },
  { role: 'tester', label: 'Tester agent' },
  { role: 'reviewer', label: 'Reviewer agent' },
  { role: 'doc_author', label: 'Doc author agent' },
  { role: 'program_manager', label: 'Program manager agent' },
  { role: 'spec_writer', label: 'Spec writer agent' },
];

export const DEFAULT_SUGGESTIONS: PhaseSuggestions = {
  artifact: ['apk', 'aab', 'ipa', 'image', 'preview_url', 'test_report', 'screenshot', 'log', 'other'],
  check: ['unit_tests', 'e2e', 'device_test', 'lint', 'ci', 'manual_qa', 'ac_verification'],
  owner_kinds: ['agent_role', 'agent', 'person'],
};

export function ownerValue(o: PhaseOwner): string {
  if (o.kind === 'agent_role') return `role:${o.role}`;
  if (o.kind === 'agent') return `agent:${o.username}`;
  return `person:${o.username ?? ''}`;
}

export function ownerFromValue(v: string): PhaseOwner {
  const [kind, rest = ''] = [v.slice(0, v.indexOf(':')), v.slice(v.indexOf(':') + 1)];
  if (kind === 'role') return { kind: 'agent_role', role: rest };
  if (kind === 'agent') return { kind: 'agent', username: rest };
  return rest ? { kind: 'person', username: rest } : { kind: 'person' };
}

/** "Builder agent", "charlie", "Accountable person". */
export function ownerLabel(o: PhaseOwner): string {
  if (o.kind === 'agent_role') return AGENT_ROLES.find((r) => r.role === o.role)?.label ?? `${o.role.replace(/_/g, ' ')} agent`;
  if (o.kind === 'agent') return `${o.username} (agent)`;
  return o.username ? o.username : 'Accountable person';
}

export function producesValue(p?: Phase['produces']): string {
  if (!p) return '';
  return 'artifact' in p ? `artifact:${p.artifact}` : `check:${p.check}`;
}

export function producesFromValue(v: string): Phase['produces'] | undefined {
  if (!v) return undefined;
  const [kind, rest] = [v.slice(0, v.indexOf(':')), v.slice(v.indexOf(':') + 1)];
  return kind === 'artifact' ? { artifact: rest } : { check: rest };
}

export function producesLabel(p?: Phase['produces']): string {
  if (!p) return 'Nothing';
  return 'artifact' in p ? `Artifact · ${p.artifact}` : `Check · ${p.check}`;
}

/** A phase key from its name: "Build APK" → build_apk (unique against `taken`). */
export function phaseKey(label: string, taken: string[]): string {
  let base = label.toLowerCase().replace(/[^a-z0-9]+/g, '_').replace(/^_+|_+$/g, '').replace(/^[^a-z]+/, '').slice(0, 36) || 'phase';
  let key = base;
  for (let n = 2; taken.includes(key); n += 1) key = `${base}_${n}`;
  return key;
}
