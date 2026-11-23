// The toolbar buttons of the comment box: what each one does to the text and where it leaves the caret.
import { describe, expect, it } from 'vitest';
import { applyFormat } from './comment-format';

const sel = (r: { value: string; selStart: number; selEnd: number }) => r.value.slice(r.selStart, r.selEnd);

describe('bold / italic / code', () => {
  it('wraps the selection', () => {
    const r = applyFormat('bold', 'make this loud', 5, 9);
    expect(r.value).toBe('make **this** loud');
    expect(sel(r)).toBe('this');
  });
  it('with nothing selected inserts a placeholder and selects it', () => {
    const r = applyFormat('italic', 'a  b', 2, 2);
    expect(r.value).toBe('a _italic text_ b');
    expect(sel(r)).toBe('italic text');
  });
  it('takes the markers off when pressed again (markers outside or inside the selection)', () => {
    expect(applyFormat('bold', 'x **this** y', 4, 8).value).toBe('x this y');
    expect(applyFormat('bold', 'x **this** y', 2, 10).value).toBe('x this y');
  });
  it('uses a fenced block for several lines and backticks for one', () => {
    expect(applyFormat('code', 'one\ntwo', 0, 7).value).toBe('```\none\ntwo\n```');
    expect(applyFormat('code', 'call foo now', 5, 8).value).toBe('call `foo` now');
  });
});

describe('link', () => {
  it('turns the selection into the link text and selects the url', () => {
    const r = applyFormat('link', 'see the guide', 4, 13);
    expect(r.value).toBe('see [the guide](url)');
    expect(sel(r)).toBe('url');
  });
  it('with nothing selected inserts a link and selects its text', () => {
    const r = applyFormat('link', '', 0, 0);
    expect(r.value).toBe('[link text](url)');
    expect(sel(r)).toBe('link text');
  });
});

describe('line prefixes', () => {
  it('quotes every line of the selection', () => {
    const r = applyFormat('quote', 'a\nb\nc', 0, 3);
    expect(r.value).toBe('> a\n> b\nc');
  });
  it('numbers lines one after another and skips blank lines', () => {
    expect(applyFormat('numbered', 'a\n\nb', 0, 4).value).toBe('1. a\n\n2. b');
  });
  it('makes bullets and removes them again', () => {
    const on = applyFormat('bullet', 'a\nb', 0, 3);
    expect(on.value).toBe('- a\n- b');
    expect(applyFormat('bullet', on.value, on.selStart, on.selEnd).value).toBe('a\nb');
  });
  it('only touches the caret line when nothing is selected, and moves the caret with it', () => {
    const r = applyFormat('heading', 'first\nsecond', 8, 8);
    expect(r.value).toBe('first\n### second');
    expect(r.selStart).toBe(12);
    expect(r.selEnd).toBe(12);
  });
  it('works on an empty box', () => {
    expect(applyFormat('quote', '', 0, 0).value).toBe('> ');
  });
  it("leaves out the next line when the selection ends right after a newline", () => {
    expect(applyFormat('bullet', 'a\nb', 0, 2).value).toBe('- a\nb');
  });
});

describe('mention', () => {
  it('inserts @ at the caret, with a space before it after a word', () => {
    expect(applyFormat('mention', 'ping', 4, 4).value).toBe('ping @');
    expect(applyFormat('mention', 'ping ', 5, 5).value).toBe('ping @');
    expect(applyFormat('mention', '', 0, 0).value).toBe('@');
  });
  it('puts the caret right after the @ so the typeahead can start', () => {
    const r = applyFormat('mention', 'hi', 2, 2);
    expect(r.selStart).toBe(r.value.length);
  });
});
