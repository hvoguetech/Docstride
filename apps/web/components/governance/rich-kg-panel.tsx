'use client';

/**
 * RichKgPanel (atlas #666/#669) — the Governance → Glossary home for the rich KG: a workspace folder
 * picker on top of the shared RichKgView (scan/load/graph). The same view is reused on the product page
 * and a folder's "…" menu via RichKgDialog (#670).
 */

import { useCallback, useEffect, useState } from 'react';
import { apiFetch } from '@/lib/use-api';
import { Card, CardHeader, CardTitle, CardDescription, CardContent } from '@/components/ui/card';
import { Share2, Compass, GitMerge } from 'lucide-react';
import { RichKgView, RichKgExplorer, RichKgDedup } from '@/components/governance/rich-kg-view';

interface WsFolder { id: string; name: string; parent_id?: string | null }

export function RichKgPanel({ wsSlug }: { wsSlug?: string }) {
  const [folders, setFolders] = useState<WsFolder[]>([]);
  const [folderId, setFolderId] = useState('');

  useEffect(() => {
    if (!wsSlug) return;
    apiFetch<WsFolder[]>(`/workspaces/${wsSlug}/folders`)
      .then((f) => { setFolders(f || []); if (f?.length) setFolderId((cur) => cur || f[0].id); })
      .catch(() => setFolders([]));
  }, [wsSlug]);

  const folderLabel = useCallback((f: WsFolder) => {
    const parent = f.parent_id ? folders.find((x) => x.id === f.parent_id) : null;
    return parent ? `${parent.name} / ${f.name}` : f.name;
  }, [folders]);

  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <Share2 className="h-5 w-5" /> Rich KG
          <span className="rounded bg-amber-100 px-1.5 py-0.5 text-[10px] font-medium uppercase text-amber-800 dark:bg-amber-950/50 dark:text-amber-200">beta</span>
        </CardTitle>
        <CardDescription>
          Pick a folder and scan its documents into a visual graph of typed entities &amp; relationships. The
          result is <strong>saved</strong> and shown until you re-scan.
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-3">
        <select value={folderId} onChange={(e) => setFolderId(e.target.value)}
          className="h-9 min-w-56 rounded-md border bg-background px-2 text-sm" aria-label="Folder to scan">
          {folders.length === 0 && <option value="">No folders</option>}
          {folders.map((f) => <option key={f.id} value={f.id}>{folderLabel(f)}</option>)}
        </select>
        {wsSlug && folderId && <RichKgView wsSlug={wsSlug} folderId={folderId} />}

        {wsSlug && (
          <div className="space-y-2 border-t pt-3">
            <h4 className="flex items-center gap-1.5 text-sm font-medium"><Compass className="h-4 w-4" /> Explore across folders</h4>
            <RichKgExplorer wsSlug={wsSlug} />
          </div>
        )}

        {wsSlug && (
          <div className="space-y-2 border-t pt-3">
            <h4 className="flex items-center gap-1.5 text-sm font-medium"><GitMerge className="h-4 w-4" /> Duplicate entities</h4>
            <RichKgDedup wsSlug={wsSlug} />
          </div>
        )}
      </CardContent>
    </Card>
  );
}
