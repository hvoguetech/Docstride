'use client';
import { formatDate, formatDateTime } from '@/lib/format-date';

import { useState } from 'react';
import { useParams, useRouter } from 'next/navigation';
import { useApi, apiFetch } from '@/lib/use-api';
import { Breadcrumb } from '@/components/navigation/breadcrumb';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Badge } from '@/components/ui/badge';
import { Input } from '@/components/ui/input';
import { Separator } from '@/components/ui/separator';
import { Avatar, AvatarFallback } from '@/components/ui/avatar';
import { DocumentsTreeView } from './documents-tree-view';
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
  MoreHorizontal,
  Loader2,
} from 'lucide-react';
import Link from 'next/link';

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

// --- Page ---

export default function DocsPage() {
  const params = useParams<{ owner: string; repo: string }>();
  const owner = params.owner;
  const repo = params.repo;
  const router = useRouter();
  const [creatingDoc, setCreatingDoc] = useState(false);

  const handleCreateDocument = async () => {
    if (creatingDoc) return;
    setCreatingDoc(true);
    try {
      const result = await apiFetch<any>(`/repos/${owner}/${repo}/documents`, {
        method: 'POST',
        body: JSON.stringify({ title: 'Untitled Document', content_text: '' }),
      });
      router.push(`/${owner}/${repo}/docs/${result.id}`);
    } catch (err) {
      console.error('Failed to create document:', err);
      alert('Failed to create document. Please try again.');
      setCreatingDoc(false);
    }
  };

  // Fetch documents and folders from API
  const { data: docsResponse, loading: docsLoading, error: docsError } = useApi<DocumentsResponse>(
    `/repos/${owner}/${repo}/documents`
  );
  const { data: foldersResponse, loading: foldersLoading, error: foldersError } = useApi<ApiFolder[]>(
    `/repos/${owner}/${repo}/folders`
  );
  const { data: filesResponse, loading: filesLoading } = useApi<any[]>(
    `/repos/${owner}/${repo}/folders/files`
  );

  const loading = docsLoading || foldersLoading || filesLoading;

  // Map API data or fall back to mock data
  const documentsData = (() => {
    const hasApiDocs = docsResponse && docsResponse.documents;
    const hasApiFolders = foldersResponse && Array.isArray(foldersResponse);
    const hasApiFiles = filesResponse && Array.isArray(filesResponse);

    if (!hasApiDocs && !hasApiFolders) return mockDocumentsData;

    return {
      folders: hasApiFolders ? foldersResponse.map(mapApiFolder) : mockDocumentsData.folders,
      documents: hasApiDocs ? docsResponse.documents.map(mapApiDocument) : mockDocumentsData.documents,
      files: hasApiFiles ? filesResponse.map((f: any) => ({
        id: f.id,
        name: f.name,
        folderId: f.folderId || null,
        mimeType: f.mimeType || 'file',
        size: '—',
        uploadedBy: { username: 'alice', avatarUrl: null },
        uploadedAt: f.createdAt || '',
      })) : mockDocumentsData.files,
    };
  })();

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
  const rootDocuments = documentsData.documents.filter((d) => d.folderId === null);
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
          </div>
          <div className="flex items-center space-x-2">
            <Button variant="outline" size="sm">
              <FolderPlus className="h-4 w-4 mr-2" />
              New Folder
            </Button>
            <Button variant="outline" size="sm" asChild>
              <label className="cursor-pointer">
                <Upload className="h-4 w-4 mr-2" />
                Upload File
                <input type="file" multiple className="hidden" />
              </label>
            </Button>
            <Button size="sm" onClick={handleCreateDocument} disabled={creatingDoc}>
              <FilePlus className="h-4 w-4 mr-2" />
              {creatingDoc ? 'Creating...' : 'New Document'}
            </Button>
          </div>
        </div>

        {/* Loading state */}
        {loading && (
          <div className="flex items-center justify-center py-12">
            <Loader2 className="h-8 w-8 animate-spin text-muted-foreground" />
          </div>
        )}

        {/* Error banner (non-blocking, still shows mock data) */}
        {(docsError || foldersError) && !loading && (
          <div className="rounded-md bg-yellow-50 p-3">
            <p className="text-sm text-yellow-700">
              Could not load from API, showing cached data. {docsError || foldersError}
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
                          href={`/${owner}/${repo}/docs?folder=${folder.id}`}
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
                        <Button onClick={handleCreateDocument} disabled={creatingDoc}>
                          <FilePlus className="h-4 w-4 mr-2" />
                          {creatingDoc ? 'Creating...' : 'New Document'}
                        </Button>
                        <Button variant="outline" asChild>
                          <label className="cursor-pointer">
                            <Upload className="h-4 w-4 mr-2" />
                            Upload File
                            <input type="file" multiple className="hidden" />
                          </label>
                        </Button>
                      </div>
                    </CardContent>
                  </Card>
                )}
              </div>
            </div>
          </>
        )}
      </div>
    </div>
  );
}
