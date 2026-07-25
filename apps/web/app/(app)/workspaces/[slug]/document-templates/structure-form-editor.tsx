'use client';

import { useMemo, useState } from 'react';
import { Button } from '@/components/ui/button';
import { Badge } from '@/components/ui/badge';
import { Plus, Trash2, ChevronUp, ChevronDown, ChevronRight, ChevronLeft } from 'lucide-react';

// Form-based editor for a Document Type's nested structure + per-node rules (atlas #409).
// Edits a tree and serializes to the same markdown the server parses (parse_template_md), so no
// backend change — it's an alternative to typing `## heading <!-- rules -->` by hand.

export interface FNode {
  title: string;
  required: boolean;
  rules: string[];
  hint?: string;
  children: FNode[];
}

// The fixed rule vocabulary the linter understands (mirrors doc_rules). Params handled inline.
const RULE_OPTIONS = [
  'non_empty', 'ac', 'ears', 'measurable', 'min_items',
  'must_contain:table', 'must_contain:code', 'must_contain:link', 'must_contain:image', 'must_contain:diagram',
];

const HEADING = /^\s{0,3}(#{2,6})\s+(.+?)\s*#*\s*$/;
const COMMENT = /<!--([\s\S]*?)-->/g;

function parseMd(md: string): FNode[] {
  const root: FNode[] = [];
  const stack: { level: number; node: FNode }[] = [];
  let cur: FNode | null = null;
  const parseRules = (t: string) => {
    const toks: string[] = [];
    for (const m of t.matchAll(COMMENT)) for (const p of m[1].trim().split(/[,\s]+/)) { const x = p.trim().toLowerCase(); if (x) toks.push(x); }
    return { optional: toks.includes('optional'), required: toks.includes('required'), rules: toks.filter((x) => x !== 'optional' && x !== 'required') };
  };
  for (const line of (md || '').split('\n')) {
    const hm = line.match(HEADING);
    if (hm) {
      const level = hm[1].length;
      const { rules, optional, required } = parseRules(hm[2]);
      const node: FNode = { title: hm[2].replace(COMMENT, '').trim(), required: !(optional && !required), rules, hint: '', children: [] };
      while (stack.length && stack[stack.length - 1].level >= level) stack.pop();
      (stack.length ? stack[stack.length - 1].node.children : root).push(node);
      stack.push({ level, node });
      cur = node;
    } else if (cur) {
      const t = line.replace(COMMENT, '').trim();
      if (t && !cur.hint) cur.hint = t;
    }
  }
  return root;
}

export function treeToMarkdown(nodes: FNode[], level = 2): string {
  return nodes
    .map((s) => {
      const ann = [s.required === false ? 'optional' : null, ...(s.rules || [])].filter(Boolean);
      const head = `${'#'.repeat(level)} ${s.title || 'Untitled'}${ann.length ? ` <!-- ${ann.join(', ')} -->` : ''}`;
      const hint = s.hint ? `\n${s.hint}` : '';
      const kids = s.children && s.children.length ? '\n\n' + treeToMarkdown(s.children, level + 1) : '';
      return `${head}${hint}${kids}`;
    })
    .join('\n\n');
}

// Immutable tree ops by path (array of child indices).
function at(nodes: FNode[], path: number[]): FNode {
  let n: any = { children: nodes };
  for (const i of path) n = n.children[i];
  return n;
}
function siblings(nodes: FNode[], path: number[]): FNode[] {
  return path.length <= 1 ? nodes : at(nodes, path.slice(0, -1)).children;
}
function clone(nodes: FNode[]): FNode[] {
  return JSON.parse(JSON.stringify(nodes));
}

export function StructureFormEditor({ value, onChange }: { value: string; onChange: (md: string) => void }) {
  const initial = useMemo(() => parseMd(value), []);  // init once; the dialog remounts per open
  const [tree, setTree] = useState<FNode[]>(initial.length ? initial : []);

  const commit = (next: FNode[]) => { setTree(next); onChange(treeToMarkdown(next)); };

  const addSection = () => commit([...tree, { title: 'New section', required: true, rules: [], children: [] }]);
  const addChild = (path: number[]) => { const t = clone(tree); at(t, path).children.push({ title: 'New subsection', required: true, rules: [], children: [] }); commit(t); };
  const del = (path: number[]) => { const t = clone(tree); siblings(t, path).splice(path[path.length - 1], 1); commit(t); };
  const setTitle = (path: number[], title: string) => { const t = clone(tree); at(t, path).title = title; commit(t); };
  const toggleReq = (path: number[]) => { const t = clone(tree); const n = at(t, path); n.required = !n.required; commit(t); };
  const addRule = (path: number[], rule: string) => {
    let r = rule;
    if (rule === 'min_items') { const n = prompt('Minimum items?', '2'); if (!n) return; r = `min_items:${parseInt(n, 10) || 1}`; }
    const t = clone(tree); const node = at(t, path); if (!node.rules.includes(r)) node.rules.push(r); commit(t);
  };
  const removeRule = (path: number[], rule: string) => { const t = clone(tree); const node = at(t, path); node.rules = node.rules.filter((x) => x !== rule); commit(t); };
  const move = (path: number[], dir: -1 | 1) => {
    const t = clone(tree); const sib = siblings(t, path); const i = path[path.length - 1]; const j = i + dir;
    if (j < 0 || j >= sib.length) return; [sib[i], sib[j]] = [sib[j], sib[i]]; commit(t);
  };
  const outdent = (path: number[]) => {
    if (path.length < 2) return;
    const t = clone(tree); const node = at(t, path); at(t, path.slice(0, -1)).children.splice(path[path.length - 1], 1);
    const grandKids = siblings(t, path.slice(0, -1)); grandKids.splice(path[path.length - 2] + 1, 0, node); commit(t);
  };
  const indent = (path: number[]) => {
    const i = path[path.length - 1]; if (i === 0) return;  // needs a preceding sibling to nest under
    const t = clone(tree); const sib = siblings(t, path); const [node] = sib.splice(i, 1); sib[i - 1].children.push(node); commit(t);
  };

  const rows = (nodes: FNode[], path: number[], depth: number): React.ReactNode =>
    nodes.map((n, i) => {
      const p = [...path, i];
      return (
        <div key={p.join('.')} className="space-y-1">
          <div className="flex items-center gap-1" style={{ marginLeft: depth * 16 }}>
            <input
              value={n.title}
              onChange={(e) => setTitle(p, e.target.value)}
              className="w-56 rounded border bg-background px-1.5 py-0.5 text-xs"
            />
            <button type="button" onClick={() => toggleReq(p)}
              className={`rounded border px-1.5 py-0.5 text-[10px] ${n.required ? 'text-foreground' : 'text-muted-foreground'}`}>
              {n.required ? 'required' : 'optional'}
            </button>
            {n.rules.map((r) => (
              <Badge key={r} variant="outline" className="cursor-pointer text-[9px] border-primary/30 text-primary"
                title="Remove rule" onClick={() => removeRule(p, r)}>
                {r} ✕
              </Badge>
            ))}
            <select
              value=""
              onChange={(e) => { if (e.target.value) addRule(p, e.target.value); e.currentTarget.value = ''; }}
              className="rounded border bg-transparent px-1 py-0.5 text-[10px] text-muted-foreground"
              title="Add rule"
            >
              <option value="">+ rule</option>
              {RULE_OPTIONS.map((r) => <option key={r} value={r}>{r}</option>)}
            </select>
            <span className="ml-auto flex items-center gap-0.5">
              <button type="button" title="Add subsection" onClick={() => addChild(p)} className="rounded p-0.5 hover:bg-muted"><Plus className="h-3.5 w-3.5" /></button>
              <button type="button" title="Indent (nest under previous)" onClick={() => indent(p)} className="rounded p-0.5 hover:bg-muted"><ChevronRight className="h-3.5 w-3.5" /></button>
              <button type="button" title="Outdent" onClick={() => outdent(p)} className="rounded p-0.5 hover:bg-muted"><ChevronLeft className="h-3.5 w-3.5" /></button>
              <button type="button" title="Move up" onClick={() => move(p, -1)} className="rounded p-0.5 hover:bg-muted"><ChevronUp className="h-3.5 w-3.5" /></button>
              <button type="button" title="Move down" onClick={() => move(p, 1)} className="rounded p-0.5 hover:bg-muted"><ChevronDown className="h-3.5 w-3.5" /></button>
              <button type="button" title="Delete" onClick={() => del(p)} className="rounded p-0.5 text-destructive hover:bg-muted"><Trash2 className="h-3.5 w-3.5" /></button>
            </span>
          </div>
          {n.children.length > 0 && rows(n.children, p, depth + 1)}
        </div>
      );
    });

  return (
    <div className="space-y-2">
      <div className="max-h-[24rem] space-y-1 overflow-y-auto rounded-md border p-2">
        {tree.length ? rows(tree, [], 0) : <p className="text-xs text-muted-foreground">No sections yet.</p>}
      </div>
      <Button type="button" variant="outline" size="sm" onClick={addSection}>
        <Plus className="mr-1 h-4 w-4" /> Add section
      </Button>
    </div>
  );
}
