'use client';
import { formatDate, formatDateTime } from '@/lib/format-date';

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
  FolderOpen,
  File,
  Image,
  FileCode,
  FilePlus,
  FolderPlus,
  Upload,
  Clock,
  Search,
  ChevronRight,
  ChevronDown,
  MoreHorizontal,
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

// Context supply chain (Phase 0): taxonomy badge metadata
const CONTEXT_TYPE_META: Record<string, { label: string; className: string }> = {
  durable_knowledge: { label: 'Durable', className: 'bg-emerald-50 text-emerald-700 border-emerald-200 dark:bg-emerald-950 dark:text-emerald-300' },
  decision: { label: 'Decision', className: 'bg-violet-50 text-violet-700 border-violet-200 dark:bg-violet-950 dark:text-violet-300' },
  working_state: { label: 'Working', className: 'bg-amber-50 text-amber-700 border-amber-200 dark:bg-amber-950 dark:text-amber-300' },
  transcript: { label: 'Transcript', className: 'bg-slate-100 text-slate-600 border-slate-200 dark:bg-slate-800 dark:text-slate-300' },
};

const CONTEXT_TYPE_FILTERS: { value: string | null; label: string }[] = [
  { value: null, label: 'All' },
  { value: 'durable_knowledge', label: 'Durable' },
  { value: 'decision', label: 'Decisions' },
  { value: 'working_state', label: 'Working' },
  { value: 'transcript', label: 'Transcripts' },
];

function ContextTypeBadge({ type }: { type?: string }) {
  const meta = type ? CONTEXT_TYPE_META[type] : undefined;
  if (!meta) return null;
  return (
    <Badge variant="outline" className={`text-[10px] px-1.5 shrink-0 ${meta.className}`}>
      {meta.label}
    </Badge>
  );
}

// Human-facing editorial category (distinct from the context-type taxonomy above).
function CategoryBadge({ name, isTemplate }: { name?: string | null; isTemplate?: boolean }) {
  if (!name && !isTemplate) return null;
  return (
    <>
      {name && (
        <Badge variant="outline" className="text-[10px] px-1.5 shrink-0 bg-sky-50 text-sky-700 border-sky-200 dark:bg-sky-950 dark:text-sky-300">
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

// --- Mock Data ---

const mockDocumentsData: {
  folders: FolderData[];
  documents: any[];
  files: any[];
  [key: string]: any;
} = {
  folders: [
    {
      id: 'folder-1',
      name: 'API Documentation',
      path: 'api_docs',
      parentId: null,
      documentCount: 5,
      children: [
        {
          id: 'folder-2',
          name: 'Authentication',
          path: 'api_docs/auth',
          parentId: 'folder-1',
          documentCount: 2,
          children: [],
        },
        {
          id: 'folder-3',
          name: 'Endpoints',
          path: 'api_docs/endpoints',
          parentId: 'folder-1',
          documentCount: 3,
          children: [],
        },
      ],
    },
    {
      id: 'folder-4',
      name: 'User Guides',
      path: 'user_guides',
      parentId: null,
      documentCount: 3,
      children: [
        {
          id: 'folder-5',
          name: 'Onboarding',
          path: 'user_guides/onboarding',
          parentId: 'folder-4',
          documentCount: 1,
          children: [],
        },
      ],
    },
    {
      id: 'folder-6',
      name: 'Architecture',
      path: 'architecture',
      parentId: null,
      documentCount: 2,
      children: [],
    },
  ],
  documents: [
    {
      id: 'doc-1',
      title: 'Getting Started',
      folderId: null,
      author: { username: 'alice', avatarUrl: null },
      currentRevision: {
        id: 'rev-1',
        revisionNumber: 3,
        editorId: 'alice',
        summary: 'Updated installation instructions',
        createdAt: '2024-01-20T14:30:00Z',
      },
      createdAt: '2024-01-15T10:00:00Z',
      updatedAt: '2024-01-20T14:30:00Z',
    },
    {
      id: 'doc-2',
      title: 'Authentication Guide',
      folderId: 'folder-2',
      author: { username: 'bob', avatarUrl: null },
      currentRevision: {
        id: 'rev-2',
        revisionNumber: 1,
        editorId: 'bob',
        summary: 'Initial version',
        createdAt: '2024-01-18T11:00:00Z',
      },
      createdAt: '2024-01-18T11:00:00Z',
      updatedAt: '2024-01-18T11:00:00Z',
    },
    {
      id: 'doc-3',
      title: 'API Reference',
      folderId: 'folder-3',
      author: { username: 'alice', avatarUrl: null },
      currentRevision: {
        id: 'rev-3',
        revisionNumber: 5,
        editorId: 'charlie',
        summary: 'Added new endpoints',
        createdAt: '2024-01-19T16:45:00Z',
      },
      createdAt: '2024-01-10T09:00:00Z',
      updatedAt: '2024-01-19T16:45:00Z',
    },
    {
      id: 'doc-4',
      title: 'Deployment Runbook',
      folderId: null,
      author: { username: 'charlie', avatarUrl: null },
      currentRevision: {
        id: 'rev-4',
        revisionNumber: 2,
        editorId: 'charlie',
        summary: 'Added rollback procedure',
        createdAt: '2024-01-21T09:15:00Z',
      },
      createdAt: '2024-01-12T08:00:00Z',
      updatedAt: '2024-01-21T09:15:00Z',
    },
    {
      id: 'doc-5',
      title: 'Contributing Guidelines',
      folderId: 'folder-4',
      author: { username: 'alice', avatarUrl: null },
      currentRevision: {
        id: 'rev-5',
        revisionNumber: 4,
        editorId: 'bob',
        summary: 'Updated code review checklist',
        createdAt: '2024-01-22T11:30:00Z',
      },
      createdAt: '2024-01-08T10:00:00Z',
      updatedAt: '2024-01-22T11:30:00Z',
    },
    {
      id: 'doc-6',
      title: 'Database Schema Overview',
      folderId: 'folder-6',
      author: { username: 'bob', avatarUrl: null },
      currentRevision: {
        id: 'rev-6',
        revisionNumber: 1,
        editorId: 'bob',
        summary: 'Initial schema documentation',
        createdAt: '2024-01-17T14:00:00Z',
      },
      createdAt: '2024-01-17T14:00:00Z',
      updatedAt: '2024-01-17T14:00:00Z',
    },
  ],
  files: [
    {
      id: 'file-1',
      name: 'architecture-diagram.png',
      folderId: 'folder-6',
      mimeType: 'image/png',
      sizeBytes: 245760,
      uploader: { username: 'alice', avatarUrl: null },
      currentVersion: {
        versionNumber: 2,
        uploaderId: 'alice',
        createdAt: '2024-01-20T13:20:00Z',
      },
      createdAt: '2024-01-17T13:20:00Z',
      updatedAt: '2024-01-20T13:20:00Z',
    },
    {
      id: 'file-2',
      name: 'requirements.pdf',
      folderId: null,
      mimeType: 'application/pdf',
      sizeBytes: 1024000,
      uploader: { username: 'bob', avatarUrl: null },
      currentVersion: {
        versionNumber: 2,
        uploaderId: 'bob',
        createdAt: '2024-01-19T10:30:00Z',
      },
      createdAt: '2024-01-16T14:00:00Z',
      updatedAt: '2024-01-19T10:30:00Z',
    },
    {
      id: 'file-3',
      name: 'api-flow.svg',
      folderId: 'folder-1',
      mimeType: 'image/svg+xml',
      sizeBytes: 38400,
      uploader: { username: 'charlie', avatarUrl: null },
      currentVersion: {
        versionNumber: 1,
        uploaderId: 'charlie',
        createdAt: '2024-01-18T15:00:00Z',
      },
      createdAt: '2024-01-18T15:00:00Z',
      updatedAt: '2024-01-18T15:00:00Z',
    },
  ],
};

// --- Helpers ---

function mapApiFolder(f: ApiFolder): FolderData {
  return {
    id: f.id,
    name: f.name,
    path: f.path || f.name,
    parentId: f.parent_id || null,
    documentCount: f.document_count || 0,
    children: (f.children || []).map(mapApiFolder),
  };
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
  const [typeFilter, setTypeFilter] = useState<string | null>(null);
  const [categoryFilter, setCategoryFilter] = useState<string | null>(null);
  // Combined client-side predicate: a doc must match both the active type and category filters.
  const matchesType = (d: any) =>
    (!typeFilter || d.contextType === typeFilter) &&
    (!categoryFilter || d.categorySlug === categoryFilter);

  const fileInputRef = useRef<HTMLInputElement>(null);
  const [uploading, setUploading] = useState(false);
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

  const openNewDoc = () => {
    setNewDocTitle('Untitled Document');
    setNewDocCategory('none');
    setNewDocIsTemplate(false);
    setShowNewDoc(true);
  };
  const submitNewDoc = () => {
    setShowNewDoc(false);
    createDocWithContent(newDocTitle.trim() || 'Untitled Document', '', {
      category: newDocCategory === 'none' ? undefined : newDocCategory,
      isTemplate: newDocIsTemplate,
    });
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
    folders: (foldersResponse && Array.isArray(foldersResponse)) ? foldersResponse.map(mapApiFolder) : [],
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

  // Current folder items (root level)
  const rootDocuments = documentsData.documents.filter((d) => d.folderId === null && matchesType(d));
  const rootFiles = documentsData.files.filter((f) => f.folderId === null);
  const rootFolders = documentsData.folders;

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
            <Button
              variant="outline"
              size="sm"
              onClick={() => fileInputRef.current?.click()}
              disabled={uploading}
            >
              <Upload className="h-4 w-4 mr-2" />
              {uploading ? 'Uploading...' : 'Upload File'}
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

        {/* Error banner (non-blocking, still shows mock data) */}
        {(docsError || foldersError) && !loading && (
          <div className="rounded-md bg-yellow-50 p-3">
            <p className="text-sm text-yellow-700">
              Could not load from API, showing cached data. {(docsError || foldersError)?.message}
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

            {/* Context type filter (Phase 0) */}
            <div className="flex items-center gap-2">
              {CONTEXT_TYPE_FILTERS.map((f) => (
                <button
                  key={f.label}
                  onClick={() => setTypeFilter(f.value)}
                  className={`text-xs rounded-full border px-3 py-1 transition-colors ${
                    typeFilter === f.value
                      ? 'bg-primary text-primary-foreground border-primary'
                      : 'bg-background text-muted-foreground hover:bg-muted'
                  }`}
                >
                  {f.label}
                </button>
              ))}
            </div>

            {/* Category filter (editorial classification) */}
            {categories.length > 0 && (
              <div className="flex items-center gap-2 flex-wrap">
                <button
                  onClick={() => setCategoryFilter(null)}
                  className={`text-xs rounded-full border px-3 py-1 transition-colors ${
                    categoryFilter === null
                      ? 'bg-primary text-primary-foreground border-primary'
                      : 'bg-background text-muted-foreground hover:bg-muted'
                  }`}
                >
                  All categories
                </button>
                {categories.map((c) => (
                  <button
                    key={c.id}
                    onClick={() => setCategoryFilter(c.slug)}
                    className={`text-xs rounded-full border px-3 py-1 transition-colors ${
                      categoryFilter === c.slug
                        ? 'bg-primary text-primary-foreground border-primary'
                        : 'bg-background text-muted-foreground hover:bg-muted'
                    }`}
                  >
                    {c.name}
                  </button>
                ))}
              </div>
            )}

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

              {/* Content area */}
              <div className="flex-1 min-w-0 space-y-6">
                {/* Breadcrumb path for current folder */}
                <div className="flex items-center space-x-1 text-sm text-muted-foreground">
                  <Folder className="h-4 w-4" />
                  <span className="font-medium text-foreground">Root</span>
                  <span className="text-muted-foreground">/</span>
                </div>

                {/* Subfolders */}
                {rootFolders.length > 0 && (
                  <div>
                    <h2 className="text-sm font-semibold text-muted-foreground uppercase tracking-wider mb-3">
                      Folders
                    </h2>
                    <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
                      {rootFolders.map((folder) => (
                        <Link
                          key={folder.id}
                          href={`/${owner}/${repo}/docs/folders/${folder.id}`}
                          className="group"
                        >
                          <Card className="transition-colors hover:border-primary/50">
                            <CardContent className="p-4 flex items-center space-x-3">
                              <div className="h-10 w-10 rounded-lg bg-blue-50 dark:bg-blue-950 flex items-center justify-center shrink-0">
                                <FolderOpen className="h-5 w-5 text-blue-500" />
                              </div>
                              <div className="min-w-0 flex-1">
                                <p className="text-sm font-medium truncate group-hover:text-primary transition-colors">
                                  {folder.name}
                                </p>
                                <p className="text-xs text-muted-foreground">
                                  {folder.documentCount} items
                                </p>
                              </div>
                              <ChevronRight className="h-4 w-4 text-muted-foreground opacity-0 group-hover:opacity-100 transition-opacity" />
                            </CardContent>
                          </Card>
                        </Link>
                      ))}
                    </div>
                  </div>
                )}

                {/* Documents */}
                {rootDocuments.length > 0 && (
                  <div>
                    <h2 className="text-sm font-semibold text-muted-foreground uppercase tracking-wider mb-3">
                      Documents
                    </h2>
                    <Card>
                      <div className="divide-y">
                        {rootDocuments.map((doc) => (
                          <Link
                            key={doc.id}
                            href={`/${owner}/${repo}/docs/${doc.id}`}
                            className="flex items-center px-4 py-3 hover:bg-muted/50 transition-colors group"
                          >
                            <div className="h-9 w-9 rounded-lg bg-blue-50 dark:bg-blue-950 flex items-center justify-center shrink-0 mr-3">
                              <FileText className="h-4 w-4 text-blue-500" />
                            </div>
                            <div className="flex-1 min-w-0">
                              <div className="flex items-center space-x-2">
                                <p className="text-sm font-medium truncate group-hover:text-primary transition-colors">
                                  {doc.title}
                                </p>
                                <ContextTypeBadge type={doc.contextType} />
                                <CategoryBadge name={doc.categoryName} isTemplate={doc.isTemplate} />
                                <Badge variant="outline" className="text-[10px] px-1.5 shrink-0">
                                  v{doc.currentRevision.revisionNumber}
                                </Badge>
                              </div>
                              <p className="text-xs text-muted-foreground mt-0.5 truncate">
                                {doc.currentRevision.summary}
                              </p>
                            </div>
                            <div className="flex items-center space-x-4 ml-4 shrink-0">
                              <div className="flex items-center space-x-1.5">
                                <Avatar className="h-5 w-5">
                                  <AvatarFallback className="text-[10px]">
                                    {doc.author.username.charAt(0).toUpperCase()}
                                  </AvatarFallback>
                                </Avatar>
                                <span className="text-xs text-muted-foreground">
                                  {doc.author.username}
                                </span>
                              </div>
                              <div className="flex items-center space-x-1 text-xs text-muted-foreground">
                                <Clock className="h-3.5 w-3.5" />
                                <span>{formatRelativeDate(doc.updatedAt)}</span>
                              </div>
                            </div>
                          </Link>
                        ))}
                      </div>
                    </Card>
                  </div>
                )}

                {/* Files */}
                {rootFiles.length > 0 && (
                  <div>
                    <h2 className="text-sm font-semibold text-muted-foreground uppercase tracking-wider mb-3">
                      Files
                    </h2>
                    <Card>
                      <div className="divide-y">
                        {rootFiles.map((file) => (
                          <div
                            key={file.id}
                            className="flex items-center px-4 py-3 hover:bg-muted/50 transition-colors"
                          >
                            <div className="h-9 w-9 rounded-lg bg-muted flex items-center justify-center shrink-0 mr-3">
                              {getFileTypeIcon(file.mimeType)}
                            </div>
                            <div className="flex-1 min-w-0">
                              <p className="text-sm font-medium truncate">
                                {file.name}
                              </p>
                              <div className="flex items-center space-x-2 mt-0.5">
                                <Badge variant="secondary" className="text-[10px] px-1.5">
                                  {getFileTypeLabel(file.mimeType)}
                                </Badge>
                                <span className="text-xs text-muted-foreground">
                                  {formatFileSize(file.sizeBytes)}
                                </span>
                              </div>
                            </div>
                            <div className="flex items-center space-x-4 ml-4 shrink-0">
                              <div className="flex items-center space-x-1.5">
                                <Avatar className="h-5 w-5">
                                  <AvatarFallback className="text-[10px]">
                                    {file.uploader.username.charAt(0).toUpperCase()}
                                  </AvatarFallback>
                                </Avatar>
                                <span className="text-xs text-muted-foreground">
                                  {file.uploader.username}
                                </span>
                              </div>
                              <div className="flex items-center space-x-1 text-xs text-muted-foreground">
                                <Clock className="h-3.5 w-3.5" />
                                <span>{formatRelativeDate(file.updatedAt)}</span>
                              </div>
                            </div>
                          </div>
                        ))}
                      </div>
                    </Card>
                  </div>
                )}

                {/* All documents across folders (recent activity) */}
                <div>
                  <h2 className="text-sm font-semibold text-muted-foreground uppercase tracking-wider mb-3">
                    Recent Activity
                  </h2>
                  <Card>
                    <div className="divide-y">
                      {documentsData.documents
                        .filter(matchesType)
                        .sort((a, b) => new Date(b.updatedAt).getTime() - new Date(a.updatedAt).getTime())
                        .slice(0, 5)
                        .map((doc) => {
                          // Find folder name for path display
                          const findFolderName = (
                            folders: typeof documentsData.folders,
                            folderId: string | null
                          ): string | null => {
                            if (!folderId) return null;
                            for (const f of folders) {
                              if (f.id === folderId) return f.name;
                              const found = findFolderName(f.children, folderId);
                              if (found) return found;
                            }
                            return null;
                          };
                          const folderName = findFolderName(documentsData.folders, doc.folderId);

                          return (
                            <Link
                              key={doc.id}
                              href={`/${owner}/${repo}/docs/${doc.id}`}
                              className="flex items-center px-4 py-3 hover:bg-muted/50 transition-colors group"
                            >
                              <div className="h-9 w-9 rounded-lg bg-blue-50 dark:bg-blue-950 flex items-center justify-center shrink-0 mr-3">
                                <FileText className="h-4 w-4 text-blue-500" />
                              </div>
                              <div className="flex-1 min-w-0">
                                <div className="flex items-center space-x-2">
                                  <p className="text-sm font-medium truncate group-hover:text-primary transition-colors">
                                    {doc.title}
                                  </p>
                                  <ContextTypeBadge type={doc.contextType} />
                                  <CategoryBadge name={doc.categoryName} isTemplate={doc.isTemplate} />
                                  <Badge variant="outline" className="text-[10px] px-1.5 shrink-0">
                                    v{doc.currentRevision.revisionNumber}
                                  </Badge>
                                </div>
                                <div className="flex items-center space-x-1 mt-0.5">
                                  {folderName && (
                                    <span className="text-xs text-muted-foreground flex items-center space-x-1">
                                      <Folder className="h-3 w-3" />
                                      <span>{folderName}</span>
                                      <span className="mx-1">-</span>
                                    </span>
                                  )}
                                  <span className="text-xs text-muted-foreground truncate">
                                    {doc.currentRevision.summary}
                                  </span>
                                </div>
                              </div>
                              <div className="flex items-center space-x-4 ml-4 shrink-0">
                                <div className="flex items-center space-x-1.5">
                                  <Avatar className="h-5 w-5">
                                    <AvatarFallback className="text-[10px]">
                                      {doc.author.username.charAt(0).toUpperCase()}
                                    </AvatarFallback>
                                  </Avatar>
                                  <span className="text-xs text-muted-foreground">
                                    {doc.author.username}
                                  </span>
                                </div>
                                <div className="flex items-center space-x-1 text-xs text-muted-foreground">
                                  <Clock className="h-3.5 w-3.5" />
                                  <span>{formatRelativeDate(doc.updatedAt)}</span>
                                </div>
                              </div>
                            </Link>
                          );
                        })}
                    </div>
                  </Card>
                </div>

                {/* Empty state */}
                {documentsData.documents.length === 0 && documentsData.files.length === 0 && (
                  <Card>
                    <CardContent className="flex flex-col items-center justify-center py-16">
                      <div className="h-16 w-16 rounded-full bg-muted flex items-center justify-center mb-4">
                        <FileText className="h-8 w-8 text-muted-foreground" />
                      </div>
                      <h3 className="text-lg font-semibold mb-1">No documents yet</h3>
                      <p className="text-sm text-muted-foreground mb-4 text-center max-w-sm">
                        Get started by creating your first document or uploading a file.
                      </p>
                      <div className="flex items-center space-x-2">
                        <Button onClick={openNewDoc} disabled={creatingDoc}>
                          <FilePlus className="h-4 w-4 mr-2" />
                          {creatingDoc ? 'Creating...' : 'New Document'}
                        </Button>
                        <Button
                          variant="outline"
                          onClick={() => fileInputRef.current?.click()}
                          disabled={uploading}
                        >
                          <Upload className="h-4 w-4 mr-2" />
                          {uploading ? 'Uploading...' : 'Upload File'}
                        </Button>
                      </div>
                    </CardContent>
                  </Card>
                )}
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
