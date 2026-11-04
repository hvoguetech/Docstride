'use client';

/**
 * What an empty "New tab" in Documents shows: the Docstride logo, name and tagline, then two cards —
 * "New document" (with the workspace's first few document types as quick picks) and "Ask the agent"
 * (with starter prompts that open the assistant with the prompt filled in, ready to send).
 */

import { useMemo, type ReactNode } from 'react';
import { FilePlus, Sparkles } from 'lucide-react';
import { cn } from '@/lib/utils';
import { APP_NAME, APP_TAGLINE, DocstrideMark } from '@/components/brand/docstride-logo';
import { useTypes, useTypeSets } from '../types/use-type-sets';

function Chip({ children, onClick }: { children: ReactNode; onClick: () => void }) {
  return (
    <button
      type="button"
      onClick={onClick}
      // Above the card's stretched button, so it gets its own clicks and focus.
      className="relative z-10 inline-flex h-7 items-center rounded-full border border-border bg-background px-3 text-[12.5px] font-medium text-foreground outline-none transition-colors hover:border-primary/50 hover:bg-accent focus-visible:ring-2 focus-visible:ring-ring motion-reduce:transition-none"
    >
      {children}
    </button>
  );
}

function ActionCard({ icon, title, description, onClick, children }: {
  icon: ReactNode; title: string; description: string; onClick: () => void; children?: ReactNode;
}) {
  // The title is the card's button; its ::after covers the card so the whole card is clickable
  // without nesting the chip buttons inside another button.
  return (
    <div
      className={cn(
        'group relative flex flex-col gap-3 rounded-2xl border border-border bg-card p-5 text-left shadow-sm',
        'transition-[border-color,box-shadow] duration-150 hover:border-primary/40 hover:shadow-md motion-reduce:transition-none',
        'has-[.card-main:focus-visible]:ring-2 has-[.card-main:focus-visible]:ring-ring has-[.card-main:focus-visible]:ring-offset-2 has-[.card-main:focus-visible]:ring-offset-background',
      )}
    >
      <div className="flex items-center gap-3">
        <span aria-hidden className="grid h-9 w-9 shrink-0 place-items-center rounded-[10px] bg-accent text-primary ring-1 ring-inset ring-primary/15 dark:text-accent-foreground">{icon}</span>
        <h2 className="text-[15px] font-semibold">
          <button type="button" onClick={onClick} className="card-main outline-none after:absolute after:inset-0 after:rounded-2xl after:content-['']">
            {title}
          </button>
        </h2>
      </div>
      <p className="text-[13px] leading-5 text-muted-foreground">{description}</p>
      {children && <div className="flex flex-wrap gap-2">{children}</div>}
    </div>
  );
}

export function DocumentsWelcome({ slug, onNewDocument, onAsk }: {
  slug: string;
  /** Open the New document dialog, optionally with a type (category slug) preselected. */
  onNewDocument: (type?: string) => void;
  /** Open the assistant, optionally with a starter prompt in its composer. */
  onAsk: (prompt?: string) => void;
}) {
  // Quick picks: the first three types of the workspace's active type set (else of all types).
  const { data: types } = useTypes(slug);
  const { data: setsData } = useTypeSets(slug);
  const quickTypes = useMemo(() => {
    const all = types ?? [];
    const bySlug = new Map(all.map((t) => [t.category_slug, t] as const));
    const active = setsData?.sets.find((s) => s.is_active);
    const inSet = active ? active.members.flatMap((m) => (bySlug.has(m) ? [bySlug.get(m)!] : [])) : [];
    return (inSet.length ? inSet : all).slice(0, 3);
  }, [types, setsData]);

  return (
    <div className="flex min-h-0 flex-1 overflow-y-auto bg-background">
      <div className="m-auto w-full max-w-[760px] px-6 py-12">
        <div className="flex flex-col items-center text-center">
          <DocstrideMark size={64} className="shadow-md" />
          <p className="mt-5 text-[28px] font-bold tracking-tight">{APP_NAME}</p>
          <p className="mt-1.5 text-sm text-foreground/70">{APP_TAGLINE}</p>
        </div>

        <div className="mt-10 grid gap-4 sm:grid-cols-2">
          <ActionCard
            icon={<FilePlus className="h-4 w-4" />}
            title="New document"
            description="Pick a document type and start writing — the new document opens in this tab."
            onClick={() => onNewDocument()}
          >
            {quickTypes.map((t) => (
              <Chip key={t.category_slug} onClick={() => onNewDocument(t.category_slug)}>{t.name}</Chip>
            ))}
          </ActionCard>
          <ActionCard
            icon={<Sparkles className="h-4 w-4" />}
            title="Ask the agent"
            description="Opens the assistant on the right — ask about this workspace's documents, issues and plans."
            onClick={() => onAsk()}
          >
            <Chip onClick={() => onAsk('Summarize this workspace')}>Summarize this workspace</Chip>
            <Chip onClick={() => onAsk('Draft a plan for ')}>Draft a plan for…</Chip>
          </ActionCard>
        </div>
      </div>
    </div>
  );
}
