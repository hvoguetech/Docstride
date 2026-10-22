/**
 * Data model parsing: Prisma schema source → entities + relations for the ER diagram.
 * Self-contained (no parser dependency, so it runs in the browser): covers the schema subset an
 * ER diagram needs — model/enum blocks, field types with ? and [], @id, @unique, @default,
 * @relation(fields, references), @@id — and reports syntax errors with a 1-based line number.
 * Pure functions (unit-tested in datamodel.test.ts).
 */

export interface DMField {
  name: string;
  type: string;
  optional: boolean;
  array: boolean;
  pk: boolean;
  unique: boolean;
  /** Field is a foreign-key scalar referenced by an @relation(fields: [...]) */
  fk: boolean;
  /** Field type is another model (relation field) */
  relation: boolean;
  defaultValue?: string;
  /** For FK scalars: the referenced model and column. */
  references?: { model: string; field: string };
}

export interface DMEntity {
  name: string;
  kind: 'model' | 'enum';
  fields: DMField[];
  values?: string[];
}

export type Cardinality = '1-1' | '1-n' | 'n-n';

export interface DMRelation {
  id: string;
  from: string;      // entity holding the foreign key (or the "many" side)
  to: string;        // referenced entity
  cardinality: Cardinality;
  label: string;     // relation field name(s)
}

export interface DMSchema { entities: DMEntity[]; relations: DMRelation[] }

export type ParseResult = { ok: true; schema: DMSchema } | { ok: false; error: string; line: number | null };

interface RawAttr { name: string; args: string }
interface RawField { name: string; type: string; optional: boolean; array: boolean; attrs: RawAttr[] }
interface RawBlock { kind: string; name: string; line: number; fields: RawField[]; blockAttrs: RawAttr[]; values: string[] }

class SchemaSyntaxError extends Error {
  constructor(message: string, public line: number) { super(message); }
}

/** Drop a // comment (outside string literals). */
function stripComment(line: string): string {
  let inStr = false;
  for (let i = 0; i < line.length; i++) {
    const c = line[i];
    if (c === '\\' && inStr) { i++; continue; }
    if (c === '"') inStr = !inStr;
    else if (!inStr && c === '/' && line[i + 1] === '/') return line.slice(0, i);
  }
  return line;
}

/** Parse "@id @default(uuid()) @relation(fields: [a], references: [id])" into attributes. */
function parseAttrs(text: string, prefix: '@' | '@@', lineNo: number): RawAttr[] {
  const out: RawAttr[] = [];
  let i = 0;
  while (i < text.length) {
    if (/\s/.test(text[i])) { i++; continue; }
    if (!text.startsWith(prefix, i) || (prefix === '@' && text[i + 1] === '@')) {
      throw new SchemaSyntaxError(`Unexpected "${text.slice(i).split(/\s/)[0]}" — attributes start with ${prefix}`, lineNo);
    }
    i += prefix.length;
    const m = /^[A-Za-z_][\w.]*/.exec(text.slice(i));
    if (!m) throw new SchemaSyntaxError(`Missing attribute name after ${prefix}`, lineNo);
    const name = m[0];
    i += name.length;
    let args = '';
    if (text[i] === '(') {
      let depth = 0; let inStr = false; const startArgs = i + 1;
      for (; i < text.length; i++) {
        const c = text[i];
        if (c === '\\' && inStr) { i++; continue; }
        if (c === '"') inStr = !inStr;
        if (inStr) continue;
        if (c === '(') depth++;
        else if (c === ')' && --depth === 0) break;
      }
      if (depth !== 0) throw new SchemaSyntaxError(`Missing ) in ${prefix}${name}(…)`, lineNo);
      args = text.slice(startArgs, i).trim();
      i++;
    }
    out.push({ name, args });
  }
  return out;
}

const BLOCK_RE = /^(model|enum|type|view|datasource|generator)\s+([A-Za-z_]\w*)\s*\{$/;
const FIELD_RE = /^([A-Za-z_]\w*)\s+([A-Za-z_][\w.]*(?:\("[^"]*"\))?)(\[\])?(\?)?(?:\s+(.*))?$/;

function tokenize(source: string): RawBlock[] {
  const lines = source.split(/\r?\n/);
  const blocks: RawBlock[] = [];
  let cur: RawBlock | null = null;
  lines.forEach((rawLine, idx) => {
    const lineNo = idx + 1;
    const line = stripComment(rawLine).trim();
    if (!line) return;
    if (!cur) {
      const m = BLOCK_RE.exec(line);
      if (!m) {
        throw new SchemaSyntaxError(
          /^(model|enum|type|view)\s+\w+\s*$/.test(line)
            ? 'Expected { at the end of the line'
            : `Expected a block such as "model Name {" but found "${line.slice(0, 40)}"`,
          lineNo,
        );
      }
      cur = { kind: m[1], name: m[2], line: lineNo, fields: [], blockAttrs: [], values: [] };
      return;
    }
    if (line === '}') { blocks.push(cur); cur = null; return; }
    if (cur.kind === 'datasource' || cur.kind === 'generator') return; // key = value config, not drawn
    if (line.startsWith('@@')) { cur.blockAttrs.push(...parseAttrs(line, '@@', lineNo)); return; }
    if (cur.kind === 'enum') {
      const m = /^([A-Za-z_]\w*)(?:\s+(.*))?$/.exec(line);
      if (!m) throw new SchemaSyntaxError(`Invalid enum value "${line.slice(0, 40)}"`, lineNo);
      if (m[2]) parseAttrs(m[2], '@', lineNo);
      cur.values.push(m[1]);
      return;
    }
    const m = FIELD_RE.exec(line);
    if (!m) {
      throw new SchemaSyntaxError(
        /^[A-Za-z_]\w*$/.test(line) ? `Field "${line}" is missing a type` : `Invalid field "${line.slice(0, 40)}"`,
        lineNo,
      );
    }
    cur.fields.push({
      name: m[1], type: m[2], array: !!m[3], optional: !!m[4],
      attrs: m[5] ? parseAttrs(m[5], '@', lineNo) : [],
    });
  });
  if (cur) {
    const open = cur as RawBlock;
    throw new SchemaSyntaxError(`Missing closing } for ${open.kind} ${open.name}`, open.line);
  }
  return blocks;
}

/** "fields: [authorId], references: [id]" → the names in the given list. */
function listArg(args: string, key: 'fields' | 'references'): string[] {
  const m = new RegExp(`${key}\\s*:\\s*\\[([^\\]]*)\\]`).exec(args);
  return m ? m[1].split(',').map((s) => s.trim()).filter(Boolean) : [];
}

export function parsePrisma(source: string): ParseResult {
  let blocks: RawBlock[];
  try {
    blocks = tokenize(source || '');
  } catch (e: any) {
    if (e instanceof SchemaSyntaxError) return { ok: false, error: e.message, line: e.line };
    return { ok: false, error: String(e?.message || e || 'Could not parse the schema'), line: null };
  }

  const modelNames = new Set(blocks.filter((b) => b.kind === 'model').map((b) => b.name));
  const entities: DMEntity[] = [];
  const pending: Array<{ model: string; field: string; target: string; array: boolean; hasRelationAttr: boolean }> = [];

  for (const b of blocks) {
    if (b.kind === 'enum') {
      entities.push({ name: b.name, kind: 'enum', fields: [], values: b.values });
      continue;
    }
    if (b.kind !== 'model') continue;
    const blockIds = new Set<string>();
    for (const a of b.blockAttrs) {
      if (a.name === 'id') a.args.replace(/fields\s*:/, '').replace(/[[\]]/g, '').split(',').forEach((s) => blockIds.add(s.trim()));
    }
    const fkNames = new Map<string, { model: string; field: string }>();
    for (const f of b.fields) {
      const rel = f.attrs.find((a) => a.name === 'relation');
      if (!rel) continue;
      const refs = listArg(rel.args, 'references');
      listArg(rel.args, 'fields').forEach((fk, i) => fkNames.set(fk, { model: f.type, field: refs[i] || 'id' }));
    }
    const fields: DMField[] = b.fields.map((f) => {
      const isRel = modelNames.has(f.type);
      const def = f.attrs.find((a) => a.name === 'default');
      if (isRel) {
        pending.push({ model: b.name, field: f.name, target: f.type, array: f.array, hasRelationAttr: f.attrs.some((a) => a.name === 'relation') });
      }
      return {
        name: f.name,
        type: f.type,
        optional: f.optional,
        array: f.array,
        pk: f.attrs.some((a) => a.name === 'id') || blockIds.has(f.name),
        unique: f.attrs.some((a) => a.name === 'unique'),
        fk: fkNames.has(f.name),
        relation: isRel,
        defaultValue: def ? def.args : undefined,
        references: fkNames.get(f.name),
      };
    });
    entities.push({ name: b.name, kind: 'model', fields });
  }

  // One edge per model pair: prefer the side holding @relation(fields) (the FK side).
  const relations: DMRelation[] = [];
  const seen = new Set<string>();
  const ordered = [...pending].sort((a, b) => Number(b.hasRelationAttr) - Number(a.hasRelationAttr));
  for (const r of ordered) {
    const key = [r.model, r.target].sort().join('|') + (r.model === r.target ? `|${r.field}` : '');
    if (seen.has(key)) continue;
    seen.add(key);
    const back = pending.find((o) => o.model === r.target && o.target === r.model && o !== r);
    let cardinality: Cardinality;
    if (r.array && back?.array) cardinality = 'n-n';
    else if (r.array || back?.array) cardinality = '1-n';
    else cardinality = '1-1';
    // Orient edges from the "many"/FK side to the referenced entity.
    const fromMany = r.array ? r.target : r.model;
    const to = r.array ? r.model : r.target;
    relations.push({
      id: `${fromMany}-${to}-${r.field}`,
      from: fromMany,
      to,
      cardinality,
      label: back ? `${r.field} / ${back.field}` : r.field,
    });
  }
  return { ok: true, schema: { entities, relations } };
}

/** Append a new model block to the source. */
export function addEntity(source: string, name: string): string {
  const clean = name.replace(/[^A-Za-z0-9_]/g, '') || 'Entity';
  const block = `model ${clean} {\n  id        String   @id @default(uuid())\n  createdAt DateTime @default(now())\n}\n`;
  return `${source.replace(/\s*$/, '')}\n\n${block}`;
}

/** Mermaid erDiagram for PNG/SVG export of the data model. */
export function toMermaidEr(schema: DMSchema): string {
  const lines = ['erDiagram'];
  for (const e of schema.entities.filter((x) => x.kind === 'model')) {
    lines.push(`  ${e.name} {`);
    for (const f of e.fields.filter((x) => !x.relation)) {
      const keys = [f.pk ? 'PK' : '', f.fk ? 'FK' : '', f.unique && !f.pk ? 'UK' : ''].filter(Boolean).join(',');
      lines.push(`    ${f.type.replace(/[^A-Za-z0-9_]/g, '')} ${f.name}${keys ? ' ' + keys : ''}`);
    }
    lines.push('  }');
  }
  const sym: Record<Cardinality, string> = { '1-1': '||--||', '1-n': '}o--||', 'n-n': '}o--o{' };
  for (const r of schema.relations) lines.push(`  ${r.from} ${sym[r.cardinality]} ${r.to} : "${r.label.replace(/"/g, '')}"`);
  return lines.join('\n');
}
