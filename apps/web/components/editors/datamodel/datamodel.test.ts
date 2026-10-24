import { describe, expect, it } from 'vitest';
import { addEntity, parsePrisma, toMermaidEr } from './parse';
import { toPostgresSql } from './to-sql';
import { autoLayout } from './layout';

const SCHEMA = `
enum Role {
  ADMIN
  MEMBER
}

model User {
  id    String @id @default(uuid())
  email String @unique
  role  Role
  posts Post[]
}

model Post {
  id       String @id @default(uuid())
  title    String
  author   User   @relation(fields: [authorId], references: [id])
  authorId String
}
`;

function parsed() {
  const r = parsePrisma(SCHEMA);
  if (!r.ok) throw new Error(r.error);
  return r.schema;
}

describe('parsePrisma', () => {
  it('reads models, enums, keys and relations', () => {
    const s = parsed();
    expect(s.entities.map((e) => e.name).sort()).toEqual(['Post', 'Role', 'User']);
    const user = s.entities.find((e) => e.name === 'User')!;
    expect(user.fields.find((f) => f.name === 'id')!.pk).toBe(true);
    expect(user.fields.find((f) => f.name === 'email')!.unique).toBe(true);
    const post = s.entities.find((e) => e.name === 'Post')!;
    expect(post.fields.find((f) => f.name === 'authorId')!.fk).toBe(true);
    expect(s.relations).toHaveLength(1);
    expect(s.relations[0].cardinality).toBe('1-n');
  });

  it('reports errors instead of throwing', () => {
    const r = parsePrisma('model Broken {\n  id String @id\n');
    expect(r.ok).toBe(false);
  });

  it('reports the line of a bad field and of an unclosed block', () => {
    const bad = parsePrisma('model A {\n  id String @id\n  title\n}\n');
    expect(bad).toMatchObject({ ok: false, line: 3 });
    const open = parsePrisma('\nmodel Broken {\n  id String @id\n');
    expect(open).toMatchObject({ ok: false, line: 2 });
  });

  it('handles comments, config blocks, composite ids, db attributes and Unsupported types', () => {
    const r = parsePrisma(`
// leading comment
datasource db {
  provider = "postgresql"
  url      = env("DATABASE_URL")
}
generator client {
  provider = "prisma-client-js"
}
/// doc comment
model Member {
  orgId  String               // trailing comment
  userId String @db.VarChar(64)
  note   String @default("a // not a comment")
  geom   Unsupported("geometry")?
  @@id([orgId, userId])
  @@map("members")
}
`);
    expect(r.ok).toBe(true);
    if (!r.ok) return;
    const m = r.schema.entities[0];
    expect(r.schema.entities).toHaveLength(1);
    expect(m.fields.filter((f) => f.pk).map((f) => f.name)).toEqual(['orgId', 'userId']);
    expect(m.fields.find((f) => f.name === 'note')!.defaultValue).toBe('"a // not a comment"');
    expect(m.fields.find((f) => f.name === 'geom')).toMatchObject({ optional: true, type: 'Unsupported("geometry")' });
  });

  it('detects many-to-many and one-to-one relations', () => {
    const r = parsePrisma(`
model Post {
  id   Int   @id
  tags Tag[]
  meta Meta?
}
model Tag {
  id    Int    @id
  posts Post[]
}
model Meta {
  id     Int  @id
  post   Post @relation(fields: [postId], references: [id])
  postId Int  @unique
}
`);
    expect(r.ok).toBe(true);
    if (!r.ok) return;
    const card = Object.fromEntries(r.schema.relations.map((x) => [[x.from, x.to].sort().join('-'), x.cardinality]));
    expect(card['Post-Tag']).toBe('n-n');
    expect(card['Meta-Post']).toBe('1-1');
  });

  it('accepts an empty schema', () => {
    const r = parsePrisma('');
    expect(r.ok).toBe(true);
  });
});

describe('addEntity', () => {
  it('appends a parseable model with a sanitized name', () => {
    const next = addEntity(SCHEMA, 'Order Item!');
    const r = parsePrisma(next);
    expect(r.ok && r.schema.entities.some((e) => e.name === 'OrderItem')).toBe(true);
  });
});

describe('exports', () => {
  it('generates Postgres DDL with enum, tables and foreign key', () => {
    const sql = toPostgresSql(parsed());
    expect(sql).toContain('CREATE TYPE "Role" AS ENUM');
    expect(sql).toContain('CREATE TABLE "User"');
    expect(sql).toContain('"email" TEXT NOT NULL UNIQUE');
    expect(sql).toContain('ALTER TABLE "Post" ADD FOREIGN KEY ("authorId") REFERENCES "User" ("id");');
  });

  it('generates a mermaid erDiagram', () => {
    const er = toMermaidEr(parsed());
    expect(er.startsWith('erDiagram')).toBe(true);
    expect(er).toContain('User {');
    expect(er).not.toContain('Role {');
  });
});

describe('autoLayout', () => {
  it('positions every entity and keeps saved positions', () => {
    const s = parsed();
    const pos = autoLayout(s, () => 4, { User: { x: 5, y: 7 } });
    expect(pos.User).toEqual({ x: 5, y: 7 });
    expect(pos.Post).toBeDefined();
  });
});
