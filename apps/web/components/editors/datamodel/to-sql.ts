/** Data model → PostgreSQL DDL (best-effort; covers scalars, PK/unique, FKs, enums). */
import type { DMSchema } from './parse';

const SQL_TYPES: Record<string, string> = {
  String: 'TEXT', Int: 'INTEGER', BigInt: 'BIGINT', Float: 'DOUBLE PRECISION', Decimal: 'NUMERIC',
  Boolean: 'BOOLEAN', DateTime: 'TIMESTAMPTZ', Json: 'JSONB', Bytes: 'BYTEA',
};

const q = (s: string) => `"${s.replace(/"/g, '""')}"`;

export function toPostgresSql(schema: DMSchema): string {
  const out: string[] = ['-- Generated from the Docstride data model (PostgreSQL)', ''];
  const enums = new Set(schema.entities.filter((e) => e.kind === 'enum').map((e) => e.name));
  for (const e of schema.entities.filter((x) => x.kind === 'enum')) {
    out.push(`CREATE TYPE ${q(e.name)} AS ENUM (${(e.values || []).map((v) => `'${v.replace(/'/g, "''")}'`).join(', ')});`, '');
  }
  const fks: string[] = [];
  for (const e of schema.entities.filter((x) => x.kind === 'model')) {
    const cols: string[] = [];
    const pks = e.fields.filter((f) => f.pk && !f.relation).map((f) => q(f.name));
    for (const f of e.fields) {
      if (f.relation) continue;
      const base = enums.has(f.type) ? q(f.type) : SQL_TYPES[f.type.replace(/\(\)$/, '')] || 'TEXT';
      const type = f.array ? `${base}[]` : base;
      const parts = [`  ${q(f.name)} ${type}`];
      if (!f.optional && !f.pk) parts.push('NOT NULL');
      if (f.unique && !f.pk) parts.push('UNIQUE');
      if (f.defaultValue === 'now()') parts.push('DEFAULT now()');
      else if (f.defaultValue === 'autoincrement()') parts[0] = `  ${q(f.name)} SERIAL`;
      else if (f.defaultValue && /^-?\d+(\.\d+)?$|^(true|false)$/.test(f.defaultValue)) parts.push(`DEFAULT ${f.defaultValue}`);
      cols.push(parts.join(' '));
    }
    if (pks.length) cols.push(`  PRIMARY KEY (${pks.join(', ')})`);
    out.push(`CREATE TABLE ${q(e.name)} (\n${cols.join(',\n')}\n);`, '');
    for (const f of e.fields) {
      if (!f.references) continue;
      fks.push(`ALTER TABLE ${q(e.name)} ADD FOREIGN KEY (${q(f.name)}) REFERENCES ${q(f.references.model)} (${q(f.references.field)});`);
    }
  }
  return [...out, ...fks, ''].join('\n');
}
