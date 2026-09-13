import { describe, it, expect } from 'vitest';
import { renderMarkdown } from './render-markdown';

describe('renderMarkdown callouts', () => {
  it('renders a single-line admonition as a styled callout', () => {
    const html = renderMarkdown('> [!TIP] Use slashes for blocks');
    expect(html).toContain('class="doc-callout"');
    expect(html).toContain('data-callout="tip"');
    expect(html).toContain('Use slashes for blocks');
    expect(html).not.toContain('[!TIP]');
  });

  it('renders a multi-line admonition and normalizes the type', () => {
    const html = renderMarkdown('> [!WARNING]\n> Locked docs are read-only.\n> Unlock first.');
    expect(html).toContain('data-callout="warning"');
    expect(html).toContain('Locked docs are read-only.');
    expect(html).toContain('Unlock first.');
  });

  it('maps aliases (check -> success, caution -> warning)', () => {
    expect(renderMarkdown('> [!check] done')).toContain('data-callout="success"');
    expect(renderMarkdown('> [!caution] careful')).toContain('data-callout="warning"');
  });

  it('leaves ordinary text untouched', () => {
    const html = renderMarkdown('# Title\n\nA normal paragraph.');
    expect(html).not.toContain('doc-callout');
    expect(html).toContain('Title');
  });
});

describe('renderMarkdown blockquotes', () => {
  it('renders a plain blockquote (the > is HTML-escaped before this rule runs)', () => {
    const html = renderMarkdown('> Use a quote to set apart a principle.');
    expect(html).toContain('<blockquote');
    expect(html).toContain('Use a quote to set apart a principle.');
    expect(html).not.toContain('&gt; Use a quote');
  });

  it('still treats an admonition as a callout, not a blockquote', () => {
    const html = renderMarkdown('> [!TIP] Press slash');
    expect(html).toContain('doc-callout');
    expect(html).not.toContain('<blockquote');
  });
});

describe('renderMarkdown nested callouts', () => {
  it('renders a callout nested inside another as a nested callout box', () => {
    const html = renderMarkdown('> [!INFO]\n> Hello World\n> > [!DANGER]\n> > Error');
    expect((html.match(/doc-callout/g) ?? [])).toHaveLength(2);
    expect(html).toContain('data-callout="info"');
    expect(html).toContain('data-callout="danger"');
    expect(html).not.toContain('[!DANGER]');
    expect(html).not.toContain('<blockquote');
  });
});
