// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import type { ReactElement } from 'react';
import { act } from 'react-dom/test-utils';
import { createRoot, type Root } from 'react-dom/client';
import { PrdNeedsYou, PrdPipeline, isPrd, needsMe, stageOf, type PrdRow } from './prd-overview';

const prd = (over: Partial<PrdRow> = {}): PrdRow => ({
  id: Math.random().toString(36).slice(2), title: 'Team invites', updated_at: new Date().toISOString(),
  status: 'draft', category_slug: 'product-spec', owner_username: 'alice', ...over,
});

describe('PRD stage and needs-you rules', () => {
  it('maps readiness to the pipeline column', () => {
    expect(stageOf(prd({ readiness: 'draft' }))).toBe('drafting');
    expect(stageOf(prd({ readiness: 'needs_rework' }))).toBe('drafting');
    expect(stageOf(prd({ readiness: 'draft', status: 'in_review' }))).toBe('review');
    expect(stageOf(prd({ readiness: 'in_review' }))).toBe('review');
    expect(stageOf(prd({ readiness: 'agent_ready' }))).toBe('ready');
    expect(stageOf(prd({ readiness: 'in_progress' }))).toBe('building');
    expect(stageOf(prd({ readiness: 'done' }))).toBe('shipped');
  });

  it('only counts authored product specs as PRDs', () => {
    expect(isPrd(prd())).toBe(true);
    expect(isPrd(prd({ category_slug: 'standard' }))).toBe(false);
    expect(isPrd(prd({ parse_status: 'ready' }))).toBe(false);
  });

  it('says why a PRD needs me', () => {
    expect(needsMe(prd({ waiting_on_me: true, owner_username: 'bob' }), 'alice')).toBe('review');
    expect(needsMe(prd({ draft_by: 'claude-code' }), 'alice')).toBe('revision');
    expect(needsMe(prd({ draft_by: 'alice' }), 'alice')).toBeNull();        // my own unpublished edit
    expect(needsMe(prd({ readiness: 'needs_rework' }), 'alice')).toBe('sent_back');
    expect(needsMe(prd({ draft_by: 'claude-code', owner_username: 'bob' }), 'alice')).toBeNull();
  });
});

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
let root: Root; let host: HTMLDivElement;
beforeEach(() => { host = document.createElement('div'); document.body.appendChild(host); root = createRoot(host); });
afterEach(() => { act(() => root.unmount()); host.remove(); });
const render = (node: ReactElement) => act(() => { root.render(node); });

describe('PRD dashboard components', () => {
  it('lists what needs me, and nothing when nothing does', () => {
    render(
      <PrdNeedsYou slug="acme" me="alice" prds={[prd({ title: 'Invites', draft_by: 'claude-code' }), prd({ title: 'Billing' })]} />,
    );
    expect(host.textContent).toContain('Invites');
    expect(host.textContent).toContain('claude-code proposed a revision');
    expect(host.textContent).not.toContain('Billing');
    render(<PrdNeedsYou slug="acme" me="alice" prds={[prd()]} />);
    expect(host.textContent).toBe('');
  });

  it('puts each PRD in its column with progress', () => {
    render(
      <PrdPipeline slug="acme" me="alice" loading={false} docsHref="/docs" prds={[
        prd({ title: 'Building one', readiness: 'in_progress', issues_total: 4, issues_closed: 1, acs_total: 3, acs_met: 3 }),
        prd({ title: 'Draft one' }),
      ]} />,
    );
    expect(host.querySelector('[data-stage="building"]')?.textContent).toContain('Building one');
    expect(host.querySelector('[data-stage="drafting"]')?.textContent).toContain('Draft one');
    expect(host.querySelector('[role="progressbar"][aria-label="Issues closed"]')?.getAttribute('aria-valuenow')).toBe('1');
  });

  it('shows how to start when there are no PRDs', () => {
    render(<PrdPipeline slug="acme" me="alice" loading={false} docsHref="/docs" prds={[]} />);
    expect(host.textContent).toContain('No PRDs yet');
  });
});
