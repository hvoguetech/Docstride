'use client';

/**
 * What the Documents editor shows when nothing is open: the Docstride logo and name, a "New file" card
 * (with quick types) and an "Ask the agent" card (with starter prompts).
 */

import type { ReactNode } from 'react';
import { FilePlus, Sparkles } from 'lucide-react';
import { cn } from '@/lib/utils';
import type { NewFileKind } from './new-file-dialog';
import { APP_NAME, APP_TAGLINE, DocstrideMark } from '@/components/brand/docstride-logo';

function Chip({ children, onClick }: { children: ReactNode; onClick: () => void }) {
  return (
    <button
      type="button"
      onClick={onClick}
      // Above the card's stretched button (z-10), so it gets its own clicks and focus.
      className="relative z-10 rounded-full border bg-background px-3 py-1 text-xs text-foreground outline-none transition-colors hover:border-primary/50 hover:bg-muted focus-visible:ring-2 focus-visible:ring-ring motion-reduce:transition-none"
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
  // The title is the card's button; its ::after covers the card so the whole card stays clickable
  // without nesting the chip buttons inside another button (WCAG 4.1.2).
  return (
    <div
      className={cn(
        'group relative flex flex-col gap-3 rounded-xl border bg-card p-5 text-left shadow-sm',
        'transition-[border-color,box-shadow] duration-150 hover:border-primary/50 hover:shadow-md motion-reduce:transition-none',
        'has-[.card-main:focus-visible]:ring-2 has-[.card-main:focus-visible]:ring-ring has-[.card-main:focus-visible]:ring-offset-2 has-[.card-main:focus-visible]:ring-offset-background',
      )}
    >
      <div className="flex items-center gap-3">
        <span aria-hidden className="grid h-9 w-9 shrink-0 place-items-center rounded-lg bg-accent text-primary ring-1 ring-inset ring-primary/15">{icon}</span>
        <h2 className="text-base font-semibold">
          <button
            type="button"
            onClick={onClick}
            className="card-main outline-none after:absolute after:inset-0 after:rounded-xl after:content-['']"
          >
            {title}
          </button>
        </h2>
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
          <DocstrideMark size={72} className="shadow-md" />
          <p className="mt-5 text-3xl font-bold tracking-tight">{APP_NAME}</p>
          <p className="mt-2 text-sm text-muted-foreground">{APP_TAGLINE}</p>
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
