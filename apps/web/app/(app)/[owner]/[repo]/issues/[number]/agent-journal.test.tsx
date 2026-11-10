// @vitest-environment jsdom
// The Work card's Plan tab, one plan per round (docs/agent-loop-plan.md, closing the remaining gaps — step 4):
// "Round 2 plan", the earlier rounds as lines that open to that round's final plan, and the round list's
// "plan 2 of 3".
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { createElement } from 'react';
import { act } from 'react-dom/test-utils';
import { createRoot, type Root } from 'react-dom/client';

vi.mock('sonner', () => ({ toast: { success: () => {}, error: () => {} } }));
vi.mock('@/lib/use-api', () => ({ apiFetch: async () => ({}), useApi: () => ({ data: null, refetch: () => {} }), API_URL: 'http://api', getToken: () => 'tok' }));
import { PlanTab } from './agent-journal';
import { RoundSummaryRow } from './round-rail';
import type { RoundSummary } from './types';

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
const now = new Date().toISOString();
const step = (position: number, title: string, status: string) => ({ id: `s${position}`, position, title, status, updated_at: now });
const ROLLUP = { total: 2, done: 0, doing: 0, skipped: 0, pending: 2 };

const ROUND2 = {
  version: 7, updated_at: now, updated_by: { username: 'coder-agent' }, written_by: { username: 'coder-agent' },
  round: { id: 'r2', number: 2, trigger: 'send_back', goal: 'Login crashes on Android 14' },
  steps: [step(1, 'Add a regression test', 'pending'), step(2, 'Handle the expired token', 'pending')], rollup: ROLLUP,
  earlier_rounds: [{
    id: 'r1', number: 1, outcome: 'sent_back', done: 2, total: 3, skipped: 0,
    steps: [{ position: 1, title: 'Read the auth flow', status: 'done' }, { position: 2, title: 'Fix the token refresh', status: 'done' },
      { position: 3, title: 'Add a regression test', status: 'doing' }],
  }],
};

let root: Root; let host: HTMLDivElement;
beforeEach(() => { host = document.createElement('div'); document.body.appendChild(host); root = createRoot(host); });
afterEach(() => { act(() => root.unmount()); host.remove(); });
const render = (plan: unknown) => act(() => {
  root.render(createElement(PlanTab, { owner: 'alice', repo: 'demo', issueNumber: 15, plan: plan as never, progress: [], stepComments: {}, onChanged: () => {} }));
});

describe('PlanTab, a plan per round', () => {
  it('says whose plan it is from round 2 on, and lists its steps', () => {
    render(ROUND2);
    expect(host.querySelector('h3')?.textContent).toBe('Round 2 plan');
    expect(Array.from(host.querySelectorAll('ol > li')).map((li) => li.textContent)).toEqual(
      expect.arrayContaining([expect.stringContaining('Add a regression test'), expect.stringContaining('Handle the expired token')]));
  });

  it('shows an earlier round as one line, and opens it to that round’s final plan, read-only', () => {
    render(ROUND2);
    const line = host.querySelector('ul[aria-label="Earlier rounds’ plans"] button') as HTMLButtonElement;
    expect(line.textContent).toContain('Round 1');
    expect(line.textContent).toContain('2 of 3 steps done');
    expect(line.textContent).toContain('sent back');
    expect(host.querySelector('ol[aria-label="Round 1 plan"]')).toBeNull();                       // closed to begin with
    act(() => { line.click(); });
    const steps = Array.from(host.querySelectorAll('ol[aria-label="Round 1 plan"] > li')).map((li) => li.textContent);
    expect(steps).toEqual(['1.Read the auth flow', '2.Fix the token refresh', '3.Add a regression test']);
    expect(host.querySelector('ol[aria-label="Round 1 plan"] input, ol[aria-label="Round 1 plan"] button')).toBeNull();   // nothing to edit
    expect(line.getAttribute('aria-expanded')).toBe('true');
    act(() => { line.click(); });
    expect(host.querySelector('ol[aria-label="Round 1 plan"]')).toBeNull();
  });

  it('keeps round 1 as it was: no heading and no earlier rounds', () => {
    render({ ...ROUND2, round: { id: 'r1', number: 1 }, earlier_rounds: [] });
    expect(host.querySelector('h3')).toBeNull();
    expect(host.querySelector('ul[aria-label="Earlier rounds’ plans"]')).toBeNull();
  });

  it('says a new round has no plan yet when everything earlier was finished, and still shows the earlier plan', () => {
    render({ ...ROUND2, steps: [], rollup: { total: 0, done: 0, doing: 0, skipped: 0, pending: 0 } });
    expect(host.textContent).toContain('Round 2 has no plan yet');
    expect(host.textContent).toContain('Write a plan');
    expect(host.querySelector('ul[aria-label="Earlier rounds’ plans"]')).not.toBeNull();
  });

  it('works against an older API that sends no round or earlier rounds', () => {
    render({ version: 1, steps: [step(1, 'Only step', 'doing')], rollup: ROLLUP });
    expect(host.querySelector('h3')).toBeNull();
    expect(host.textContent).toContain('Only step');
  });
});

describe('RoundSummaryRow', () => {
  const round = (plan: RoundSummary['plan']): RoundSummary => ({
    id: 'r1', number: 1, trigger: 'initial', goal: null, outcome: 'sent_back', opened_at: now, closed_at: now, closed_by: null,
    reason: 'Login crashes', chain: ['coder-agent'], plan,
  });
  const row = (r: RoundSummary) => {
    act(() => { root.render(createElement('ul', null, createElement(RoundSummaryRow, { r }))); });
    return host.textContent ?? '';
  };

  it('adds “plan 2 of 3” when the round had a plan', () => {
    expect(row(round({ done: 2, total: 3 }))).toContain('plan 2 of 3');
  });
  it('adds nothing when it had none (or the API is older)', () => {
    expect(row(round(null))).not.toContain('plan');
    expect(row(round(undefined))).not.toContain('plan');
  });
});
