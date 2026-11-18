// @vitest-environment jsdom
// Tying a comment to a line: picking the block under the pointer, and painting the highlight even when
// bold/links split the commented text.
import { describe, expect, it } from 'vitest';
import { blockText, boxAnchorFor, commentableBlock, markAcrossTags } from './comment-anchor';
import { renderMarkdown } from '@/lib/render-markdown';

const OPEN = '<mark data-thread="t">';

describe('markAcrossTags', () => {
  it('wraps each piece of text when the match crosses inline tags', () => {
    const html = '<p><strong>Documents</strong> like this one — specs</p>';
    expect(markAcrossTags(html, 'Documents like this one — specs', OPEN))
      .toBe('<p><strong><mark data-thread="t">Documents</mark></strong><mark data-thread="t"> like this one — specs</mark></p>');
  });
  it('matches through entities and collapses whitespace', () => {
    const html = '<p>Fish &amp; <em>chips</em>\nand   peas</p>';
    const out = markAcrossTags(html, 'Fish & chips and peas', OPEN)!;
    expect(out).toContain('<mark data-thread="t">Fish &amp; </mark>');
    expect(out).toContain('<em><mark data-thread="t">chips</mark></em>');
    expect(out.replace(/<\/?mark[^>]*>/g, '')).toBe(html);   // marks only added, nothing lost
  });
  it('highlights only the matched part of a run', () => {
    expect(markAcrossTags('<p>alpha beta gamma</p>', 'beta', OPEN)).toBe('<p>alpha <mark data-thread="t">beta</mark> gamma</p>');
  });
  it('never matches text inside a tag', () => {
    expect(markAcrossTags('<p class="my-2 leading-relaxed">hello</p>', 'leading', OPEN)).toBeNull();
  });
  it('returns null when the text is not there, or empty', () => {
    expect(markAcrossTags('<p>hello</p>', 'goodbye', OPEN)).toBeNull();
    expect(markAcrossTags('<p>hello</p>', '   ', OPEN)).toBeNull();
  });
});

const root = (md: string) => {
  const el = document.createElement('div');
  el.innerHTML = `<div>${renderMarkdown(md)}</div>`;   // root > one wrapper per chunk > blocks, like the page
  document.body.appendChild(el);
  return el;
};

describe('blocks', () => {
  it('a list item is a block, and its text leaves out a nested list', () => {
    const r = root('- parent **bold** text\n  - child item\n');
    const li = r.querySelector('li')!;
    expect(blockText(li)).toBe('parent bold text');
    expect(commentableBlock(li.querySelector('strong'), r)).toBe(li);
    expect(blockText(commentableBlock(r.querySelector('li li'), r)!)).toBe('child item');
  });
  it('a paragraph inside a loose list item counts as the item', () => {
    const r = root('- one\n\n- two\n');
    const li = r.querySelector('li')!;
    expect(commentableBlock(li.querySelector('p'), r)).toBe(li);
  });
  it('headings, paragraphs and code blocks are blocks; tables and diagrams are not', () => {
    const r = root('# Title\n\nSome text\n\n```js\nlet x = 1;\n```\n\n| a | b |\n|---|---|\n| 1 | 2 |\n\n```mermaid\ngraph TD; A-->B;\n```\n');
    expect(commentableBlock(r.querySelector('h1'), r)?.tagName).toBe('H1');
    expect(commentableBlock(r.querySelector('p'), r)?.tagName).toBe('P');
    expect(commentableBlock(r.querySelector('pre code'), r)?.tagName).toBe('PRE');
    expect(commentableBlock(r.querySelector('td'), r)).toBeNull();
    expect(commentableBlock(r.querySelector('.doc-mermaid pre'), r)).toBeNull();
  });
  it('ignores things outside the root and blocks with almost no text', () => {
    const r = root('x\n\nreal text\n');
    expect(commentableBlock(document.body, r)).toBeNull();
    expect(commentableBlock(r.querySelector('p'), r)).toBeNull();   // "x" is one character
  });
  it('a box goes straight after the block; for a table cell, after the whole table', () => {
    const r = root('Some text\n\n| a | b |\n|---|---|\n| 1 | 2 |\n');
    expect(boxAnchorFor(r.querySelector('p'), r)).toBe(r.querySelector('p'));
    const anchor = boxAnchorFor(r.querySelector('td'), r)!;
    expect(anchor.contains(r.querySelector('table'))).toBe(true);
    expect(anchor.parentElement?.parentElement).toBe(r);
  });
});
