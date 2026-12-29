/**
 * How pages and the ⌘K palette talk. A page says which issue the palette's actions (assign, status,
 * priority) apply to; the palette says when it created or changed something so the page can refetch.
 */
export type PaletteTarget = { owner: string; repo: string; number: number };

export const ISSUES_CHANGED = 'docstride:issues-changed';
export const NEW_ISSUE = 'docstride:new-issue';

let getTarget: (() => PaletteTarget | null) | null = null;

/** Register what the current page's target is. Returns the clean-up. */
export function setPaletteTarget(fn: () => PaletteTarget | null): () => void {
  getTarget = fn;
  return () => { if (getTarget === fn) getTarget = null; };
}

export const paletteTarget = (): PaletteTarget | null => getTarget?.() ?? null;

export const announceIssuesChanged = () => window.dispatchEvent(new Event(ISSUES_CHANGED));

/** Ask the page to open its New issue sheet. False when no page on screen can. */
export function requestNewIssue(owner: string, repo: string): boolean {
  return !window.dispatchEvent(new CustomEvent(NEW_ISSUE, { detail: { owner, repo }, cancelable: true }));
}

/** Single keys do nothing while you type or while a dialog or menu is open. */
export function isTypingOrBusy(target: EventTarget | null): boolean {
  const el = target as HTMLElement | null;
  return !!el?.closest?.('input, textarea, select, [contenteditable="true"], [role="dialog"], [role="menu"], [role="listbox"]');
}

export const SINGLE_KEYS: Record<string, 'create' | 'assign' | 'status' | 'priority' | 'search'> = {
  c: 'create', a: 'assign', s: 'status', p: 'priority', '/': 'search',
};
