'use client';
import { formatDate } from '@/lib/format-date';
import { KindPicker } from '@/components/artifacts/kind-picker';
import { getEditor, isVisualKind } from '@/lib/editors/registry';
import type { ArtifactKind } from '@/lib/editors/types';
import { ARTIFACT_EDITORS_ENABLED } from '@/lib/editors/feature-flag';

import { useEffect, useRef, useState } from 'react';
import { useParams, useRouter, useSearchParams } from 'next/navigation';
import { apiFetch, getToken, API_URL } from '@/lib/use-api';
import { useApiQuery } from '@/lib/api-query';
import { queryKeys } from '@/lib/query-keys';
import { useQueryClient } from '@tanstack/react-query';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Badge } from '@/components/ui/badge';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Checkbox } from '@/components/ui/checkbox';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select';
import { Separator } from '@/components/ui/separator';
import { Avatar, AvatarFallback } from '@/components/ui/avatar';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
import { DocumentsTreeView, FileViewerDialog } from './documents-tree-view';
import { DocsOverview } from './docs-overview';
import { DocHeaderRow, DocWorkspace } from './[docId]/doc-workspace';
import { WorkflowPicker } from './workflow-picker';
import { Skeleton } from '@/components/ui/skeleton';
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu';
import {
  FileText,
  Folder,
  File,
  Image,
  FileCode,
  FilePlus,
  FolderPlus,
  Upload,
  Search,
  Paperclip,
  Plus,
  ChevronDown,
} from 'lucide-react';
import Link from 'next/link';
import { toast } from 'sonner';
import { cn } from '@/lib/utils';
import { IconTooltip } from '@/components/ui/icon-tooltip';

// --- Types ---

interface FolderData {
  id: string;
  name: string;
  path: string;
  parentId: string | null;
  documentCount: number;
  children: FolderData[];
}

interface ApiDocument {
  id: string;
  title: string;
  folder_id: string | null;
  author_id: string;
  context_type?: string;
  context_status?: string;
  category_slug?: string | null;
  category_name?: string | null;
  is_template?: boolean;
  artifact_kind?: string | null;
  current_revision?: {
    id: string;
    revision_number: number;
    editor_id: string;
    summary: string;
    created_at: string;
  } | null;
  created_at: string;
  updated_at: string;
}

interface DocCategory {
  id: string;
  slug: string;
  name: string;
  description?: string | null;
  default_context_type: string;
  is_builtin: boolean;
}

// Human-facing editorial category (distinct from the context-type taxonomy above).
function CategoryBadge({ name, isTemplate }: { name?: string | null; isTemplate?: boolean }) {
  if (!name && !isTemplate) return null;
  return (
    <>
      {name && (
        <Badge variant="outline" className="text-[10px] px-1.5 shrink-0 bg-primary/10 text-primary border-primary/30 dark:bg-primary/15">
          {name}
        </Badge>
      )}
      {isTemplate && (
        <Badge variant="outline" className="text-[10px] px-1.5 shrink-0 bg-muted text-muted-foreground">
          Template
        </Badge>
      )}
    </>
  );
}

interface ApiFolder {
  id: string;
  name: string;
  path: string;
  parent_id: string | null;
  document_count?: number;
  children?: ApiFolder[];
}

interface DocumentsResponse {
  documents: ApiDocument[];
  total: number;
}

// --- Helpers ---

// The /folders API returns a FLAT list (each item carries parent_id); nest it into a tree by
// parent so subfolders render under their parent instead of all collapsing to root. (Previously
// this mapped 1:1 and read a non-existent f.children, so every folder became a root node.)
function buildFolderTree(apiFolders: ApiFolder[]): FolderData[] {
  const nodes = new Map<string, FolderData>();
  for (const f of apiFolders) {
    nodes.set(f.id, {
      id: f.id,
      name: f.name,
      path: f.path || f.name,
      parentId: f.parent_id || null,
      documentCount: f.document_count || 0,
      children: [],
    });
  }
  const roots: FolderData[] = [];
  for (const node of nodes.values()) {
    const parent = node.parentId ? nodes.get(node.parentId) : undefined;
    if (parent) parent.children.push(node);
    else roots.push(node); // no parent, or parent missing → top level
  }
  return roots;
}

function mapApiDocument(d: ApiDocument): any {
  return {
    id: d.id,
    title: d.title,
    folderId: d.folder_id || null,
    artifactKind: d.artifact_kind || 'markdown',
    contextType: d.context_type || 'durable_knowledge',
    contextStatus: d.context_status || 'active',
    categorySlug: d.category_slug || null,
    categoryName: d.category_name || null,
    isTemplate: Boolean(d.is_template),
    author: { username: d.author_id || 'unknown', avatarUrl: null },
    currentRevision: d.current_revision
      ? {
          id: d.current_revision.id,
          revisionNumber: d.current_revision.revision_number,
          editorId: d.current_revision.editor_id,
          summary: d.current_revision.summary || '',
          createdAt: d.current_revision.created_at,
        }
      : {
          id: 'rev-0',
          revisionNumber: 1,
          editorId: d.author_id || 'unknown',
          summary: '',
          createdAt: d.created_at,
        },
    createdAt: d.created_at,
    updatedAt: d.updated_at,
  };
}

function formatFileSize(bytes: number) {
  if (bytes === 0) return '0 B';
  const k = 1024;
  const sizes = ['B', 'KB', 'MB', 'GB'];
  const i = Math.floor(Math.log(bytes) / Math.log(k));
  return parseFloat((bytes / Math.pow(k, i)).toFixed(1)) + ' ' + sizes[i];
}

function formatRelativeDate(dateStr: string) {
  const date = new Date(dateStr);
  const now = new Date();
  const diffMs = now.getTime() - date.getTime();
  const diffDays = Math.floor(diffMs / (1000 * 60 * 60 * 24));
  if (diffDays === 0) return 'Today';
  if (diffDays === 1) return 'Yesterday';
  if (diffDays < 7) return `${diffDays} days ago`;
  if (diffDays < 30) {
    const weeks = Math.floor(diffDays / 7);
    return `${weeks} ${weeks === 1 ? 'week' : 'weeks'} ago`;
  }
  return formatDate(date);
}

function getFileTypeIcon(mimeType: string) {
  if (mimeType.startsWith('image/')) return <Image className="h-5 w-5 text-purple-500" />;
  if (mimeType === 'application/pdf') return <FileCode className="h-5 w-5 text-red-500" />;
  return <File className="h-5 w-5 text-gray-400" />;
}

function getFileTypeLabel(mimeType: string) {
  if (mimeType.startsWith('image/')) return 'Image';
  if (mimeType === 'application/pdf') return 'PDF';
  if (mimeType.startsWith('text/')) return 'Text';
  return 'File';
}

// Multipart upload — apiFetch forces a JSON Content-Type, so we use raw fetch
// with FormData and the same Authorization header apiFetch attaches.
async function uploadFileToFolder(
  owner: string,
  repo: string,
  file: File,
  folderId?: string | null
): Promise<void> {
  const token = getToken();
  const formData = new FormData();
  formData.append('file', file);
  if (folderId) formData.append('folder_id', folderId);

  const res = await fetch(`${API_URL}/api/v1/repos/${owner}/${repo}/folders/files`, {
    method: 'POST',
    headers: token ? { Authorization: `Bearer ${token}` } : undefined,
    body: formData,
  });

  if (!res.ok) {
    let detail = `Upload failed (${res.status})`;
    try {
      const data = await res.json();
      detail = data.detail || detail;
    } catch {}
    throw new Error(detail);
  }
}

// --- Page ---

// Header tabs: Specs (tree + overview), Files (uploaded attachments), Folders.
type DocsTab = 'specs' | 'files' | 'folders';

export default function DocsPage() {
  const params = useParams<{ owner: string; repo: string }>();
  const owner = params.owner;
  const repo = params.repo;
  const router = useRouter();
  const [creatingDoc, setCreatingDoc] = useState(false);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const [uploading, setUploading] = useState(false);
  const [showNewFolder, setShowNewFolder] = useState(false);
  const [newFolderName, setNewFolderName] = useState('');
  const [creatingFolder, setCreatingFolder] = useState(false);
  // Header tabs + search. The tab is mirrored in ?tab= so a reload or shared link keeps it.
  const [tab, setTabState] = useState<DocsTab>('specs');
  const [query, setQuery] = useState('');
  const [viewFile, setViewFile] = useState<{ id: string; name: string; mimeType: string } | null>(null);

  const createDocWithContent = async (
    title: string,
    content: string,
    opts?: { category?: string; isTemplate?: boolean },
  ) => {
    if (creatingDoc) return;
    setCreatingDoc(true);
    try {
      const result = await apiFetch<any>(`/repos/${owner}/${repo}/documents`, {
        method: 'POST',
        body: JSON.stringify({
          title,
          content_text: content,
          category: opts?.category || null,
          is_template: opts?.isTemplate ?? false,
        }),
      });
      router.push(`/${owner}/${repo}/docs/${result.id}`);
    } catch (err) {
      console.error('Failed to create document:', err);
      toast.error('Failed to create document. Please try again.');
      setCreatingDoc(false);
    }
  };

  // New-document dialog (lets the author pick a category + template flag at create time).
  const [showNewDoc, setShowNewDoc] = useState(false);
  const [newDocTitle, setNewDocTitle] = useState('Untitled Document');
  const [newDocCategory, setNewDocCategory] = useState<string>('none');
  const [newDocIsTemplate, setNewDocIsTemplate] = useState(false);
  // The active workflow's primary spec category (from WorkflowPicker) — the New Document default.
  const [activeSpecCat, setActiveSpecCat] = useState<string | undefined>(undefined);
  // Optional file uploaded from within the New Document dialog (becomes the doc's content).
  const [newDocUpload, setNewDocUpload] = useState<{ name: string; content: string } | null>(null);
  const newDocFileRef = useRef<HTMLInputElement>(null);
  // Typed artifacts: Document (markdown) or a visual kind (diagram / data model / mockup / drawing).
  const [newDocKind, setNewDocKind] = useState<ArtifactKind>('markdown');

  const openNewDoc = () => {
    setNewDocTitle('Untitled Document');
    setNewDocCategory(activeSpecCat || 'none');
    setNewDocIsTemplate(false);
    setNewDocUpload(null);
    setNewDocKind('markdown');
    setShowNewDoc(true);
  };
  // The explorer's "New Document" link (from any doc page) lands here with ?new=document — open the
  // dialog, then drop the param so closing the dialog doesn't reopen it.
  const searchParams = useSearchParams();
  const wantsNewDoc = searchParams?.get('new') === 'document';
  const tabParam = searchParams?.get('tab');
  useEffect(() => {
    if (tabParam === 'specs' || tabParam === 'files' || tabParam === 'folders') setTabState(tabParam);
  }, [tabParam]);
  // A spec opened IN PLACE — shown to the right of the Explorer instead of navigating to its page.
  // Mirrored in ?doc= (pushState) so Back/Forward, reloads and shared links keep it open.
  const docParam = searchParams?.get('doc') ?? null;
  const [selectedDocId, setSelectedDocId] = useState<string | null>(null);
  // The doc header's explorer toggle hides the Explorer beside an open spec (more room to read).
  const [explorerHidden, setExplorerHidden] = useState(false);
  useEffect(() => {
    setSelectedDocId(docParam);
  }, [docParam]);
  const openDoc = (id: string) => {
    // Everything opens in place — specs and visual items (diagrams, data models, mockups, drawings).
    setSelectedDocId(id);
    setQuery('');
    setTabState('specs');
    try {
      const url = new URL(window.location.href);
      url.searchParams.set('doc', id);
      url.searchParams.delete('tab');
      if (url.search !== window.location.search) window.history.pushState(null, '', url.pathname + url.search);
    } catch { /* ignore */ }
  };
  const closeDoc = () => {
    setSelectedDocId(null);
    try {
      const url = new URL(window.location.href);
      url.searchParams.delete('doc');
      window.history.pushState(null, '', url.pathname + url.search);
    } catch { /* ignore */ }
  };
  const setTab = (next: DocsTab) => {
    setTabState(next);
    try {
      const url = new URL(window.location.href);
      if (next === 'specs') url.searchParams.delete('tab');
      else url.searchParams.set('tab', next);
      window.history.replaceState(null, '', url.pathname + url.search);
    } catch { /* ignore */ }
  };
  const openedFromUrl = useRef(false);
  useEffect(() => {
    if (!wantsNewDoc || openedFromUrl.current) return;
    openedFromUrl.current = true;
    openNewDoc();
    // Strip the param without a navigation (a router.replace here can land after the user has
    // started filling the dialog and re-trigger this effect, resetting it).
    window.history.replaceState(null, '', `/${owner}/${repo}/docs`);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [wantsNewDoc]);
  // If the dialog opened before the methodology loaded, adopt its default type once it arrives.
  useEffect(() => {
    if (showNewDoc && activeSpecCat && newDocCategory === 'none') setNewDocCategory(activeSpecCat);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [activeSpecCat]);
  const readNewDocFile = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const f = e.target.files?.[0];
    if (!f) return;
    try {
      const content = await f.text();
      setNewDocUpload({ name: f.name, content });
      const base = f.name.replace(/\.(md|markdown|mdx|txt|mmd|mermaid|prisma|html?|excalidraw|json)$/i, '');
      if (!newDocTitle.trim() || newDocTitle === 'Untitled Document') {
        setNewDocTitle(base || 'Untitled Document');
      }
    } catch {
      toast.error('Could not read that file');
    }
  };
  const submitNewDoc = async () => {
    setShowNewDoc(false);
    if (isVisualKind(newDocKind)) {
      // Visual artifact: the starter (or uploaded file) becomes the first revision's content_json.
      const def = getEditor(newDocKind);
      const title = newDocTitle.trim() || `Untitled ${def.label}`;
      const content_json = newDocUpload ? def.fromUpload(newDocUpload.content) : def.empty();
      if (creatingDoc) return;
      setCreatingDoc(true);
      try {
        const result = await apiFetch<any>(`/repos/${owner}/${repo}/documents`, {
          method: 'POST',
          body: JSON.stringify({ title, artifact_kind: newDocKind, content_json }),
        });
        queryClient.invalidateQueries({ queryKey: queryKeys.docs.all(owner, repo) });
        router.push(`/${owner}/${repo}/docs/${result.id}`);
      } catch (err: any) {
        toast.error(err?.message || 'Failed to create. Please try again.');
        setCreatingDoc(false);
      }
      return;
    }
    const cat = newDocCategory === 'none' ? undefined : newDocCategory;
    const title = newDocTitle.trim() || 'Untitled Document';
    let content = '';
    if (newDocUpload) {
      content = newDocUpload.content;  // an uploaded .md/.txt file becomes the document content
    } else if (cat) {
      // Scaffold the body from the document type's structure template (atlas #372).
      try {
        const tpls = await apiFetch<{ key: string; content: string }[]>(
          `/repos/${owner}/${repo}/documents/templates?category=${encodeURIComponent(cat)}`,
        );
        const skel = tpls.find((t) => t.key.startsWith('category:'));
        if (skel?.content) content = skel.content.replace(/\{title\}/g, title);
      } catch {
        /* fall back to a blank doc */
      }
    }
    createDocWithContent(title, content, { category: cat, isTemplate: newDocIsTemplate });
  };

  // Fetch documents and folders from API (TanStack Query is the single data layer).
  const { data: docsResponse, isLoading: docsLoading, error: docsError } = useApiQuery<DocumentsResponse>(
    queryKeys.docs.list(owner, repo),
    `/repos/${owner}/${repo}/documents`,
  );
  const {
    data: foldersResponse,
    isLoading: foldersLoading,
    error: foldersError,
  } = useApiQuery<ApiFolder[]>(queryKeys.folders.list(owner, repo), `/repos/${owner}/${repo}/folders`);
  const {
    data: filesResponse,
    isLoading: filesLoading,
  } = useApiQuery<any[]>(queryKeys.folders.files(owner, repo), `/repos/${owner}/${repo}/folders/files`);
  // Categories available to this repo (platform built-ins + workspace's own) for the filter chips.
  const { data: categoriesResponse } = useApiQuery<DocCategory[]>(
    ['doc-categories', owner, repo],
    `/repos/${owner}/${repo}/document-categories`,
  );
  const categories = categoriesResponse ?? [];

  const queryClient = useQueryClient();
  const refetchFolders = () => queryClient.invalidateQueries({ queryKey: queryKeys.folders.list(owner, repo) });
  const refetchFiles = () => queryClient.invalidateQueries({ queryKey: queryKeys.folders.files(owner, repo) });

  const loading = docsLoading || foldersLoading || filesLoading;

  const handleFilesSelected = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const selected = e.target.files;
    if (!selected || selected.length === 0) return;
    setUploading(true);
    try {
      // This page is scoped to the repository root, so no folder_id is sent.
      for (const file of Array.from(selected)) {
        await uploadFileToFolder(owner, repo, file, null);
      }
      await refetchFiles();
    } catch (err: any) {
      console.error('Failed to upload file(s):', err);
      toast.error(err?.message || 'Failed to upload file(s). Please try again.');
    } finally {
      setUploading(false);
      // Reset the input so selecting the same file again re-triggers onChange.
      if (fileInputRef.current) fileInputRef.current.value = '';
    }
  };


  const handleCreateFolder = async () => {
    const name = newFolderName.trim();
    if (!name || creatingFolder) return;
    setCreatingFolder(true);
    try {
      await apiFetch(`/repos/${owner}/${repo}/folders`, {
        method: 'POST',
        body: JSON.stringify({ name }),
      });
      setShowNewFolder(false);
      setNewFolderName('');
      await refetchFolders();
    } catch (err: any) {
      console.error('Failed to create folder:', err);
      toast.error(err?.message || 'Failed to create folder. Please try again.');
    } finally {
      setCreatingFolder(false);
    }
  };

  // Render only real API data (empty arrays when none) — never fall back to mock,
  // which previously linked to non-existent ids (e.g. /docs/doc-5).
  const documentsData = {
    folders: (foldersResponse && Array.isArray(foldersResponse)) ? buildFolderTree(foldersResponse) : [],
    documents: (docsResponse && docsResponse.documents) ? docsResponse.documents.map(mapApiDocument) : [],
    files: (filesResponse && Array.isArray(filesResponse)) ? filesResponse.map((f: any) => ({
      id: f.id,
      name: f.name,
      folderId: f.folder_id || f.folderId || null,
      mimeType: f.mime_type || f.mimeType || 'file',
      sizeBytes: f.size_bytes || f.sizeBytes || 0,
      uploader: { username: f.uploader?.username || f.uploaded_by || 'unknown', avatarUrl: null },
      updatedAt: f.updated_at || f.updatedAt || f.created_at || '',
    })) : [],
  };


  const totalDocuments = documentsData.documents.length;
  const totalFiles = documentsData.files.length;

  // Flatten folder count
  const countFolders = (folders: typeof documentsData.folders): number => {
    let c = folders.length;
    folders.forEach((f) => {
      c += countFolders(f.children);
    });
    return c;
  };
  const totalFolders = countFolders(documentsData.folders);

  // For the tree view, flatten document and file references
  const treeDocuments = documentsData.documents.map((d) => ({
    id: d.id,
    title: d.title,
    folderId: d.folderId,
    artifactKind: d.artifactKind,
  }));
  const treeFiles = documentsData.files.map((f) => ({
    id: f.id,
    name: f.name,
    mimeType: f.mimeType,
    folderId: f.folderId,
  }));

  // Tab contents + search (title / name / path match, case-insensitive).
  const q = query.trim().toLowerCase();
  const folderList: { id: string; name: string; path: string; depth: number }[] = [];
  // Readable path from folder names (the API's `path` is id-based for nested folders).
  const walkFolders = (nodes: FolderData[], depth = 0, parent = '') =>
    nodes.forEach((f) => {
      const path = parent ? `${parent} / ${f.name}` : f.name;
      folderList.push({ id: f.id, name: f.name, path, depth });
      walkFolders(f.children, depth + 1, path);
    });
  walkFolders(documentsData.folders);
  const folderPath = new Map(folderList.map((f) => [f.id, f.path]));
  const docsPerFolder = new Map<string, number>();
  documentsData.documents.forEach((d: any) => {
    if (d.folderId) docsPerFolder.set(d.folderId, (docsPerFolder.get(d.folderId) ?? 0) + 1);
  });
  const matchingDocs = q ? documentsData.documents.filter((d: any) => d.title.toLowerCase().includes(q)) : [];
  const visibleFiles = q ? documentsData.files.filter((f) => f.name.toLowerCase().includes(q)) : documentsData.files;
  const visibleFolders = q
    ? folderList.filter((f) => f.name.toLowerCase().includes(q) || f.path.toLowerCase().includes(q))
    : folderList;
  const tabs = [
    { key: 'specs' as const, label: 'Specs', icon: FileText, count: totalDocuments },
    { key: 'files' as const, label: 'Files', icon: Paperclip, count: totalFiles },
    { key: 'folders' as const, label: 'Folders', icon: Folder, count: totalFolders },
  ];
  // Diagrams, data models, mockups and drawings (everything that isn't a markdown spec).
  const diagramCount = documentsData.documents.filter((d: any) => d.artifactKind && d.artifactKind !== 'markdown').length;
  // Document type (category) per id, for the overview's Needs attention rows.
  const docTypes: Record<string, string | null> = Object.fromEntries(
    documentsData.documents.map((d: any) => [d.id, d.categoryName]),
  );
  // An item is showing in place (search results take over the right side while typing).
  const docOpen = !!selectedDocId && !q;
  const searchPlaceholder =
    tab === 'files' ? 'Search files…' : tab === 'folders' ? 'Search folders…' : 'Search specs…';

  return (
    <div className="min-h-screen bg-background">

      {/* No breadcrumb on this page: the title sits right under the app header (layout py-6 only).
          px-0: the layout's container already pads the sides, so no second inset here. */}
      <div className="container mx-auto px-0 pb-6 space-y-6">
        {/* Header: title + the project's methodology card */}
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="min-w-0">
            <h1 className="flex items-center gap-2 text-2xl font-bold">
              <FileText className="h-6 w-6 shrink-0 text-muted-foreground" />
              <span>Specs</span>
            </h1>
            <p className="mt-1 text-sm text-muted-foreground">
              Editable, governed specs with revisions, acceptance criteria and readiness.
            </p>
          </div>
          <WorkflowPicker owner={owner} repo={repo} onActive={setActiveSpecCat} />
        </div>

        {/* Tabs (Specs / Files / Folders) with search + create actions on the same bar */}
        <div className="flex flex-wrap items-end gap-x-4 gap-y-2 border-b">
          <div role="tablist" aria-label="Specs, files and folders" className="-mb-px flex items-center gap-1">
            {tabs.map((t) => {
              const Icon = t.icon;
              const active = tab === t.key;
              return (
                <button
                  key={t.key}
                  type="button"
                  role="tab"
                  id={`docs-tab-${t.key}`}
                  aria-selected={active}
                  aria-controls="docs-tabpanel"
                  // Clicking "Specs" again while an item is open goes back to the overview.
                  onClick={() => (t.key === 'specs' && tab === 'specs' && selectedDocId ? closeDoc() : setTab(t.key))}
                  className={cn(
                    'inline-flex h-10 items-center gap-2 border-b-2 px-3 text-sm outline-none transition-colors focus-visible:ring-2 focus-visible:ring-ring',
                    active
                      ? 'border-primary font-medium text-foreground'
                      : 'border-transparent text-muted-foreground hover:text-foreground',
                  )}
                >
                  <Icon className="h-4 w-4" />
                  {t.label}
                  {!loading && (
                    <span className="rounded-full bg-muted px-2 text-xs tabular-nums text-muted-foreground">
                      {t.count}
                    </span>
                  )}
                </button>
              );
            })}
          </div>
          <div className="ml-auto flex flex-wrap items-center gap-2 pb-2">
            <div className="relative w-64 lg:w-72">
              <Search className="pointer-events-none absolute left-2.5 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" />
              <Input
                type="search"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                placeholder={searchPlaceholder}
                aria-label={searchPlaceholder}
                className="h-8 pl-8"
              />
            </div>
            {/* Single hidden input shared by every Upload entry point */}
            <input
              ref={fileInputRef}
              type="file"
              multiple
              className="hidden"
              onChange={handleFilesSelected}
            />
            <Button
              variant="outline"
              size="sm"
              className="h-8"
              onClick={() => fileInputRef.current?.click()}
              disabled={uploading}
              title="Attach a binary file (image, PDF, …) — stored as an attachment. To bring in a spec, use New spec → Upload a file."
            >
              <Upload className="mr-2 h-4 w-4" />
              {uploading ? 'Uploading…' : 'Upload'}
            </Button>
            <div className="flex">
              <Button size="sm" className="h-8 rounded-r-none" onClick={openNewDoc} disabled={creatingDoc}>
                <Plus className="mr-1.5 h-4 w-4" />
                {creatingDoc ? 'Creating…' : 'New spec'}
              </Button>
              {/* modal={false}: these items open dialogs / the file picker, which a modal menu would block */}
              <DropdownMenu modal={false}>
                <IconTooltip label="More ways to add">
                  <DropdownMenuTrigger asChild>
                    <Button
                      size="sm"
                      className="h-8 rounded-l-none border-l border-primary-foreground/25 px-2"
                      aria-label="More ways to add"
                      disabled={creatingDoc}
                    >
                      <ChevronDown className="h-4 w-4" />
                    </Button>
                  </DropdownMenuTrigger>
                </IconTooltip>
                <DropdownMenuContent align="end" className="w-48" onCloseAutoFocus={(e) => e.preventDefault()}>
                  <DropdownMenuItem onClick={openNewDoc}>
                    <FilePlus className="mr-2 h-4 w-4" />
                    New spec
                  </DropdownMenuItem>
                  <DropdownMenuItem onClick={() => setShowNewFolder(true)}>
                    <FolderPlus className="mr-2 h-4 w-4" />
                    New folder
                  </DropdownMenuItem>
                  <DropdownMenuSeparator />
                  <DropdownMenuItem onClick={() => fileInputRef.current?.click()} disabled={uploading}>
                    <Upload className="mr-2 h-4 w-4" />
                    Upload file
                  </DropdownMenuItem>
                </DropdownMenuContent>
              </DropdownMenu>
            </div>
          </div>
        </div>

        {/* Loading state */}
        {loading && (
          <div className="flex gap-6">
            {/* Sidebar skeleton */}
            <aside className="w-64 shrink-0">
              <Card>
                <CardContent className="p-3 space-y-3">
                  <Skeleton className="h-6 w-full" />
                  <Skeleton className="h-6 w-5/6" />
                  <Skeleton className="h-6 w-4/6" />
                  <Skeleton className="h-6 w-3/4" />
                </CardContent>
              </Card>
            </aside>

            {/* Content area skeleton */}
            <div className="flex-1 min-w-0 space-y-6">
              {/* Header / breadcrumb path */}
              <Skeleton className="h-8 w-64" />

              {/* Folder card grid */}
              <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
                <Skeleton className="h-24 w-full" />
                <Skeleton className="h-24 w-full" />
                <Skeleton className="h-24 w-full" />
              </div>

              {/* Document list */}
              <Card>
                <div className="divide-y">
                  <Skeleton className="h-14 w-full rounded-none" />
                  <Skeleton className="h-14 w-full rounded-none" />
                  <Skeleton className="h-14 w-full rounded-none" />
                  <Skeleton className="h-14 w-full rounded-none" />
                  <Skeleton className="h-14 w-full rounded-none" />
                </div>
              </Card>
            </div>
          </div>
        )}

        {/* Error banner (non-blocking) */}
        {(docsError || foldersError) && !loading && (
          <div className="rounded-md bg-yellow-50 p-3">
            <p className="text-sm text-yellow-700">
              Could not load documents from API. {(docsError || foldersError)?.message}
            </p>
          </div>
        )}

        {!loading && (
          // !mt-0: the panel starts right on the tab bar's rule, so the Explorer card can hang from it.
          <div id="docs-tabpanel" role="tabpanel" aria-labelledby={`docs-tab-${tab}`} className="!mt-0">
            {tab === 'specs' && (
              /* Specs: folder tree + overview dashboard; a search swaps the dashboard for results */
              /* With an item open, the Explorer and the item form one surface hanging from the tab
                 bar's rule (no gap, one shared divider); the overview keeps its breathing room. */
              <div className={cn('flex', docOpen ? 'gap-0' : 'gap-6')}>
                {/* Explorer: no top border / top corners — its top edge is the tab bar's rule */}
                <aside className={cn('w-64 shrink-0', docOpen && explorerHidden && 'hidden')}>
                  <Card className={cn('rounded-t-none border-t-0', docOpen && 'rounded-br-none border-r-0')}>
                    <CardContent className="p-3">
                      <DocumentsTreeView
                        folders={documentsData.folders}
                        documents={treeDocuments}
                        files={treeFiles}
                        owner={owner}
                        repo={repo}
                        headerIcons
                        hideFooterActions
                        folderClickToggles
                        activeDocId={selectedDocId}
                        onSelectDoc={openDoc}
                      />
                    </CardContent>
                  </Card>
                </aside>

                <div className={cn('flex-1 min-w-0', docOpen ? 'pt-0' : 'pt-6')}>
                  {q ? (
                    <Card>
                      <div className="flex items-center justify-between gap-3 border-b px-4 py-2.5 text-sm">
                        <span className="font-medium">
                          {matchingDocs.length} {matchingDocs.length === 1 ? 'spec matches' : 'specs match'} “{query.trim()}”
                        </span>
                        <button
                          type="button"
                          onClick={() => setQuery('')}
                          className="text-muted-foreground hover:text-foreground"
                        >
                          Clear
                        </button>
                      </div>
                      {matchingDocs.length === 0 ? (
                        <p className="px-4 py-10 text-center text-sm text-muted-foreground">
                          No specs match your search.
                        </p>
                      ) : (
                        <ul className="divide-y">
                          {matchingDocs.map((d: any) => (
                            <li key={d.id}>
                              <button
                                type="button"
                                onClick={() => openDoc(d.id)}
                                className="flex w-full items-center gap-3 px-4 py-2.5 text-left transition-colors hover:bg-muted/50"
                              >
                                <FileText className="h-4 w-4 shrink-0 text-primary" />
                                <span className="min-w-0 flex-1">
                                  <span className="block truncate text-sm font-medium">{d.title}</span>
                                  <span className="block truncate text-xs text-muted-foreground">
                                    {d.folderId ? folderPath.get(d.folderId) ?? 'Folder' : 'No folder'}
                                  </span>
                                </span>
                                <span className="shrink-0 text-xs text-muted-foreground">
                                  {formatRelativeDate(d.updatedAt)}
                                </span>
                              </button>
                            </li>
                          ))}
                        </ul>
                      )}
                    </Card>
                  ) : selectedDocId ? (
                    /* The item itself — same view as its own page (a spec's toolbar, panels, editor and
                       Spec Agent, or a diagram / data model / mockup / drawing in its visual editor) */
                    <div
                      className={cn(
                        'flex h-[calc(100vh-13.5rem)] min-h-[560px] overflow-hidden rounded-b-lg border border-t-0 bg-background',
                        !explorerHidden && 'rounded-bl-none',
                      )}
                    >
                      <DocWorkspace
                        key={selectedDocId}
                        owner={owner}
                        repo={repo}
                        docId={selectedDocId}
                        inlineHeader
                        panelDialogs
                        compactMeta
                        agentDefaultOpen={false}
                        agentStorageKey="spec-agent-open-specs-page"
                        header={
                          <DocHeaderRow
                            owner={owner}
                            repo={repo}
                            docId={selectedDocId}
                            variant="title"
                            className="px-3 py-0"
                            explorerOpen={!explorerHidden}
                            onToggleExplorer={() => setExplorerHidden((v) => !v)}
                          />
                        }
                      />
                    </div>
                  ) : (
                    <DocsOverview owner={owner} repo={repo} diagramCount={diagramCount} docTypes={docTypes} onOpenDoc={openDoc} />
                  )}
                </div>
              </div>
            )}

            {tab === 'files' && (
              <Card className="mt-6">
                {visibleFiles.length === 0 ? (
                  <div className="flex flex-col items-center gap-3 px-4 py-12 text-center">
                    <Paperclip className="h-8 w-8 text-muted-foreground" />
                    <p className="text-sm text-muted-foreground">
                      {q ? 'No files match your search.' : 'No files yet. Upload images, PDFs or other attachments.'}
                    </p>
                    {!q && (
                      <Button variant="outline" size="sm" onClick={() => fileInputRef.current?.click()} disabled={uploading}>
                        <Upload className="mr-2 h-4 w-4" />
                        Upload file
                      </Button>
                    )}
                  </div>
                ) : (
                  <table className="w-full text-sm">
                    <thead>
                      <tr className="border-b text-left text-xs text-muted-foreground">
                        <th className="px-4 py-2 font-medium">Name</th>
                        <th className="px-4 py-2 font-medium">Type</th>
                        <th className="px-4 py-2 font-medium">Size</th>
                        <th className="px-4 py-2 font-medium">Folder</th>
                        <th className="px-4 py-2 font-medium">Updated</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y">
                      {visibleFiles.map((f) => (
                        <tr key={f.id} className="hover:bg-muted/50">
                          <td className="max-w-0 px-4 py-2.5">
                            <button
                              type="button"
                              onClick={() => setViewFile({ id: f.id, name: f.name, mimeType: f.mimeType })}
                              className="flex w-full min-w-0 items-center gap-2 text-left font-medium hover:underline"
                            >
                              {getFileTypeIcon(f.mimeType)}
                              <span className="truncate">{f.name}</span>
                            </button>
                          </td>
                          <td className="px-4 py-2.5 text-muted-foreground">{getFileTypeLabel(f.mimeType)}</td>
                          <td className="px-4 py-2.5 tabular-nums text-muted-foreground">{formatFileSize(f.sizeBytes)}</td>
                          <td className="px-4 py-2.5 text-muted-foreground">
                            {f.folderId ? folderPath.get(f.folderId) ?? '—' : '—'}
                          </td>
                          <td className="px-4 py-2.5 text-muted-foreground">
                            {f.updatedAt ? formatRelativeDate(f.updatedAt) : '—'}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                )}
              </Card>
            )}

            {tab === 'folders' && (
              visibleFolders.length === 0 ? (
                <Card className="mt-6">
                  <div className="flex flex-col items-center gap-3 px-4 py-12 text-center">
                    <Folder className="h-8 w-8 text-muted-foreground" />
                    <p className="text-sm text-muted-foreground">
                      {q ? 'No folders match your search.' : 'No folders yet.'}
                    </p>
                    {!q && (
                      <Button variant="outline" size="sm" onClick={() => setShowNewFolder(true)}>
                        <FolderPlus className="mr-2 h-4 w-4" />
                        New folder
                      </Button>
                    )}
                  </div>
                </Card>
              ) : (
                <div className="mt-6 grid gap-3 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4">
                  {visibleFolders.map((f) => {
                    const n = docsPerFolder.get(f.id) ?? 0;
                    return (
                      <Link
                        key={f.id}
                        href={`/${owner}/${repo}/docs/folders/${f.id}`}
                        className="flex items-center gap-3 rounded-lg border bg-card p-3 transition-colors hover:bg-muted/50"
                      >
                        <span className="grid h-9 w-9 shrink-0 place-items-center rounded-md bg-accent text-primary">
                          <Folder className="h-4 w-4" />
                        </span>
                        <span className="min-w-0">
                          <span className="block truncate text-sm font-medium">{f.name}</span>
                          <span className="block truncate text-xs text-muted-foreground">
                            {f.depth > 0 ? `${f.path} · ` : ''}
                            {n} {n === 1 ? 'spec' : 'specs'}
                          </span>
                        </span>
                      </Link>
                    );
                  })}
                </div>
              )
            )}
          </div>
        )}

        <FileViewerDialog file={viewFile} owner={owner} repo={repo} onClose={() => setViewFile(null)} />

        {/* New Document Dialog (pick a category + template flag at create time) */}
        <Dialog open={showNewDoc} onOpenChange={setShowNewDoc}>
          <DialogContent>
            <DialogHeader>
              <DialogTitle>New spec</DialogTitle>
              <DialogDescription>
                Pick a document type (defaults to your active methodology), then start from its
                structure or upload a .md/.txt file as the content.
              </DialogDescription>
            </DialogHeader>
            <div className="space-y-4 py-2">
              {ARTIFACT_EDITORS_ENABLED && (
                <div className="space-y-1.5">
                  <Label>Kind</Label>
                  <KindPicker value={newDocKind} onChange={(k) => { setNewDocKind(k); setNewDocUpload(null); if (newDocFileRef.current) newDocFileRef.current.value = ''; }} />
                </div>
              )}
              <div className="space-y-1.5">
                <Label htmlFor="new-doc-title">Title</Label>
                <Input
                  id="new-doc-title"
                  value={newDocTitle}
                  onChange={(e) => setNewDocTitle(e.target.value)}
                  autoFocus
                />
              </div>
              {!isVisualKind(newDocKind) && (
              <div className="space-y-1.5">
                <Label>Document type</Label>
                <Select value={newDocCategory} onValueChange={setNewDocCategory}>
                  <SelectTrigger>
                    <SelectValue placeholder="No type" />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value="none">No type</SelectItem>
                    {categories.map((c) => (
                      <SelectItem key={c.id} value={c.slug}>
                        {c.name}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </div>
              )}
              <div className="space-y-1.5">
                <Label>Upload a file (optional)</Label>
                <input
                  ref={newDocFileRef}
                  type="file"
                  accept={isVisualKind(newDocKind) ? getEditor(newDocKind).uploadAccept : '.md,.markdown,.mdx,.txt,text/markdown,text/plain'}
                  onChange={readNewDocFile}
                  className="block w-full text-xs file:mr-2 file:rounded file:border file:bg-muted file:px-2 file:py-1 file:text-xs"
                />
                {newDocUpload ? (
                  <p className="text-[11px] text-muted-foreground">
                    Using <span className="font-medium">{newDocUpload.name}</span> as the content.
                    <button
                      type="button"
                      className="ml-1 underline"
                      onClick={() => { setNewDocUpload(null); if (newDocFileRef.current) newDocFileRef.current.value = ''; }}
                    >
                      clear
                    </button>
                  </p>
                ) : isVisualKind(newDocKind) ? (
                  <p className="text-[11px] text-muted-foreground">
                    Leave empty to start from a sample; or upload a {getEditor(newDocKind).uploadAccept} file.
                  </p>
                ) : (
                  <p className="text-[11px] text-muted-foreground">
                    Leave empty to start from the type&rsquo;s structure; a .md/.txt file becomes this
                    document&rsquo;s content (structured into sections + draft acceptance criteria).
                  </p>
                )}
              </div>
              {!isVisualKind(newDocKind) && (
              <div className="flex items-center gap-2">
                <Checkbox
                  id="new-doc-template"
                  checked={newDocIsTemplate}
                  onCheckedChange={(v) => setNewDocIsTemplate(v === true)}
                />
                <Label htmlFor="new-doc-template" className="font-normal">
                  This is a reusable template
                </Label>
              </div>
              )}
            </div>
            <DialogFooter>
              <Button variant="outline" onClick={() => setShowNewDoc(false)} disabled={creatingDoc}>
                Cancel
              </Button>
              <Button onClick={submitNewDoc} disabled={creatingDoc}>
                {creatingDoc ? 'Creating…' : 'Create'}
              </Button>
            </DialogFooter>
          </DialogContent>
        </Dialog>

        {/* New Folder Dialog */}
        <Dialog open={showNewFolder} onOpenChange={setShowNewFolder}>
          <DialogContent>
            <DialogHeader>
              <DialogTitle>Create Folder</DialogTitle>
              <DialogDescription>Create a new top-level folder.</DialogDescription>
            </DialogHeader>
            <div className="py-2">
              <label className="text-sm font-medium">Folder name</label>
              <Input
                placeholder="Folder name"
                value={newFolderName}
                onChange={(e) => setNewFolderName(e.target.value)}
                className="mt-1"
                autoFocus
                onKeyDown={(e) => {
                  if (e.key === 'Enter') handleCreateFolder();
                }}
              />
            </div>
            <DialogFooter>
              <Button variant="outline" onClick={() => setShowNewFolder(false)}>
                Cancel
              </Button>
              <Button disabled={!newFolderName.trim() || creatingFolder} onClick={handleCreateFolder}>
                {creatingFolder ? 'Creating...' : 'Create'}
              </Button>
            </DialogFooter>
          </DialogContent>
        </Dialog>
      </div>
    </div>
  );
}
