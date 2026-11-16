'use client';

/**
 * Files on a document comment — the paste / drop / pick part of the comment box, and how a posted
 * comment shows its files.
 *
 *   • useCommentFiles(uploadPath) — checks each file, uploads it as soon as it is added and keeps the
 *     list of uploaded files (their ids are sent with the comment as `attachment_ids`);
 *   • useFileDrop(files)          — drag-and-drop onto a box, and pasting a screenshot into it;
 *   • ComposerFileStrip / AttachButton / AttachHint — what the person sees while writing;
 *   • CommentFiles                — a posted comment's files: pictures inline, other files as links.
 *
 * Files are fetched with the person's sign-in (a plain <img src> or <a href> can't send it), except
 * links the store has already signed itself, which are used as they are.
 */

import {
  useCallback, useEffect, useRef, useState,
  type ChangeEvent, type ClipboardEvent, type DragEvent,
} from 'react';
import { FileText, Loader2, Paperclip, X } from 'lucide-react';
import { API_URL, getToken } from '@/lib/use-api';
import { cn } from '@/lib/utils';

// Same limits the API enforces (services/attachments.py) — checked here first so a wrong file is
// refused straight away instead of after the upload.
export const MAX_COMMENT_FILE_BYTES = 25 * 1024 * 1024;
export const MAX_COMMENT_FILES = 10;
const DENIED_EXTENSIONS = new Set([
  'exe', 'bat', 'cmd', 'com', 'msi', 'scr', 'cpl', 'jar',
  'sh', 'bash', 'zsh', 'ps1', 'psm1', 'vbs', 'js', 'app', 'dmg', 'deb', 'rpm',
]);

export function formatSize(bytes?: number | null): string {
  if (!bytes) return '';
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${Math.round(bytes / 1024)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

/** Why a file can't be attached, or null when it can. */
export function checkCommentFile(file: { name: string; size: number }): string | null {
  const ext = file.name.includes('.') ? file.name.split('.').pop()!.toLowerCase() : '';
  if (DENIED_EXTENSIONS.has(ext)) return `${file.name} can’t be attached: .${ext} files aren’t allowed`;
  if (file.size === 0) return `${file.name} is empty`;
  if (file.size > MAX_COMMENT_FILE_BYTES) {
    return `${file.name} is ${formatSize(file.size)}, over the ${MAX_COMMENT_FILE_BYTES / (1024 * 1024)} MB limit`;
  }
  return null;
}

// ── while writing ───────────────────────────────────────────────────────────

export interface ComposerFile { id: string; filename: string; is_image: boolean; size?: number; preview?: string }
interface PendingFile { key: string; name: string; is_image: boolean; preview?: string }

const canPreview = () => typeof URL !== 'undefined' && typeof URL.createObjectURL === 'function';

export function useCommentFiles(uploadPath?: string) {
  const [files, setFiles] = useState<ComposerFile[]>([]);
  const [pending, setPending] = useState<PendingFile[]>([]);
  const [errors, setErrors] = useState<string[]>([]);
  const inputRef = useRef<HTMLInputElement>(null);
  const count = useRef(0);          // uploaded + uploading, readable between renders
  const alive = useRef(true);
  const previews = useRef(new Set<string>());
  useEffect(() => {
    alive.current = true;
    const urls = previews.current;
    return () => { alive.current = false; urls.forEach((u) => URL.revokeObjectURL(u)); urls.clear(); };
  }, []);

  const upload = useCallback(async (file: File) => {
    const key = `${Date.now()}-${Math.random()}`;
    const isImage = file.type.toLowerCase().startsWith('image/');
    const preview = isImage && canPreview() ? URL.createObjectURL(file) : undefined;
    if (preview) previews.current.add(preview);
    setPending((p) => [...p, { key, name: file.name, is_image: isImage, preview }]);
    try {
      const fd = new FormData();
      fd.append('file', file);
      const res = await fetch(`${API_URL}/api/v1${uploadPath}`, {
        method: 'POST',
        headers: { Authorization: `Bearer ${getToken()}` },   // no Content-Type: the browser sets the multipart boundary
        body: fd,
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(typeof data.detail === 'string' ? data.detail : `Upload failed (${res.status})`);
      if (!alive.current) return;
      setFiles((fs) => [...fs, { id: data.id, filename: data.filename ?? file.name, is_image: !!data.is_image, size: data.size, preview }]);
    } catch (e) {
      count.current -= 1;
      if (preview) { URL.revokeObjectURL(preview); previews.current.delete(preview); }
      if (alive.current) setErrors((es) => [...es, `${file.name}: ${e instanceof Error ? e.message : 'upload failed'}`]);
    } finally {
      if (alive.current) setPending((p) => p.filter((x) => x.key !== key));
    }
  }, [uploadPath]);

  const addFiles = useCallback((list: FileList | File[]) => {
    if (!uploadPath) return;
    const incoming = Array.from(list);
    if (incoming.length === 0) return;
    const problems: string[] = [];
    const accepted: File[] = [];
    for (const f of incoming) {
      const bad = checkCommentFile(f);
      if (bad) { problems.push(bad); continue; }
      if (count.current + accepted.length >= MAX_COMMENT_FILES) {
        problems.push(`A comment takes up to ${MAX_COMMENT_FILES} files — ${f.name} was left out`);
        continue;
      }
      accepted.push(f);
    }
    setErrors(problems);
    count.current += accepted.length;
    accepted.forEach((f) => { void upload(f); });
  }, [uploadPath, upload]);

  const remove = useCallback((id: string) => {
    setFiles((fs) => {
      const gone = fs.find((f) => f.id === id);
      if (gone?.preview) { URL.revokeObjectURL(gone.preview); previews.current.delete(gone.preview); }
      return fs.filter((f) => f.id !== id);
    });
    count.current = Math.max(0, count.current - 1);
  }, []);

  /** Forget everything — after the comment is sent, or the box is closed. */
  const clear = useCallback(() => {
    previews.current.forEach((u) => URL.revokeObjectURL(u));
    previews.current.clear();
    setFiles([]); setPending([]); setErrors([]);
    count.current = 0;
  }, []);

  const inputProps = {
    ref: inputRef,
    type: 'file' as const,
    multiple: true,
    hidden: true,
    'aria-label': 'Choose files to attach',
    onChange: (e: ChangeEvent<HTMLInputElement>) => {
      if (e.target.files) addFiles(e.target.files);
      e.target.value = '';           // picking the same file again must still fire
    },
  };

  return {
    enabled: !!uploadPath,
    files, pending, errors,
    uploading: pending.length > 0,
    ids: files.map((f) => f.id),
    addFiles, remove, clear,
    dismissErrors: () => setErrors([]),
    openPicker: () => inputRef.current?.click(),
    inputProps,
  };
}
export type CommentFilesState = ReturnType<typeof useCommentFiles>;

/** Drag-and-drop onto a box, and pasting a screenshot. Spread `handlers` on the box's wrapper. */
export function useFileDrop(files: Pick<CommentFilesState, 'enabled' | 'addFiles'>) {
  const [dragging, setDragging] = useState(false);
  const depth = useRef(0);   // dragenter/leave fire for every child; count them so the overlay doesn't flicker
  const carriesFiles = (e: DragEvent) => Array.from(e.dataTransfer?.types ?? []).includes('Files');
  const handlers = files.enabled ? {
    onDragEnter: (e: DragEvent) => { if (!carriesFiles(e)) return; e.preventDefault(); depth.current += 1; setDragging(true); },
    onDragOver: (e: DragEvent) => { if (!carriesFiles(e)) return; e.preventDefault(); e.dataTransfer.dropEffect = 'copy'; },
    onDragLeave: (e: DragEvent) => {
      if (!carriesFiles(e)) return;
      depth.current = Math.max(0, depth.current - 1);
      if (depth.current === 0) setDragging(false);
    },
    onDrop: (e: DragEvent) => {
      if (!carriesFiles(e)) return;
      e.preventDefault(); depth.current = 0; setDragging(false);
      files.addFiles(e.dataTransfer.files);
    },
    // A screenshot on the clipboard becomes a file; copied text (even with a picture alongside, like
    // cells from a spreadsheet) pastes as text, as usual.
    onPaste: (e: ClipboardEvent) => {
      const list = e.clipboardData?.files;
      if (list && list.length > 0 && !e.clipboardData.getData('text/plain')) { e.preventDefault(); files.addFiles(list); }
    },
  } : {};
  return { dragging, handlers };
}

/** Shown over a box while a file is dragged onto it. */
export function DropOverlay() {
  return (
    <div aria-hidden className="pointer-events-none absolute inset-0 z-10 grid place-items-center rounded-[inherit] border-2 border-dashed border-primary bg-primary/10 text-center">
      <div>
        <div className="text-[14px] font-semibold text-primary">Drop to attach</div>
        <div className="mt-0.5 text-[11.5px] text-primary/80">Pictures show in the comment · other files become a link</div>
      </div>
    </div>
  );
}

/** The 📎 button — for a toolbar or beside a reply box. */
export function AttachButton({ files, className }: { files: CommentFilesState; className?: string }) {
  if (!files.enabled) return null;
  return (
    <>
      <input {...files.inputProps} />
      <button type="button" aria-label="Attach files" title="Attach files"
        onMouseDown={(e) => e.preventDefault()}   // keep the caret in the text box
        onClick={files.openPicker}
        className={cn('grid h-7 w-7 place-items-center rounded text-muted-foreground outline-none hover:bg-muted hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring', className)}>
        <Paperclip aria-hidden className="h-3.5 w-3.5" />
      </button>
    </>
  );
}

/** "Paste, drop, or click to add files" — the line under the text box. */
export function AttachHint({ files }: { files: CommentFilesState }) {
  if (!files.enabled) return null;
  return (
    <button type="button" onClick={files.openPicker}
      className="inline-flex items-center gap-1.5 rounded-md bg-muted/60 px-2.5 py-1.5 text-[12px] text-muted-foreground outline-none hover:bg-muted hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring">
      <Paperclip aria-hidden className="h-3.5 w-3.5" />
      Paste, drop, or click to add files
    </button>
  );
}

/** The files added so far (and the ones still going up), with a remove button, and any problems. */
export function ComposerFileStrip({ files, className }: { files: CommentFilesState; className?: string }) {
  if (files.files.length === 0 && files.pending.length === 0 && files.errors.length === 0) return null;
  return (
    <div className={cn('space-y-1.5', className)}>
      {(files.files.length > 0 || files.pending.length > 0) && (
        <ul aria-label="Attached files" className="flex flex-wrap gap-1.5">
          {files.files.map((f) => (
            <li key={f.id} className="flex max-w-[16rem] items-center gap-1.5 rounded-md border border-border bg-card py-1 pl-1.5 pr-1 text-[12px]">
              {f.is_image && f.preview
                // eslint-disable-next-line @next/next/no-img-element
                ? <img src={f.preview} alt="" className="h-6 w-6 shrink-0 rounded object-cover" />
                : <FileText aria-hidden className="h-4 w-4 shrink-0 text-muted-foreground" />}
              <span className="truncate" title={f.filename}>{f.filename}</span>
              {f.size ? <span className="shrink-0 text-muted-foreground">{formatSize(f.size)}</span> : null}
              <button type="button" aria-label={`Remove ${f.filename}`} onClick={() => files.remove(f.id)}
                className="grid h-5 w-5 shrink-0 place-items-center rounded text-muted-foreground hover:bg-muted hover:text-foreground">
                <X aria-hidden className="h-3 w-3" />
              </button>
            </li>
          ))}
          {files.pending.map((p) => (
            <li key={p.key} aria-busy className="flex max-w-[16rem] items-center gap-1.5 rounded-md border border-dashed border-border bg-muted/40 px-2 py-1 text-[12px] text-muted-foreground">
              <Loader2 aria-hidden className="h-3.5 w-3.5 shrink-0 animate-spin" />
              <span className="truncate" title={p.name}>Uploading {p.name}…</span>
            </li>
          ))}
        </ul>
      )}
      {files.errors.length > 0 && (
        <div role="alert" className="flex items-start gap-2 rounded-md border border-destructive/30 bg-destructive/10 px-2.5 py-1.5 text-[12px] text-destructive">
          <ul className="min-w-0 flex-1 space-y-0.5">
            {files.errors.map((e, i) => <li key={i}>{e}</li>)}
          </ul>
          <button type="button" aria-label="Dismiss" onClick={files.dismissErrors} className="shrink-0 hover:opacity-70">
            <X aria-hidden className="h-3.5 w-3.5" />
          </button>
        </div>
      )}
    </div>
  );
}

// ── in a posted comment ─────────────────────────────────────────────────────

export interface CommentFileItem {
  id: string; filename: string; is_image: boolean; url: string;
  size?: number | null; content_type?: string | null; kind?: string;
}

// A link the object store has signed itself is used as given; one that goes through our API needs
// the person's sign-in, so it is fetched with it.
const isSigned = (url: string) => /^https?:\/\//i.test(url) && !url.startsWith(API_URL);
const absolute = (url: string) => (/^https?:\/\//i.test(url) ? url : `${API_URL}${url}`);

async function fetchFile(url: string): Promise<Blob> {
  const res = await fetch(absolute(url), { headers: { Authorization: `Bearer ${getToken()}` } });
  if (!res.ok) throw new Error(`Couldn’t load the file (${res.status})`);
  return res.blob();
}

async function openFile(file: CommentFileItem, mode: 'open' | 'download') {
  if (isSigned(file.url)) { window.open(file.url, '_blank', 'noopener,noreferrer'); return; }
  const obj = URL.createObjectURL(await fetchFile(file.url));
  if (mode === 'open') {
    window.open(obj, '_blank', 'noopener,noreferrer');
  } else {
    const a = document.createElement('a');
    a.href = obj; a.download = file.filename;
    document.body.appendChild(a); a.click(); a.remove();
  }
  window.setTimeout(() => URL.revokeObjectURL(obj), 60_000);   // long enough for the new tab / download to take it
}

function CommentImage({ file }: { file: CommentFileItem }) {
  const signed = isSigned(file.url);
  const [src, setSrc] = useState<string | null>(signed ? file.url : null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    if (signed) { setSrc(file.url); return; }
    let cancelled = false;
    let obj: string | null = null;
    fetchFile(file.url)
      .then((b) => { if (!cancelled) { obj = URL.createObjectURL(b); setSrc(obj); } })
      .catch(() => { if (!cancelled) setFailed(true); });
    return () => { cancelled = true; if (obj) URL.revokeObjectURL(obj); };
  }, [file.url, signed]);

  if (failed) return <FileLink file={file} />;
  if (!src) {
    return <div aria-busy aria-label={`Loading ${file.filename}`} className="h-24 w-40 animate-pulse rounded-md border border-border bg-muted" />;
  }
  return (
    <button type="button" onClick={() => void openFile(file, 'open')} title={`${file.filename} — open full size`}
      className="block overflow-hidden rounded-md border border-border outline-none focus-visible:ring-2 focus-visible:ring-ring">
      {/* eslint-disable-next-line @next/next/no-img-element */}
      <img src={src} alt={file.filename} loading="lazy" className="max-h-44 max-w-[18rem] object-cover" />
    </button>
  );
}

function FileLink({ file }: { file: CommentFileItem }) {
  return (
    <button type="button" onClick={() => void openFile(file, 'download')} title={`Download ${file.filename}`}
      className="inline-flex max-w-[18rem] items-center gap-1.5 rounded-md border border-border bg-card px-2 py-1 text-[12px] outline-none hover:bg-muted focus-visible:ring-2 focus-visible:ring-ring">
      <FileText aria-hidden className="h-3.5 w-3.5 shrink-0 text-primary" />
      <span className="truncate font-medium text-primary">{file.filename}</span>
      {file.size ? <span className="shrink-0 text-muted-foreground">{formatSize(file.size)}</span> : null}
    </button>
  );
}

/** A posted comment's files: pictures inline (click for full size), anything else as a download link. */
export function CommentFiles({ attachments, className }: { attachments?: CommentFileItem[] | null; className?: string }) {
  const files = (attachments ?? []).filter((a) => !a.kind || a.kind === 'file');
  if (files.length === 0) return null;
  return (
    <div className={cn('mt-1.5 flex flex-wrap items-start gap-1.5', className)}>
      {files.map((f) => (f.is_image ? <CommentImage key={f.id} file={f} /> : <FileLink key={f.id} file={f} />))}
    </div>
  );
}
