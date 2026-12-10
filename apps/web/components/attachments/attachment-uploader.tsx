'use client';

import { useEffect, useRef, useState } from 'react';
import { API_URL, getToken } from '@/lib/use-api';
import { Button } from '@/components/ui/button';
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from '@/components/ui/tooltip';
import { cn } from '@/lib/utils';
import { Paperclip, X, Loader2, FileText, Link2, Library } from 'lucide-react';
import { AttachFromAtlasDialog } from './attach-from-atlas-dialog';

export interface UploadedAttachment {
  id: string;
  filename: string;
  is_image: boolean;
  url?: string;
  size?: number;
  /** file (uploaded / copied bytes) | document (version-pinned doc) | link (external URL). */
  kind?: 'file' | 'document' | 'link';
  title?: string | null;
  document_id?: string | null;
  revision_number?: number | null;
}

export function attachmentLabel(a: UploadedAttachment): string {
  if (a.kind === 'document') return `${a.title || a.filename}${a.revision_number != null ? ` · v${a.revision_number}` : ''}`;
  if (a.kind === 'link') return a.title || a.url || a.filename;
  return a.filename;
}

/**
 * File-picker + drag-drop uploader (atlas #158). Uploads each file to the repo's
 * attachments endpoint (multipart — not via apiFetch, which forces JSON) and reports
 * the resulting attachment ids up via onChange. The caller submits those ids with the
 * comment/body. No clipboard-paste (per scope).
 *
 * ``filesOnly`` hides "From Atlas" (documents and links) — for a place that takes plain files, like a feedback
 * note; ``maxFiles`` caps how many can be attached; ``onUploadingChange`` lets the form hold its submit button
 * while an upload is still on its way.
 *
 * ``variant="compact"`` is the Linear-style comment box: ``children`` (the editor) fills a card, and its bottom
 * row holds the attached files, two icon buttons (Attach files, From Atlas — each explains itself on hover) and
 * ``trailing`` (the send button). The whole card takes dropped files.
 */
export function AttachmentUploader({
  owner,
  repo,
  value,
  onChange,
  issueNumber,
  maxFiles,
  filesOnly,
  onUploadingChange,
  variant = 'default',
  children,
  trailing,
  className,
  openPickerRef,
}: {
  owner: string;
  repo: string;
  /** Enables the picker's "This issue" tab (files already on the issue). */
  issueNumber?: number;
  value: UploadedAttachment[];
  onChange: (attachments: UploadedAttachment[]) => void;
  /** At most this many attachments (the button and drop target stop taking files once it is reached). */
  maxFiles?: number;
  /** Plain files only: no "From Atlas" (documents, links, files already in Atlas). */
  filesOnly?: boolean;
  onUploadingChange?: (uploading: boolean) => void;
  /** "compact": a card around ``children`` with icon buttons in its bottom row (the comment box). */
  variant?: 'default' | 'compact';
  children?: React.ReactNode;
  /** Compact only: shown after the icons, at the right end of the bottom row (e.g. the send button). */
  trailing?: React.ReactNode;
  className?: string;
  /** Set to a function that opens the file picker — for "Attach files…" in the editor's "/" menu. */
  openPickerRef?: React.MutableRefObject<(() => void) | null>;
}) {
  const [dragging, setDragging] = useState(false);
  const inputRef = useRef<HTMLInputElement>(null);
  const [uploading, setUploading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [pickerOpen, setPickerOpen] = useState(false);
  const full = maxFiles != null && value.length >= maxFiles;
  if (openPickerRef) openPickerRef.current = () => inputRef.current?.click();
  useEffect(() => { onUploadingChange?.(uploading); }, [uploading, onUploadingChange]);

  async function uploadFiles(files: FileList | File[]) {
    setError(null);
    const room = maxFiles == null ? Infinity : Math.max(0, maxFiles - value.length);
    const chosen = Array.from(files).slice(0, room);
    if (chosen.length < Array.from(files).length) {
      setError(room === 0 ? `You can attach up to ${maxFiles} files` : `You can attach up to ${maxFiles} files — the rest were left out`);
    }
    if (chosen.length === 0) {
      if (inputRef.current) inputRef.current.value = '';
      return;
    }
    setUploading(true);
    const token = getToken();
    const done: UploadedAttachment[] = [];
    try {
      for (const file of chosen) {
        const fd = new FormData();
        fd.append('file', file);
        const res = await fetch(`${API_URL}/api/v1/repos/${owner}/${repo}/attachments`, {
          method: 'POST',
          headers: { Authorization: `Bearer ${token}` }, // no Content-Type: browser sets the multipart boundary
          body: fd,
        });
        const data = await res.json().catch(() => ({}));
        if (!res.ok) throw new Error(data.detail || `Upload failed (${res.status})`);
        done.push({ id: data.id, filename: data.filename, is_image: data.is_image, url: data.url, size: data.size, kind: 'file' });
      }
      onChange([...value, ...done]);
    } catch (e: any) {
      // Files that did go up before one failed are kept, so the person only retries the one that didn't.
      if (done.length) onChange([...value, ...done]);
      setError(e?.message || 'Upload failed');
    } finally {
      setUploading(false);
      if (inputRef.current) inputRef.current.value = '';
    }
  }

  const chips = value.length > 0 && (
    <div className="flex flex-wrap gap-1.5">
      {value.map((a) => (
        <span
          key={a.id}
          className="inline-flex items-center gap-1 rounded border bg-muted px-2 py-0.5 text-xs"
        >
          {a.kind === 'document' ? <FileText className="h-3 w-3" /> : a.kind === 'link' ? <Link2 className="h-3 w-3" /> : <Paperclip className="h-3 w-3" />}
          <span className="max-w-[16rem] truncate">{attachmentLabel(a)}</span>
          <button
            type="button"
            aria-label={`Remove ${attachmentLabel(a)}`}
            onClick={() => onChange(value.filter((x) => x.id !== a.id))}
            className="text-muted-foreground hover:text-foreground"
          >
            <X className="h-3 w-3" />
          </button>
        </span>
      ))}
    </div>
  );
  const picker = !filesOnly && (
    <AttachFromAtlasDialog
      owner={owner}
      repo={repo}
      issueNumber={issueNumber}
      open={pickerOpen}
      onOpenChange={setPickerOpen}
      onAttach={(att) => onChange([...value, att])}
    />
  );

  if (variant === 'compact') {
    const iconBtn = 'grid h-8 w-8 place-items-center rounded-md text-muted-foreground outline-none transition-colors hover:bg-muted hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-40';
    return (
      <div
        onDragOver={(e) => { e.preventDefault(); if (!full) setDragging(true); }}
        onDragLeave={(e) => { if (!e.currentTarget.contains(e.relatedTarget as Node)) setDragging(false); }}
        onDrop={(e) => {
          e.preventDefault();
          setDragging(false);
          if (e.dataTransfer.files?.length) uploadFiles(e.dataTransfer.files);
        }}
        className={cn(
          'rounded-xl border border-border bg-card shadow-[0_1px_2px_rgba(16,18,29,0.05)] transition-colors focus-within:border-foreground/20',
          dragging && 'border-primary bg-primary/[0.04]',
          className,
        )}
      >
        <input ref={inputRef} type="file" multiple hidden onChange={(e) => e.target.files && uploadFiles(e.target.files)} />
        {children}
        <div className="flex items-end gap-2 px-2.5 pb-2.5">
          <div className="min-w-0 flex-1 space-y-1 pl-1">
            {chips}
            {error && <p className="text-xs text-red-600">{error}</p>}
          </div>
          <TooltipProvider delayDuration={200}>
            <div className="flex shrink-0 items-center gap-0.5">
              <Tooltip>
                <TooltipTrigger asChild>
                  <button type="button" aria-label="Attach files" disabled={uploading || full}
                    onClick={() => inputRef.current?.click()} className={iconBtn}>
                    {uploading ? <Loader2 className="h-4 w-4 animate-spin" /> : <Paperclip className="h-4 w-4" />}
                  </button>
                </TooltipTrigger>
                <TooltipContent side="top" className="max-w-[220px] text-center">
                  {full ? `${maxFiles} of ${maxFiles} files attached` : 'Attach files from your computer — or drag & drop them here'}
                </TooltipContent>
              </Tooltip>
              {!filesOnly && (
                <Tooltip>
                  <TooltipTrigger asChild>
                    <button type="button" aria-label="Attach from Atlas" onClick={() => setPickerOpen(true)} className={iconBtn}>
                      <Library className="h-4 w-4" />
                    </button>
                  </TooltipTrigger>
                  <TooltipContent side="top" className="max-w-[240px] text-center">
                    From Atlas — attach a document, a link, or a file already in this project
                  </TooltipContent>
                </Tooltip>
              )}
              {trailing}
            </div>
          </TooltipProvider>
        </div>
        {picker}
      </div>
    );
  }

  return (
    <div className="space-y-1.5">
      <div
        onDragOver={(e) => e.preventDefault()}
        onDrop={(e) => {
          e.preventDefault();
          if (e.dataTransfer.files?.length) uploadFiles(e.dataTransfer.files);
        }}
        className="flex items-center gap-2"
      >
        <input
          ref={inputRef}
          type="file"
          multiple
          hidden
          onChange={(e) => e.target.files && uploadFiles(e.target.files)}
        />
        <Button
          type="button"
          variant="outline"
          size="sm"
          disabled={uploading || full}
          onClick={() => inputRef.current?.click()}
        >
          {uploading ? (
            <Loader2 className="mr-1.5 h-4 w-4 animate-spin" />
          ) : (
            <Paperclip className="mr-1.5 h-4 w-4" />
          )}
          Attach files
        </Button>
        {!filesOnly && (
          <Button type="button" variant="outline" size="sm" onClick={() => setPickerOpen(true)}>
            <Library className="mr-1.5 h-4 w-4" />
            From Atlas
          </Button>
        )}
        <span className="text-xs text-muted-foreground">
          {full ? `${maxFiles} of ${maxFiles} files attached` : maxFiles != null ? `or drag & drop · up to ${maxFiles} files` : 'or drag & drop'}
        </span>
      </div>
      {error && <p className="text-xs text-red-600">{error}</p>}
      {chips}
      {picker}
    </div>
  );
}
