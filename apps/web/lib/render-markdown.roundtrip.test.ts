import { describe, it, expect } from 'vitest';
import { renderMarkdown } from './render-markdown';

describe('document read and publish fidelity', () => {
  it('renders all heading levels, strikethrough and image nodes', () => {
    for (let level = 1; level <= 6; level++) expect(renderMarkdown(`${'#'.repeat(level)} Heading`)).toContain(`<h${level}`);
    expect(renderMarkdown('~~removed~~')).toContain('<s>removed</s>');
    expect(renderMarkdown('![Diagram](/logo.svg)')).toContain('<img src="/logo.svg" alt="Diagram"');
  });
  it('keeps literal inline code out of formatting and link passes', () => {
    const html = renderMarkdown('`<h2> **raw** https://example.com </h2>`');
    expect(html).toContain('&lt;h2&gt; **raw** https://example.com &lt;/h2&gt;');
    expect(html).not.toContain('<strong>');
    expect(html).not.toContain('<a');
  });
  it('preserves nested lists, non-one starts and hard line breaks', () => {
    expect((renderMarkdown('- outer\n  - inner').match(/<ul/g) ?? []).length).toBe(2);
    expect(renderMarkdown('4. Fourth\n5. Fifth')).toContain('start="4"');
    expect(renderMarkdown('line one  \nline two')).toContain('<br>');
  });
  it('preserves escaped punctuation and decodes entities exactly once', () => {
    const html = renderMarkdown('\\*literal\\* &lt;Title&gt;');
    expect(html).toContain('*literal* &lt;Title&gt;');
    expect(html).not.toContain('&amp;lt;');
  });
  it('retains code whitespace, long fences and a backtick example', () => {
    const html = renderMarkdown('````ts\n  const code = "```";\n\n\n  return code;\n````');
    expect(html).toContain('  const code = &quot;```&quot;;\n\n\n  return code;');
    expect(html).toContain('language-ts');
  });
  it('does not turn source HTML or dangerous links into executable markup', () => {
    expect(renderMarkdown('<img src=x onerror=alert(1)>')).not.toContain('<img');
    expect(renderMarkdown('[bad](javascript:alert(1))')).not.toContain('href="javascript:');
  });
});
