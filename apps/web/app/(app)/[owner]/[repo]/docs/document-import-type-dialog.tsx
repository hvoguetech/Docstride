'use client';

import { useState } from 'react';
import { useApiQuery } from '@/lib/api-query';
import {
  Dialog, DialogContent, DialogHeader, DialogTitle, DialogDescription, DialogFooter,
} from '@/components/ui/dialog';
import { Button } from '@/components/ui/button';
import { Loader2, FileText } from 'lucide-react';
import { cn } from '@/lib/utils';

interface DocCategory { slug: string; name: string; description?: string | null; is_builtin?: boolean }

/**
 * On document import, ask what TYPE (document category) the file is. The chosen category drives the
 * per-type structure linter (services/spec_structure, atlas #372) once the doc is created — "General"
 * imports with no category, so no structure checks apply.
 */
export function DocumentImportTypeDialog({
  owner, repo, fileName, open, onPick, onCancel,
}: {
  owner: string;
  repo: string;
  fileName?: string;
  open: boolean;
  onPick: (categorySlug: string | null) => void;
  onCancel: () => void;
}) {
  const { data, isLoading } = useApiQuery<DocCategory[]>(
    ['repo-doc-categories', owner, repo],
    `/repos/${owner}/${repo}/document-categories`,
    { enabled: open },
  );
  const categories = data ?? [];
  // undefined = nothing picked yet (Import disabled); null = "General" (no type); string = a category slug.
  const [selected, setSelected] = useState<string | null | undefined>(undefined);

  const row = (key: string, name: string, desc: string | null | undefined, value: string | null) => (
    <button
      key={key}
      type="button"
      onClick={() => setSelected(value)}
      className={cn(
        'flex w-full items-start gap-2 rounded-md border p-2.5 text-left transition-colors hover:bg-muted',
        selected === value ? 'border-primary bg-muted' : 'border-border/60',
      )}
    >
      <FileText className="mt-0.5 h-4 w-4 shrink-0 text-muted-foreground" />
      <span className="min-w-0">
        <span className="block text-sm font-medium">{name}</span>
        {desc && <span className="block truncate text-xs text-muted-foreground">{desc}</span>}
      </span>
    </button>
  );

  return (
    <Dialog open={open} onOpenChange={(o) => { if (!o) onCancel(); }}>
      <DialogContent className="max-w-md">
        <DialogHeader>
          <DialogTitle>What type of document is this?</DialogTitle>
          <DialogDescription>
            {fileName ? <>Importing <span className="font-medium text-foreground">{fileName}</span>. </> : null}
            The type sets which required-structure the document is linted against.
          </DialogDescription>
        </DialogHeader>

        <div className="max-h-72 space-y-1 overflow-y-auto py-1">
          {isLoading ? (
            <div className="flex justify-center py-6"><Loader2 className="h-5 w-5 animate-spin text-muted-foreground" /></div>
          ) : (
            <>
              {categories.map((c) => row(c.slug, c.name, c.description, c.slug))}
              {row('__general__', 'General', 'No specific type — skip structure linting.', null)}
            </>
          )}
        </div>

        <DialogFooter>
          <Button variant="ghost" onClick={onCancel}>Cancel</Button>
          <Button onClick={() => onPick(selected ?? null)} disabled={selected === undefined}>Import</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
