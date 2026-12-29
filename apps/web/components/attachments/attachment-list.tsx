import Link from '@/components/app-link';
import { FileDown, FileText, Link2 } from 'lucide-react';

export interface AttachmentItem {
  id: string;
  filename: string;
  content_type?: string | null;
  size?: number | null;
  is_image: boolean;
  url: string;
  kind?: 'file' | 'document' | 'link';
  title?: string | null;
  revision_number?: number | null;
}

function prettySize(bytes?: number | null): string {
  if (!bytes) return '';
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(0)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

/**
 * Render attachments (atlas #159): images as inline thumbnails (click to open full),
 * other files as a download link. Image `src` uses the attachment url — a presigned
 * GET in production; on the local proxy driver the image needs an authenticated fetch,
 * so previews there fall back to a download link.
 */
export function AttachmentList({ attachments }: { attachments?: AttachmentItem[] }) {
  if (!attachments || attachments.length === 0) return null;
  return (
    <div className="mt-2 flex flex-wrap gap-2">
      {attachments.map((a) =>
        a.kind === 'document' ? (
          <Link
            key={a.id}
            href={a.url}
            title={`${a.title || a.filename} — pinned to version ${a.revision_number ?? ''}`}
            className="inline-flex items-center gap-1.5 rounded border bg-muted px-2 py-1 text-xs hover:bg-accent"
          >
            <FileText className="h-3.5 w-3.5 shrink-0 text-primary" />
            <span className="truncate max-w-[16rem]">{a.title || a.filename}</span>
            {a.revision_number != null ? <span className="font-mono text-muted-foreground">v{a.revision_number}</span> : null}
          </Link>
        ) : a.kind === 'link' ? (
          <a
            key={a.id}
            href={a.url}
            target="_blank"
            rel="noreferrer noopener"
            title={a.url}
            className="inline-flex items-center gap-1.5 rounded border bg-muted px-2 py-1 text-xs hover:bg-accent"
          >
            <Link2 className="h-3.5 w-3.5 shrink-0" />
            <span className="truncate max-w-[16rem]">{a.title || a.url}</span>
          </a>
        ) : a.is_image ? (
          <a key={a.id} href={a.url} target="_blank" rel="noreferrer" title={a.filename} className="block">
            <img
              src={a.url}
              alt={a.filename}
              loading="lazy"
              className="max-h-40 max-w-[16rem] rounded border object-cover"
            />
          </a>
        ) : (
          <a
            key={a.id}
            href={a.url}
            target="_blank"
            rel="noreferrer"
            className="inline-flex items-center gap-1.5 rounded border bg-muted px-2 py-1 text-xs hover:bg-accent"
          >
            <FileDown className="h-3.5 w-3.5 shrink-0" />
            <span className="truncate max-w-[16rem]">{a.filename}</span>
            {a.size ? <span className="text-muted-foreground">{prettySize(a.size)}</span> : null}
          </a>
        )
      )}
    </div>
  );
}
