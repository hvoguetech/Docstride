'use client';

/**
 * What the Documents editor shows when nothing is open: the app logo and name, a "New file" card
 * (with quick types) and an "Ask the agent" card (with starter prompts).
 */

import type { ReactNode } from 'react';
import { FilePlus, Sparkles } from 'lucide-react';
import type { NewFileKind } from './new-file-dialog';

function Chip({ children, onClick }: { children: ReactNode; onClick: () => void }) {
  return (
    <button
      type="button"
      onClick={(e) => { e.stopPropagation(); onClick(); }}
      className="rounded-full border bg-background px-3 py-1 text-xs text-foreground/90 transition-colors hover:border-primary/40 hover:bg-muted"
    >
      {children}
    </button>
  );
}

function ActionCard({
  icon,
  title,
  description,
  onClick,
  children,
}: {
  icon: ReactNode;
  title: string;
  description: string;
  onClick: () => void;
  children: ReactNode;
}) {
  return (
    <div
      role="button"
      tabIndex={0}
      onClick={onClick}
      onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); onClick(); } }}
      className="flex cursor-pointer flex-col gap-3 rounded-xl border bg-card p-5 text-left outline-none transition-colors hover:border-primary/40 hover:bg-muted/30 focus-visible:ring-2 focus-visible:ring-ring"
    >
      <div className="flex items-center gap-3">
        <span className="grid h-9 w-9 shrink-0 place-items-center rounded-lg border bg-accent text-primary">{icon}</span>
        <span className="text-base font-semibold">{title}</span>
      </div>
      <p className="text-sm text-muted-foreground">{description}</p>
      <div className="flex flex-wrap gap-2">{children}</div>
    </div>
  );
}

export function DocumentsWelcome({
  onNewFile,
  onAskAgent,
}: {
  onNewFile: (kind?: NewFileKind) => void;
  onAskAgent: (prompt?: string) => void;
}) {
  return (
    <div className="flex flex-1 overflow-y-auto">
      <div className="m-auto w-full max-w-3xl px-6 py-12">
        <div className="flex flex-col items-center text-center">
          {/* The app logo (same mark as the top bar), larger. */}
          <span className="grid h-16 w-16 place-items-center rounded-2xl bg-primary text-3xl font-bold text-primary-foreground shadow-sm">
            R
          </span>
          <h2 className="mt-5 text-3xl font-bold tracking-tight">Ramanaos</h2>
          <p className="mt-2 text-sm text-muted-foreground">Spec-driven project management for humans and agents</p>
        </div>

        <div className="mt-10 grid gap-4 sm:grid-cols-2">
          <ActionCard
            icon={<FilePlus className="h-4 w-4" />}
            title="New file"
            description="Create a Markdown spec, mockup, diagram, data model or drawing."
            onClick={() => onNewFile()}
          >
            <Chip onClick={() => onNewFile('markdown')}>Markdown</Chip>
            <Chip onClick={() => onNewFile('mockup')}>Mockup</Chip>
            <Chip onClick={() => onNewFile('mermaid')}>Diagram</Chip>
          </ActionCard>
          <ActionCard
            icon={<Sparkles className="h-4 w-4" />}
            title="Ask the agent"
            description="Opens the assistant on the right — ask about this project's specs, issues and plans."
            onClick={() => onAskAgent()}
          >
            <Chip onClick={() => onAskAgent('Summarize this project')}>Summarize this project</Chip>
            <Chip onClick={() => onAskAgent('Draft a plan for ')}>Draft a plan for…</Chip>
          </ActionCard>
        </div>

      </div>
    </div>
  );
}
