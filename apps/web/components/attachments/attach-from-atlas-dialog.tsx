'use client';

/**
 * "Attach from Atlas" — attach something that's already in Atlas instead of uploading from the computer:
 *   • Documents   — a workspace document at a chosen version (a version-pinned card; latest by default)
 *   • Files       — a file from the workspace's Documents › Files (copied, no re-upload)
 *   • This issue  — a file already attached to this issue (its comments / description / artifacts)
 *   • Link        — an external URL (Figma, Drive, …) as a titled card
 * Each choice creates an (unlinked) attachment and hands it to `onAttach`; the caller links it on save,
 * exactly like an upload.
 */

import { useMemo, useState } from 'react';
import { toast } from 'sonner';
import { FileText, File as FileIcon, Link2, Paperclip, Loader2, Search } from 'lucide-react';
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { apiFetch, useApi } from '@/lib/use-api';
import { cn } from '@/lib/utils';
import type { UploadedAttachment } from './attachment-uploader';

type Attachable = {
  documents: { id: string; title: string; current_revision_number: number | null }[];
  files: { id: string; name: string; size: number | null; content_type: string | null }[];
  issue_files: { source: 'attachment' | 'artifact'; id: string; name: string; size: number | null }[];
};
type Version = { revision_number: number; summary?: string | null; is_live: boolean };
type Tab = 'documents' | 'files' | 'issue' | 'link';

function prettySize(bytes?: number | null): string {
  if (!bytes) return '';
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(0)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

export function AttachFromAtlasDialog({
  owner, repo, issueNumber, open, onOpenChange, onAttach,
}: {
  owner: string;
  repo: string;
  issueNumber?: number;
  open: boolean;
  onOpenChange: (o: boolean) => void;
  onAttach: (att: UploadedAttachment) => void;
}) {
  const base = `/repos/${owner}/${repo}/attachments`;
  const { data, loading } = useApi<Attachable>(
    open ? `${base}/attachable${issueNumber != null ? `?issue_number=${issueNumber}` : ''}` : null, [open, issueNumber],
  );
  const [tab, setTab] = useState<Tab>('documents');
  const [query, setQuery] = useState('');
  const [busy, setBusy] = useState<string | null>(null);
  // Documents: the expanded doc's versions + chosen version (null = latest).
  const [openDoc, setOpenDoc] = useState<string | null>(null);
  const [versions, setVersions] = useState<Version[] | null>(null);
  const [pickedVersion, setPickedVersion] = useState<string>('');
  const [linkUrl, setLinkUrl] = useState('');
  const [linkTitle, setLinkTitle] = useState('');

  const q = query.trim().toLowerCase();
  const docs = useMemo(() => (data?.documents ?? []).filter((d) => !q || d.title.toLowerCase().includes(q)), [data, q]);
  const files = useMemo(() => (data?.files ?? []).filter((f) => !q || f.name.toLowerCase().includes(q)), [data, q]);
  const issueFiles = useMemo(() => (data?.issue_files ?? []).filter((f) => !q || f.name.toLowerCase().includes(q)), [data, q]);

  const attach = async (key: string, path: string, body: unknown) => {
    setBusy(key);
    try {
      const att = await apiFetch<UploadedAttachment>(`${base}/${path}`, { method: 'POST', body: JSON.stringify(body) });
      onAttach(att);
      toast.success(`Attached ${att.title || att.filename}`);
    } catch (e) {
      toast.error(e instanceof Error ? e.message : 'Could not attach');
    } finally {
      setBusy(null);
    }
  };

  const expandDoc = async (id: string) => {
    if (openDoc === id) { setOpenDoc(null); return; }
    setOpenDoc(id); setVersions(null); setPickedVersion('');
    try { setVersions(await apiFetch<Version[]>(`${base}/document-versions?document_id=${id}`)); } catch { setVersions([]); }
  };

  const tabs: { key: Tab; label: string; Icon: typeof FileText; count?: number }[] = [
    { key: 'documents', label: 'Documents', Icon: FileText, count: data?.documents.length },
    { key: 'files', label: 'Files', Icon: FileIcon, count: data?.files.length },
    ...(issueNumber != null ? [{ key: 'issue' as Tab, label: 'This issue', Icon: Paperclip, count: data?.issue_files.length }] : []),
    { key: 'link', label: 'Link', Icon: Link2 },
  ];

  const row = 'flex items-center gap-2 rounded-md border px-2.5 py-2 text-sm';

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-xl">
        <DialogHeader>
          <DialogTitle>Attach from Atlas</DialogTitle>
          <DialogDescription>Attach a document, a workspace file, a file already on this issue, or a link.</DialogDescription>
        </DialogHeader>

        <div className="flex gap-1 border-b">
          {tabs.map(({ key, label, Icon, count }) => (
            <button key={key} type="button" onClick={() => setTab(key)}
              className={cn('-mb-px inline-flex items-center gap-1.5 border-b-2 px-2.5 py-1.5 text-[13px]',
                tab === key ? 'border-primary font-medium text-foreground' : 'border-transparent text-muted-foreground hover:text-foreground')}>
              <Icon className="h-3.5 w-3.5" /> {label}{count != null ? <span className="text-[11px] text-muted-foreground">{count}</span> : null}
            </button>
          ))}
        </div>

        {tab !== 'link' && (
          <div className="relative">
            <Search className="absolute left-2 top-2 h-4 w-4 text-muted-foreground" />
            <Input value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Search…" className="h-8 pl-8" />
          </div>
        )}

        <div className="max-h-[50vh] space-y-1.5 overflow-y-auto">
          {loading && tab !== 'link' ? (
            <div className="flex justify-center py-8"><Loader2 className="h-5 w-5 animate-spin text-muted-foreground" /></div>
          ) : tab === 'documents' ? (
            docs.length === 0 ? <p className="py-6 text-center text-sm text-muted-foreground">No documents.</p> : docs.map((d) => (
              <div key={d.id} className="rounded-md border">
                <div className="flex items-center gap-2 px-2.5 py-2 text-sm">
                  <FileText className="h-4 w-4 shrink-0 text-muted-foreground" />
                  <button type="button" onClick={() => void expandDoc(d.id)} className="min-w-0 flex-1 truncate text-left hover:underline" title="Choose a version">
                    {d.title}
                  </button>
                  {d.current_revision_number != null && <span className="font-mono text-[11px] text-muted-foreground">v{d.current_revision_number}</span>}
                  <Button size="sm" variant="outline" className="h-7" disabled={busy === d.id}
                    onClick={() => void attach(d.id, 'document', { document_id: d.id, revision_number: openDoc === d.id && pickedVersion ? Number(pickedVersion) : null })}>
                    {busy === d.id ? <Loader2 className="h-3 w-3 animate-spin" /> : 'Attach'}
                  </Button>
                </div>
                {openDoc === d.id && (
                  <div className="flex items-center gap-2 border-t bg-muted/30 px-2.5 py-1.5 text-[12px]">
                    <span className="text-muted-foreground">Version</span>
                    {versions == null ? <Loader2 className="h-3 w-3 animate-spin" /> : (
                      <select value={pickedVersion} onChange={(e) => setPickedVersion(e.target.value)} className="h-7 rounded border bg-background px-1.5 text-[12px]">
                        <option value="">Latest{d.current_revision_number != null ? ` (v${d.current_revision_number})` : ''}</option>
                        {versions.map((v) => (
                          <option key={v.revision_number} value={String(v.revision_number)}>
                            v{v.revision_number}{v.is_live ? ' (current)' : ''}{v.summary ? ` — ${v.summary.slice(0, 40)}` : ''}
                          </option>
                        ))}
                      </select>
                    )}
                  </div>
                )}
              </div>
            ))
          ) : tab === 'files' ? (
            files.length === 0 ? <p className="py-6 text-center text-sm text-muted-foreground">No files in this workspace.</p> : files.map((f) => (
              <div key={f.id} className={row}>
                <FileIcon className="h-4 w-4 shrink-0 text-muted-foreground" />
                <span className="min-w-0 flex-1 truncate">{f.name}</span>
                <span className="text-[11px] text-muted-foreground">{prettySize(f.size)}</span>
                <Button size="sm" variant="outline" className="h-7" disabled={busy === f.id}
                  onClick={() => void attach(f.id, 'from-file', { source: 'workspace_file', id: f.id })}>
                  {busy === f.id ? <Loader2 className="h-3 w-3 animate-spin" /> : 'Attach'}
                </Button>
              </div>
            ))
          ) : tab === 'issue' ? (
            issueFiles.length === 0 ? <p className="py-6 text-center text-sm text-muted-foreground">No files on this issue yet.</p> : issueFiles.map((f) => (
              <div key={`${f.source}-${f.id}`} className={row}>
                <Paperclip className="h-4 w-4 shrink-0 text-muted-foreground" />
                <span className="min-w-0 flex-1 truncate">{f.name}</span>
                <span className="text-[11px] text-muted-foreground">{f.source === 'artifact' ? 'artifact' : prettySize(f.size)}</span>
                <Button size="sm" variant="outline" className="h-7" disabled={busy === f.id}
                  onClick={() => void attach(f.id, 'from-file', { source: f.source, id: f.id })}>
                  {busy === f.id ? <Loader2 className="h-3 w-3 animate-spin" /> : 'Attach'}
                </Button>
              </div>
            ))
          ) : (
            <div className="space-y-2 py-1">
              <Input value={linkUrl} onChange={(e) => setLinkUrl(e.target.value)} placeholder="https://…" />
              <Input value={linkTitle} onChange={(e) => setLinkTitle(e.target.value)} placeholder="Title (optional)" />
              <Button size="sm" disabled={!/^https?:\/\/\S+/.test(linkUrl.trim()) || busy === 'link'}
                onClick={() => void attach('link', 'link', { url: linkUrl.trim(), title: linkTitle.trim() || null }).then(() => { setLinkUrl(''); setLinkTitle(''); })}>
                {busy === 'link' ? <Loader2 className="mr-1.5 h-3.5 w-3.5 animate-spin" /> : <Link2 className="mr-1.5 h-3.5 w-3.5" />} Attach link
              </Button>
            </div>
          )}
        </div>
      </DialogContent>
    </Dialog>
  );
}
