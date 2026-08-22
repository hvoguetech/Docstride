'use client';

// Shared renderer for a drafted/confirmed Product Model (atlas Product-centric workflow) — used by the
// product detail page and the onboarding wizard (#654).

import { HelpCircle } from 'lucide-react';

export interface KV {
  name?: string; description?: string; term?: string; definition?: string;
  decision?: string; rationale?: string;
}
export interface PModel {
  identity?: string;
  thesis?: string;
  personas?: KV[]; features?: KV[]; glossary?: KV[]; decisions?: KV[];
  assumptions?: string[]; open_questions?: string[];
}

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div>
      <h4 className="mb-1 text-xs font-semibold uppercase tracking-wide text-muted-foreground">{title}</h4>
      {children}
    </div>
  );
}

export function ModelView({ m }: { m: PModel }) {
  const pair = (items?: KV[], a: keyof KV = 'name', b: keyof KV = 'description') => (
    <ul className="space-y-1 text-sm">
      {(items || []).map((it, i) => (
        <li key={i}><span className="font-medium">{it[a]}</span>{it[b] ? <span className="text-muted-foreground"> — {it[b]}</span> : null}</li>
      ))}
    </ul>
  );
  return (
    <div className="space-y-4">
      {m.identity && <Section title="Identity & purpose"><p className="text-sm">{m.identity}</p></Section>}
      {m.thesis && <Section title="Thesis"><p className="text-sm">{m.thesis}</p></Section>}
      {!!m.personas?.length && <Section title="Personas">{pair(m.personas)}</Section>}
      {!!m.features?.length && <Section title="Features">{pair(m.features)}</Section>}
      {!!m.glossary?.length && <Section title="Glossary">{pair(m.glossary, 'term', 'definition')}</Section>}
      {!!m.decisions?.length && <Section title="Decisions">{pair(m.decisions, 'decision', 'rationale')}</Section>}
      {!!m.assumptions?.length && (
        <Section title="Assumptions"><ul className="list-disc space-y-0.5 pl-5 text-sm">{m.assumptions.map((a, i) => <li key={i}>{a}</li>)}</ul></Section>
      )}
      {!!m.open_questions?.length && (
        <Section title="Open questions">
          <ul className="space-y-1 text-sm">
            {m.open_questions.map((q, i) => (
              <li key={i} className="flex gap-1.5"><HelpCircle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-amber-500" /> {q}</li>
            ))}
          </ul>
        </Section>
      )}
    </div>
  );
}
