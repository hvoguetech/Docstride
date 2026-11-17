// @vitest-environment jsdom
// Next up, the two changes of docs/agent-loop-plan.md "closing the remaining gaps": the spec-change line with its
// Start round / Keep going buttons (step 5), and a failed action reloading the ledger so a second person isn't left
// looking at a button that can no longer work (step 6).
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { createElement } from 'react';
import { act } from 'react-dom/test-utils';
import { createRoot, type Root } from 'react-dom/client';

const m = vi.hoisted(() => ({ apiFetch: vi.fn(), success: vi.fn(), error: vi.fn() }));
vi.mock('sonner', () => ({ toast: { success: m.success, error: m.error } }));
vi.mock('@/lib/use-api', () => ({ apiFetch: m.apiFetch, useApi: () => ({ data: null, refetch: () => {} }), API_URL: 'http://api', getToken: () => 'tok' }));
import { NextUp } from './next-up';
import { RoundHeader } from './round-rail';

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const SPEC_LINE = {
  owner: { kind: 'you', username: 'akash' }, kind: 'spec_change',
  title: 'The spec changed (Payments spec v3 to v4): start round 2?',
  detail: 'coder-agent is on it right now — a new round hands them the new goal. Round 1 was built against the old version.',
  actions: [{ key: 'start_round', label: 'Start round 2' }, { key: 'keep_going', label: 'Keep going' }],
};
const SEND_BACK_LINE = {
  owner: { kind: 'you', username: 'akash' }, kind: 'review', title: 'coder-agent handed round 1 to you — review it', detail: null,
  actions: [{ key: 'close', label: 'Accept & close', enabled: true }, { key: 'unblock', label: 'Mark unblocked' }],
};
const view = (...ledger: unknown[]) => ({ issue_number: 12, ledger, people: { people: [], routable_agents: [] } }) as never;

let root: Root; let host: HTMLDivElement; let changed: ReturnType<typeof vi.fn>;
beforeEach(() => {
  host = document.createElement('div'); document.body.appendChild(host); root = createRoot(host);
  changed = vi.fn(); m.apiFetch.mockReset(); m.success.mockReset(); m.error.mockReset();
});
afterEach(() => { act(() => root.unmount()); host.remove(); });
const render = (next: unknown) => act(() => { root.render(createElement(NextUp, { owner: 'alice', repo: 'demo', next: next as never, onChanged: changed as unknown as () => void })); });
const button = (label: string) => Array.from(host.querySelectorAll('button')).find((b) => b.textContent?.includes(label)) as HTMLButtonElement;
const press = async (label: string) => { await act(async () => { button(label).click(); }); };

describe('the spec-change line', () => {
  it('asks which round the spec change belongs to, with both buttons', () => {
    render(view(SPEC_LINE));
    expect(host.textContent).toContain('The spec changed (Payments spec v3 to v4): start round 2?');
    expect(host.textContent).toContain('coder-agent is on it right now');
    expect(button('Start round 2')).toBeTruthy();
    expect(button('Keep going')).toBeTruthy();
  });

  it('Start round 2 posts the decision, then redraws the ledger', async () => {
    m.apiFetch.mockResolvedValue({});
    render(view(SPEC_LINE));
    await press('Start round 2');
    expect(m.apiFetch).toHaveBeenCalledWith('/repos/alice/demo/issues/12/rounds/spec-change', { method: 'POST', body: JSON.stringify({ action: 'start_round' }) });
    expect(m.success).toHaveBeenCalledWith('Started the next round');
    expect(changed).toHaveBeenCalledTimes(1);
  });

  it('Keep going posts the other decision', async () => {
    m.apiFetch.mockResolvedValue({});
    render(view(SPEC_LINE));
    await press('Keep going');
    expect(m.apiFetch).toHaveBeenCalledWith('/repos/alice/demo/issues/12/rounds/spec-change', { method: 'POST', body: JSON.stringify({ action: 'keep_going' }) });
    expect(changed).toHaveBeenCalledTimes(1);
  });
});

describe('a second person’s failed action', () => {
  const conflict = (msg: string) => Object.assign(new Error(msg), { status: 409 });

  it('shows the message and reloads the ledger, so the stale line goes away', async () => {
    m.apiFetch.mockRejectedValue(conflict('Someone already handled this spec change'));
    render(view(SPEC_LINE));
    await press('Start round 2');
    expect(m.error).toHaveBeenCalledWith('Someone already handled this spec change');
    expect(changed).toHaveBeenCalledTimes(1);                         // redrawn from the server
    expect(button('Start round 2').disabled).toBe(false);             // and not left spinning
  });

  it('does the same for the other actions (Mark unblocked: “Someone already unblocked this issue.”)', async () => {
    m.apiFetch.mockRejectedValue(conflict('Someone already unblocked this issue.'));
    render(view(SEND_BACK_LINE));
    await press('Mark unblocked');
    expect(m.error).toHaveBeenCalledWith('Someone already unblocked this issue.');
    expect(changed).toHaveBeenCalledTimes(1);
  });

  it('reloads only for a conflict: another failure just shows its message', async () => {
    m.apiFetch.mockRejectedValue(Object.assign(new Error('Only a person can decide what a spec change means'), { status: 403 }));
    render(view(SPEC_LINE));
    await press('Keep going');
    expect(m.error).toHaveBeenCalledWith('Only a person can decide what a spec change means');
    expect(changed).not.toHaveBeenCalled();
  });
});

describe('the round header after a spec change', () => {
  it('says the spec changed and which versions, not “started by …”', () => {
    const round = { id: 'r2', number: 2, trigger: 'spec_change', goal: 'The spec changed: Payments spec v3 to v4', opened_by: { username: 'akash' },
      opened_at: new Date().toISOString(), closed_at: null, outcome: null, steps: [], current: null, handoff: null };
    act(() => { root.render(createElement(RoundHeader, { next: { round, phases: null, state: 'open' } as never })); });
    expect(host.textContent).toContain('Round 2');
    expect(host.textContent).toContain('the spec changed: Payments spec v3 to v4');
    expect(host.textContent).not.toContain('started by');
  });
});
