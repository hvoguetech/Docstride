'use client';

import { useRef, useState } from 'react';
import { useParams, useRouter } from 'next/navigation';
import { apiFetch, getToken, API_URL } from '@/lib/use-api';
import { useApiQuery } from '@/lib/api-query';
import { queryKeys } from '@/lib/query-keys';
import { useQueryClient } from '@tanstack/react-query';
import { Button } from '@/components/ui/button';
import { Badge } from '@/components/ui/badge';
import { Input } from '@/components/ui/input';
import { Breadcrumb } from '@/components/navigation/breadcrumb';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
import {
  FileText,
  Folder,
  FolderOpen,
  FolderPlus,
  FilePlus,
  Upload,
  File,
  Image,
  ChevronRight,
  Loader2,
  Eye,
  Download,
} from 'lucide-react';
import Link from 'next/link';
import { toast } from 'sonner';
import { FileViewerDialog } from '../../documents-tree-view';

// --- Types (match apps/api response shapes) ---

interface ApiFolder {
  id: string;
  repository_id: string;
  parent_id: string | null;
  name: string;
  path: string | null;
  created_at: string;
  updated_at: string;
}

interface ApiDocument {
  id: string;
  title: string;
  folder_id: string | null;
  author_id: string;
  context_type?: string;
  context_status?: string;
  updated_at: string;
  created_at: string;
}

interface FolderContents {
  folder: ApiFolder;
  folders: ApiFolder[];
  documents: ApiDocument[];
}

// _serialize_file() returns camelCase fields.
interface ApiFile {
  id: string;
  name: string;
  folderId: string | null;
  mimeType: string;
  uploadedBy: string;
  createdAt: string;
}

function relativeTime(dateStr: string): string {
  const date = new Date(dateStr);
  const now = new Date();
  const days = Math.floor((now.getTime() - date.getTime()) / (1000 * 60 * 60 * 24));
  if (days === 0) return 'today';
  if (days === 1) return 'yesterday';
  if (days < 7) return `${days} days ago`;
  if (days < 30) return `${Math.floor(days / 7)} weeks ago`;
  return `${Math.floor(days / 30)} months ago`;
}

const CONTEXT_TYPE_LABEL: Record<string, string> = {
  durable_knowledge: 'Durable',
  decision: 'Decision',
  working_state: 'Working',
  transcript: 'Transcript',
};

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

// Download streams a binary FileResponse; fetch as a blob with the auth header.
// inline=true forces same-origin streaming (no presigned-URL redirect), so the fetch
// isn't blocked by the object store's CORS policy.
async function downloadFile(owner: string, repo: string, file: ApiFile): Promise<void> {
  const token = getToken();
  const res = await fetch(
    `${API_URL}/api/v1/repos/${owner}/${repo}/folders/files/${file.id}/download?inline=true`,
    { headers: token ? { Authorization: `Bearer ${token}` } : undefined }
  );
  if (!res.ok) {
    throw new Error(`Download failed (${res.status})`);
  }
  const blob = await res.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = file.name;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 10000);
}

// --- "New folder" route variant ---

function NewFolderPage({ owner, repo }: { owner: string; repo: string }) {
  const router = useRouter();
  const [newFolderName, setNewFolderName] = useState('');
  const [creating, setCreating] = useState(false);

  const handleCreate = async () => {
    const name = newFolderName.trim();
    if (!name || creating) return;
    setCreating(true);
    try {
      await apiFetch(`/repos/${owner}/${repo}/folders`, {
        method: 'POST',
        body: JSON.stringify({ name }),
      });
      router.push(`/${owner}/${repo}/docs`);
    } catch (err: any) {
      console.error('Failed to create folder:', err);
      toast.error(err?.message || 'Failed to create folder. Please try again.');
      setCreating(false);
    }
  };

  return (
    <div className="space-y-6">
      <Breadcrumb
        items={[
          { title: owner, href: `/${owner}` },
          { title: repo, href: `/${owner}/${repo}` },
          { title: 'Documents', href: `/${owner}/${repo}/docs` },
          { title: 'New Folder', isCurrentPage: true },
        ]}
      />

      <div className="max-w-lg mx-auto py-12">
        <h1 className="text-2xl font-bold mb-6">Create New Folder</h1>
        <div className="space-y-4">
          <div className="space-y-1">
            <label className="text-sm font-medium">Folder name</label>
            <Input
              placeholder="e.g. API Documentation, Guides, Architecture"
              value={newFolderName}
              onChange={(e) => setNewFolderName(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter') handleCreate();
              }}
              autoFocus
            />
          </div>
          <div className="flex gap-2">
            <Button onClick={handleCreate} disabled={!newFolderName.trim() || creating}>
              <FolderPlus className="h-4 w-4 mr-2" />
              {creating ? 'Creating...' : 'Create Folder'}
            </Button>
            <Button variant="outline" onClick={() => router.push(`/${owner}/${repo}/docs`)}>
              Cancel
            </Button>
          </div>
        </div>
      </div>
    </div>
  );
}

// --- Folder detail page ---

export default function FolderPage() {
  const params = useParams();
  const router = useRouter();
  const owner = params.owner as string;
  const repo = params.repo as string;
  const folderId = params.folderId as string;

  const isNew = folderId === 'new';

  const queryClient = useQueryClient();

  // Folder + its contents (child folders + documents).
  const {
    data: contents,
    isLoading: contentsLoading,
    error: contentsError,
  } = useApiQuery<FolderContents>(
    queryKeys.folders.contents(owner, repo, folderId),
    isNew ? null : `/repos/${owner}/${repo}/folders/${folderId}/contents`,
  );
  const refetchContents = () =>
    queryClient.invalidateQueries({ queryKey: queryKeys.folders.contents(owner, repo, folderId) });

  // Files scoped to this folder (contents endpoint does not include files).
  const {
    data: filesResponse,
    isLoading: filesLoading,
  } = useApiQuery<ApiFile[]>(
    queryKeys.folders.filesIn(owner, repo, folderId),
    isNew ? null : `/repos/${owner}/${repo}/folders/files?folder_id=${folderId}`,
  );
  const refetchFiles = () =>
    queryClient.invalidateQueries({ queryKey: queryKeys.folders.filesIn(owner, repo, folderId) });

  // Parent folder (for breadcrumb) — only fetched once we know the parent_id.
  const parentId = contents?.folder?.parent_id || null;
  const { data: parentFolder } = useApiQuery<ApiFolder>(
    queryKeys.folders.detail(owner, repo, parentId ?? 'none'),
    parentId ? `/repos/${owner}/${repo}/folders/${parentId}` : null,
  );

  const [showNewFolder, setShowNewFolder] = useState(false);
  const [showNewDoc, setShowNewDoc] = useState(false);
  const [viewFile, setViewFile] = useState<ApiFile | null>(null);
  const [newFolderName, setNewFolderName] = useState('');
  const [newDocTitle, setNewDocTitle] = useState('');
  const [creatingFolder, setCreatingFolder] = useState(false);
  const [creatingDoc, setCreatingDoc] = useState(false);
  const [uploading, setUploading] = useState(false);
  const fileInputRef = useRef<HTMLInputElement>(null);

  // Render the dedicated create form for the /folders/new route.
  if (isNew) {
    return <NewFolderPage owner={owner} repo={repo} />;
  }

  const loading = contentsLoading || filesLoading;

  const handleCreateSubfolder = async () => {
    const name = newFolderName.trim();
    if (!name || creatingFolder) return;
    setCreatingFolder(true);
    try {
      await apiFetch(`/repos/${owner}/${repo}/folders`, {
        method: 'POST',
        body: JSON.stringify({ name, parent_id: folderId }),
      });
      setShowNewFolder(false);
      setNewFolderName('');
      await refetchContents();
    } catch (err: any) {
      console.error('Failed to create folder:', err);
      toast.error(err?.message || 'Failed to create folder. Please try again.');
    } finally {
      setCreatingFolder(false);
    }
  };

  const handleCreateDocument = async () => {
    const title = newDocTitle.trim();
    if (!title || creatingDoc) return;
    setCreatingDoc(true);
    try {
      const result = await apiFetch<{ id: string }>(`/repos/${owner}/${repo}/documents`, {
        method: 'POST',
        body: JSON.stringify({ title, folder_id: folderId, content_text: '' }),
      });
      setShowNewDoc(false);
      setNewDocTitle('');
      router.push(`/${owner}/${repo}/docs/${result.id}`);
    } catch (err: any) {
      console.error('Failed to create document:', err);
      toast.error(err?.message || 'Failed to create document. Please try again.');
      setCreatingDoc(false);
    }
  };

  const handleFilesSelected = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const selected = e.target.files;
    if (!selected || selected.length === 0) return;
    setUploading(true);
    try {
      for (const file of Array.from(selected)) {
        await uploadFileToFolder(owner, repo, file, folderId);
      }
      await refetchFiles();
    } catch (err: any) {
      console.error('Failed to upload file(s):', err);
      toast.error(err?.message || 'Failed to upload file(s). Please try again.');
    } finally {
      setUploading(false);
      if (fileInputRef.current) fileInputRef.current.value = '';
    }
  };

  const handleDownload = async (file: ApiFile) => {
    try {
      await downloadFile(owner, repo, file);
    } catch (err: any) {
      console.error('Failed to download file:', err);
      toast.error(err?.message || 'Failed to download file. Please try again.');
    }
  };

  // Loading state
  if (loading) {
    return (
      <div className="flex items-center justify-center py-24">
        <Loader2 className="h-8 w-8 animate-spin text-muted-foreground" />
      </div>
    );
  }

  // Not found / error
  if (contentsError || !contents) {
    return (
      <div className="py-12 text-center">
        <Folder className="h-12 w-12 text-muted-foreground mx-auto mb-4" />
        <h2 className="text-xl font-semibold mb-2">Folder not found</h2>
        {contentsError && (
          <p className="text-sm text-muted-foreground mb-4">{contentsError.message}</p>
        )}
        <Button variant="outline" asChild>
          <Link href={`/${owner}/${repo}/docs`}>Back to Documents</Link>
        </Button>
      </div>
    );
  }

  const folder = contents.folder;
  const childFolders = contents.folders || [];
  const documents = contents.documents || [];
  const files = filesResponse || [];

  // Build breadcrumb
  const breadcrumbItems: { title: string; href?: string; isCurrentPage?: boolean }[] = [
    { title: owner, href: `/${owner}` },
    { title: repo, href: `/${owner}/${repo}` },
    { title: 'Documents', href: `/${owner}/${repo}/docs` },
  ];
  if (parentFolder) {
    breadcrumbItems.push({
      title: parentFolder.name,
      href: `/${owner}/${repo}/docs/folders/${parentFolder.id}`,
    });
  }
  breadcrumbItems.push({ title: folder.name, isCurrentPage: true });

  const isEmpty = childFolders.length === 0 && documents.length === 0 && files.length === 0;

  return (
    <div className="space-y-6">
      <Breadcrumb items={breadcrumbItems} />

      {/* Hidden file input shared by upload buttons */}
      <input
        ref={fileInputRef}
        type="file"
        multiple
        className="hidden"
        onChange={handleFilesSelected}
      />

      {/* Header */}
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-3">
          <FolderOpen className="h-6 w-6 text-muted-foreground" />
          <h1 className="text-2xl font-bold">{folder.name}</h1>
          <Badge variant="secondary">
            {documents.length} doc{documents.length !== 1 ? 's' : ''}
            {files.length > 0 && `, ${files.length} file${files.length !== 1 ? 's' : ''}`}
          </Badge>
        </div>
        <div className="flex items-center gap-2">
          <Button variant="outline" size="sm" onClick={() => setShowNewFolder(true)}>
            <FolderPlus className="h-4 w-4 mr-2" />
            New Subfolder
          </Button>
          <Button variant="outline" size="sm" onClick={() => setShowNewDoc(true)}>
            <FilePlus className="h-4 w-4 mr-2" />
            New Document
          </Button>
          <Button
            variant="outline"
            size="sm"
            onClick={() => fileInputRef.current?.click()}
            disabled={uploading}
          >
            <Upload className="h-4 w-4 mr-2" />
            {uploading ? 'Uploading...' : 'Upload'}
          </Button>
        </div>
      </div>

      {/* Subfolders */}
      {childFolders.length > 0 && (
        <div>
          <h2 className="text-sm font-medium text-muted-foreground mb-3">Folders</h2>
          <div className="grid gap-3 md:grid-cols-2 lg:grid-cols-3">
            {childFolders.map((child) => (
              <Link
                key={child.id}
                href={`/${owner}/${repo}/docs/folders/${child.id}`}
                className="flex items-center gap-3 p-3 border rounded-lg hover:bg-muted/50 transition-colors"
              >
                <Folder className="h-5 w-5 text-primary flex-shrink-0" />
                <div className="min-w-0">
                  <p className="font-medium truncate">{child.name}</p>
                </div>
                <ChevronRight className="h-4 w-4 text-muted-foreground ml-auto flex-shrink-0" />
              </Link>
            ))}
          </div>
        </div>
      )}

      {/* Documents */}
      {documents.length > 0 && (
        <div>
          <h2 className="text-sm font-medium text-muted-foreground mb-3">Documents</h2>
          <div className="border rounded-lg divide-y divide-border">
            {documents.map((doc) => (
              <Link
                key={doc.id}
                href={`/${owner}/${repo}/docs/${doc.id}`}
                className="flex items-center justify-between px-4 py-3 transition-colors hover:bg-muted/60"
              >
                <div className="flex items-center gap-3 min-w-0">
                  <FileText className="h-5 w-5 text-muted-foreground flex-shrink-0" />
                  <div className="min-w-0">
                    <p className="font-medium truncate">{doc.title}</p>
                    <p className="text-xs text-muted-foreground">
                      updated {relativeTime(doc.updated_at)}
                    </p>
                  </div>
                </div>
                {doc.context_type && CONTEXT_TYPE_LABEL[doc.context_type] && (
                  <Badge variant="secondary" className="flex-shrink-0">
                    {CONTEXT_TYPE_LABEL[doc.context_type]}
                  </Badge>
                )}
              </Link>
            ))}
          </div>
        </div>
      )}

      {/* Files */}
      {files.length > 0 && (
        <div>
          <h2 className="text-sm font-medium text-muted-foreground mb-3">Files</h2>
          <div className="border rounded-lg divide-y divide-border">
            {files.map((file) => (
              <div
                key={file.id}
                className="flex items-center justify-between px-4 py-3 transition-colors hover:bg-muted/60"
              >
                <div className="flex items-center gap-3">
                  {file.mimeType.startsWith('image/') || /^(png|jpe?g|gif|svg|webp)$/i.test(file.mimeType) ? (
                    <Image className="h-5 w-5 text-green-500" />
                  ) : (
                    <File className="h-5 w-5 text-muted-foreground" />
                  )}
                  <div>
                    <button
                      type="button"
                      onClick={() => setViewFile(file)}
                      className="font-medium text-left hover:underline"
                      title={`Open ${file.name}`}
                    >
                      {file.name}
                    </button>
                    <p className="text-xs text-muted-foreground">
                      uploaded {relativeTime(file.createdAt)}
                    </p>
                  </div>
                </div>
                <div className="flex items-center gap-1">
                  <Button variant="ghost" size="sm" onClick={() => setViewFile(file)}>
                    <Eye className="h-4 w-4 mr-1.5" />
                    Open
                  </Button>
                  <Button variant="ghost" size="sm" onClick={() => handleDownload(file)}>
                    <Download className="h-4 w-4 mr-1.5" />
                    Download
                  </Button>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* Empty state */}
      {isEmpty && (
        <div className="py-12 text-center border rounded-lg">
          <FolderOpen className="h-10 w-10 text-muted-foreground mx-auto mb-3" />
          <h3 className="font-semibold mb-1">This folder is empty</h3>
          <p className="text-sm text-muted-foreground mb-4">Add documents or files to get started.</p>
          <div className="flex justify-center gap-2">
            <Button size="sm" onClick={() => setShowNewDoc(true)}>
              <FilePlus className="h-4 w-4 mr-2" />
              New Document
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
          </div>
        </div>
      )}

      {/* New Folder Dialog */}
      <Dialog open={showNewFolder} onOpenChange={setShowNewFolder}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Create Subfolder</DialogTitle>
            <DialogDescription>Create a new folder inside "{folder.name}".</DialogDescription>
          </DialogHeader>
          <div className="py-2">
            <label className="text-sm font-medium">Folder name</label>
            <Input
              placeholder="Folder name"
              value={newFolderName}
              onChange={(e) => setNewFolderName(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter') handleCreateSubfolder();
              }}
              className="mt-1"
              autoFocus
            />
          </div>
          <DialogFooter>
            <Button variant="outline" onClick={() => setShowNewFolder(false)}>
              Cancel
            </Button>
            <Button disabled={!newFolderName.trim() || creatingFolder} onClick={handleCreateSubfolder}>
              {creatingFolder ? 'Creating...' : 'Create'}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      {/* New Document Dialog */}
      <Dialog open={showNewDoc} onOpenChange={setShowNewDoc}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Create Document</DialogTitle>
            <DialogDescription>Create a new document in "{folder.name}".</DialogDescription>
          </DialogHeader>
          <div className="py-2">
            <label className="text-sm font-medium">Document title</label>
            <Input
              placeholder="Document title"
              value={newDocTitle}
              onChange={(e) => setNewDocTitle(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter') handleCreateDocument();
              }}
              className="mt-1"
              autoFocus
            />
          </div>
          <DialogFooter>
            <Button variant="outline" onClick={() => setShowNewDoc(false)}>
              Cancel
            </Button>
            <Button disabled={!newDocTitle.trim() || creatingDoc} onClick={handleCreateDocument}>
              {creatingDoc ? 'Creating...' : 'Create & Open Editor'}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      <FileViewerDialog file={viewFile} owner={owner} repo={repo} onClose={() => setViewFile(null)} />
    </div>
  );
}
