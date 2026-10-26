'use client';

/**
 * Visual blocks inside a Markdown file's preview — the app's visual editors rendered in place:
 *   mermaid    ```mermaid (or ```mmd)                 → the diagram
 *   datamodel  ```prisma / ```datamodel               → the ER diagram (Data model editor's viewer)
 *   mockup     ```mockup, or ```html holding a whole page → the sandboxed mockup
 *   excalidraw ```excalidraw, or ```json of a drawing → the drawing
 * An unlabelled fence is recognised by what it starts with. Blocks pasted without a fence (a Prisma
 * schema, a diagram starting with `flowchart LR`, a whole HTML page) are fenced for the preview by
 * `fenceBareVisuals` — the file itself is never changed.
 */

import { useMemo, useState, type ComponentType } from 'react';
import { Code2 } from 'lucide-react';
import { getEditor } from '@/lib/editors/registry';
import type { VisualKind } from '@/lib/editors/types';
import { useThemeMode } from './use-theme-mode';
import { MermaidBlock } from './mermaid/mermaid-block';

// First line of a Mermaid diagram (keyword alone, or flowchart/graph + direction, or pie + options).
const MERMAID_HEAD =
  /^(?:(?:flowchart|graph)(?:\s+(?:TB|TD|BT|RL|LR))?|sequenceDiagram|classDiagram(?:-v2)?|stateDiagram(?:-v2)?|erDiagram|journey|gantt|pie(?:\s+(?:showData|title\b.*))?|quadrantChart|requirementDiagram|gitGraph|mindmap|timeline|sankey-beta|xychart-beta|block-beta|packet-beta|architecture-beta|kanban|C4Context|C4Container|C4Component|C4Dynamic|C4Deployment)\s*$/;
// First line of a Prisma block.
const PRISMA_HEAD = /^\s*(?:model|enum|type|view|datasource|generator)\s+\w+\s*\{\s*$/;
// A whole HTML page.
const HTML_DOC = /^\s*<(?:!doctype\s+html|html)[\s>]/i;

const firstLine = (code: string) =>
  code.split('\n').find((l) => l.trim() && !/^\s*(?:\/\/|%%)/.test(l))?.trim() ?? '';

function isExcalidraw(code: string): boolean {
  if (!code.trimStart().startsWith('{')) return false;
  try {
    const o = JSON.parse(code);
    return !!o && typeof o === 'object' && (o.type === 'excalidraw' || Array.isArray(o.elements));
  } catch {
    return false;
  }
}

/** Which visual editor (if any) a fenced block belongs to, from its language and its text. */
export function visualKindOf(lang: string, code: string): VisualKind | null {
  const l = lang.toLowerCase();
  if (l === 'mermaid' || l === 'mmd') return 'mermaid';
  if (l === 'prisma' || l === 'datamodel' || l === 'data-model') return 'datamodel';
  if (l === 'mockup') return 'mockup';
  if (l === 'excalidraw') return 'excalidraw';
  if (l === 'html' || l === 'htm') return HTML_DOC.test(code) ? 'mockup' : null;
  if (l === 'json') return isExcalidraw(code) ? 'excalidraw' : null;
  if (l) return null;
  const head = firstLine(code);
  if (MERMAID_HEAD.test(head)) return 'mermaid';
  if (PRISMA_HEAD.test(head)) return 'datamodel';
  if (HTML_DOC.test(code)) return 'mockup';
  if (isExcalidraw(code)) return 'excalidraw';
  return null;
}

/** Fence visual blocks pasted without a fence, so the preview can draw them. Text only. */
export function fenceBareVisuals(md: string): string {
  const lines = md.split('\n');
  const out: string[] = [];
  let fence: string | null = null;
  const braces = (s: string) => (s.match(/\{/g)?.length ?? 0) - (s.match(/\}/g)?.length ?? 0);
  for (let i = 0; i < lines.length; i++) {
    const line = lines[i];
    const f = line.match(/^\s{0,3}(`{3,}|~{3,})(.*)$/);
    if (fence) {
      out.push(line);
      if (f && f[1][0] === fence[0] && f[1].length >= fence.length && !f[2].trim()) fence = null;
      continue;
    }
    if (f) {
      fence = f[1];
      out.push(line);
      continue;
    }
    const startsParagraph = i === 0 || !lines[i - 1].trim();

    // A Prisma schema: one or more model / enum / … blocks, with blank lines or // comments between.
    if (PRISMA_HEAD.test(line)) {
      const block: string[] = [];
      let j = i;
      while (j < lines.length && PRISMA_HEAD.test(lines[j])) {
        let depth = 0;
        do {
          block.push(lines[j]);
          depth += braces(lines[j]);
          j++;
        } while (j < lines.length && depth > 0);
        let k = j;
        while (k < lines.length && (!lines[k].trim() || /^\s*\/\//.test(lines[k]))) k++;
        if (k < lines.length && PRISMA_HEAD.test(lines[k])) {
          block.push(...lines.slice(j, k));
          j = k;
        } else break;
      }
      out.push('````prisma', ...block, '````');
      i = j - 1;
      continue;
    }

    // A Mermaid diagram: its keyword line starts a paragraph; it runs to the next blank line.
    if (startsParagraph && MERMAID_HEAD.test(line.trim())) {
      let j = i;
      while (j < lines.length && lines[j].trim()) j++;
      out.push('````mermaid', ...lines.slice(i, j), '````');
      i = j - 1;
      continue;
    }

    // A whole HTML page (a mockup): up to </html>.
    if (HTML_DOC.test(line)) {
      let j = i;
      while (j < lines.length && !/<\/html>/i.test(lines[j])) j++;
      j = Math.min(j + 1, lines.length);
      out.push('````html', ...lines.slice(i, j), '````');
      i = j - 1;
      continue;
    }

    out.push(line);
  }
  return out.join('\n');
}

/** A visual block in the preview: the editor's viewer, with a Source toggle. */
export function VisualBlock({ kind, code }: { kind: VisualKind; code: string }) {
  const theme = useThemeMode();
  const [showSource, setShowSource] = useState(false);
  const def = getEditor(kind);
  const value = useMemo(
    () => (kind === 'datamodel' ? { source: code, layout: {} } : kind === 'mockup' ? { html: code } : def.fromUpload(code)),
    [kind, code, def],
  );
  if (kind === 'mermaid') return <MermaidBlock source={code} />;
  const Viewer = def.Viewer as ComponentType<any>;
  const Icon = def.icon;
  return (
    <div className="not-prose my-3 overflow-hidden rounded-md border bg-card">
      <div className="flex items-center gap-2 border-b px-3 py-1.5 text-[11px] text-muted-foreground">
        <Icon className="h-3.5 w-3.5" /> {def.label}
        <div className="flex-1" />
        <button type="button" className="inline-flex items-center gap-1 hover:text-foreground" onClick={() => setShowSource((v) => !v)}>
          <Code2 className="h-3.5 w-3.5" /> {showSource ? 'Preview' : 'Source'}
        </button>
      </div>
      {showSource ? (
        <pre className="m-0 overflow-auto whitespace-pre p-3 font-mono text-xs">{code}</pre>
      ) : (
        // The wheel scrolls the page, not the diagram (Ctrl/⌘ + wheel still zooms; drag still pans).
        <div onWheelCapture={(e) => { if (!e.ctrlKey && !e.metaKey) e.stopPropagation(); }}>
          <Viewer value={value} theme={theme} />
        </div>
      )}
    </div>
  );
}
