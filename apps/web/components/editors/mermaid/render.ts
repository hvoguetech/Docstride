/**
 * Mermaid rendering shared by the artifact editor/viewer and the ```mermaid blocks in markdown.
 * Mermaid is imported lazily (it is large) and always runs with securityLevel 'strict' — no
 * scripts, no HTML labels, no click handlers — because diagram source can come from agents.
 */
import type { Theme } from '@/lib/editors/types';

let counter = 0;
let lastTheme: Theme | null = null;
let mermaidPromise: Promise<typeof import('mermaid').default> | null = null;

async function getMermaid(theme: Theme) {
  if (!mermaidPromise) mermaidPromise = import('mermaid').then((m) => m.default);
  const mermaid = await mermaidPromise;
  if (lastTheme !== theme) {
    mermaid.initialize({
      startOnLoad: false,
      securityLevel: 'strict',
      theme: theme === 'dark' ? 'dark' : 'default',
      fontFamily: 'ui-sans-serif, system-ui, sans-serif',
    });
    lastTheme = theme;
  }
  return mermaid;
}

export type MermaidResult = { svg: string; error: null } | { svg: null; error: string; line: number | null };

/** Render Mermaid source to SVG. Never throws; parse errors come back with a line number when known. */
export async function renderMermaid(source: string, theme: Theme): Promise<MermaidResult> {
  const src = source.trim();
  if (!src) return { svg: null, error: 'The diagram is empty.', line: null };
  try {
    const mermaid = await getMermaid(theme);
    await mermaid.parse(src);
    const id = `mmd-${Date.now().toString(36)}-${counter++}`;
    const { svg } = await mermaid.render(id, src);
    return { svg, error: null };
  } catch (e: any) {
    // Mermaid leaves an error placeholder element in the body on failure; clean it up.
    if (typeof document !== 'undefined') {
      document.querySelectorAll('[id^="dmmd-"], [id^="mmd-"]').forEach((el) => {
        if (el.parentElement === document.body) el.remove();
      });
    }
    const msg = String(e?.message || e || 'Invalid Mermaid syntax');
    const m = /line (\d+)/i.exec(msg) || (e?.hash?.loc ? [null, String(e.hash.loc.first_line)] : null);
    return { svg: null, error: msg.split('\n').slice(0, 4).join('\n'), line: m ? Number(m[1]) : null };
  }
}
