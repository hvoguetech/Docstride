import { describe, it, expect } from 'vitest';
import { renderMarkdown } from './render-markdown';

describe('renderMarkdown — mermaid fences', () => {
  it('wraps a ```mermaid fence in a hydration placeholder with the source preserved as a <pre> fallback', () => {
    const md = ['# Title', '', '```mermaid', 'flowchart LR', '  A --> B', '```', '', 'After.'].join('\n');
    const html = renderMarkdown(md);
    // The placeholder the read surface hydrates:
    // The placeholder also carries the block's kind / hash / label, so it can be commented on as a whole.
    expect(html).toMatch(/<div class="doc-mermaid" data-mermaid data-block-kind="mermaid" data-block-hash="[0-9a-f]{8}" data-block-label="[^"]*">/);
    // …keeps the source as a <pre><code> fallback (degrades to code if JS never runs):
    expect(html).toContain('flowchart LR');
    expect(html).toContain('A --&gt; B'); // escaped inside the code fallback
    // Surrounding markdown still renders normally.
    expect(html).toContain('<h1');
    expect(html).toContain('After.');
  });

  it('leaves non-mermaid code fences as ordinary code blocks', () => {
    const md = ['```js', 'const a = 1 < 2;', '```'].join('\n');
    const html = renderMarkdown(md);
    expect(html).not.toContain('data-mermaid');
    expect(html).toContain('<pre');
    expect(html).toContain('const a = 1 &lt; 2;');
  });

  it('does not treat a fence merely containing the word mermaid as a diagram', () => {
    const md = ['```text', 'we use mermaid here', '```'].join('\n');
    const html = renderMarkdown(md);
    expect(html).not.toContain('data-mermaid');
  });
});
