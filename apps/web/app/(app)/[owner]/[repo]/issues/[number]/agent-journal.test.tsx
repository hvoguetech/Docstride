// @vitest-environment jsdom
// The Work card's Plan tab, one plan per round (docs/agent-loop-plan.md, closing the remaining gaps — step 4):
// "Round 2 plan", the earlier rounds as lines that open to that round's final plan, and the round list's
// "plan 2 of 3". And what stays visible once a round has closed: comments on finished steps, progress lines
// that still name their step, and Activity / Questions grouped by round.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { createElement } from 'react';
import { act } from 'react-dom/test-utils';
import { createRoot, type Root } from 'react-dom/client';

vi.mock('sonner', () => ({ toast: { success: () => {}, error: () => {} } }));
const api = vi.hoisted(() => ({ data: null as unknown }));
vi.mock('@/lib/use-api', () => ({ apiFetch: async () => ({}), useApi: () => ({ data: api.data, refetch: () => {} }), API_URL: 'http://api', getToken: () => 'tok' }));
import { PlanTab, ActivityTab, QuestionsPanel, roundSlots, slotOf, type JournalComment } from './agent-journal';
import { RoundSummaryRow } from './round-rail';
import type { RoundSummary, RoundView } from './types';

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
beforeEach(() => { api.data = null; host = document.createElement('div'); document.body.appendChild(host); root = createRoot(host); });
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


// ── What stays visible after a round closes ─────────────────────────────────────────────────────────────────────

const T = { r1: '2026-11-01T10:00:00Z', r1mid: '2026-11-01T12:00:00Z', r2: '2026-11-02T10:00:00Z', r2mid: '2026-11-02T12:00:00Z' };
const comment = (id: string, body: string, createdAt: string, stepId?: string, extra: Partial<JournalComment> = {}): JournalComment =>
  ({ id, body, createdAt, user: { username: 'alice' }, meta: stepId ? { step_id: stepId } : null, ...extra });
const summary = (id: string, number: number, opened_at: string): RoundSummary =>
  ({ id, number, trigger: 'initial', goal: null, outcome: 'sent_back', opened_at, closed_at: T.r2, closed_by: null, reason: null, chain: [], plan: null });
const current = (id: string, number: number, opened_at: string) => ({ id, number, opened_at } as unknown as RoundView);

describe('PlanTab, comments after the round closes', () => {
  // Round 1's steps were finished and left the live plan; their ids live on in the round's snapshot.
  const PLAN = {
    ...ROUND2,
    earlier_rounds: [{
      id: 'r1', number: 1, outcome: 'sent_back', done: 2, total: 3, skipped: 0,
      steps: [{ id: 'old1', position: 1, title: 'Read the auth flow', status: 'done' }, { id: 'old2', position: 2, title: 'Fix the token refresh', status: 'done' },
        { id: 's1', position: 3, title: 'Add a regression test', status: 'doing' }],
    }],
  };
  const renderWith = (plan: unknown, stepComments: Record<string, JournalComment[]>) => act(() => {
    root.render(createElement(PlanTab, { owner: 'alice', repo: 'demo', issueNumber: 15, plan: plan as never, progress: [], stepComments, onChanged: () => {} }));
  });

  it('shows a comment on a finished step under that step in the earlier round’s plan', () => {
    renderWith(PLAN, { old2: [comment('c1', 'Use the shared refresh helper', T.r1mid, 'old2')] });
    const line = host.querySelector('ul[aria-label="Earlier rounds’ plans"] button') as HTMLButtonElement;
    expect(line.textContent).toContain('1 comment');                         // visible before opening
    act(() => { line.click(); });
    const items = Array.from(host.querySelectorAll('ol[aria-label="Round 1 plan"] > li'));
    expect(items[1].textContent).toContain('Fix the token refresh');
    expect(items[1].textContent).toContain('alice: Use the shared refresh helper');
    expect(items[0].textContent).not.toContain('shared refresh');
    expect(host.querySelector('section[aria-label="Comments on steps no longer in the plan"]')).toBeNull();   // not an orphan
  });

  it('still shows a comment on a step that is in both the live plan and the old snapshot, once, on the live step', () => {
    renderWith(PLAN, { s1: [comment('c2', 'Cover the Android 14 case', T.r1mid, 's1')] });
    expect(host.querySelectorAll('ol:not([aria-label]) > li')[0].textContent).toContain('Cover the Android 14 case');
    expect(host.querySelector('section[aria-label="Comments on steps no longer in the plan"]')).toBeNull();
    const line = host.querySelector('ul[aria-label="Earlier rounds’ plans"] button') as HTMLButtonElement;
    expect(line.textContent).not.toContain('comment');                      // not counted against round 1 as well
    act(() => { line.click(); });
    expect(host.querySelector('ol[aria-label="Round 1 plan"]')!.textContent).not.toContain('Cover the Android 14 case');
    expect(host.textContent!.split('Cover the Android 14 case')).toHaveLength(2);   // shown exactly once
  });

  it('files a comment on a step that several rounds recorded under the last round that recorded it', () => {
    const plan = {
      ...PLAN, steps: [],
      round: { id: 'r3', number: 3, trigger: 'send_back', goal: null }, rollup: { total: 0, done: 0, doing: 0, skipped: 0, pending: 0 },
      earlier_rounds: [
        { id: 'r2', number: 2, outcome: 'sent_back', done: 1, total: 1, skipped: 0, steps: [{ id: 'x', position: 1, title: 'Handle the expired token', status: 'done' }] },
        { id: 'r1', number: 1, outcome: 'sent_back', done: 0, total: 1, skipped: 0, steps: [{ id: 'x', position: 1, title: 'Handle the expired token', status: 'doing' }] },
      ],
    };
    renderWith(plan, { x: [comment('c9', 'Cap the retries at 3', T.r2mid, 'x')] });
    const lines = Array.from(host.querySelectorAll('ul[aria-label="Earlier rounds’ plans"] button')) as HTMLButtonElement[];
    expect(lines[0].textContent).toContain('Round 2');
    expect(lines[0].textContent).toContain('1 comment');
    expect(lines[1].textContent).not.toContain('comment');
    act(() => { lines[0].click(); });                                        // one round opens at a time
    expect(host.querySelector('ol[aria-label="Round 2 plan"]')!.textContent).toContain('Cap the retries at 3');
    act(() => { lines[1].click(); });
    expect(host.querySelector('ol[aria-label="Round 1 plan"]')!.textContent).not.toContain('Cap the retries at 3');
  });

  it('keeps a comment whose step is gone (removed from the plan, or an old snapshot without ids) in its own section', () => {
    renderWith(PLAN, { gone: [comment('c3', 'Why was this dropped?', T.r2mid, 'gone'), comment('c4', 'Also this', T.r1mid, 'gone')] });
    const sec = host.querySelector('section[aria-label="Comments on steps no longer in the plan"]') as HTMLElement;
    expect(sec).not.toBeNull();
    expect(sec.textContent).toContain('2 comments on steps no longer in the plan');
    expect(sec.textContent!.indexOf('Also this')).toBeLessThan(sec.textContent!.indexOf('Why was this dropped?'));   // oldest first
  });

  it('shows the orphaned comments when the new round has no plan yet', () => {
    renderWith({ ...PLAN, steps: [], rollup: { total: 0, done: 0, doing: 0, skipped: 0, pending: 0 } }, { gone: [comment('c5', 'Left over', T.r1mid, 'gone')] });
    expect(host.textContent).toContain('Round 2 has no plan yet');
    expect(host.textContent).toContain('1 comment on steps no longer in the plan');
  });

  it('shows no orphan section while the plan is still loading, or when every comment has a home', () => {
    renderWith(null, { gone: [comment('c6', 'x', T.r1mid, 'gone')] });
    expect(host.querySelector('section[aria-label="Comments on steps no longer in the plan"]')).toBeNull();
    renderWith(PLAN, { old1: [comment('c7', 'fine', T.r1mid, 'old1')], s2: [comment('c8', 'fine too', T.r2mid, 's2')] });
    expect(host.querySelector('section[aria-label="Comments on steps no longer in the plan"]')).toBeNull();
  });
});

describe('round windows', () => {
  const slots = roundSlots(current('r2', 2, T.r2), [summary('r1', 1, T.r1)]);

  it('orders rounds oldest first and marks the open one current', () => {
    expect(slots.map((s) => [s.number, s.current])).toEqual([[1, false], [2, true]]);
  });
  it('treats the last round as current when there is no open round (a closed issue)', () => {
    expect(roundSlots(null, [summary('r2', 2, T.r2), summary('r1', 1, T.r1)]).map((s) => [s.number, s.current])).toEqual([[1, false], [2, true]]);
  });
  it('does not list the open round twice when the API also sends it among the rounds', () => {
    expect(roundSlots(current('r2', 2, T.r2), [summary('r2', 2, T.r2), summary('r1', 1, T.r1)])).toHaveLength(2);
  });
  it('files an entry under the latest round opened by then, round 1 before any, and undated ones under the current round', () => {
    expect(slotOf(T.r1mid, slots).number).toBe(1);
    expect(slotOf(T.r2mid, slots).number).toBe(2);
    expect(slotOf(T.r2, slots).number).toBe(2);                        // exactly when round 2 opened
    expect(slotOf('2026-10-01T00:00:00Z', slots).number).toBe(1);      // before the first round
    expect(slotOf(null, slots).number).toBe(2);
  });
});

describe('ActivityTab, by round', () => {
  const live = [{ id: 's1', position: 1, title: 'Add a regression test', status: 'pending' }, { id: 's2', position: 2, title: 'Handle the expired token', status: 'pending' }];
  const earlier = [{ id: 'r1', number: 1, outcome: 'sent_back', done: 2, total: 3, skipped: 0,
    steps: [{ id: 'old1', position: 1, title: 'Read the auth flow', status: 'done' }, { id: 'old2', position: 2, title: 'Fix the token refresh', status: 'done' }] }];
  const progress = [
    comment('p1', 'Read the auth code', T.r1mid, 'old1', { kind: 'progress', meta: { step_id: 'old1', percent: 100 } }),
    comment('p2', 'Refresh fixed', T.r1mid, 'old2', { kind: 'progress', meta: { step_id: 'old2' } }),
    comment('p3', 'Writing the test', T.r2mid, 's1', { kind: 'progress', meta: { step_id: 's1' } }),
  ];
  const slots = roundSlots(current('r2', 2, T.r2), [summary('r1', 1, T.r1)]);
  const render2 = (props: Partial<Parameters<typeof ActivityTab>[0]> = {}) => act(() => {
    root.render(createElement(ActivityTab, { progress, steps: live as never, earlier: earlier as never, slots, ...props }));
  });
  const section = (n: number) => host.querySelector(`section[aria-label="Round ${n} activity"]`) as HTMLElement | null;

  it('shows the current round’s updates and folds the earlier round behind one line', () => {
    render2();
    expect(section(2)!.textContent).toContain('Writing the test');
    expect(section(2)!.textContent).toContain('Round 2 · current · 1 update');
    const fold = section(1)!.querySelector('button') as HTMLButtonElement;
    expect(fold.textContent).toContain('Round 1 · 2 updates');
    expect(fold.getAttribute('aria-expanded')).toBe('false');
    expect(section(1)!.textContent).not.toContain('Read the auth code');
    act(() => { fold.click(); });
    expect(section(1)!.textContent).toContain('Read the auth code');
    expect(fold.getAttribute('aria-expanded')).toBe('true');
  });

  it('puts the newest round first and each round’s newest update first', () => {
    render2();
    const text = host.textContent!;
    expect(text.indexOf('Round 2')).toBeLessThan(text.indexOf('Round 1'));
    act(() => { (section(1)!.querySelector('button') as HTMLButtonElement).click(); });
    expect(host.textContent!.indexOf('Refresh fixed')).toBeLessThan(host.textContent!.indexOf('Read the auth code'));
  });

  it('keeps the step label on an update after its step left the live plan', () => {
    render2();
    act(() => { (section(1)!.querySelector('button') as HTMLButtonElement).click(); });
    expect(section(1)!.textContent).toContain('round 1 · step 2: Fix the token refresh');
    expect(section(2)!.textContent).toContain('step 1: Add a regression test');
    expect(section(2)!.textContent).not.toContain('round 2 ·');
  });

  it('leaves the label off, without breaking, when no snapshot knows the step', () => {
    render2({ earlier: [] });
    act(() => { (section(1)!.querySelector('button') as HTMLButtonElement).click(); });
    expect(section(1)!.textContent).toContain('Read the auth code');
    expect(section(1)!.textContent).not.toContain('step 1');
  });

  it('says so when the current round has no updates yet, and hides rounds with none', () => {
    render2({ progress: [progress[0]], slots: roundSlots(current('r3', 3, '2026-11-03T10:00:00Z'), [summary('r2', 2, T.r2), summary('r1', 1, T.r1)]) });
    expect(host.querySelector('section[aria-label="Round 3 activity"]')!.textContent).toContain('No updates in this round yet.');
    expect(host.querySelector('section[aria-label="Round 2 activity"]')).toBeNull();
    expect(host.querySelector('section[aria-label="Round 1 activity"]')).not.toBeNull();
  });

  it('is one plain list, newest first, for a single round or an API that sends no rounds', () => {
    render2({ slots: [] });
    expect(host.querySelector('section')).toBeNull();
    expect(host.textContent!.indexOf('Writing the test')).toBeLessThan(host.textContent!.indexOf('Read the auth code'));
    render2({ slots: roundSlots(current('r1', 1, T.r1), []) });
    expect(host.querySelector('section')).toBeNull();
  });

  it('says there are no updates when there are none', () => {
    render2({ progress: [] });
    expect(host.textContent).toContain('No progress updates yet.');
  });
});

describe('QuestionsPanel, by round', () => {
  const q = (id: string, question: string, asked_at: string, status: string, direction = 'to_agent') =>
    ({ id, question, asked_at, status, direction, options: [], allow_other: false, thread: [], asked_by: { username: 'alice' } });
  const slots = roundSlots(current('r2', 2, T.r2), [summary('r1', 1, T.r1)]);
  const load = (questions: unknown[]) => {
    api.data = { counts: { total: questions.length, resolved: questions.filter((x) => (x as { status: string }).status === 'resolved').length }, questions };
  };
  const mount = (props: { slots?: typeof slots } = { slots }) => act(() => {
    root.render(createElement(QuestionsPanel, { owner: 'alice', repo: 'demo', issueNumber: 15, onChanged: () => {}, embedded: true, ...props }));
  });
  const section = (n: number) => host.querySelector(`section[aria-label="Round ${n} questions"]`) as HTMLElement | null;
  const tabButton = (label: string) => Array.from(host.querySelectorAll('button')).find((b) => b.textContent?.startsWith(label)) as HTMLButtonElement;

  it('groups questions under the round they were asked in, current round open and a finished one folded', () => {
    load([q('a', 'Which database?', T.r1mid, 'resolved'), q('b', 'How is paging done?', T.r2mid, 'open')]);
    mount();
    expect(section(2)!.textContent).toContain('How is paging done?');
    expect(section(2)!.textContent).toContain('Round 2 · current · 1 question');
    const fold = section(1)!.querySelector('button') as HTMLButtonElement;
    expect(fold.textContent).toContain('Round 1 · 1 question');
    expect(section(1)!.textContent).not.toContain('Which database?');
    act(() => { fold.click(); });
    expect(section(1)!.textContent).toContain('Which database?');
  });

  it('keeps an earlier round open while a question in it still needs someone', () => {
    load([q('a', 'Which database?', T.r1mid, 'answered'), q('c', 'Cache it?', T.r1mid, 'open', 'to_person')]);
    mount();
    expect(section(1)!.textContent).toContain('Which database?');
    expect(section(1)!.querySelector('button[aria-expanded]')).toBeNull();      // nothing to fold while it waits on someone
  });

  it('opens every round with a match when a filter is chosen, so “Resolved” is not a row of folded lines', () => {
    load([q('a', 'Which database?', T.r1mid, 'resolved'), q('b', 'How is paging done?', T.r2mid, 'resolved')]);
    mount();
    expect(section(1)!.textContent).not.toContain('Which database?');
    act(() => { tabButton('Resolved').click(); });
    expect(section(1)!.textContent).toContain('Which database?');
    expect(section(2)!.textContent).toContain('How is paging done?');
  });

  it('is one flat list with no round lines for a single round or an API that sends no rounds', () => {
    load([q('a', 'Which database?', T.r1mid, 'resolved'), q('b', 'How is paging done?', T.r2mid, 'open')]);
    mount({ slots: [] });
    expect(host.querySelector('section')).toBeNull();
    expect(host.textContent).toContain('Which database?');
    expect(host.textContent).toContain('How is paging done?');
    mount({ slots: roundSlots(current('r1', 1, T.r1), []) });
    expect(host.querySelector('section')).toBeNull();
  });

  it('says nothing is here when a filter matches nothing, in either layout', () => {
    load([q('a', 'Which database?', T.r1mid, 'resolved')]);
    mount();
    act(() => { tabButton('Open').click(); });
    expect(host.textContent).toContain('Nothing here.');
    mount({ slots: [] });
    expect(host.textContent).toContain('Nothing here.');
  });
});
