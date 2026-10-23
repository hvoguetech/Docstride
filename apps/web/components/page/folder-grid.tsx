import type { ReactNode } from 'react';
import Link from 'next/link';
import type { LucideIcon } from 'lucide-react';
import { Folder } from 'lucide-react';
import { Card } from '@/components/ui/card';

export interface FolderCardItem {
  id: string;
  name: string;
  /** Second line, e.g. "docs / guides · 1 spec". */
  subtitle: string;
  /** Makes the card a link; without it the card is static. */
  href?: string;
}

/** Grid of folder cards (the Folders tab on Specs and Documents). */
export function FolderGrid({ folders }: { folders: FolderCardItem[] }) {
  return (
    <div className="mt-6 grid gap-3 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4">
      {folders.map((f) => {
        const body = (
          <>
            <span className="grid h-9 w-9 shrink-0 place-items-center rounded-md bg-accent text-primary">
              <Folder className="h-4 w-4" />
            </span>
            <span className="min-w-0">
              <span className="block truncate text-sm font-medium">{f.name}</span>
              <span className="block truncate text-xs text-muted-foreground">{f.subtitle}</span>
            </span>
          </>
        );
        return f.href ? (
          <Link
            key={f.id}
            href={f.href}
            className="flex items-center gap-3 rounded-lg border bg-card p-3 transition-colors hover:bg-muted/50"
          >
            {body}
          </Link>
        ) : (
          <div key={f.id} className="flex items-center gap-3 rounded-lg border bg-card p-3">
            {body}
          </div>
        );
      })}
    </div>
  );
}

/** A card with an icon, a line of text and an optional action (e.g. "No folders yet. [New folder]"). */
export function EmptyState({
  icon: Icon,
  text,
  action,
}: {
  icon: LucideIcon;
  text: ReactNode;
  action?: ReactNode;
}) {
  return (
    <Card className="mt-6">
      <div className="flex flex-col items-center gap-3 px-4 py-12 text-center">
        <Icon className="h-8 w-8 text-muted-foreground" />
        <p className="text-sm text-muted-foreground">{text}</p>
        {action}
      </div>
    </Card>
  );
}
