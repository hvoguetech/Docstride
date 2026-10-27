'use client';

/**
 * New File dialog for the Documents editor: Type (Markdown spec or a visual kind), Location (root or
 * a folder) and Name. Creates the item through the same project API as the Specs page
 * (POST /repos/{owner}/{repo}/documents) and hands the new id back so it opens in a tab.
 */

import { useEffect, useState } from 'react';
import { Folder, Loader2 } from 'lucide-react';
import { toast } from 'sonner';
import { apiFetch } from '@/lib/use-api';
import { getEditor, isVisualKind } from '@/lib/editors/registry';
import { ARTIFACT_EDITORS_ENABLED } from '@/lib/editors/feature-flag';
import { Button } from '@/components/ui/button';
import { Label } from '@/components/ui/label';
import {
  Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle,
} from '@/components/ui/dialog';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';

export type NewFileKind = 'markdown' | 'mockup' | 'mermaid' | 'datamodel' | 'excalidraw';

const TYPES: { kind: NewFileKind; label: string; ext: string }[] = [
  { kind: 'markdown', label: 'Markdown', ext: '.md' },
  { kind: 'mockup', label: 'Mockup', ext: '.html' },
  { kind: 'mermaid', label: 'Diagram', ext: '.mmd' },
  { kind: 'datamodel', label: 'Data model', ext: '.prisma' },
  { kind: 'excalidraw', label: 'Drawing', ext: '.excalidraw' },
];
const ROOT = '__root__';

export function NewFileDialog({
  open,
  onOpenChange,
  owner,
  repo,
  folders,
  initialKind = 'markdown',
  onCreated,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  owner: string;
  repo: string;
  /** Folders to offer under Location, with readable paths ("docs / guides"). */
  folders: { id: string; path: string }[];
  initialKind?: NewFileKind;
  onCreated: (id: string) => void;
}) {
  const types = ARTIFACT_EDITORS_ENABLED ? TYPES : TYPES.filter((t) => t.kind === 'markdown');
  const [kind, setKind] = useState<NewFileKind>(initialKind);
  const [folderId, setFolderId] = useState<string>(ROOT);
  const [name, setName] = useState('');
  const [creating, setCreating] = useState(false);

  // Each time it opens: start from the requested type, the root folder and an empty name.
  useEffect(() => {
    if (!open) return;
    setKind(types.some((t) => t.kind === initialKind) ? initialKind : 'markdown');
    setFolderId(ROOT);
    setName('');
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, initialKind]);

  const type = types.find((t) => t.kind === kind) ?? types[0];

  const create = async () => {
    if (creating) return;
    setCreating(true);
    const title = name.trim() || (kind === 'markdown' ? 'Untitled Document' : `Untitled ${type.label}`);
    const folder_id = folderId === ROOT ? null : folderId;
    try {
      const body = isVisualKind(kind)
        ? { title, folder_id, artifact_kind: kind, content_json: getEditor(kind).empty() }
        : { title, folder_id, content_text: '' };
      const created = await apiFetch<{ id: string }>(`/repos/${owner}/${repo}/documents`, {
        method: 'POST',
        body: JSON.stringify(body),
      });
      onOpenChange(false);
      onCreated(created.id);
    } catch (err: any) {
      toast.error(err?.message || 'Failed to create. Please try again.');
    } finally {
      setCreating(false);
    }
  };

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-md">
        <DialogHeader>
          <DialogTitle>New File</DialogTitle>
          <DialogDescription className="sr-only">Pick a type, a folder and a name.</DialogDescription>
        </DialogHeader>
        <div className="space-y-4 py-1">
          <div className="space-y-1.5">
            <Label htmlFor="new-file-type">Type</Label>
            <Select value={kind} onValueChange={(v) => setKind(v as NewFileKind)}>
              <SelectTrigger id="new-file-type"><SelectValue /></SelectTrigger>
              <SelectContent>
                {types.map((t) => <SelectItem key={t.kind} value={t.kind}>{t.label}</SelectItem>)}
              </SelectContent>
            </Select>
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="new-file-location">Location</Label>
            <Select value={folderId} onValueChange={setFolderId}>
              <SelectTrigger id="new-file-location"><SelectValue /></SelectTrigger>
              <SelectContent>
                {[{ id: ROOT, path: '' }, ...folders].map((f) => (
                  <SelectItem key={f.id} value={f.id}>
                    <span className="inline-flex items-center gap-2">
                      <Folder aria-hidden className="h-4 w-4 shrink-0 text-muted-foreground" />
                      /{f.path ? ` ${f.path}` : ''}
                    </span>
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="new-file-name">Name</Label>
            {/* One box holding the name and the extension: a single border that turns the accent
                colour on focus (no offset ring, which drew a second outline around it). */}
            <div className="flex h-10 items-center rounded-md border border-input bg-background transition-colors focus-within:border-primary focus-within:ring-1 focus-within:ring-primary">
              <input
                id="new-file-name"
                autoFocus
                value={name}
                onChange={(e) => setName(e.target.value)}
                onKeyDown={(e) => { if (e.key === 'Enter') create(); }}
                placeholder="document"
                autoComplete="off"
                aria-describedby="new-file-ext"
                className="h-full min-w-0 flex-1 bg-transparent px-3 text-sm outline-none placeholder:text-muted-foreground"
              />
              <span id="new-file-ext" className="shrink-0 select-none pr-3 font-mono text-sm text-muted-foreground">
                <span className="sr-only">File extension: </span>{type.ext}
              </span>
            </div>
          </div>
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={() => onOpenChange(false)} disabled={creating}>Cancel</Button>
          <Button onClick={create} disabled={creating}>
            {creating && <Loader2 className="mr-2 h-4 w-4 animate-spin" />}
            Create
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
