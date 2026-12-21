// @vitest-environment jsdom
// A mockup in a document: sized to its content, a device toggle, and a full-size view.
import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import { createElement } from 'react';
import { act } from 'react-dom/test-utils';
import { createRoot, type Root } from 'react-dom/client';
import MockupViewer from './mockup-viewer';
import { withAnnotationBridge } from './annotation-bridge';

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
let root: Root; let host: HTMLDivElement;
beforeEach(() => { host = document.createElement('div'); document.body.appendChild(host); root = createRoot(host); });
afterEach(() => { act(() => root.unmount()); host.remove(); document.body.innerHTML = ''; document.body.style.overflow = ''; });

const HTML = '<html><body><button>Pay now</button></body></html>';
const render = () => act(() => { root.render(createElement(MockupViewer, { value: { html: HTML }, theme: 'light' } as never)); });
const frame = () => host.querySelector('iframe') as HTMLIFrameElement;
const fromFrame = (data: Record<string, unknown>, source: Window | null = frame().contentWindow) =>
  act(() => { window.dispatchEvent(new MessageEvent('message', { data: { source: 'docstride-mockup', ...data }, source })); });
const button = (label: string) => Array.from(host.querySelectorAll('button')).find((b) => b.textContent?.includes(label)) as HTMLButtonElement;

describe('MockupViewer', () => {
  it('sizes the frame to the height its content reports, within limits', () => {
    render();
    expect(frame().style.height).toBe('600px');                  // until the mockup reports
    fromFrame({ type: 'size', height: 312.4 });
    expect(frame().style.height).toBe('312px');
    fromFrame({ type: 'size', height: 99999 });
    expect(frame().style.height).toBe('2400px');
    fromFrame({ type: 'size', height: 3 });
    expect(frame().style.height).toBe('160px');
  });

  it('ignores size reports from other frames', () => {
    render();
    const other = document.createElement('iframe');
    document.body.appendChild(other);
    fromFrame({ type: 'size', height: 300 }, other.contentWindow);
    expect(frame().style.height).toBe('600px');
  });

  it('switches device width without reloading the mockup', () => {
    render();
    const srcdoc = frame().getAttribute('srcdoc');
    expect(frame().style.width).toBe('1280px');
    act(() => { button('Mobile').click(); });
    expect(frame().style.width).toBe('390px');
    expect(button('Mobile').getAttribute('aria-pressed')).toBe('true');
    expect(frame().getAttribute('srcdoc')).toBe(srcdoc);
  });

  it('opens full size in place (same frame) and closes on Esc, a pick, or a pin click', () => {
    render();
    const f = frame();
    act(() => { button('Full size').click(); });
    const viewer = host.querySelector('[data-mockup-viewer]')!;
    expect(viewer.getAttribute('data-mockup-viewer')).toBe('expanded');
    expect(viewer.getAttribute('role')).toBe('dialog');
    expect(frame()).toBe(f);
    expect(document.body.style.overflow).toBe('hidden');
    act(() => { window.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' })); });
    expect(viewer.getAttribute('data-mockup-viewer')).toBe('');
    expect(document.body.style.overflow).toBe('');

    act(() => { button('Full size').click(); });
    fromFrame({ type: 'picked', description: 'button "Pay now"', selector: 'button' });
    expect(viewer.getAttribute('data-mockup-viewer')).toBe('');
    act(() => { button('Full size').click(); });
    fromFrame({ type: 'open', id: 't1' });
    expect(viewer.getAttribute('data-mockup-viewer')).toBe('');
  });

  it('offers "Point to comment" in full size only where comments are allowed, and asks the page for it', () => {
    render();
    act(() => { button('Full size').click(); });
    expect(button('Point to comment')).toBeUndefined();
    act(() => { button('Close full size').click(); });

    host.setAttribute('data-visual-commentable', '');
    let asked = 0;
    host.addEventListener('docstride:mockup-point', () => { asked++; });
    act(() => { button('Full size').click(); });
    act(() => { button('Point to comment').click(); });
    expect(asked).toBe(1);
    expect(host.textContent).toContain('Click an element in the mockup');
    fromFrame({ type: 'cancelled' });
    expect(button('Point to comment')).toBeDefined();
  });
});

describe('annotation bridge', () => {
  it('is added before </body> and reports the content height', () => {
    const out = withAnnotationBridge(HTML);
    expect(out).toMatch(/<script data-docstride-bridge>[\s\S]*<\/script><\/body>/);
    expect(out).toContain("type: 'size'");
  });
});
