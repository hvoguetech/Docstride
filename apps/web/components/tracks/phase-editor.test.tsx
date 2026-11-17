// @vitest-environment jsdom
// PhaseEditor on a track that extends another (docs/agent-loop-plan.md §2.3): where each phase comes from,
// the parent's order kept, Reset replacing the whole row, removed parent phases and Restore.
import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import { createElement } from 'react';
import { act } from 'react-dom/test-utils';
import { createRoot, type Root } from 'react-dom/client';
import { PhaseEditor, samePhase, type EditablePhase } from './phase-editor';
import { trackName, type Phase } from '@/lib/phases';

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const MOBILE: Phase[] = [
  { key: 'implement', label: 'Implement', owner: { kind: 'agent_role', role: 'developer' } },
  { key: 'build', label: 'Build APK', owner: { kind: 'agent_role', role: 'builder' }, produces: { artifact: 'apk' }, auto: { command: 'build-android' } },
  { key: 'device_test', label: 'Device test', owner: { kind: 'agent_role', role: 'tester' }, produces: { check: 'device_test' } },
  { key: 'review', label: 'Review', owner: { kind: 'person' } },
];
// iOS: Build changed to an IPA, TestFlight added, Device test removed
const IOS: EditablePhase[] = [
  MOBILE[0],
  { ...MOBILE[1], label: 'Build IPA', produces: { artifact: 'ipa' }, auto: { command: 'build-ios' } },
  { key: 'testflight', label: 'TestFlight beta', owner: { kind: 'agent_role', role: 'tester' }, produces: { check: 'manual_qa' } },
  MOBILE[3],
];

let root: Root; let host: HTMLDivElement;
let changes: EditablePhase[][] = [];
beforeEach(() => { host = document.createElement('div'); document.body.appendChild(host); root = createRoot(host); changes = []; });
afterEach(() => { act(() => root.unmount()); host.remove(); });

function render(value: EditablePhase[], origin?: { label: string; phases: Phase[] }) {
  act(() => { root.render(createElement(PhaseEditor, { value, onChange: (v: EditablePhase[]) => changes.push(v), showAuto: true, origin })); });
}
const rows = () => Array.from(host.querySelectorAll('ol > li'));
const btn = (label: string) => host.querySelector<HTMLButtonElement>(`button[aria-label="${label}"]`)!;
const click = (el: Element) => act(() => { (el as HTMLElement).click(); });

describe('samePhase', () => {
  it('ignores the order of requires and editor-only fields, and sees real changes', () => {
    const a: EditablePhase = { ...MOBILE[1], requires: ['implement', 'x'] };
    const edited: EditablePhase = { ...a, requires: ['x', 'implement'], isNew: true, tempId: 't' };
    expect(samePhase(edited, a)).toBe(true);
    expect(samePhase({ ...a, label: ' Build APK ' }, a)).toBe(true);
    expect(samePhase({ ...a, label: 'Build IPA' }, a)).toBe(false);
    expect(samePhase({ ...a, produces: { artifact: 'ipa' } }, a)).toBe(false);
    expect(samePhase({ ...a, owner: { kind: 'agent', username: 'bot' } }, a)).toBe(false);
    expect(samePhase({ ...a, auto: undefined }, a)).toBe(false);
  });
});

describe('trackName', () => {
  it('names a child track with its parent', () => {
    expect(trackName({ id: '1', key: 'ios', label: 'iOS', parent: { id: '0', key: 'mobile', label: 'Mobile' } })).toBe('Mobile › iOS');
    expect(trackName({ id: '0', key: 'mobile', label: 'Mobile', parent: null })).toBe('Mobile');
  });
});

describe('PhaseEditor with a parent track', () => {
  it('marks each phase as from the parent, changed or added, and keeps inherited phases in the parent’s order', () => {
    render(IOS, { label: 'Mobile', phases: MOBILE });
    const text = rows().map((r) => r.textContent);
    expect(text[0]).toContain('from Mobile');
    expect(text[1]).toContain('changed');
    expect(text[2]).toContain('added here');
    expect(text[3]).toContain('from Mobile');
    expect(host.textContent).toContain('From');                           // the column header
    expect(btn('Move phase 1 down').disabled).toBe(true);                  // inherited: locked
    expect(btn('Move phase 1 down').title).toBe('Keeps Mobile’s order');
    expect(btn('Move phase 2 up').disabled).toBe(true);                    // changed, still Mobile's phase
    expect(btn('Move phase 3 up').disabled).toBe(false);                   // added here: free
    expect(btn('Move phase 3 down').disabled).toBe(false);
  });

  it('Reset puts the parent’s phase back whole (no leftover command)', () => {
    render(IOS, { label: 'Mobile', phases: MOBILE });
    click(btn('Reset Build IPA to Mobile’s'));
    const next = changes.at(-1)!;
    expect(next[1]).toEqual(MOBILE[1]);
    expect(next.map((p) => p.key)).toEqual(['implement', 'build', 'testflight', 'review']);
  });

  it('lists the parent’s phases removed here and restores one in the parent’s order', () => {
    render(IOS, { label: 'Mobile', phases: MOBILE });
    expect(host.textContent).toContain('Removed from Mobile:');
    expect(host.querySelector('s')?.textContent).toBe('Device test');
    click(Array.from(host.querySelectorAll('button')).find((b) => b.textContent === 'Restore Device test')!);
    // after Build (the nearest of Mobile's earlier phases still here), before the added TestFlight
    expect(changes.at(-1)!.map((p) => p.key)).toEqual(['implement', 'build', 'device_test', 'testflight', 'review']);
  });

  it('shows no From column or Removed strip on a track that extends nothing', () => {
    render(MOBILE);
    expect(host.textContent).not.toContain('from Mobile');
    expect(host.textContent).not.toContain('Removed from');
    expect(btn('Move phase 2 up').disabled).toBe(false);
  });
});
