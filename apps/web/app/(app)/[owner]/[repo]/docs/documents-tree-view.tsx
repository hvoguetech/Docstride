'use client';

import { KindIcon } from '@/components/artifacts/kind-icon';
import { useState, useRef, useEffect, createContext, useContext } from 'react';
import { useRouter } from 'next/navigation';
import { useQueryClient } from '@tanstack/react-query';
import { toast } from 'sonner';
import { apiFetch, getToken } from '@/lib/use-api';
import { useCurrentUser } from '@/lib/use-current-user';
import { Button } from '@/components/ui/button';
import { Badge } from '@/components/ui/badge';
import { IconTooltip } from '@/components/ui/icon-tooltip';
import { FolderShareDialog } from './folder-share-dialog';
import { DocumentImportTypeDialog } from './document-import-type-dialog';
import { PdfAnnotator } from './pdf-annotator';
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu';
import {
  Dialog, DialogContent, DialogHeader, DialogTitle, DialogDescription,
} from '@/components/ui/dialog';
import {
  ChevronRight, ChevronDown, Folder, FolderOpen, FileText, File, Image, FileCode,
  FolderPlus, FilePlus, Upload, MoreHorizontal, Edit, Trash2, Loader2, Rocket, X,
  Eye, Download, Share2, Highlighter, ChevronsUpDown, ChevronsDownUp,
} from 'lucide-react';
import Link from 'next/link';

const API_URL = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:4000';

// --- Types ---

interface FileItem { id: string; name: string; mimeType: string; folderId: string | null; }
interface DocumentItem { id: string; title: string; folderId: string | null; artifactKind?: string | null; }
interface FolderNode {
  id: string; name: string; path: string; parentId: string | null;
  documentCount: number; children: FolderNode[];
}
interface DocumentsTreeViewProps {
  folders: FolderNode[]; documents: DocumentItem[]; files: FileItem[];
  owner: string; repo: string;
  activeFolderId?: string | null; activeDocId?: string | null;
  // Reuse outside the repo docs surface (atlas #437): `linkBase` overrides the doc/folder href base
  // (default `/{owner}/{repo}/docs`); `readOnly` makes it a navigation-only tree (hides every
  // mutating action + the release/footer/upload controls) so it works against scopes — e.g. the
  // workspace Documents view — that don't have the repo-only endpoints. Defaults preserve behavior.
  linkBase?: string; readOnly?: boolean;
  // Master-detail without navigation (atlas #445): when provided, clicking a document calls this
  // instead of routing to `linkBase/{id}` — the caller shows the doc in a right pane, URL unchanged.
  onSelectDoc?: (id: string) => void;
  // Per-row Share affordances (atlas #437): when provided, a Share button appears on each doc /
  // folder row (even in readOnly nav mode) and calls back — so a scope that manages its OWN sharing
  // (the workspace Documents hub) can open its own dialog against workspace endpoints. Repo docs
  // pass neither, so their tree is unchanged.
  onShareDoc?: (id: string, title: string) => void;
  onShareFolder?: (id: string, name: string) => void;
  // Specs page layout: Expand all / Collapse all / New release from specs become icon buttons in the
  // Explorer header, and the footer's New Document / New Folder / Upload File (already in the page
  // header there) are hidden. Other callers (doc pages, workspace docs) keep the defaults.
  headerIcons?: boolean;
  hideFooterActions?: boolean;
  // Folder names toggle open/closed instead of opening the folder view (Root still links there).
  folderClickToggles?: boolean;
}

type MoveTarget = { kind: 'document' | 'file'; id: string; name: string; folderId: string | null };

// --- Actions context (so menu items deep in the recursion can act without prop-threading) ---

interface TreeActions {
  owner: string; repo: string;
  linkBase: string; readOnly: boolean;
  // Clicking a folder's name just expands / collapses it (no navigation to the folder view).
  folderClickToggles: boolean;
  onSelectDoc?: (id: string) => void;
  onShareDoc?: (id: string, title: string) => void;
  onShareFolder?: (id: string, name: string) => void;
  busy: string | null;
  openFolder: (id: string) => void;
  newDoc: (folderId: string) => void;
  uploadTo: (folderId: string | null) => void;
  newSubfolder: (parentId: string) => void;
  renameFolder: (id: string, current: string) => void;
  deleteFolder: (id: string, name: string) => void;
  shareFolder: (id: string, name: string) => void;
  renameDoc: (id: string, current: string) => void;
  deleteDoc: (id: string, name: string) => void;
  renameFile: (id: string, current: string) => void;
  deleteFile: (id: string, name: string) => void;
  openFile: (file: FileItem) => void;
  downloadFile: (file: FileItem) => void;
  startMove: (t: MoveTarget) => void;
  // Multi-select for "New release from specs".
  selectMode: boolean;
  selectedDocs: Set<string>;
  toggleDoc: (id: string) => void;
}
const TreeActionsContext = createContext<TreeActions | null>(null);
const useTreeActions = () => {
  const ctx = useContext(TreeActionsContext);
  if (!ctx) throw new Error('TreeActions not provided');
  return ctx;
};

// --- Helpers ---

function getFileIcon(mimeType: string) {
  // `mimeType` may be a real MIME type or a bare extension (see fileKind).
  const t = (mimeType || '').toLowerCase();
  if (t.startsWith('image/') || /^(png|jpe?g|gif|svg|webp|bmp|ico|avif)$/.test(t)) return <Image className="h-4 w-4 text-purple-500" />;
  if (t === 'application/pdf' || t === 'pdf') return <FileCode className="h-4 w-4 text-red-500" />;
  if (t.startsWith('text/') || /^(txt|md|markdown|json|csv|log|ya?ml|xml|html|css|js|tsx?|py|sh|sql)$/.test(t)) return <FileText className="h-4 w-4 text-gray-500" />;
  return <File className="h-4 w-4 text-gray-400" />;
}

function flattenFolders(nodes: FolderNode[], acc: { id: string; name: string; depth: number }[] = [], depth = 0) {
  for (const n of nodes) {
    acc.push({ id: n.id, name: n.name, depth });
    flattenFolders(n.children, acc, depth + 1);
  }
  return acc;
}

// --- Folder Node ---

interface FolderNodeComponentProps {
  folder: FolderNode; documents: DocumentItem[]; files: FileItem[];
  owner: string; repo: string; level: number;
  expandedFolders: Set<string>; onToggle: (folderId: string) => void;
  activeFolderId?: string | null; activeDocId?: string | null;
}

function FolderNodeComponent({
  folder, documents, files, owner, repo, level,
  expandedFolders, onToggle, activeFolderId, activeDocId,
}: FolderNodeComponentProps) {
  const a = useTreeActions();
  const isExpanded = expandedFolders.has(folder.id);
  const hasChildren = folder.children.length > 0;
  const folderDocs = documents.filter((d) => d.folderId === folder.id);
  const folderFiles = files.filter((f) => f.folderId === folder.id);
  const hasContent = hasChildren || folderDocs.length > 0;
  const isActive = activeFolderId === folder.id;

  return (
    <div>
      <div
        className={`flex items-center space-x-1 py-1 px-1 rounded-md group cursor-pointer transition-colors ${
          isActive ? 'bg-accent text-accent-foreground' : 'hover:bg-muted/50'
        }`}
        style={{ paddingLeft: `${level * 16 + 4}px` }}
      >
        {hasContent ? (
          <IconTooltip label={isExpanded ? 'Collapse folder' : 'Expand folder'}>
            <button
              type="button"
              className="flex items-center justify-center h-5 w-5 rounded hover:bg-muted shrink-0"
              aria-label={isExpanded ? `Collapse ${folder.name}` : `Expand ${folder.name}`}
              aria-expanded={isExpanded}
              onClick={(e) => { e.stopPropagation(); onToggle(folder.id); }}
            >
              {isExpanded ? <ChevronDown className="h-3.5 w-3.5 text-muted-foreground" />
                          : <ChevronRight className="h-3.5 w-3.5 text-muted-foreground" />}
            </button>
          </IconTooltip>
        ) : (
          <span className="h-5 w-5 shrink-0" />
        )}

        {isExpanded ? <FolderOpen className="h-4 w-4 text-primary shrink-0" />
                    : <Folder className="h-4 w-4 text-primary shrink-0" />}

        {a.readOnly || a.folderClickToggles ? (
          <button
            type="button"
            className="flex-1 text-sm font-medium truncate text-left"
            aria-expanded={isExpanded}
            onClick={() => onToggle(folder.id)}
          >
            {folder.name}
          </button>
        ) : (
          <Link
            href={`${a.linkBase}?folder=${folder.id}`}
            className="flex-1 text-sm font-medium truncate hover:underline"
            onClick={() => { if (!isExpanded) onToggle(folder.id); }}
          >
            {folder.name}
          </Link>
        )}

        {folder.documentCount > 0 && (
          <Badge variant="secondary" className="h-5 px-1.5 text-[10px] font-normal shrink-0">
            {folder.documentCount}
          </Badge>
        )}

        {a.onShareFolder && (
          <IconTooltip label="Share folder">
            <Button
              variant="ghost" size="sm"
              className="h-5 w-5 p-0 opacity-0 group-hover:opacity-100 shrink-0"
              aria-label="Share folder"
              onClick={(e) => { e.stopPropagation(); a.onShareFolder!(folder.id, folder.name); }}
            >
              <Share2 className="h-3.5 w-3.5" />
            </Button>
          </IconTooltip>
        )}

        {!a.readOnly && (
        <DropdownMenu>
          <IconTooltip label="Folder actions">
            <DropdownMenuTrigger asChild>
              <Button variant="ghost" size="sm" className="h-5 w-5 p-0 opacity-0 group-hover:opacity-100 shrink-0" aria-label={`Actions for ${folder.name}`}>
                {a.busy === folder.id ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <MoreHorizontal className="h-3.5 w-3.5" />}
              </Button>
            </DropdownMenuTrigger>
          </IconTooltip>
          <DropdownMenuContent align="end" onCloseAutoFocus={(e) => e.preventDefault()}>
            <DropdownMenuItem onClick={() => a.openFolder(folder.id)}>
              <FolderOpen className="h-4 w-4 mr-2" /> Open Folder
            </DropdownMenuItem>
            <DropdownMenuItem onClick={() => a.newDoc(folder.id)}>
              <FilePlus className="h-4 w-4 mr-2" /> New Document
            </DropdownMenuItem>
            <DropdownMenuItem onClick={() => a.uploadTo(folder.id)}>
              <Upload className="h-4 w-4 mr-2" /> Upload File
            </DropdownMenuItem>
            <DropdownMenuItem onClick={() => a.newSubfolder(folder.id)}>
              <FolderPlus className="h-4 w-4 mr-2" /> New Subfolder
            </DropdownMenuItem>
            <DropdownMenuSeparator />
            <DropdownMenuItem onClick={() => a.renameFolder(folder.id, folder.name)}>
              <Edit className="h-4 w-4 mr-2" /> Rename
            </DropdownMenuItem>
            <DropdownMenuItem onClick={() => a.shareFolder(folder.id, folder.name)}>
              <Share2 className="h-4 w-4 mr-2" /> Share
            </DropdownMenuItem>
            <DropdownMenuItem className="text-red-600" onClick={() => a.deleteFolder(folder.id, folder.name)}>
              <Trash2 className="h-4 w-4 mr-2" /> Delete
            </DropdownMenuItem>
          </DropdownMenuContent>
        </DropdownMenu>
        )}
      </div>

      {isExpanded && (
        <div>
          {folder.children.map((child) => (
            <FolderNodeComponent
              key={child.id} folder={child} documents={documents} files={files}
              owner={owner} repo={repo} level={level + 1}
              expandedFolders={expandedFolders} onToggle={onToggle}
              activeFolderId={activeFolderId} activeDocId={activeDocId}
            />
          ))}
          {folderDocs.map((doc) => (
            <DocRow key={doc.id} doc={doc} owner={owner} repo={repo} level={level + 1} activeDocId={activeDocId} />
          ))}
          {!hasContent && (
            <div className="py-1 text-xs text-muted-foreground" style={{ paddingLeft: `${(level + 1) * 16 + 28}px` }}>
              Empty folder
            </div>
          )}
        </div>
      )}
    </div>
  );
}

// --- Document & File rows (shared between nested + root) ---

function DocRow({ doc, owner, repo, level, activeDocId }: {
  doc: DocumentItem; owner: string; repo: string; level: number; activeDocId?: string | null;
}) {
  const a = useTreeActions();
  return (
    <div
      className={`flex items-center space-x-1 py-1 px-1 rounded-md group transition-colors ${
        activeDocId === doc.id ? 'bg-accent text-accent-foreground' : 'hover:bg-muted/50'
      }`}
      style={{ paddingLeft: `${level * 16 + 4}px` }}
    >
      {a.selectMode ? (
        <input
          type="checkbox"
          className="w-4 h-4 shrink-0 accent-primary cursor-pointer"
          checked={a.selectedDocs.has(doc.id)}
          onChange={() => a.toggleDoc(doc.id)}
          onClick={(e) => e.stopPropagation()}
          aria-label={`Select ${doc.title}`}
        />
      ) : (
        <span className="w-5 shrink-0" />
      )}
      <KindIcon kind={doc.artifactKind} className="h-4 w-4 text-primary shrink-0" />
      {a.selectMode ? (
        <button type="button" onClick={() => a.toggleDoc(doc.id)} className="flex-1 text-sm truncate text-left">
          {doc.title}
        </button>
      ) : a.onSelectDoc ? (
        <button type="button" onClick={() => a.onSelectDoc!(doc.id)} className="flex-1 text-sm truncate text-left hover:underline">
          {doc.title}
        </button>
      ) : (
        <Link href={`${a.linkBase}/${doc.id}`} className="flex-1 text-sm truncate hover:underline">
          {doc.title}
        </Link>
      )}
      {a.onShareDoc && (
        <IconTooltip label="Share document">
          <Button
            variant="ghost" size="sm"
            className="h-5 w-5 p-0 opacity-0 group-hover:opacity-100 shrink-0"
            aria-label="Share document"
            onClick={(e) => { e.stopPropagation(); a.onShareDoc!(doc.id, doc.title); }}
          >
            <Share2 className="h-3.5 w-3.5" />
          </Button>
        </IconTooltip>
      )}
      {!a.readOnly && (
      <DropdownMenu>
        <IconTooltip label="More actions">
          <DropdownMenuTrigger asChild>
            <Button variant="ghost" size="sm" className="h-5 w-5 p-0 opacity-0 group-hover:opacity-100 shrink-0" aria-label={`Actions for ${doc.title}`}>
              {a.busy === doc.id ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <MoreHorizontal className="h-3.5 w-3.5" />}
            </Button>
          </DropdownMenuTrigger>
        </IconTooltip>
        <DropdownMenuContent align="end" onCloseAutoFocus={(e) => e.preventDefault()}>
          <DropdownMenuItem onClick={() => a.renameDoc(doc.id, doc.title)}>
            <Edit className="h-4 w-4 mr-2" /> Rename
          </DropdownMenuItem>
          <DropdownMenuItem onClick={() => a.startMove({ kind: 'document', id: doc.id, name: doc.title, folderId: doc.folderId })}>
            <Folder className="h-4 w-4 mr-2" /> Move
          </DropdownMenuItem>
          <DropdownMenuSeparator />
          <DropdownMenuItem className="text-red-600" onClick={() => a.deleteDoc(doc.id, doc.title)}>
            <Trash2 className="h-4 w-4 mr-2" /> Delete
          </DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>
      )}
    </div>
  );
}

function FileRow({ file, level }: { file: FileItem; level: number }) {
  const a = useTreeActions();
  return (
    <div
      className="flex items-center space-x-1 py-1 px-1 rounded-md group hover:bg-muted/50 transition-colors"
      style={{ paddingLeft: `${level * 16 + 4}px` }}
    >
      <span className="w-5 shrink-0" />
      {getFileIcon(file.mimeType)}
      <button
        type="button"
        onClick={() => a.openFile(file)}
        className="flex-1 text-sm truncate text-left text-foreground/80 hover:text-foreground hover:underline"
        title={`Open ${file.name}`}
      >
        {file.name}
      </button>
      <Badge variant="outline" className="text-[9px] px-1 py-0 shrink-0 text-muted-foreground border-muted-foreground/30" title="Uploaded attachment (not a spec)">File</Badge>
      {!a.readOnly && (
      <DropdownMenu>
        <IconTooltip label="More actions">
          <DropdownMenuTrigger asChild>
            <Button variant="ghost" size="sm" className="h-5 w-5 p-0 opacity-0 group-hover:opacity-100 shrink-0" aria-label={`Actions for ${file.name}`}>
              {a.busy === file.id ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <MoreHorizontal className="h-3.5 w-3.5" />}
            </Button>
          </DropdownMenuTrigger>
        </IconTooltip>
        <DropdownMenuContent align="end" onCloseAutoFocus={(e) => e.preventDefault()}>
          <DropdownMenuItem onClick={() => a.openFile(file)}>
            <Eye className="h-4 w-4 mr-2" /> Open
          </DropdownMenuItem>
          <DropdownMenuItem onClick={() => a.downloadFile(file)}>
            <Download className="h-4 w-4 mr-2" /> Download
          </DropdownMenuItem>
          <DropdownMenuSeparator />
          <DropdownMenuItem onClick={() => a.renameFile(file.id, file.name)}>
            <Edit className="h-4 w-4 mr-2" /> Rename
          </DropdownMenuItem>
          <DropdownMenuItem onClick={() => a.startMove({ kind: 'file', id: file.id, name: file.name, folderId: file.folderId })}>
            <Folder className="h-4 w-4 mr-2" /> Move
          </DropdownMenuItem>
          <DropdownMenuSeparator />
          <DropdownMenuItem className="text-red-600" onClick={() => a.deleteFile(file.id, file.name)}>
            <Trash2 className="h-4 w-4 mr-2" /> Delete
          </DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>
      )}
    </div>
  );
}

// --- Main Tree View ---

// Classify a file for preview. The API's `mimeType` is actually the filename EXTENSION
// (folders._serialize_file uses name.rsplit('.')), so match both real MIME types and bare
// extensions, and fall back to the filename's own extension.
const IMG_EXT = ['png', 'jpg', 'jpeg', 'gif', 'svg', 'webp', 'bmp', 'ico', 'avif'];
const TXT_EXT = ['txt', 'md', 'markdown', 'json', 'csv', 'log', 'yml', 'yaml', 'xml', 'html', 'css', 'js', 'ts', 'tsx', 'py', 'sh', 'sql'];
function fileKind(file: { name: string; mimeType: string }) {
  const ext = (file.name.split('.').pop() || '').toLowerCase();
  const mt = (file.mimeType || '').toLowerCase();
  return {
    isPdf: mt === 'application/pdf' || mt === 'pdf' || ext === 'pdf',
    isImage: mt.startsWith('image/') || IMG_EXT.includes(mt) || IMG_EXT.includes(ext),
    isText: mt.startsWith('text/') || mt === 'application/json' || TXT_EXT.includes(mt) || TXT_EXT.includes(ext),
  };
}

// --- File viewer (in-app preview for PDFs / images / text; download for the rest) ---
// Fetches the bytes with the Authorization header (a browser <iframe>/<a> nav can't send
// it), forcing ?inline=true so the API streams same-origin — no dependency on S3 CORS.

type PreviewFile = { id: string; name: string; mimeType: string };

/** Loads a project file's bytes (with the auth header) as an object URL, plus its text for text files. */
function useFileBlob(file: PreviewFile | null, owner: string, repo: string) {
  const [url, setUrl] = useState<string | null>(null);
  const [text, setText] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!file) return;
    let objectUrl: string | null = null;
    let cancelled = false;
    setLoading(true); setError(null); setUrl(null); setText(null);
    (async () => {
      try {
        const token = getToken();
        const res = await fetch(
          `${API_URL}/api/v1/repos/${owner}/${repo}/folders/files/${file.id}/download?inline=true`,
          { headers: token ? { Authorization: `Bearer ${token}` } : undefined },
        );
        if (!res.ok) throw new Error(`Could not load file (${res.status})`);
        const blob = await res.blob();
        if (cancelled) return;
        objectUrl = URL.createObjectURL(blob);
        setUrl(objectUrl);
        if (fileKind(file).isText) {
          setText(await blob.text());
        }
      } catch (e: any) {
        if (!cancelled) setError(e?.message || 'Could not load file');
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => { cancelled = true; if (objectUrl) URL.revokeObjectURL(objectUrl); };
  }, [file, owner, repo]);

  return { url, text, loading, error };
}

/** The preview itself: PDF (or its annotator), image, text, or a download prompt. */
function FileBody({ file, owner, repo, url, text, loading, error, annotating }: {
  file: PreviewFile | null; owner: string; repo: string;
  url: string | null; text: string | null; loading: boolean; error: string | null; annotating: boolean;
}) {
  const kind = file ? fileKind(file) : { isPdf: false, isImage: false, isText: false };
  return (
    <>
      {loading && (
        <div className="flex h-full items-center justify-center">
          <Loader2 className="h-6 w-6 animate-spin text-muted-foreground" />
        </div>
      )}
      {error && !loading && (
        <div className="flex h-full items-center justify-center px-6 text-center text-sm text-destructive">{error}</div>
      )}
      {!loading && !error && url && (
        kind.isPdf ? (
          annotating && file ? (
            <PdfAnnotator owner={owner} repo={repo} fileId={file.id} fileName={file.name} blobUrl={url} />
          ) : (
            <iframe src={url} title={file?.name} className="h-full w-full border-0" />
          )
        ) : kind.isImage ? (
          <div className="flex h-full items-center justify-center p-4">
            {/* object URL preview; next/image adds no value for a blob */}
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img src={url} alt={file?.name} className="max-h-full max-w-full object-contain" />
          </div>
        ) : text !== null ? (
          <pre className="whitespace-pre-wrap break-words p-4 font-mono text-xs">{text}</pre>
        ) : (
          <div className="flex h-full flex-col items-center justify-center gap-3 text-sm text-muted-foreground">
            <File className="h-10 w-10" />
            <p>Preview isn&apos;t available for this file type.</p>
            <Button size="sm" asChild><a href={url} download={file?.name}>Download {file?.name}</a></Button>
          </div>
        )
      )}
    </>
  );
}

/**
 * A project file shown inline (e.g. in an editor tab): a one-line bar — `header` on the left;
 * Annotate (PDFs), Open in new tab and Download on the right — over the preview.
 */
export function FilePreview({ file, owner, repo, header }: {
  file: PreviewFile; owner: string; repo: string; header?: React.ReactNode;
}) {
  const blob = useFileBlob(file, owner, repo);
  const [annotating, setAnnotating] = useState(false);
  const isPdf = fileKind(file).isPdf;
  return (
    <div className="flex min-w-0 flex-1 flex-col overflow-hidden">
      <div className="flex shrink-0 items-center gap-2 border-b py-1.5 pr-3">
        <div className="min-w-0 flex-1">{header}</div>
        {blob.url && (
          <div className="flex shrink-0 items-center gap-1">
            {isPdf && (
              <IconTooltip label={annotating ? 'Preview' : 'Annotate'}>
                <Button variant={annotating ? 'secondary' : 'ghost'} size="sm" className="h-8 w-8 p-0" onClick={() => setAnnotating((v) => !v)} aria-label={annotating ? 'Preview' : 'Annotate'}>
                  <Highlighter className="h-4 w-4" />
                </Button>
              </IconTooltip>
            )}
            <IconTooltip label="Open in new tab">
              <Button variant="ghost" size="sm" className="h-8 w-8 p-0" asChild>
                <a href={blob.url} target="_blank" rel="noopener noreferrer" aria-label="Open in new tab"><Eye className="h-4 w-4" /></a>
              </Button>
            </IconTooltip>
            <IconTooltip label="Download">
              <Button variant="ghost" size="sm" className="h-8 w-8 p-0" asChild>
                <a href={blob.url} download={file.name} aria-label="Download"><Download className="h-4 w-4" /></a>
              </Button>
            </IconTooltip>
          </div>
        )}
      </div>
      <div className="min-h-0 flex-1 overflow-auto bg-muted/30">
        <FileBody file={file} owner={owner} repo={repo} {...blob} annotating={annotating} />
      </div>
    </div>
  );
}

export function FileViewerDialog({ file, owner, repo, onClose }: {
  file: PreviewFile | null;
  owner: string; repo: string; onClose: () => void;
}) {
  const { url, text, loading, error } = useFileBlob(file, owner, repo);
  const [annotating, setAnnotating] = useState(false);
  useEffect(() => { setAnnotating(false); }, [file]);

  const isPdf = file ? fileKind(file).isPdf : false;

  return (
    <Dialog open={!!file} onOpenChange={(o) => { if (!o) onClose(); }}>
      <DialogContent className="max-w-5xl w-[92vw] h-[88vh] flex flex-col p-0 gap-0">
        <DialogHeader className="flex-row items-center justify-between space-y-0 border-b px-4 py-3">
          <div className="min-w-0">
            <DialogTitle className="truncate text-base">{file?.name}</DialogTitle>
            <DialogDescription className="text-xs">{file?.mimeType}</DialogDescription>
          </div>
          {url && (
            <div className="flex items-center gap-2 pr-6">
              {isPdf && (
                <Button variant={annotating ? 'default' : 'outline'} size="sm" onClick={() => setAnnotating((v) => !v)}>
                  <Highlighter className="h-4 w-4 mr-1.5" />{annotating ? 'Preview' : 'Annotate'}
                </Button>
              )}
              <Button variant="outline" size="sm" asChild>
                <a href={url} target="_blank" rel="noopener noreferrer">Open in new tab</a>
              </Button>
              <Button variant="outline" size="sm" asChild>
                <a href={url} download={file?.name}><Download className="h-4 w-4 mr-1.5" />Download</a>
              </Button>
            </div>
          )}
        </DialogHeader>
        <div className="min-h-0 flex-1 overflow-auto bg-muted/30">
          <FileBody file={file} owner={owner} repo={repo} url={url} text={text} loading={loading} error={error} annotating={annotating} />
        </div>
      </DialogContent>
    </Dialog>
  );
}

export function DocumentsTreeView({
  folders, documents, files, owner, repo, activeFolderId, activeDocId,
  linkBase, readOnly = false, onSelectDoc, onShareDoc, onShareFolder,
  headerIcons = false, hideFooterActions = false, folderClickToggles = false,
}: DocumentsTreeViewProps) {
  const docsBase = linkBase ?? `/${owner}/${repo}/docs`;
  const router = useRouter();
  const queryClient = useQueryClient();
  const [expandedFolders, setExpandedFolders] = useState<Set<string>>(new Set());
  const [busy, setBusy] = useState<string | null>(null);
  const [moveTarget, setMoveTarget] = useState<MoveTarget | null>(null);
  const [sharingFolder, setSharingFolder] = useState<{ id: string; name: string } | null>(null);
  const [viewFile, setViewFile] = useState<FileItem | null>(null);
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const uploadFolderRef = useRef<string | null>(null);
  const importInputRef = useRef<HTMLInputElement | null>(null);
  // Multi-select for "New release from specs".
  const [selectMode, setSelectMode] = useState(false);
  const [selectedDocs, setSelectedDocs] = useState<Set<string>>(new Set());
  const [creatingRelease, setCreatingRelease] = useState(false);

  const base = `/repos/${owner}/${repo}`;
  // Owner-only bulk backfill (import all existing uploaded files as specs). Best-effort
  // client gate (repo owner === URL owner); the endpoint enforces workspace-owner.
  const { user } = useCurrentUser();
  const isOwner = !!user && user.username === owner;
  const [backfilling, setBackfilling] = useState(false);
  // A file chosen for spec-import, awaiting its document TYPE (opens the type-picker dialog).
  const [pendingImport, setPendingImport] = useState<File | null>(null);
  // Import / Import all CTAs hidden per product request. Flip to true to re-enable
  // (import machinery + handlers below are left intact).
  const SHOW_IMPORT_CTAS = false;

  const toggleDoc = (id: string) => setSelectedDocs((prev) => {
    const next = new Set(prev);
    next.has(id) ? next.delete(id) : next.add(id);
    return next;
  });
  const exitSelect = () => { setSelectMode(false); setSelectedDocs(new Set()); };

  const createReleaseFromSpecs = async () => {
    if (selectedDocs.size === 0 || creatingRelease) return;
    setCreatingRelease(true);
    try {
      const rel = await apiFetch<{ id: string }>(`${base}/releases`, {
        method: 'POST',
        body: JSON.stringify({ spec_document_ids: Array.from(selectedDocs) }),
      });
      exitSelect();
      router.push(`/${owner}/${repo}/releases/${rel.id}`);
    } catch (e: any) {
      toast.error(e?.message || 'Failed to create release from specs');
    } finally {
      setCreatingRelease(false);
    }
  };
  const refresh = () => {
    queryClient.invalidateQueries({ queryKey: ['folders', owner, repo] });
    queryClient.invalidateQueries({ queryKey: ['docs', owner, repo] });
  };

  // Direct download (no preview): fetch bytes with auth, then save via an object URL.
  async function downloadFileNow(file: FileItem) {
    setBusy(file.id);
    try {
      const token = getToken();
      const res = await fetch(
        `${API_URL}/api/v1/repos/${owner}/${repo}/folders/files/${file.id}/download?inline=true`,
        { headers: token ? { Authorization: `Bearer ${token}` } : undefined },
      );
      if (!res.ok) throw new Error(`Download failed (${res.status})`);
      const blob = await res.blob();
      const objectUrl = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = objectUrl;
      a.download = file.name;
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(objectUrl), 10000);
    } catch (e: any) {
      toast.error(e?.message || 'Download failed');
    } finally {
      setBusy(null);
    }
  }

  async function run(id: string, fn: () => Promise<void>, okMsg?: string) {
    setBusy(id);
    try {
      await fn();
      if (okMsg) toast.success(okMsg);
      refresh();
    } catch (e: any) {
      toast.error(e?.message || 'Action failed');
    } finally {
      setBusy(null);
    }
  }

  const actions: TreeActions = {
    owner, repo, busy,
    linkBase: docsBase, readOnly, folderClickToggles, onSelectDoc, onShareDoc, onShareFolder,
    selectMode, selectedDocs, toggleDoc,
    // Stay on the page the tree is shown on (docsBase = linkBase, default the project's Specs page).
    openFolder: (id) => router.push(`${docsBase}?folder=${id}`),
    newDoc: (folderId) => router.push(folderId ? `${docsBase}?folder=${folderId}&new=document` : `${docsBase}?new=document`),
    uploadTo: (folderId) => { uploadFolderRef.current = folderId; fileInputRef.current?.click(); },
    newSubfolder: (parentId) => {
      const name = window.prompt('New subfolder name:')?.trim();
      if (!name) return;
      run(parentId, async () => {
        await apiFetch(`${base}/folders`, { method: 'POST', body: JSON.stringify(parentId ? { name, parent_id: parentId } : { name }) });
      }, 'Subfolder created');
    },
    renameFolder: (id, current) => {
      const name = window.prompt('Rename folder:', current)?.trim();
      if (!name || name === current) return;
      run(id, async () => { await apiFetch(`${base}/folders/${id}`, { method: 'PATCH', body: JSON.stringify({ name }) }); }, 'Folder renamed');
    },
    deleteFolder: (id, name) => {
      if (!window.confirm(`Delete folder "${name}" and its contents? This cannot be undone.`)) return;
      run(id, async () => { await apiFetch(`${base}/folders/${id}`, { method: 'DELETE' }); }, 'Folder deleted');
    },
    shareFolder: (id, name) => setSharingFolder({ id, name }),
    renameDoc: (id, current) => {
      const title = window.prompt('Rename document:', current)?.trim();
      if (!title || title === current) return;
      run(id, async () => { await apiFetch(`${base}/documents/${id}`, { method: 'PATCH', body: JSON.stringify({ title }) }); }, 'Document renamed');
    },
    deleteDoc: (id, name) => {
      if (!window.confirm(`Delete document "${name}"? This cannot be undone.`)) return;
      run(id, async () => { await apiFetch(`${base}/documents/${id}`, { method: 'DELETE' }); }, 'Document deleted');
    },
    renameFile: (id, current) => {
      const name = window.prompt('Rename file:', current)?.trim();
      if (!name || name === current) return;
      run(id, async () => { await apiFetch(`${base}/folders/files/${id}`, { method: 'PATCH', body: JSON.stringify({ name }) }); }, 'File renamed');
    },
    deleteFile: (id, name) => {
      if (!window.confirm(`Delete file "${name}"? This cannot be undone.`)) return;
      run(id, async () => { await apiFetch(`${base}/folders/files/${id}`, { method: 'DELETE' }); }, 'File deleted');
    },
    openFile: (file) => setViewFile(file),
    downloadFile: (file) => downloadFileNow(file),
    startMove: (t) => setMoveTarget(t),
  };

  async function handleUpload(e: React.ChangeEvent<HTMLInputElement>) {
    const list = e.target.files;
    if (!list || list.length === 0) return;
    const folderId = uploadFolderRef.current;
    const token = typeof window !== 'undefined' ? localStorage.getItem('authToken') : null;
    setBusy(folderId || 'root');
    try {
      for (const file of Array.from(list)) {
        const fd = new FormData();
        fd.append('file', file);
        if (folderId) fd.append('folder_id', folderId);
        const res = await fetch(`${API_URL}/api/v1/repos/${owner}/${repo}/folders/files`, {
          method: 'POST', headers: token ? { Authorization: `Bearer ${token}` } : undefined, body: fd,
        });
        if (!res.ok) throw new Error(`Upload failed (${res.status})`);
      }
      toast.success('Uploaded');
      refresh();
    } catch (err: any) {
      toast.error(err?.message || 'Upload failed');
    } finally {
      setBusy(null);
      if (fileInputRef.current) fileInputRef.current.value = '';
    }
  }

  // Import a parseable file (.md/.html/.pdf/.docx) AS A SPEC DOCUMENT (not a file attachment) so it
  // shows up in Specs. On file-select we first ask the document TYPE (category) — that choice drives
  // the per-type structure linter — then runImport() POSTs to /documents/import with the category.
  function handleImportSpec(e: React.ChangeEvent<HTMLInputElement>) {
    const list = e.target.files;
    if (list && list.length > 0) setPendingImport(list[0]);
    if (importInputRef.current) importInputRef.current.value = '';
  }

  async function runImport(file: File, categorySlug: string | null) {
    const token = typeof window !== 'undefined' ? localStorage.getItem('authToken') : null;
    setBusy('root');
    try {
      const fd = new FormData();
      fd.append('file', file);
      if (categorySlug) fd.append('category', categorySlug);
      const res = await fetch(`${API_URL}/api/v1/repos/${owner}/${repo}/documents/import`, {
        method: 'POST', headers: token ? { Authorization: `Bearer ${token}` } : undefined, body: fd,
      });
      if (!res.ok) {
        let detail = `Import failed (${res.status})`;
        try { const j = await res.json(); if (j?.detail) detail = j.detail; } catch { /* ignore */ }
        throw new Error(detail);
      }
      const doc = await res.json();
      toast.success(categorySlug ? `Imported as ${categorySlug.replace(/-/g, ' ')}` : 'Imported as spec document');
      refresh();
      if (doc?.id) {
        router.push(`/${owner}/${repo}/docs/${doc.id}`);
        // Surface the per-type structure linter (computed on read; atlas #372) as a toast.
        apiFetch<{ checked: boolean; conforms: boolean; missing?: string[]; issues?: unknown[] }>(
          `${base}/documents/${doc.id}/structure-lint`,
        ).then((r) => {
          if (!r?.checked) return;
          if (r.conforms) { toast.success('Structure ✓ — all required sections present'); return; }
          const n = r.issues?.length ?? r.missing?.length ?? 0;
          const miss = r.missing?.length
            ? ` — missing: ${r.missing.slice(0, 3).join(', ')}${r.missing.length > 3 ? '…' : ''}`
            : '';
          toast.warning(`Structure: ${n} issue${n === 1 ? '' : 's'}${miss}`);
        }).catch(() => { /* linter is best-effort */ });
      }
    } catch (err: any) {
      toast.error(err?.message || 'Import failed');
    } finally {
      setBusy(null);
    }
  }

  // Owner-only bulk backfill: import ALL existing uploaded parseable files as spec docs.
  async function handleBackfill() {
    if (!window.confirm(
      'Import all existing uploaded files (.md/.html/.pdf/.docx) in this repo as spec documents? Files already imported are skipped.'
    )) return;
    setBackfilling(true);
    try {
      const res = await apiFetch<{ counts: { imported: number; skipped: number; failed: number } }>(
        `${base}/documents/import-existing-files`,
        { method: 'POST' },
      );
      const c = res?.counts;
      toast.success(
        `Imported ${c?.imported ?? 0} · skipped ${c?.skipped ?? 0}${c?.failed ? ` · failed ${c.failed}` : ''}`
      );
      refresh();
    } catch (err: any) {
      toast.error(err?.message || 'Import failed');
    } finally {
      setBackfilling(false);
    }
  }

  async function doMove(destFolderId: string | null) {
    if (!moveTarget) return;
    const t = moveTarget;
    setMoveTarget(null);
    await run(t.id, async () => {
      const path = t.kind === 'document' ? `${base}/documents/${t.id}` : `${base}/folders/files/${t.id}`;
      await apiFetch(path, { method: 'PATCH', body: JSON.stringify({ folder_id: destFolderId }) });
    }, `Moved "${t.name}"`);
  }

  const handleToggle = (folderId: string) => {
    setExpandedFolders((prev) => {
      const next = new Set(prev);
      next.has(folderId) ? next.delete(folderId) : next.add(folderId);
      return next;
    });
  };
  const collectAllIds = (items: FolderNode[]): string[] =>
    items.flatMap((i) => [i.id, ...collectAllIds(i.children)]);
  const expandAll = () => setExpandedFolders(new Set(collectAllIds(folders)));
  const collapseAll = () => setExpandedFolders(new Set());

  const rootDocs = documents.filter((d) => d.folderId === null);
  const rootFiles = files.filter((f) => f.folderId === null);
  const folderOptions = flattenFolders(folders);

  return (
    <TreeActionsContext.Provider value={actions}>
      <input ref={fileInputRef} type="file" multiple className="hidden" onChange={handleUpload} />
      <input ref={importInputRef} type="file" accept=".md,.markdown,.txt,.html,.htm,.pdf,.docx" className="hidden" onChange={handleImportSpec} />
      <DocumentImportTypeDialog
        owner={owner}
        repo={repo}
        fileName={pendingImport?.name}
        open={pendingImport !== null}
        onPick={(slug) => { const f = pendingImport; setPendingImport(null); if (f) runImport(f, slug); }}
        onCancel={() => setPendingImport(null)}
      />
      <FileViewerDialog file={viewFile} owner={owner} repo={repo} onClose={() => setViewFile(null)} />
      <FolderShareDialog
        owner={owner}
        repo={repo}
        folderId={sharingFolder?.id ?? null}
        folderName={sharingFolder?.name}
        open={sharingFolder !== null}
        onOpenChange={(o) => { if (!o) setSharingFolder(null); }}
      />

      <div className="space-y-2">
        <div className="flex items-center justify-between px-1">
          <span className="text-xs font-semibold uppercase tracking-wider text-muted-foreground">Explorer</span>
          <div className="flex items-center space-x-0.5">
            {SHOW_IMPORT_CTAS && (
              <>
                <Button variant="ghost" size="sm" className="h-6 px-1.5 text-xs"
                        onClick={() => importInputRef.current?.click()}
                        title="Import a .md / .html / .pdf / .docx file as a spec document">Import</Button>
                {isOwner && (
                  <Button variant="ghost" size="sm" className="h-6 px-1.5 text-xs"
                          onClick={handleBackfill} disabled={backfilling}
                          title="Import ALL existing uploaded files in this repo as spec documents (workspace owner only)">
                    {backfilling ? '…' : 'Import all'}
                  </Button>
                )}
              </>
            )}
            {headerIcons ? (
              <>
                <IconTooltip label="Expand all folders">
                  <Button variant="ghost" size="sm" className="h-7 w-7 p-0 text-muted-foreground hover:text-foreground"
                          onClick={expandAll} aria-label="Expand all folders">
                    <ChevronsUpDown className="h-4 w-4" />
                  </Button>
                </IconTooltip>
                <IconTooltip label="Collapse all folders">
                  <Button variant="ghost" size="sm" className="h-7 w-7 p-0 text-muted-foreground hover:text-foreground"
                          onClick={collapseAll} aria-label="Collapse all folders">
                    <ChevronsDownUp className="h-4 w-4" />
                  </Button>
                </IconTooltip>
                {!readOnly && !selectMode && (
                  <IconTooltip label="New release from specs">
                    <Button variant="ghost" size="sm" className="h-7 w-7 p-0 text-muted-foreground hover:text-foreground"
                            onClick={() => setSelectMode(true)} aria-label="New release from specs">
                      <Rocket className="h-4 w-4" />
                    </Button>
                  </IconTooltip>
                )}
              </>
            ) : (
              <>
                <Button variant="ghost" size="sm" className="h-6 px-1.5 text-xs" onClick={expandAll}>Expand</Button>
                <Button variant="ghost" size="sm" className="h-6 px-1.5 text-xs" onClick={collapseAll}>Collapse</Button>
              </>
            )}
          </div>
        </div>

        {/* Multi-select → New release from specs */}
        {!readOnly && (selectMode ? (
          <div className="flex items-center gap-1 px-1 py-1 rounded-md bg-muted/50">
            <Button size="sm" className="h-6 px-2 text-xs flex-1"
                    disabled={selectedDocs.size === 0 || creatingRelease}
                    onClick={createReleaseFromSpecs}>
              {creatingRelease ? <Loader2 className="h-3 w-3 mr-1 animate-spin" /> : <Rocket className="h-3 w-3 mr-1" />}
              New release from specs{selectedDocs.size > 0 ? ` (${selectedDocs.size})` : ''}
            </Button>
            <IconTooltip label="Cancel selection">
              <Button variant="ghost" size="sm" className="h-6 w-6 p-0" aria-label="Cancel selection" onClick={exitSelect}>
                <X className="h-3.5 w-3.5" />
              </Button>
            </IconTooltip>
          </div>
        ) : headerIcons ? null : (
          <Button variant="ghost" size="sm" className="w-full justify-start h-7 text-xs text-muted-foreground"
                  onClick={() => setSelectMode(true)}>
            <Rocket className="h-3.5 w-3.5 mr-2" /> New release from specs
          </Button>
        ))}

        <div className="px-1 text-[10px] font-semibold uppercase tracking-wider text-muted-foreground/70">
          {selectMode ? 'Select specs to include' : 'Documents'}
        </div>
        <div className="space-y-0.5">
          <Link
            href={docsBase}
            className={`flex items-center space-x-1 py-1 px-1 rounded-md text-sm font-medium transition-colors ${
              !activeFolderId && !activeDocId ? 'bg-accent text-accent-foreground' : 'hover:bg-muted/50'
            }`}
          >
            <Folder className="h-4 w-4 text-primary" />
            <span>Root</span>
          </Link>

          {folders.map((folder) => (
            <FolderNodeComponent
              key={folder.id} folder={folder} documents={documents} files={files}
              owner={owner} repo={repo} level={0}
              expandedFolders={expandedFolders} onToggle={handleToggle}
              activeFolderId={activeFolderId} activeDocId={activeDocId}
            />
          ))}

          {rootDocs.map((doc) => (
            <DocRow key={doc.id} doc={doc} owner={owner} repo={repo} level={0} activeDocId={activeDocId} />
          ))}
        </div>

        {/* Attachments — uploaded files, kept separate from the spec documents above. */}
        {files.length > 0 && (
          <div className="pt-2">
            <div className="px-1 mb-0.5 text-[10px] font-semibold uppercase tracking-wider text-muted-foreground/70">
              Attachments ({files.length})
            </div>
            <div className="space-y-0.5">
              {files.map((file) => (
                <FileRow key={file.id} file={file} level={0} />
              ))}
            </div>
          </div>
        )}

        {!readOnly && !hideFooterActions && (
        <div className="space-y-1 pt-3 border-t">
          <Button variant="ghost" size="sm" className="w-full justify-start h-7 text-xs text-muted-foreground"
                  onClick={() => actions.newDoc('')}>
            <FilePlus className="h-3.5 w-3.5 mr-2" /> New Document
          </Button>
          <Button variant="ghost" size="sm" className="w-full justify-start h-7 text-xs text-muted-foreground"
                  onClick={() => actions.newSubfolder('')}>
            <FolderPlus className="h-3.5 w-3.5 mr-2" /> New Folder
          </Button>
          <Button variant="ghost" size="sm" className="w-full justify-start h-7 text-xs text-muted-foreground"
                  onClick={() => actions.uploadTo(null)}>
            <Upload className="h-3.5 w-3.5 mr-2" /> Upload File
          </Button>
        </div>
        )}
      </div>

      {/* Move dialog — folder picker */}
      <Dialog open={moveTarget !== null} onOpenChange={(o) => { if (!o) setMoveTarget(null); }}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Move “{moveTarget?.name}”</DialogTitle>
            <DialogDescription>Choose a destination folder.</DialogDescription>
          </DialogHeader>
          <div className="max-h-72 overflow-y-auto space-y-0.5">
            <button
              className="w-full text-left text-sm rounded-md px-2 py-1.5 hover:bg-muted disabled:opacity-50"
              disabled={moveTarget?.folderId === null}
              onClick={() => doMove(null)}
            >
              <Folder className="h-4 w-4 mr-2 inline text-primary" /> Root
            </button>
            {folderOptions.map((f) => (
              <button
                key={f.id}
                className="w-full text-left text-sm rounded-md px-2 py-1.5 hover:bg-muted disabled:opacity-50"
                disabled={moveTarget?.folderId === f.id}
                onClick={() => doMove(f.id)}
              >
                <Folder className="h-4 w-4 mr-2 inline text-primary" />
                <span style={{ paddingLeft: `${f.depth * 12}px` }}>{f.name}</span>
              </button>
            ))}
          </div>
        </DialogContent>
      </Dialog>
    </TreeActionsContext.Provider>
  );
}
