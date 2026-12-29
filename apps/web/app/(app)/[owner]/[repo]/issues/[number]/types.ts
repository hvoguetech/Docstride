// Shapes served by GET /issues/{n}/next (apps/api/app/services/issue_next.py) and the issue itself.

import type { Phase, TrackRef } from '@/lib/phases';

export type OwnerKind = 'you' | 'person' | 'agent' | 'nobody';
export interface Owner { kind: OwnerKind; username: string | null }

export interface LedgerAction {
  key: 'answer' | 'close' | 'send_back' | 'open_spec' | 'unblock' | 'nudge' | 'release' | 'open_issue'
    | 'ask_agent' | 'route' | 'pick_up' | 'hand_on' | 'continue_round' | 'start_round' | 'keep_going';
  label?: string;
  enabled?: boolean;
  question_id?: string;
  options?: string[];
  allow_other?: boolean;
  documents?: { id: string; title: string; readiness: string; locked: boolean }[];
  number?: number;
}

export interface LedgerItem {
  owner: Owner;
  kind: string;
  title: string;
  detail: string | null;
  actions: LedgerAction[];
  updated_at?: string | null;
  percent?: number | null;
}

// Checks (docs/agent-loop-plan.md, step 3).
export interface CheckView {
  id: string;
  kind: string;
  kind_label: string;
  status: 'pass' | 'fail' | 'error' | 'skipped';
  summary: string | null;
  target: { artifact_id?: string; commit?: string } | null;
  target_text: string;
  run_by: { id: string; username: string; type: 'human' | 'agent' } | null;
  round: number | null;
  phase: string | null;
  ac: { id: string; ref: string | null } | null;
  report_artifact_id: string | null;
  opened_round: number | null;
  created_at: string | null;
}
export interface DoneItem {
  key: string; label: string; ok: boolean; resolves: 'agent' | 'person'; detail: string | null;
  /** key === 'checks': the round's check kinds and the latest check of each. */
  checks?: { kind: string; kind_label: string; check: CheckView | null }[];
}
export interface AcceptanceCriterion { id: string; ref: string | null; description: string; status: string; evidence: string | null; ok: boolean; check?: CheckView | null }

export interface UserRef { id: string; username: string; type: 'human' | 'agent'; avatar_url?: string | null }

// Tracks and phases (docs/agent-loop-plan.md, step 1).
export type { Phase, PhaseOwner, TrackRef } from '@/lib/phases';
export interface PhasesView {
  track: TrackRef | null;
  source: 'issue' | 'track' | 'repo' | 'workspace' | 'builtin';
  customized: boolean;
  current: string | null;
  steps: (Phase & { state: 'done' | 'current' | 'pending' })[];
}

// Rounds and hand-offs (docs/agent-loop-plan.md, step 2).
export interface HandoffAbout { commit?: string; pr?: number; artifact_id?: string; artifact_text?: string }
export interface RoundWho { kind: 'you' | 'person' | 'agent' | 'role' | 'nobody'; username: string | null; role: string | null }
export interface RoundStep extends Phase {
  state: 'done' | 'current' | 'waiting' | 'pending' | 'failed' | 'skipped';
  who: RoundWho;
  about: HandoffAbout | null;
  at: string | null;
}
export interface HandoffView {
  id: string;
  round: number | null;
  phase: string;
  phase_label: string;
  status: 'pending' | 'claimed' | 'done' | 'failed' | 'cancelled';
  to: { kind: 'agent_role' | 'agent' | 'person'; role: string | null; username: string | null; text: string };
  from: UserRef | null;
  claimed_by: UserRef | null;
  about: HandoffAbout | null;
  note: string | null;
  auto: { command: string; invocation_id?: string; error?: string } | null;
  created_at: string | null;
  claimed_at: string | null;
  done_at: string | null;
  /** A failed check past the round limit waits for the accountable person (step 3). */
  check_in?: boolean;
  check_id?: string | null;
}
export type RoundTrigger = 'initial' | 'send_back' | 'feedback' | 'check_failed' | 'spec_change' | 'reopened';
export type RoundOutcome = 'handed_off' | 'sent_back' | 'check_failed' | 'accepted' | 'superseded';
export interface RoundView {
  id: string;
  number: number;
  trigger: RoundTrigger;
  goal: string | null;
  opened_at: string | null;
  opened_by: UserRef | null;
  closed_at: string | null;
  outcome: RoundOutcome | null;
  steps: RoundStep[];
  current: string | null;
  handoff: HandoffView | null;
}
export interface RoundSummary {
  id: string;
  number: number;
  trigger: RoundTrigger;
  goal: string | null;
  outcome: RoundOutcome | null;
  opened_at: string | null;
  closed_at: string | null;
  closed_by: UserRef | null;
  reason: string | null;
  chain: string[];
  /** What the plan read when the round ended ("2 of 3 steps"); null when it had no plan. */
  plan?: { done: number; total: number } | null;
}

export interface NextView {
  issue_number: number;
  stage: { key: string; label: string; owner: Owner; steps: { key: string; label: string; state: 'done' | 'current' | 'pending' }[] };
  phases?: PhasesView;
  /** The open round (or, on a closed issue, the last one); null before work starts. */
  round?: RoundView | null;
  /** Earlier rounds, newest first. */
  rounds?: RoundSummary[];
  ledger: LedgerItem[];
  done: { can_close: boolean; items: DoneItem[]; acceptance_criteria: AcceptanceCriterion[] };
  people: {
    accountable: UserRef | null;
    agent: (UserRef & { claimed: boolean; claimed_at: string | null; key_expires_in_days: number | null }) | null;
    holder: UserRef | null;
    routable_agents: { username: string; display_name: string; role: string | null }[];
    people: { id: string; username: string; avatar_url?: string | null }[];
  };
  spec: { linked: { id: string; title: string; readiness: string; locked: boolean }[]; ready: boolean; not_ready: string[] };
  activity: any;
  plan: { version: number; rollup: { total: number; done: number; doing: number; skipped: number; pending: number } } | null;
  team: any;
  status: string;
  state: 'open' | 'closed';
}

export interface Issue {
  id: string;
  number: number;
  title: string;
  body: string | null;
  type: string;
  state: string;
  status: string | null;
  priority: string;
  version: number;
  created_at: string;
  author: { id: string; username: string; user_type?: string | null; avatar_url?: string | null } | null;
  labels: { id: string; name: string; color: string }[];
  assignees: { id: string; username: string; avatar_url?: string | null }[];
  milestone: { id: string; title: string } | null;
  milestone_id: string | null;
  release_id: string | null;
  subtasks: { total: number; done: number; open: number } | null;
  agent_activity: any;
  agent_lanes: any[] | null;
  attachments: any[];
  parent: { number: number; title: string } | null;
  children: { number: number; title: string; state?: string }[];
}

export function ago(iso?: string | null): string {
  if (!iso) return '';
  const s = Math.max(0, (Date.now() - new Date(iso).getTime()) / 1000);
  if (s < 60) return 'just now';
  if (s < 3600) return `${Math.floor(s / 60)}m ago`;
  if (s < 86400) return `${Math.floor(s / 3600)}h ago`;
  return `${Math.floor(s / 86400)}d ago`;
}
