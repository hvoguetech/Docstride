// @vitest-environment jsdom
// Resizing the document's side panel: drag, keyboard, limits, reset and remembering the width.
import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import { createElement } from 'react';
import { act } from 'react-dom/test-utils';
import { createRoot, type Root } from 'react-dom/client';
import {
  ALIGNED_FLOOR, PANEL_DEFAULT_WIDTH, PANEL_MAX_WIDTH, PANEL_MIN_WIDTH, PanelResizeHandle, clampPanelWidth, maxPanelWidth,
  useAlignedPanelWidth, usePanelWidth,
} from './side-panel-resize';

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
let root: Root; let host: HTMLDivElement;
beforeEach(() => {
  window.localStorage.clear();
  Object.defineProperty(window, 'innerWidth', { value: 1600, configurable: true });
  host = document.createElement('div'); document.body.appendChild(host); root = createRoot(host);
});
afterEach(() => { act(() => root.unmount()); host.remove(); document.body.innerHTML = ''; });

// A panel wired up the way the document page does it.
function Panel({ name }: { name: string }) {
  const w = usePanelWidth(name);
  return createElement('aside', { 'data-width': w.width, style: { width: w.width } },
    createElement(PanelResizeHandle, { width: w.width, onWidth: w.setWidth, onReset: w.reset, label: 'Resize' }));
}
const render = (name = 'comments') => act(() => { root.render(createElement(Panel, { name })); });
const width = () => Number(host.querySelector('aside')!.getAttribute('data-width'));
const handle = () => host.querySelector('[role="separator"]') as HTMLElement;
const pointer = (type: string, x: number) => act(() => {
  const e = new MouseEvent(type, { bubbles: true, clientX: x, button: 0 });
  Object.defineProperty(e, 'pointerId', { value: 1 });
  handle().dispatchEvent(e);
});
const key = (k: string, shiftKey = false) => act(() => {
  handle().dispatchEvent(new KeyboardEvent('keydown', { key: k, shiftKey, bubbles: true }));
});

describe('limits', () => {
  it('keeps the width between the minimum and the maximum', () => {
    expect(clampPanelWidth(10, 1600)).toBe(PANEL_MIN_WIDTH);
    expect(clampPanelWidth(5000, 1600)).toBe(PANEL_MAX_WIDTH);
    expect(clampPanelWidth(500, 1600)).toBe(500);
    expect(clampPanelWidth(Number.NaN, 1600)).toBe(PANEL_DEFAULT_WIDTH);
  });
  it('never lets the panel take more than 60% of a small window', () => {
    expect(maxPanelWidth(1000)).toBe(600);
    expect(maxPanelWidth(400)).toBe(PANEL_MIN_WIDTH);
  });
});

describe('PanelResizeHandle', () => {
  it('starts at the default width', () => {
    render();
    expect(width()).toBe(PANEL_DEFAULT_WIDTH);
    expect(handle().getAttribute('aria-orientation')).toBe('vertical');
  });

  it('dragging the edge left widens the panel, right narrows it', () => {
    render();
    pointer('pointerdown', 1000); pointer('pointermove', 900); pointer('pointerup', 900);
    expect(width()).toBe(PANEL_DEFAULT_WIDTH + 100);
    pointer('pointerdown', 900); pointer('pointermove', 980); pointer('pointerup', 980);
    expect(width()).toBe(PANEL_DEFAULT_WIDTH + 20);
  });

  it('moving the pointer without pressing does nothing', () => {
    render();
    pointer('pointermove', 100);
    expect(width()).toBe(PANEL_DEFAULT_WIDTH);
  });

  it('cannot be dragged past the limits', () => {
    render();
    pointer('pointerdown', 1000); pointer('pointermove', -2000); pointer('pointerup', -2000);
    expect(width()).toBe(PANEL_MAX_WIDTH);
    pointer('pointerdown', 0); pointer('pointermove', 3000); pointer('pointerup', 3000);
    expect(width()).toBe(PANEL_MIN_WIDTH);
  });

  it('keyboard: arrows step, Shift steps more, Home/End go to the ends', () => {
    render();
    key('ArrowLeft'); expect(width()).toBe(PANEL_DEFAULT_WIDTH + 16);
    key('ArrowRight', true); expect(width()).toBe(PANEL_DEFAULT_WIDTH + 16 - 64);
    key('End'); expect(width()).toBe(PANEL_MAX_WIDTH);
    key('Home'); expect(width()).toBe(PANEL_MIN_WIDTH);
  });

  it('double-click goes back to the default width', () => {
    render();
    key('End');
    act(() => { handle().dispatchEvent(new MouseEvent('dblclick', { bubbles: true })); });
    expect(width()).toBe(PANEL_DEFAULT_WIDTH);
    expect(window.localStorage.getItem('docstride:doc-side-panel-width:comments')).toBeNull();
  });

  it('remembers the width per panel', () => {
    render('comments');
    key('End');
    act(() => root.unmount());
    root = createRoot(host);
    render('comments');
    expect(width()).toBe(PANEL_MAX_WIDTH);
    render('ai');
    expect(width()).toBe(PANEL_DEFAULT_WIDTH);         // the assistant keeps its own width
  });
});

describe('a page-given minimum (the width that lines the panel up with the header divider)', () => {
  function MinPanel({ min }: { min: number | null }) {
    const w = usePanelWidth('comments', min);
    return createElement('aside', { 'data-width': w.width },
      createElement(PanelResizeHandle, { width: w.width, onWidth: w.setWidth, onReset: w.reset, label: 'Resize', min: w.min }));
  }
  const renderMin = (min: number | null) => act(() => { root.render(createElement(MinPanel, { min })); });

  it('opens at that width and cannot be dragged or keyed narrower', () => {
    renderMin(410);
    expect(width()).toBe(410);
    pointer('pointerdown', 1000); pointer('pointermove', 1200); pointer('pointerup', 1200);
    expect(width()).toBe(410);
    key('ArrowLeft'); expect(width()).toBe(426);
    key('Home'); expect(width()).toBe(410);
    expect(handle().getAttribute('aria-valuemin')).toBe('410');
  });

  it('double-click returns to it', () => {
    renderMin(410);
    key('End');
    act(() => { handle().dispatchEvent(new MouseEvent('dblclick', { bubbles: true })); });
    expect(width()).toBe(410);
  });

  it('a remembered width narrower than it is widened to it', () => {
    window.localStorage.setItem('docstride:doc-side-panel-width:comments', '320');
    renderMin(410);
    expect(width()).toBe(410);
  });

  it('without one, the standard default and minimum apply', () => {
    renderMin(null);
    expect(width()).toBe(PANEL_DEFAULT_WIDTH);
    key('Home'); expect(width()).toBe(PANEL_MIN_WIDTH);
  });
});

describe('useAlignedPanelWidth', () => {
  function Probe({ open }: { open: boolean }) {
    const w = useAlignedPanelWidth(open);
    return createElement('output', null, w == null ? 'none' : String(w));
  }
  const place = (el: HTMLElement, left: number, right: number) => {
    el.getBoundingClientRect = () => ({ left, right, top: 0, bottom: 10, width: right - left, height: 10, x: left, y: 0, toJSON: () => ({}) });
  };
  it('is the distance from the header divider to the panel’s right edge (never under the floor)', async () => {
    const well = document.createElement('div'); const divider = document.createElement('span');
    divider.setAttribute('data-people-divider', ''); well.appendChild(divider); document.body.appendChild(well);
    const panel = document.createElement('aside'); panel.id = 'doc-side-panel'; document.body.appendChild(panel);
    place(divider, 1100, 1101); place(panel, 1048, 1400);
    act(() => { root.render(createElement(Probe, { open: true })); });
    expect(host.textContent).toBe('300');
    place(divider, 1300, 1301);   // the header got wider: only 100px left — the floor wins
    await act(async () => { window.dispatchEvent(new Event('resize')); await new Promise((r) => setTimeout(r, 60)); });
    expect(host.textContent).toBe(String(ALIGNED_FLOOR));
  });
  it('is not measured while the panel is closed', () => {
    act(() => { root.render(createElement(Probe, { open: false })); });
    expect(host.textContent).toBe('none');
  });
});
