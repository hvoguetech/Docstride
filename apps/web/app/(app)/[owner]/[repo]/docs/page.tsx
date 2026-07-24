'use client';
import { formatDate } from '@/lib/format-date';

import { useRef, useState } from 'react';
import { useParams, useRouter } from 'next/navigation';
import { apiFetch, getToken, API_URL } from '@/lib/use-api';
import { useApiQuery } from '@/lib/api-query';
import { queryKeys } from '@/lib/query-keys';
import { useQueryClient } from '@tanstack/react-query';
import { Breadcrumb } from '@/components/navigation/breadcrumb';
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
import { DocumentsTreeView } from './documents-tree-view';
import { DocsOverview } from './docs-overview';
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
  FileUp,
  Search,
  ChevronDown,
} from 'lucide-react';
import Link from 'next/link';
import { toast } from 'sonner';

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
  if (diffDays < 30) return `${Math.floor(diffDays / 7)} weeks ago`;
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

export default function DocsPage() {
  const params = useParams<{ owner: string; repo: string }>();
  const owner = params.owner;
  const repo = params.repo;
  const router = useRouter();
  const [creatingDoc, setCreatingDoc] = useState(false);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const [uploading, setUploading] = useState(false);
  const docFileInputRef = useRef<HTMLInputElement>(null);
  const [importingDoc, setImportingDoc] = useState(false);
  const [showNewFolder, setShowNewFolder] = useState(false);
  const [newFolderName, setNewFolderName] = useState('');
  const [creatingFolder, setCreatingFolder] = useState(false);

  // Built-in spec templates offered in the New Document dropdown.
  const { data: specTemplates } = useApiQuery<{ key: string; name: string; description: string; content: string }[]>(
    ['spec-templates', owner, repo],
    `/repos/${owner}/${repo}/documents/templates`,
  );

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

  const openNewDoc = () => {
    setNewDocTitle('Untitled Document');
    setNewDocCategory(activeSpecCat || 'none');
    setNewDocIsTemplate(false);
    setShowNewDoc(true);
  };
  const submitNewDoc = async () => {
    setShowNewDoc(false);
    const cat = newDocCategory === 'none' ? undefined : newDocCategory;
    const title = newDocTitle.trim() || 'Untitled Document';
    let content = '';
    if (cat) {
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

  // Template dropdown keeps creating from a skeleton; carry the chosen category if one is set.
  const handleCreateFromTemplate = (tmpl: { name: string; content: string }) => {
    const title = 'Untitled Document';
    createDocWithContent(title, (tmpl.content || '').replace(/\{title\}/g, title), {
      category: newDocCategory === 'none' ? undefined : newDocCategory,
      isTemplate: newDocIsTemplate,
    });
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

  // Upload a .md/.txt spec as a governed DOCUMENT (not a binary attachment): read the text and
  // create a Document, defaulting to the active methodology's spec type so it becomes a structured
  // spec (sections + draft ACs via the extraction pipeline). Atlas #401.
  const handleDocFilesSelected = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const selected = e.target.files;
    if (!selected || selected.length === 0) return;
    setImportingDoc(true);
    let firstId: string | null = null;
    const n = selected.length;
    try {
      for (const file of Array.from(selected)) {
        const text = await file.text();
        const title = file.name.replace(/\.(md|markdown|mdx|txt)$/i, '') || 'Untitled Document';
        const result = await apiFetch<any>(`/repos/${owner}/${repo}/documents`, {
          method: 'POST',
          body: JSON.stringify({ title, content_text: text, category: activeSpecCat || null }),
        });
        if (!firstId) firstId = result.id;
      }
      toast.success(`Imported ${n} document${n > 1 ? 's' : ''} as spec${n > 1 ? 's' : ''}`);
      if (n === 1 && firstId) {
        router.push(`/${owner}/${repo}/docs/${firstId}`);
      } else {
        queryClient.invalidateQueries({ queryKey: queryKeys.docs.list(owner, repo) });
      }
    } catch (err: any) {
      console.error('Failed to import document(s):', err);
      toast.error(err?.message || 'Failed to import document(s). Please try again.');
    } finally {
      setImportingDoc(false);
      if (docFileInputRef.current) docFileInputRef.current.value = '';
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

  const breadcrumbs = [
    { title: owner, href: `/${owner}` },
    { title: repo, href: `/${owner}/${repo}` },
    { title: 'Documents', isCurrentPage: true },
  ];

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
  }));
  const treeFiles = documentsData.files.map((f) => ({
    id: f.id,
    name: f.name,
    mimeType: f.mimeType,
    folderId: f.folderId,
  }));

  return (
    <div className="min-h-screen bg-background">
      <div className="container mx-auto px-4 py-4">
        <Breadcrumb items={breadcrumbs} />
      </div>

      <div className="container mx-auto px-4 py-6 space-y-6">
        {/* Header */}
        <div className="flex items-center justify-between">
          <div>
            <h1 className="text-2xl font-bold flex items-center space-x-2">
              <FileText className="h-6 w-6" />
              <span>Documents</span>
            </h1>
            <p className="text-sm text-muted-foreground mt-1">
              Create and manage project documentation with full revision history
            </p>
            <p className="text-xs text-muted-foreground/70 mt-1">
              <span className="font-medium">Documents</span> are editable, governed specs (revisions, acceptance criteria, readiness).{' '}
              <span className="font-medium">Files</span> are uploaded attachments.
            </p>
          </div>
          <div className="flex items-center space-x-2">
            {/* Single hidden input shared by both Upload File buttons */}
            <input
              ref={fileInputRef}
              type="file"
              multiple
              className="hidden"
              onChange={handleFilesSelected}
            />
            <Button variant="outline" size="sm" onClick={() => setShowNewFolder(true)}>
              <FolderPlus className="h-4 w-4 mr-2" />
              New Folder
            </Button>
            <WorkflowPicker owner={owner} repo={repo} onActive={setActiveSpecCat} />
            <input
              ref={docFileInputRef}
              type="file"
              multiple
              accept=".md,.markdown,.mdx,.txt,text/markdown,text/plain"
              className="hidden"
              onChange={handleDocFilesSelected}
            />
            <Button
              variant="outline"
              size="sm"
              onClick={() => docFileInputRef.current?.click()}
              disabled={importingDoc}
              title="Import a .md/.txt spec as a structured document (becomes a real spec, not an attachment)"
            >
              <FileUp className="h-4 w-4 mr-2" />
              {importingDoc ? 'Importing...' : 'Upload document'}
            </Button>
            <Button
              variant="outline"
              size="sm"
              onClick={() => fileInputRef.current?.click()}
              disabled={uploading}
              title="Attach a binary file (image, PDF, …) — stored as an attachment, not a document"
            >
              <Upload className="h-4 w-4 mr-2" />
              {uploading ? 'Uploading...' : 'Upload file'}
            </Button>
            <div className="flex items-center">
              <Button size="sm" className="rounded-r-none" onClick={openNewDoc} disabled={creatingDoc}>
                <FilePlus className="h-4 w-4 mr-2" />
                {creatingDoc ? 'Creating...' : 'New Document'}
              </Button>
              <DropdownMenu>
                <DropdownMenuTrigger asChild>
                  <Button size="sm" className="rounded-l-none border-l border-primary-foreground/20 px-1.5"
                          disabled={creatingDoc} aria-label="Choose a template">
                    <ChevronDown className="h-4 w-4" />
                  </Button>
                </DropdownMenuTrigger>
                <DropdownMenuContent align="end" className="w-64">
                  {(specTemplates || []).map((t) => (
                    <DropdownMenuItem key={t.key} onClick={() => (
                      t.key === 'blank' ? openNewDoc() : handleCreateFromTemplate(t)
                    )}>
                      <FileText className="h-4 w-4 mr-2 mt-0.5 shrink-0" />
                      <div className="flex flex-col">
                        <span className="text-sm">{t.name}</span>
                        <span className="text-[11px] text-muted-foreground">{t.description}</span>
                      </div>
                    </DropdownMenuItem>
                  ))}
                  {(!specTemplates || specTemplates.length === 0) && (
                    <DropdownMenuItem disabled>No templates</DropdownMenuItem>
                  )}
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
          <>
            {/* Search */}
            <div className="flex items-center space-x-3">
              <div className="relative flex-1 max-w-md">
                <Search className="absolute left-3 top-1/2 -translate-y-1/2 text-muted-foreground h-4 w-4" />
                <Input
                  placeholder="Search documents and files..."
                  className="pl-9"
                />
              </div>
              <div className="flex items-center space-x-4 text-sm text-muted-foreground">
                <span className="flex items-center space-x-1">
                  <FileText className="h-4 w-4" />
                  <span>{totalDocuments} documents</span>
                </span>
                <span className="flex items-center space-x-1">
                  <File className="h-4 w-4" />
                  <span>{totalFiles} files</span>
                </span>
                <span className="flex items-center space-x-1">
                  <Folder className="h-4 w-4" />
                  <span>{totalFolders} folders</span>
                </span>
              </div>
            </div>

            {/* Main layout: sidebar + content */}
            <div className="flex gap-6">
              {/* Sidebar: folder tree */}
              <aside className="w-64 shrink-0">
                <Card>
                  <CardContent className="p-3">
                    <DocumentsTreeView
                      folders={documentsData.folders}
                      documents={treeDocuments}
                      files={treeFiles}
                      owner={owner}
                      repo={repo}
                    />
                  </CardContent>
                </Card>
              </aside>

              {/* Content area: overview dashboard (browsing lives in the left tree) */}
              <div className="flex-1 min-w-0">
                <DocsOverview owner={owner} repo={repo} />
              </div>
            </div>
          </>
        )}

        {/* New Document Dialog (pick a category + template flag at create time) */}
        <Dialog open={showNewDoc} onOpenChange={setShowNewDoc}>
          <DialogContent>
            <DialogHeader>
              <DialogTitle>New Document</DialogTitle>
              <DialogDescription>
                Give it a title and (optionally) a category, then start editing.
              </DialogDescription>
            </DialogHeader>
            <div className="space-y-4 py-2">
              <div className="space-y-1.5">
                <Label htmlFor="new-doc-title">Title</Label>
                <Input
                  id="new-doc-title"
                  value={newDocTitle}
                  onChange={(e) => setNewDocTitle(e.target.value)}
                  autoFocus
                />
              </div>
              <div className="space-y-1.5">
                <Label>Category</Label>
                <Select value={newDocCategory} onValueChange={setNewDocCategory}>
                  <SelectTrigger>
                    <SelectValue placeholder="No category" />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value="none">No category</SelectItem>
                    {categories.map((c) => (
                      <SelectItem key={c.id} value={c.slug}>
                        {c.name}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </div>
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
