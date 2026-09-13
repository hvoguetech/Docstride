// Shared structure model for the Types redesign — the single source of truth for turning a Document
// Type's markdown template into a section tree and back, plus the PLAIN-WORD vocabulary that
// replaces the old `<!-- optional, ears, ac, min_items:2 -->` comment syntax on the surface.
//
// parse/serialize MUST stay in lockstep with the server's parse_template_md
// (apps/api/app/services/document_template.py) — the server re-parses on save (authoritative), so
// exact parity keeps the live preview honest.

export interface Section {
  key?: string;
  title: string;
  hint?: string;          // author guidance (the first prose line under a heading)
  required: boolean;
  rules: string[];        // canonical rule tokens: non_empty, ac, ears, measurable, min_items:N, must_contain:X
  children: Section[];
  level?: number;
}

const HEADING = /^\s{0,3}(#{2,6})\s+(.+?)\s*#*\s*$/;
const COMMENT = /<!--([\s\S]*?)-->/g;

function parseRules(text: string): { rules: string[]; optional: boolean; required: boolean } {
  const toks: string[] = [];
  for (const m of text.matchAll(COMMENT)) {
    for (const part of m[1].trim().split(/[,\s]+/)) {
      const p = part.trim().toLowerCase();
      if (p) toks.push(p);
    }
  }
  return {
    optional: toks.includes('optional'),
    required: toks.includes('required'),
    rules: toks.filter((t) => t !== 'optional' && t !== 'required'),
  };
}

const slugify = (t: string) =>
  (t || '').trim().toLowerCase().replace(/[^a-z0-9]+/g, '_').replace(/^_+|_+$/g, '') || 'section';

// Markdown template body → nested section tree (mirror of server parse_template_md).
export function parseStructure(md: string): Section[] {
  const root: Section[] = [];
  const stack: { level: number; node: Section }[] = [];
  let cur: Section | null = null;
  for (const line of (md || '').split('\n')) {
    const hm = line.match(HEADING);
    if (hm) {
      const level = hm[1].length;
      const { rules, optional, required } = parseRules(hm[2]);
      const title = hm[2].replace(COMMENT, '').trim();
      const node: Section = {
        key: slugify(title), title, hint: '',
        required: !(optional && !required), rules, level, children: [],
      };
      while (stack.length && stack[stack.length - 1].level >= level) stack.pop();
      (stack.length ? stack[stack.length - 1].node.children : root).push(node);
      stack.push({ level, node });
      cur = node;
    } else if (cur) {
      const { rules, optional, required } = parseRules(line);
      if (rules.length) cur.rules = Array.from(new Set([...cur.rules, ...rules]));
      if (optional) cur.required = false;
      if (required) cur.required = true;
      const t = line.replace(COMMENT, '').trim();
      if (t && !cur.hint) cur.hint = t;
    }
  }
  return root;
}

// Section tree → markdown template body (mirror of the old treeToMarkdown; the server re-parses it).
export function serializeStructure(nodes: Section[], level = 2): string {
  return nodes
    .map((s) => {
      const ann = [s.required === false ? 'optional' : null, ...(s.rules || [])].filter(Boolean);
      const head = `${'#'.repeat(level)} ${s.title || 'Untitled'}${ann.length ? ` <!-- ${ann.join(', ')} -->` : ''}`;
      const hint = s.hint ? `\n${s.hint}` : '';
      const kids = s.children && s.children.length ? '\n\n' + serializeStructure(s.children, level + 1) : '';
      return `${head}${hint}${kids}`;
    })
    .join('\n\n');
}

// (total, required) across the whole (possibly nested) tree — powers "N sections · M required".
export function countSections(nodes: Section[]): { total: number; required: number } {
  let total = 0;
  let required = 0;
  const walk = (ns: Section[]) => {
    for (const n of ns) {
      total += 1;
      if (n.required !== false) required += 1;
      if (n.children?.length) walk(n.children);
    }
  };
  walk(nodes);
  return { total, required };
}

// ── The rule library, in plain words ────────────────────────────────────────
// `full` is the sentence shown on a check chip in the editor; `short` is the compact tag shown in
// the live document preview. Params (min_items:N) are formatted per-value.

export interface CheckDef { id: string; full: string; short: string; param?: 'int' }

export const RULE_LIBRARY: CheckDef[] = [
  { id: 'non_empty', full: 'Cannot be left empty', short: 'non-empty' },
  { id: 'ac', full: 'Written as acceptance criteria', short: 'AC' },
  { id: 'ears', full: 'Uses EARS requirement syntax', short: 'EARS' },
  { id: 'measurable', full: 'States something measurable', short: 'measurable' },
  { id: 'min_items', full: 'At least N items', short: 'N+ items', param: 'int' },
  { id: 'must_contain:table', full: 'Must contain a table', short: 'table' },
  { id: 'must_contain:code', full: 'Must contain a code block', short: 'code' },
  { id: 'must_contain:link', full: 'Must contain a link', short: 'link' },
  { id: 'must_contain:image', full: 'Must contain an image', short: 'image' },
  { id: 'must_contain:diagram', full: 'Must contain a diagram', short: 'diagram' },
];

// A concrete rule token → its plain-word labels ({full, short}). Handles min_items:N params.
export function ruleLabel(rule: string): { full: string; short: string } {
  const m = rule.match(/^min_items:(\d+)$/);
  if (m) return { full: `At least ${m[1]} items`, short: `${m[1]}+ items` };
  const def = RULE_LIBRARY.find((r) => r.id === rule);
  if (def) return { full: def.full, short: def.short };
  return { full: rule, short: rule };
}

// ── Retrieval bucket (context type), stated in words ─────────────────────────
export interface ContextTypeDef { v: string; noun: string; label: string }
export const CONTEXT_TYPES: ContextTypeDef[] = [
  { v: 'durable_knowledge', noun: 'durable knowledge', label: 'Durable knowledge — specs, design, reference' },
  { v: 'decision', noun: 'an append-only decision record', label: 'Decision record — append-only' },
  { v: 'working_state', noun: 'working state', label: 'Working state — tasks, notes' },
  { v: 'transcript', noun: 'a transcript', label: 'Transcript' },
];

// "Agents read this type as durable knowledge" — the footer sentence in the editor & preview.
export function contextTypeSentence(ct?: string): string {
  const noun = CONTEXT_TYPES.find((c) => c.v === ct)?.noun ?? 'durable knowledge';
  return `Agents read this type as ${noun}`;
}

// ── Shared API shapes ────────────────────────────────────────────────────────
export interface TemplateStructure {
  category_slug: string;
  name: string;
  description?: string;
  context_type?: string;
  is_builtin?: boolean;
  category_id?: string | null;
  body_md: string;
  sections: Section[];
  is_override: boolean;
  scope_used: string;
}

export interface TypeSet {
  slug: string;
  name: string;
  description: string;
  members: string[];
  default_slug: string | null;
  count: number;
  is_active: boolean;
}

export interface TypeSetsResponse {
  active_slug: string;
  sets: TypeSet[];
}
