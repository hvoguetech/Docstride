'use client';

import { useState } from 'react';
import Link from 'next/link';
import { useQueryClient } from '@tanstack/react-query';
import { useApiQuery } from '@/lib/api-query';
import { apiFetch } from '@/lib/use-api';
import { Button } from '@/components/ui/button';
import { IconTooltip } from '@/components/ui/icon-tooltip';
import {
  DropdownMenu,
  DropdownMenuTrigger,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
} from '@/components/ui/dropdown-menu';
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogDescription,
} from '@/components/ui/dialog';
import { Input } from '@/components/ui/input';
import { Link2, FileText, Plus, X, Loader2 } from 'lucide-react';

interface RefDoc {
  id: string;
  title: string;
}

// Referenced-specs control: open a referenced spec (navigate), remove a reference, or add a
// new one (search the repo's documents and link it). Always rendered so "+ Add reference" is
// reachable even when there are no references yet.
export function SpecReferences({
  owner,
  repo,
  docId,
  iconOnly = false,
}: {
  owner: string;
  repo: string;
  docId: string;
  // Compact trigger (icon + tooltip; the count shows as a small badge) for tight headers.
  iconOnly?: boolean;
}) {
  const queryClient = useQueryClient();
  const refsKey = ['docs', 'references', owner, repo, docId];
  const [addOpen, setAddOpen] = useState(false);
  const [query, setQuery] = useState('');
  const [busyId, setBusyId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const { data } = useApiQuery<RefDoc[]>(
    refsKey,
    `/repos/${owner}/${repo}/documents/${docId}/references`,
  );
  const refs = data ?? [];
  const refIds = new Set(refs.map((r) => r.id));

  // Candidate documents to link — fetched only while the add dialog is open, self + already
  // linked filtered out, then client-side title filter.
  const { data: allResp } = useApiQuery<{ documents: RefDoc[] }>(
    ['docs', 'list', owner, repo],
    addOpen ? `/repos/${owner}/${repo}/documents` : null,
  );
  const q = query.trim().toLowerCase();
  const candidates = (allResp?.documents ?? []).filter(
    (d) =>
      d.id !== docId &&
      !refIds.has(d.id) &&
      (!q || d.title.toLowerCase().includes(q)),
  );

  const refresh = () => queryClient.invalidateQueries({ queryKey: refsKey });
  const refPath = (id: string) => `/repos/${owner}/${repo}/documents/${docId}/references/${id}`;

  async function addRef(id: string) {
    setBusyId(id);
    setError(null);
    try {
      await apiFetch(refPath(id), { method: 'POST' });
      refresh();
    } catch (e: any) {
      setError(e?.message || 'Failed to add reference');
    } finally {
      setBusyId(null);
    }
  }

  async function removeRef(id: string) {
    setBusyId(id);
    setError(null);
    try {
      await apiFetch(refPath(id), { method: 'DELETE' });
      refresh();
    } catch (e: any) {
      setError(e?.message || 'Failed to remove reference');
    } finally {
      setBusyId(null);
    }
  }

  return (
    <>
      <DropdownMenu>
        {iconOnly ? (
          <IconTooltip label={refs.length ? `References (${refs.length})` : 'References'}>
            <DropdownMenuTrigger asChild>
              <Button
                variant="ghost"
                size="sm"
                className="relative h-8 w-8 shrink-0 p-0"
                aria-label={refs.length ? `References (${refs.length})` : 'References'}
              >
                <Link2 className="h-4 w-4" />
                {refs.length > 0 && (
                  <span className="absolute -right-0.5 -top-0.5 flex h-4 min-w-4 items-center justify-center rounded-full bg-primary px-1 text-[10px] font-semibold leading-none text-primary-foreground">
                    {refs.length}
                  </span>
                )}
              </Button>
            </DropdownMenuTrigger>
          </IconTooltip>
        ) : (
          <DropdownMenuTrigger asChild>
            <Button
              variant="ghost"
              size="sm"
              className="h-8 shrink-0"
              title="Open, add, or remove specs this document references"
            >
              <Link2 className="h-4 w-4 mr-1.5" /> References{refs.length ? ` (${refs.length})` : ''}
            </Button>
          </DropdownMenuTrigger>
        )}
        <DropdownMenuContent align="end" className="w-72">
          <DropdownMenuLabel>Referenced specs</DropdownMenuLabel>
          {refs.length === 0 && (
            <div className="px-2 py-1.5 text-xs text-muted-foreground">No references yet.</div>
          )}
          {refs.map((r) => (
            <div key={r.id} className="flex items-center gap-1 pr-1">
              <DropdownMenuItem asChild className="flex-1">
                <Link href={`/${owner}/${repo}/docs/${r.id}`} className="flex items-center gap-2">
                  <FileText className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />
                  <span className="truncate">{r.title}</span>
                </Link>
              </DropdownMenuItem>
              <button
                className="rounded p-1 text-muted-foreground hover:bg-muted hover:text-foreground disabled:opacity-50"
                title="Remove reference"
                disabled={busyId === r.id}
                onClick={(e) => {
                  e.preventDefault();
                  e.stopPropagation();
                  removeRef(r.id);
                }}
              >
                {busyId === r.id ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                ) : (
                  <X className="h-3.5 w-3.5" />
                )}
              </button>
            </div>
          ))}
          <DropdownMenuSeparator />
          <DropdownMenuItem
            onSelect={(e) => {
              // Open the dialog after the menu closes to avoid Radix focus-trap conflicts.
              e.preventDefault();
              requestAnimationFrame(() => setAddOpen(true));
            }}
          >
            <Plus className="h-3.5 w-3.5 mr-2" /> Add reference…
          </DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>

      <Dialog open={addOpen} onOpenChange={setAddOpen}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Add a reference</DialogTitle>
            <DialogDescription>
              Link another spec/document. Click one to add it — you can add several.
            </DialogDescription>
          </DialogHeader>
          {error && <p className="text-sm text-red-600">{error}</p>}
          <Input
            autoFocus
            placeholder="Search documents…"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
          />
          <div className="mt-2 max-h-72 space-y-1 overflow-y-auto">
            {candidates.length === 0 && (
              <p className="py-6 text-center text-sm text-muted-foreground">
                No matching documents.
              </p>
            )}
            {candidates.map((d) => (
              <button
                key={d.id}
                disabled={busyId === d.id}
                onClick={() => addRef(d.id)}
                className="flex w-full items-center gap-2 rounded-md px-3 py-2 text-left text-sm hover:bg-muted disabled:opacity-50"
              >
                {busyId === d.id ? (
                  <Loader2 className="h-3.5 w-3.5 shrink-0 animate-spin" />
                ) : (
                  <FileText className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />
                )}
                <span className="truncate">{d.title}</span>
              </button>
            ))}
          </div>
        </DialogContent>
      </Dialog>
    </>
  );
}
