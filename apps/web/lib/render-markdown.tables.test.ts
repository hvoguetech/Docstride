import { describe, it, expect } from 'vitest';
import { renderMarkdown } from './render-markdown';

// These cover the two block types the editor gained (table, task list). The markdown shapes here are
// exactly what tiptap-markdown emits for those nodes, so a break in either direction shows up here.

describe('renderMarkdown tables', () => {
  const table = [
    '| Field | Type | Required |',
    '| --- | --- | --- |',
    '| id | uuid | yes |',
    '| name | string | no |',
  ].join('\n');

  it('renders a GFM table as a real table, not pipe text', () => {
    const html = renderMarkdown(table);
    expect(html).toContain('<table');
    expect(html).toContain('<thead>');
    expect(html).toContain('<th');
    expect(html).toContain('Required');
    expect(html).toContain('<td');
    expect(html).toContain('uuid');
    // no leftover pipes and no paragraph-wrapped rows
    expect(html).not.toContain('| --- |');
    expect(html).not.toMatch(/<p[^>]*>\s*\|/);
  });

  it('keeps every body cell in its own column', () => {
    const html = renderMarkdown(table);
    const rows = html.match(/<tr>/g) ?? [];
    expect(rows).toHaveLength(3);        // header + 2 body rows
    expect((html.match(/<td/g) ?? [])).toHaveLength(6);
  });

  it('still applies inline markdown inside cells', () => {
    const html = renderMarkdown('| a | b |\n| --- | --- |\n| **bold** | `code` |');
    expect(html).toContain('<strong>bold</strong>');
    expect(html).toContain('<code');
  });

  it('honours column alignment', () => {
    const html = renderMarkdown('| l | c | r |\n| :-- | :-: | --: |\n| 1 | 2 | 3 |');
    expect(html).toContain('text-align:left');
    expect(html).toContain('text-align:center');
    expect(html).toContain('text-align:right');
  });

  it('renders a header-only table', () => {
    const html = renderMarkdown('| only |\n| --- |');
    expect(html).toContain('<th');
    expect(html).not.toContain('<tbody>');
  });

  it('leaves a table inside a fenced code block as literal markdown', () => {
    const html = renderMarkdown(['```', '| a | b |', '| --- | --- |', '| 1 | 2 |', '```'].join('\n'));
    expect(html).toContain('<pre');
    expect(html).not.toContain('<table');
    expect(html).toContain('| --- | --- |');
  });

  it('still renders a real table that follows a code fence', () => {
    const html = renderMarkdown(
      ['```', 'code | not a table', '```', '', '| a | b |', '| --- | --- |', '| 1 | 2 |'].join('\n'),
    );
    expect(html).toContain('<pre');
    expect(html).toContain('<table');
  });

  it('keeps an escaped pipe inside a cell', () => {
    const html = renderMarkdown('| expr | note |\n| --- | --- |\n| a \\| b | or |');
    expect(html).toContain('a | b');
    expect((html.match(/<td/g) ?? [])).toHaveLength(2);
  });

  it('does not wrap closing tags in paragraphs', () => {
    const html = renderMarkdown('| a |\n| --- |\n| 1 |');
    expect(html).not.toContain('<p class="my-2 leading-relaxed"></table>');
    expect(html).not.toContain('<p class="my-2 leading-relaxed"></div>');
  });

  it('leaves pipe-looking text that is not a table alone', () => {
    const html = renderMarkdown('| this is not | a table');
    expect(html).not.toContain('<table');
    expect(html).toContain('this is not');
  });
});

describe('renderMarkdown task lists', () => {
  it('renders checkboxes for - [ ] / - [x]', () => {
    const html = renderMarkdown('- [ ] draft the spec\n- [x] gather requirements');
    expect(html).toContain('type="checkbox"');
    expect(html).toContain('disabled');
    expect(html).toContain('checked');
    expect(html).toContain('draft the spec');
    expect(html).not.toContain('[ ]');
    expect(html).not.toContain('[x]');
  });

  it('wraps task items in a list', () => {
    const html = renderMarkdown('- [ ] one\n- [ ] two');
    expect(html).toContain('<ul');
    expect((html.match(/<li/g) ?? [])).toHaveLength(2);
  });

  it('leaves plain bullets as bullets', () => {
    const html = renderMarkdown('- plain item');
    expect(html).toContain('list-disc');
    expect(html).not.toContain('type="checkbox"');
  });
});

describe('renderMarkdown fenced code is verbatim', () => {
  const fence = (body: string[]) => ['```', ...body, '```'].join('\n');

  it('leaves a checklist inside a fence as literal text', () => {
    const html = renderMarkdown(fence(['- [ ] first', '- [x] second']));
    expect(html).toContain('<pre');
    expect(html).not.toContain('type="checkbox"');
    expect(html).toContain('- [ ] first');
  });

  it('leaves headings, callouts and bullets inside a fence alone', () => {
    const html = renderMarkdown(fence(['# not a heading', '> [!NOTE] not a callout', '- not a bullet']));
    expect(html).not.toContain('<h1');
    expect(html).not.toContain('doc-callout');
    expect(html).not.toContain('<li');
    expect(html).toContain('# not a heading');
  });

  it('does not leave the fence placeholder behind', () => {
    const html = renderMarkdown(['before', '', fence(['x']), '', 'after'].join('\n'));
    expect(html).not.toContain('data-md-fence');
    expect(html).toContain('<pre');
    expect(html).toContain('before');
    expect(html).toContain('after');
  });
});

describe('renderMarkdown spec-item reflow', () => {
  it('does not shred a requirements table into a header with no body', () => {
    const html = renderMarkdown(
      ['| ID | Requirement |', '| --- | --- |', '| **FR-1** | Log in |', '| **FR-2** | Log out |'].join('\n'),
    );
    expect((html.match(/<tr>/g) ?? [])).toHaveLength(3);
    expect(html).toContain('Log in');
    expect(html).toContain('Log out');
  });

  it('still reflows run-together spec items in prose', () => {
    // FR-2 gets broken onto its own line rather than running on after FR-1.
    const html = renderMarkdown('**FR-1** Log in **FR-2** Log out');
    expect(html).toMatch(/Log in\s*\n\s*<strong id="fr-2"/);
  });
});
