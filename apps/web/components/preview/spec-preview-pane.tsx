'use client';

// Spec preview (atlas — /preview): renders the LLM-generated, self-contained HTML prototype for a
// spec in a sandboxed iframe. The HTML is generated + stored server-side by `POST /studio/documents/
// {id}/preview` (the /preview chat command); this just fetches + displays it. refreshSignal re-fetches
// after a fresh generation. Empty until /preview has been run for the spec.

import { useApiQuery } from '@/lib/api-query';
import { Loader2, Monitor } from 'lucide-react';

export function SpecPreviewPane({ docId, refreshSignal }: { docId: string; refreshSignal?: number }) {
  const { data, isLoading } = useApiQuery<{ html: string | null; revision_number: number | null }>(
    ['spec-preview', docId, refreshSignal ?? 0],
    `/studio/documents/${docId}/preview`,
  );

  if (isLoading) {
    return <div className="flex h-full items-center justify-center"><Loader2 className="h-5 w-5 animate-spin text-muted-foreground" /></div>;
  }
  if (!data?.html) {
    return (
      <div className="flex h-full flex-col items-center justify-center gap-2 px-6 text-center text-muted-foreground">
        <Monitor className="h-8 w-8" />
        <p className="font-medium">No prototype yet</p>
        <p className="text-sm">Run <code>/preview</code> in the chat to generate a clickable HTML prototype of this spec (or <code>/preview v3</code> for a specific version).</p>
      </div>
    );
  }
  return (
    <div className="flex h-full flex-col">
      {typeof data.revision_number === 'number' && (
        <div className="shrink-0 border-b px-3 py-1.5 text-[11px] text-muted-foreground">
          Prototype of spec v{data.revision_number} · generated from the spec
        </div>
      )}
      {/* Sandboxed: scripts run for interactivity, but no top-navigation/form escapes. */}
      <iframe
        title="Spec prototype"
        srcDoc={data.html}
        sandbox="allow-scripts"
        className="min-h-0 flex-1 w-full border-0 bg-white"
      />
    </div>
  );
}
