'use client';

import { kindIcon, kindLabel } from '@/lib/editors/registry';

/** Small icon for a document's kind (explorer rows, lists, Design tab cards). */
export function KindIcon({ kind, className = 'h-4 w-4' }: { kind?: string | null; className?: string }) {
  const Icon = kindIcon(kind);
  return <Icon className={className} aria-label={kindLabel(kind)} />;
}
