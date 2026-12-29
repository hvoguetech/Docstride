// @vitest-environment jsdom
import { describe, expect, it } from 'vitest';
import { isTypingOrBusy, NEW_ISSUE, paletteTarget, requestNewIssue, setPaletteTarget } from './palette-bridge';

describe('palette bridge', () => {
  it('returns the registered target until the page leaves', () => {
    const off = setPaletteTarget(() => ({ owner: 'a', repo: 'r', number: 3 }));
    expect(paletteTarget()?.number).toBe(3);
    off();
    expect(paletteTarget()).toBeNull();
  });
  it('says whether a page took the new-issue request', () => {
    expect(requestNewIssue('a', 'r')).toBe(false);
    const take = (e: Event) => e.preventDefault();
    window.addEventListener(NEW_ISSUE, take);
    expect(requestNewIssue('a', 'r')).toBe(true);
    window.removeEventListener(NEW_ISSUE, take);
  });
  it('keeps single keys quiet in fields, dialogs and menus', () => {
    document.body.innerHTML = '<input id="i"><div role="dialog"><button id="d"></button></div><div role="menu"><span id="m"></span></div><div id="ok"></div>';
    const busy = (id: string) => isTypingOrBusy(document.getElementById(id));
    expect([busy('i'), busy('d'), busy('m'), busy('ok')]).toEqual([true, true, true, false]);
  });
});
