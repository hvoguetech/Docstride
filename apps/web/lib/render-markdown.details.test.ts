import { describe, expect, it } from 'vitest';
import { renderMarkdown } from './render-markdown';

describe('renderMarkdown: collapsible sections and mentions', () => {
  it('turns a [!DETAILS] quote into <details> with the first line as the summary', () => {
    const html = renderMarkdown('> [!DETAILS]\n> Steps to reproduce\n>\n> Open the page');
    expect(html).toContain('<details class="doc-details">');
    expect(html).toMatch(/<summary>Steps to reproduce<\/summary>/);
    expect(html).toContain('Open the page');
    expect(html).not.toContain('[!DETAILS]');
  });
  it('still renders callouts', () => {
    expect(renderMarkdown('> [!TIP]\n> Use the board')).toContain('data-callout="tip"');
  });
  it('highlights @mentions only when asked', () => {
    expect(renderMarkdown('ping @bob', { mentions: true })).toContain('<span class="font-medium text-primary">@bob</span>');
    expect(renderMarkdown('ping @bob')).not.toContain('text-primary">@bob');
    // an email is linkified, never turned into a mention
    expect(renderMarkdown('mail a@b.com', { mentions: true })).not.toContain('font-medium text-primary');
  });
});
