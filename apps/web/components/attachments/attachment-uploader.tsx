'use client';

import { useRef, useState } from 'react';
import { API_URL, getToken } from '@/lib/use-api';
import { Button } from '@/components/ui/button';
import { Paperclip, X, Loader2, FileText, Link2, Library } from 'lucide-react';
import { AttachFromAtlasDialog } from './attach-from-atlas-dialog';

export interface UploadedAttachment {
  id: string;
  filename: string;
  is_image: boolean;
  url?: string;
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
 */
export function AttachmentUploader({
  owner,
  repo,
  value,
  onChange,
  issueNumber,
}: {
  owner: string;
  repo: string;
  /** Enables the picker's "This issue" tab (files already on the issue). */
  issueNumber?: number;
  value: UploadedAttachment[];
  onChange: (attachments: UploadedAttachment[]) => void;
}) {
  const inputRef = useRef<HTMLInputElement>(null);
  const [uploading, setUploading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [pickerOpen, setPickerOpen] = useState(false);

  async function uploadFiles(files: FileList | File[]) {
    setError(null);
    setUploading(true);
    const token = getToken();
    const done: UploadedAttachment[] = [];
    try {
      for (const file of Array.from(files)) {
        const fd = new FormData();
        fd.append('file', file);
        const res = await fetch(`${API_URL}/api/v1/repos/${owner}/${repo}/attachments`, {
          method: 'POST',
          headers: { Authorization: `Bearer ${token}` }, // no Content-Type: browser sets the multipart boundary
          body: fd,
        });
        const data = await res.json().catch(() => ({}));
        if (!res.ok) throw new Error(data.detail || `Upload failed (${res.status})`);
        done.push({ id: data.id, filename: data.filename, is_image: data.is_image, url: data.url, kind: 'file' });
      }
      onChange([...value, ...done]);
    } catch (e: any) {
      setError(e?.message || 'Upload failed');
    } finally {
      setUploading(false);
      if (inputRef.current) inputRef.current.value = '';
    }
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
          disabled={uploading}
          onClick={() => inputRef.current?.click()}
        >
          {uploading ? (
            <Loader2 className="mr-1.5 h-4 w-4 animate-spin" />
          ) : (
            <Paperclip className="mr-1.5 h-4 w-4" />
          )}
          Attach files
        </Button>
        <Button type="button" variant="outline" size="sm" onClick={() => setPickerOpen(true)}>
          <Library className="mr-1.5 h-4 w-4" />
          From Atlas
        </Button>
        <span className="text-xs text-muted-foreground">or drag &amp; drop</span>
      </div>
      {error && <p className="text-xs text-red-600">{error}</p>}
      {value.length > 0 && (
        <div className="flex flex-wrap gap-1.5">
          {value.map((a) => (
            <span
              key={a.id}
              className="inline-flex items-center gap-1 rounded border bg-muted px-2 py-0.5 text-xs"
            >
              {a.kind === 'document' ? <FileText className="h-3 w-3" /> : a.kind === 'link' ? <Link2 className="h-3 w-3" /> : null}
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
      )}
      <AttachFromAtlasDialog
        owner={owner}
        repo={repo}
        issueNumber={issueNumber}
        open={pickerOpen}
        onOpenChange={setPickerOpen}
        onAttach={(att) => onChange([...value, att])}
      />
    </div>
  );
}
