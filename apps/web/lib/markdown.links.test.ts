import { describe, expect, it } from 'vitest';
import { renderMarkdown } from './markdown';

describe('renderMarkdown links', () => {
  it('turns an issue reference into a link', () => {
    const html = renderMarkdown('see [#2 Fix login](/alice/demo/issues/2) please');
    expect(html).toContain('<a href="/alice/demo/issues/2"');
    expect(html).toContain('>#2 Fix login</a>');
  });
  it('opens web links in a new tab', () => {
    expect(renderMarkdown('[docs](https://example.com/a?b=1&c=2)')).toContain('target="_blank"');
  });
  it('leaves unsafe or odd urls as text', () => {
    expect(renderMarkdown('[x](javascript:alert(1))')).not.toContain('<a ');
    expect(renderMarkdown('[x](//evil.com)')).not.toContain('<a ');
  });
  it('still escapes html in the label', () => {
    expect(renderMarkdown('[<b>x</b>](/a)')).toContain('&lt;b&gt;x&lt;/b&gt;');
  });
});
