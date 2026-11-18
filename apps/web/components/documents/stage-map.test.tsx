// @vitest-environment jsdom
// The ⓘ map in the stage pill: the six stages, which are editable, and workspace-renamed stage names.
import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import { createElement } from 'react';
import { act } from 'react-dom/test-utils';
import { createRoot, type Root } from 'react-dom/client';
import { StageMap, StageMapInfo } from './stage-map';

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
let root: Root; let host: HTMLDivElement;
beforeEach(() => { host = document.createElement('div'); document.body.appendChild(host); root = createRoot(host); });
afterEach(() => { act(() => root.unmount()); host.remove(); document.body.innerHTML = ''; });
const render = (node: ReturnType<typeof createElement>) => act(() => { root.render(node); });
const texts = () => Array.from(host.querySelectorAll('text')).map((t) => t.textContent);

describe('StageMap', () => {
  it('shows the six stages, three editable and three locked', () => {
    render(createElement(StageMap));
    const t = texts();
    for (const n of ['Draft', 'In Review', 'Approved', 'In Progress', 'Done', 'Needs Rework']) expect(t).toContain(n);
    expect(t.filter((x) => x === 'Editable')).toHaveLength(3);
    expect(t.filter((x) => x === 'Locked')).toHaveLength(3);
  });

  it('uses the names a workspace gave its stages', () => {
    render(createElement(StageMap, { stages: [
      { key: 'a', name: 'Idea', phase: 'editing' }, { key: 'b', name: 'Idea 2', phase: 'editing' },
      { key: 'c', name: 'Peer review', phase: 'review' }, { key: 'd', name: 'Shipped', phase: 'done' },
    ] }));
    const t = texts();
    expect(t).toContain('Idea'); expect(t).not.toContain('Idea 2'); expect(t).toContain('Peer review');
    expect(t).toContain('Shipped'); expect(t).toContain('Approved');   // unnamed phase falls back
  });

  it('outlines the stage the document is in', () => {
    render(createElement(StageMap, { currentPhase: 'review' }));
    const widths = Array.from(host.querySelectorAll('rect[rx="8"]')).map((r) => r.getAttribute('stroke-width'));
    expect(widths.filter((w) => w === '2.5')).toHaveLength(1);
  });
});

describe('StageMapInfo', () => {
  it('is a labelled button', () => {
    render(createElement(StageMapInfo, {}));
    expect(host.querySelector('button[aria-label="How stages work"]')).toBeTruthy();
  });
});
