// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';
import { Editor } from '@tiptap/react';
import StarterKit from '@tiptap/starter-kit';
import { Markdown } from 'tiptap-markdown';
import { Callout, DocImage, Link, RawAngleBrackets } from './extensions';
import { TABLE_EXTENSIONS, TASK_EXTENSIONS } from './table-extensions';
import { Mermaid } from './mermaid-extension';
import { visualBlockExtensions } from './visual-block-extension';
import { renderMarkdown } from '@/lib/render-markdown';

// The Mermaid node's fidelity lives entirely in its markdown serialize/parse (a ```mermaid fence),
// not in the rendered picture — so stub the diagram component (which lazy-loads the heavy `mermaid`
// lib on mount) and exercise the real serialize/parse below.
vi.mock('../mermaid-diagram', () => ({ MermaidDiagram: () => null, useIsDark: () => false }));
// Same for visual blocks: fidelity is the fence serialize/parse, so skip the (lazy, heavy) viewers.
vi.mock('../visual-block-view', () => ({ VisualBlockView: () => null }));

const editors: Editor[] = [];
async function open(content: string) {
  const editor = new Editor({
    extensions: [StarterKit, Markdown.configure({ html: false, linkify: true, breaks: false }),
      RawAngleBrackets, Callout, Link, DocImage, Mermaid, ...visualBlockExtensions(() => {}), ...TABLE_EXTENSIONS, ...TASK_EXTENSIONS], content,
  });
  editors.push(editor);
  await new Promise(resolve => setTimeout(resolve, 0)); // TipTap's onCreate installs serializers.
  return editor;
}
afterEach(() => editors.splice(0).forEach(e => e.destroy()));

describe('editor → saved Markdown → reopened editor', () => {
  it('preserves all basic block and inline types across repeated saves', async () => {
    const source = '# Heading\n\n## Two\n\n### Three\n\n#### Four\n\n**bold** *italic* ~~strike~~ `inline` <Title> [link](https://example.com)\n\n- bullet\n  - nested\n\n4. fourth\n5. fifth\n\n- [x] done\n- [ ] todo\n\n> quotation\n\n> [!TIP]\n> Useful note\n\n---\n\n![mark](/brand-mark.svg)';
    const original = await open(source);
    const saved = original.storage.markdown.getMarkdown();
    const reopened = await open(saved);
    expect(reopened.getJSON()).toEqual(original.getJSON());
    expect(reopened.storage.markdown.getMarkdown()).toBe(saved);
    const preview = renderMarkdown(saved);
    expect(preview).toContain('<h4');
    expect(preview).toContain('<s>strike</s>');
    expect(preview).toContain('data-callout="tip"');
    expect(preview).not.toContain('&amp;lt;');
  });
  it('preserves table alignment, escaped pipes and hard breaks without literal tags', async () => {
    const original = await open('| Field | Notes |\n| :--- | ---: |\n| a \\| b | line one<br>line two |');
    expect(original.getHTML()).toContain('text-align: right');
    const saved = original.storage.markdown.getMarkdown();
    expect(saved).toContain('<br>');
    expect(saved).toContain('---:');
    const reopened = await open(saved);
    expect(reopened.getJSON()).toEqual(original.getJSON());
    expect(renderMarkdown(saved)).not.toContain('&lt;br');
    expect(renderMarkdown(saved)).toContain('line one<br>');
  });
  it('preserves code containing triple backticks and significant blank lines', async () => {
    const original = await open('````ts\n  const example = "```";\n\n\n  return example;\n````');
    const saved = original.storage.markdown.getMarkdown();
    expect(saved).toContain('````ts');
    expect(saved).toContain('\n\n\n');
    const reopened = await open(saved);
    expect(reopened.getJSON()).toEqual(original.getJSON());
  });
  it('round-trips a ```mermaid diagram as its own node (not a code block)', async () => {
    const original = await open('# Flow\n\n```mermaid\ngraph TD\n  A[Cart] --> B[Checkout]\n```\n\n## After');
    // The fence became a Mermaid node carrying the source — NOT StarterKit's codeBlock.
    const json = JSON.stringify(original.getJSON());
    expect(json).toContain('"type":"mermaid"');
    expect(json).not.toContain('"type":"codeBlock"');
    expect(original.getJSON()).toMatchObject({
      content: expect.arrayContaining([
        { type: 'mermaid', attrs: { source: expect.stringContaining('A[Cart] --> B[Checkout]') } },
      ]),
    });
    // …and it serializes back to a ```mermaid fence, so an agent reading the doc sees portable markdown.
    const saved = original.storage.markdown.getMarkdown();
    expect(saved).toContain('```mermaid');
    expect(saved).toContain('graph TD\n  A[Cart] --> B[Checkout]');
    expect(saved).toContain('## After');   // content after the diagram survives
    const reopened = await open(saved);
    expect(reopened.getJSON()).toEqual(original.getJSON());
    expect(reopened.storage.markdown.getMarkdown()).toBe(saved);
  });
  it('round-trips data model, mockup and drawing blocks as their own nodes', async () => {
    const prisma = 'model User {\n  id    String @id\n  posts Post[]\n}';
    const html = '<!doctype html>\n<p>Hi ```not a fence``` there</p>';   // contains ``` → needs a longer fence
    const drawing = '{"elements":[{"id":"a","type":"rectangle","x":0,"y":0}]}';
    const source = `# Design\n\n\`\`\`datamodel\n${prisma}\n\`\`\`\n\n\`\`\`\`mockup\n${html}\n\`\`\`\`\n\n\`\`\`excalidraw\n${drawing}\n\`\`\`\n\n## After`;
    const original = await open(source);
    const json = JSON.stringify(original.getJSON());
    expect(json).toContain('"type":"visual_datamodel"');
    expect(json).toContain('"type":"visual_mockup"');
    expect(json).toContain('"type":"visual_excalidraw"');
    expect(json).not.toContain('"type":"codeBlock"');
    expect(original.getJSON()).toMatchObject({
      content: expect.arrayContaining([
        { type: 'visual_datamodel', attrs: { source: prisma } },
        { type: 'visual_mockup', attrs: { source: html } },
        { type: 'visual_excalidraw', attrs: { source: drawing } },
      ]),
    });
    const saved = original.storage.markdown.getMarkdown();
    expect(saved).toContain('```datamodel\n' + prisma + '\n```');
    expect(saved).toContain('````mockup\n' + html + '\n````');
    expect(saved).toContain('```excalidraw\n' + drawing + '\n```');
    expect(saved).toContain('## After');
    const reopened = await open(saved);
    expect(reopened.getJSON()).toEqual(original.getJSON());
    expect(reopened.storage.markdown.getMarkdown()).toBe(saved);
    // The read view gets placeholders the hydration hook upgrades to the viewers.
    const preview = renderMarkdown(saved);
    expect(preview).toContain('data-visual-block="datamodel"');
    expect(preview).toContain('data-visual-block="mockup"');
    expect(preview).toContain('data-visual-block="excalidraw"');
  });
  it('leaves an ordinary ```html code sample as a code block', async () => {
    const original = await open('```html\n<p>sample</p>\n```');
    expect(JSON.stringify(original.getJSON())).toContain('"type":"codeBlock"');
  });
});
