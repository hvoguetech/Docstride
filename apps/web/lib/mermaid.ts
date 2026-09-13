/**
 * Mermaid rendering — one framework-agnostic helper shared by every surface that shows a diagram:
 * the block editor's node view, the read/preview surface's hydration pass, and the popup editor's
 * live preview. Keeping the `mermaid.render` call in ONE place means theme handling, the security
 * posture, and error shaping stay identical wherever a ```mermaid fence is drawn.
 *
 * Why a ```mermaid code fence (not a bespoke block): it IS the markup — a fenced code block round-trips
 * through tiptap-markdown untouched, so what a person (or an agent) writes is portable markdown. The
 * renderer just upgrades that fence to a picture. See `lib/render-markdown.ts` (read surface) and
 * `components/documents/editor/mermaid-extension.tsx` (editor).
 *
 * The library itself is loaded LAZILY (dynamic import) the first time a diagram is actually rendered,
 * so it never weighs down the editor/doc bundle for documents that have none. `mermaid` is a direct
 * dependency of this app (it also ships transitively inside streamdown) — pinned so a streamdown bump
 * can't move it out from under us.
 */

// eslint-disable-next-line @typescript-eslint/no-explicit-any
type MermaidApi = any;

let mermaidPromise: Promise<MermaidApi> | null = null;
let renderSeq = 0;

// `securityLevel: 'strict'` is the important bit: spec content can be authored by agents, so the SVG
// mermaid produces is sanitised (DOMPurify), interaction/click handlers are disabled and raw HTML
// labels are off. We never enable `htmlLabels` or `securityLevel: 'loose'`.
function getMermaid(): Promise<MermaidApi> {
  if (!mermaidPromise) {
    mermaidPromise = import('mermaid').then((m) => {
      const mermaid = m.default;
      mermaid.initialize({ startOnLoad: false, securityLevel: 'strict' });
      return mermaid;
    });
  }
  return mermaidPromise;
}

export type MermaidResult = { ok: true; svg: string } | { ok: false; error: string };

/**
 * Render mermaid source to an SVG string (or a cleaned-up error). Never throws — a syntax error is a
 * normal state for a diagram someone is mid-editing, so it's returned, not raised.
 */
export async function renderMermaid(source: string, opts: { dark?: boolean } = {}): Promise<MermaidResult> {
  const text = (source || '').trim();
  if (!text) return { ok: false, error: 'Empty diagram' };
  try {
    const mermaid = await getMermaid();
    // Theme is a global init option in mermaid; set it per render so a light→dark toggle recolours
    // existing diagrams. init is cheap and idempotent.
    mermaid.initialize({ startOnLoad: false, securityLevel: 'strict', theme: opts.dark ? 'dark' : 'default' });
    // A fresh id each call — mermaid injects a temporary measuring node keyed by id, and a collision
    // throws. `mermaid.parse` first so a syntax error surfaces as our message, not a half-rendered SVG.
    await mermaid.parse(text);
    const { svg } = await mermaid.render(`mmd-${Date.now()}-${renderSeq++}`, text);
    return { ok: true, svg };
  } catch (e) {
    const raw = e instanceof Error ? e.message : String(e);
    // mermaid error messages can be multi-line with an ascii-art pointer; keep the first meaningful line.
    const error = raw.split('\n').map((l) => l.trim()).filter(Boolean)[0] || 'Could not render this diagram';
    return { ok: false, error };
  }
}

/** Is the document currently in dark mode? next-themes toggles the `.dark` class on <html>. */
export function isDarkMode(): boolean {
  return typeof document !== 'undefined' && document.documentElement.classList.contains('dark');
}

// ── starter templates ─────────────────────────────────────────────────────────
// The SDLC-relevant diagram kinds a spec/PRD author reaches for. The default (inserted when you pick
// "Diagram" from the / or + menu) is a small system-shape flowchart — nodes, a datastore and a queue —
// because that's the most common thing an architecture/spec doc needs.

export interface MermaidTemplate { id: string; label: string; source: string }

export const MERMAID_TEMPLATES: MermaidTemplate[] = [
  {
    id: 'flowchart',
    label: 'Flowchart / architecture',
    source: `flowchart LR
  User([User]) --> API[API service]
  API --> DB[(Database)]
  API --> Queue[[Job queue]]
  Queue --> Worker[Worker]`,
  },
  {
    id: 'sequence',
    label: 'Sequence',
    source: `sequenceDiagram
  actor User
  participant API
  participant Worker
  User->>API: Submit request
  API->>Worker: Enqueue job
  Worker-->>API: Result
  API-->>User: Response`,
  },
  {
    id: 'state',
    label: 'State machine',
    source: `stateDiagram-v2
  [*] --> Draft
  Draft --> InReview: request review
  InReview --> Approved: approve
  InReview --> Draft: request changes
  Approved --> [*]`,
  },
  {
    id: 'class',
    label: 'Class / data model',
    source: `classDiagram
  class Document {
    +string id
    +string title
    +publish()
  }
  class Revision {
    +int number
    +string content
  }
  Document "1" --> "many" Revision`,
  },
  {
    id: 'er',
    label: 'Entity relationship',
    source: `erDiagram
  DOCUMENT ||--o{ REVISION : has
  DOCUMENT ||--o{ COMMENT : has
  USER ||--o{ COMMENT : writes
  DOCUMENT {
    string id
    string title
  }`,
  },
  {
    id: 'gantt',
    label: 'Timeline (Gantt)',
    source: `gantt
  title Release plan
  dateFormat YYYY-MM-DD
  section Build
  Spec            :done,    s1, 2026-01-01, 5d
  Implementation  :active,  s2, after s1, 10d
  section Ship
  Review & QA     :         s3, after s2, 4d`,
  },
  {
    id: 'journey',
    label: 'User journey',
    source: `journey
  title Author a spec
  section Draft
    Open document: 4: Author
    Write requirements: 3: Author
  section Review
    Request review: 4: Author
    Approve: 5: Reviewer`,
  },
];

export const DEFAULT_MERMAID_SOURCE = MERMAID_TEMPLATES[0].source;

export const MERMAID_DOCS_URL = 'https://mermaid.js.org/intro/';
