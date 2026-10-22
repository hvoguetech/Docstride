/**
 * Render ```mermaid blocks inside HTML produced from markdown strings (the spec page's read view,
 * edit preview and revision viewer), after it has been put in the DOM.
 *
 * The original <pre> stays in the DOM (hidden) and the diagram goes into a shadow root next to it,
 * so the container's light-DOM text is unchanged — doc annotations are anchored by text offsets and
 * must not shift because a diagram was drawn. Mermaid itself is only loaded when a block exists.
 */
import type { Theme } from '@/lib/editors/types';

export const MERMAID_PRE_SELECTOR = 'pre[data-lang="mermaid"]';
const HOST_ATTR = 'data-mermaid-host';
const DONE_ATTR = 'data-mermaid-done';
/** Blocks in `container` that have not been drawn yet. */
export const pendingMermaidBlocks = (container: HTMLElement) =>
  Array.from(container.querySelectorAll<HTMLPreElement>(`${MERMAID_PRE_SELECTOR}:not([${DONE_ATTR}])`));

const SHADOW_CSS = `
  :host { display: block; margin: 1rem 0; }
  .box { border: 1px solid var(--mm-border); border-radius: 8px; padding: 12px; overflow-x: auto; background: var(--mm-bg); }
  .bar { font: 11px ui-sans-serif, system-ui, sans-serif; color: var(--mm-muted); margin-bottom: 8px; display: flex; gap: 8px; }
  .bar button { all: unset; cursor: pointer; margin-left: auto; text-decoration: underline; }
  .bar button:focus-visible { outline: 2px solid var(--mm-muted); outline-offset: 2px; }
  svg { max-width: 100%; height: auto; display: block; margin: 0 auto; }
  pre { margin: 0; font: 12px ui-monospace, SFMono-Regular, Menlo, monospace; white-space: pre; }
`;

/** Draw every not-yet-drawn mermaid block in `container`. Returns a cleanup that restores the DOM. */
export function hydrateMermaid(container: HTMLElement | null, theme: Theme): () => void {
  if (!container) return () => {};
  const blocks = pendingMermaidBlocks(container);
  if (!blocks.length) return () => {};
  let cancelled = false;
  const hosts: HTMLElement[] = [];

  for (const pre of blocks) {
    const source = (pre.textContent || '').trim();
    pre.setAttribute(DONE_ATTR, '');
    if (!source) continue;
    const host = document.createElement('div');
    host.setAttribute(HOST_ATTR, '');
    host.contentEditable = 'false';
    pre.after(host);
    hosts.push(host);
    const root = host.attachShadow({ mode: 'open' });
    const dark = theme === 'dark';
    root.innerHTML = `<style>${SHADOW_CSS}</style><div class="box" style="--mm-border:${dark ? '#2a2a33' : '#e4e4e7'};--mm-bg:${dark ? '#0f0f14' : '#ffffff'};--mm-muted:${dark ? '#a1a1aa' : '#71717a'}"><div class="bar">Mermaid diagram<button type="button">Source</button></div><div class="body">Rendering…</div></div>`;
    const body = root.querySelector('.body') as HTMLElement;
    const toggle = root.querySelector('button') as HTMLButtonElement;
    let svg = '';
    let showingSource = false;
    const showSource = () => { body.replaceChildren(Object.assign(document.createElement('pre'), { textContent: source })); };
    toggle.addEventListener('click', () => {
      showingSource = !showingSource;
      toggle.textContent = showingSource ? 'Diagram' : 'Source';
      if (showingSource || !svg) showSource(); else body.innerHTML = svg;
    });
    pre.style.display = 'none';

    import('./render').then(({ renderMermaid }) => renderMermaid(source, theme)).then((res) => {
      if (cancelled) return;
      if (res.error === null) {
        svg = res.svg;
        if (!showingSource) body.innerHTML = svg; // SVG from mermaid in securityLevel 'strict'
      } else {
        // Invalid diagram: fall back to the original code block, plus the parser message.
        host.remove();
        pre.style.display = '';
        pre.title = `Mermaid: ${res.error}`;
      }
    }).catch(() => {
      if (cancelled) return;
      host.remove();
      pre.style.display = '';
    });
  }

  return () => {
    cancelled = true;
    for (const h of hosts) h.remove();
    for (const pre of blocks) { pre.style.display = ''; pre.removeAttribute(DONE_ATTR); }
  };
}
