import { describe, expect, it } from 'vitest';
import {
  blockHash, blockLabel, describeVisualAnchor, elementAnchor, parseVisualAnchor, visualAnchor,
} from './visual-anchor';
import { renderMarkdown } from './render-markdown';

describe('visual anchors', () => {
  it('hash is stable, 8 hex chars, and ignores surrounding whitespace / CRLF', () => {
    const h = blockHash('<h1>Checkout</h1>');
    expect(h).toMatch(/^[0-9a-f]{8}$/);
    expect(blockHash('  <h1>Checkout</h1>\r\n')).toBe(h);
    expect(blockHash('<h1>Checkout!</h1>')).not.toBe(h);
  });

  it('labels each kind from its source', () => {
    expect(blockLabel('mockup', '<html><head><title>Checkout</title></head><body><h1>Pay</h1></body></html>')).toBe('Checkout');
    expect(blockLabel('mockup', '<div><h2 class="x">Failed screen</h2><p>…</p></div>')).toBe('Failed screen');
    expect(blockLabel('datamodel', 'model User {\n id Int\n}\nmodel Order {\n id Int\n}')).toBe('User, Order');
    expect(blockLabel('excalidraw', '{"elements":[{"type":"text","text":"Inbox"}]}')).toBe('Inbox');
    expect(blockLabel('mermaid', 'flowchart TD\n  A[Start] --> B[Pay]')).toBe('flowchart: Start');
    expect(blockLabel('mockup', '')).toBe('screen');
  });

  it('round-trips block and element anchors, and leaves text anchors alone', () => {
    const block = visualAnchor('mockup', 'Checkout', '9f3a12bc');
    expect(block).toBe('[Mockup: Checkout] #9f3a12bc');
    expect(parseVisualAnchor(block)).toEqual({ head: 'Mockup: Checkout', hash: '9f3a12bc' });
    const el = elementAnchor(block, 'button "Pay now"', 'body:nth-of-type(1) > button:nth-of-type(2)');
    expect(parseVisualAnchor(el)).toEqual({
      head: 'Mockup: Checkout',
      hash: '9f3a12bc', element: { description: 'button "Pay now"', selector: 'body:nth-of-type(1) > button:nth-of-type(2)' },
    });
    expect(describeVisualAnchor(el)).toBe('Mockup: Checkout › button "Pay now"');
    expect(describeVisualAnchor(block)).toBe('Mockup: Checkout');
    expect(parseVisualAnchor('This workspace is where your team writes specs.')).toBeNull();
    expect(parseVisualAnchor('[link] text #notahash')).toBeNull();
    expect(describeVisualAnchor('plain text')).toBe('plain text');
  });

  it('the renderer stamps visual blocks with kind, hash and label', () => {
    const src = '<title>Checkout</title><button>Pay</button>';
    const html = renderMarkdown('```mockup\n' + src + '\n```\n\n```mermaid\nflowchart TD\n  A[Start]\n```');
    expect(html).toContain(`data-block-kind="mockup" data-block-hash="${blockHash(src)}" data-block-label="Checkout"`);
    expect(html).toMatch(/class="doc-mermaid" data-mermaid data-block-kind="mermaid" data-block-hash="[0-9a-f]{8}" data-block-label="flowchart: Start"/);
    expect(renderMarkdown('```js\nx\n```')).not.toContain('data-block-hash');
  });
});
