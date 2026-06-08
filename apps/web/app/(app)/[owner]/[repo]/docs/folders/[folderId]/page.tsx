'use client';

import { useState } from 'react';
import { useParams, useRouter } from 'next/navigation';
import { Button } from '@/components/ui/button';
import { Card, CardContent } from '@/components/ui/card';
import { Badge } from '@/components/ui/badge';
import { Input } from '@/components/ui/input';
import { Avatar, AvatarFallback } from '@/components/ui/avatar';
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
  FolderPlus,
  FilePlus,
  Upload,
  File,
  Image,
  Clock,
  MoreHorizontal,
  Edit,
  Trash2,
  ArrowLeft,
  ChevronRight,
} from 'lucide-react';
import Link from 'next/link';

// Mock folder data
const allFolders: Record<string, {
  id: string;
  name: string;
  path: string;
  parentId: string | null;
  parentName: string | null;
}> = {
  'folder-1': { id: 'folder-1', name: 'API Documentation', path: 'api_docs', parentId: null, parentName: null },
  'folder-2': { id: 'folder-2', name: 'Authentication', path: 'api_docs/auth', parentId: 'folder-1', parentName: 'API Documentation' },
  'folder-3': { id: 'folder-3', name: 'Endpoints', path: 'api_docs/endpoints', parentId: 'folder-1', parentName: 'API Documentation' },
  'folder-4': { id: 'folder-4', name: 'User Guides', path: 'user_guides', parentId: null, parentName: null },
  'folder-5': { id: 'folder-5', name: 'Onboarding', path: 'user_guides/onboarding', parentId: 'folder-4', parentName: 'User Guides' },
  'folder-6': { id: 'folder-6', name: 'Architecture', path: 'architecture', parentId: null, parentName: null },
  'new': { id: 'new', name: 'New Folder', path: '', parentId: null, parentName: null },
};

const folderChildren: Record<string, string[]> = {
  'folder-1': ['folder-2', 'folder-3'],
  'folder-2': [],
  'folder-3': [],
  'folder-4': ['folder-5'],
  'folder-5': [],
  'folder-6': [],
};

const folderDocuments: Record<string, { id: string; title: string; author: string; updatedAt: string; revisionCount: number; summary: string }[]> = {
  'folder-1': [],
  'folder-2': [
    { id: 'doc-2', title: 'Authentication Guide', author: 'bob', updatedAt: '2024-01-18', revisionCount: 1, summary: 'Initial version' },
  ],
  'folder-3': [
    { id: 'doc-3', title: 'API Reference', author: 'alice', updatedAt: '2024-01-19', revisionCount: 5, summary: 'Added new endpoints' },
    { id: 'doc-7', title: 'REST Conventions', author: 'charlie', updatedAt: '2024-01-17', revisionCount: 2, summary: 'Updated naming conventions' },
  ],
  'folder-4': [
    { id: 'doc-8', title: 'Quick Start Tutorial', author: 'alice', updatedAt: '2024-01-16', revisionCount: 3, summary: 'Streamlined steps' },
  ],
  'folder-5': [
    { id: 'doc-9', title: 'New User Onboarding', author: 'bob', updatedAt: '2024-01-15', revisionCount: 1, summary: 'Initial draft' },
  ],
  'folder-6': [
    { id: 'doc-10', title: 'System Architecture', author: 'charlie', updatedAt: '2024-01-14', revisionCount: 4, summary: 'Added deployment diagram' },
    { id: 'doc-11', title: 'Database Schema', author: 'alice', updatedAt: '2024-01-13', revisionCount: 2, summary: 'Updated ERD' },
  ],
};

const folderFiles: Record<string, { id: string; name: string; type: string; size: string; uploadedAt: string }[]> = {
  'folder-3': [
    { id: 'file-3', name: 'openapi-spec.yaml', type: 'application/yaml', size: '45 KB', uploadedAt: '2024-01-19' },
  ],
  'folder-6': [
    { id: 'file-4', name: 'architecture-diagram.png', type: 'image/png', size: '1.2 MB', uploadedAt: '2024-01-14' },
  ],
};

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

export default function FolderPage() {
  const params = useParams();
  const router = useRouter();
  const owner = params.owner as string;
  const repo = params.repo as string;
  const folderId = params.folderId as string;

  const [showNewFolder, setShowNewFolder] = useState(folderId === 'new');
  const [showNewDoc, setShowNewDoc] = useState(false);
  const [newFolderName, setNewFolderName] = useState('');
  const [newDocTitle, setNewDocTitle] = useState('');

  // Handle "new" folder route
  if (folderId === 'new') {
    return (
      <div className="space-y-6">
        <Breadcrumb items={[
          { title: owner, href: `/${owner}` },
          { title: repo, href: `/${owner}/${repo}` },
          { title: 'Documents', href: `/${owner}/${repo}/docs` },
          { title: 'New Folder', isCurrentPage: true },
        ]} />

        <div className="max-w-lg mx-auto py-12">
          <h1 className="text-2xl font-bold mb-6">Create New Folder</h1>
          <div className="space-y-4">
            <div className="space-y-1">
              <label className="text-sm font-medium">Folder name</label>
              <Input
                placeholder="e.g. API Documentation, Guides, Architecture"
                value={newFolderName}
                onChange={(e) => setNewFolderName(e.target.value)}
                autoFocus
              />
            </div>
            <div className="flex gap-2">
              <Button
                onClick={() => {
                  // Mock create - redirect back to docs
                  router.push(`/${owner}/${repo}/docs`);
                }}
                disabled={!newFolderName.trim()}
              >
                <FolderPlus className="h-4 w-4 mr-2" />
                Create Folder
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

  const folder = allFolders[folderId];
  if (!folder) {
    return (
      <div className="py-12 text-center">
        <Folder className="h-12 w-12 text-muted-foreground mx-auto mb-4" />
        <h2 className="text-xl font-semibold mb-2">Folder not found</h2>
        <Button variant="outline" asChild>
          <Link href={`/${owner}/${repo}/docs`}>Back to Documents</Link>
        </Button>
      </div>
    );
  }

  const children = folderChildren[folderId] || [];
  const documents = folderDocuments[folderId] || [];
  const files = folderFiles[folderId] || [];

  // Build breadcrumb
  const breadcrumbItems: { title: string; href?: string; isCurrentPage?: boolean }[] = [
    { title: owner, href: `/${owner}` },
    { title: repo, href: `/${owner}/${repo}` },
    { title: 'Documents', href: `/${owner}/${repo}/docs` },
  ];
  if (folder.parentId && folder.parentName) {
    breadcrumbItems.push({
      title: folder.parentName,
      href: `/${owner}/${repo}/docs/folders/${folder.parentId}`,
    });
  }
  breadcrumbItems.push({ title: folder.name, isCurrentPage: true });

  return (
    <div className="space-y-6">
      <Breadcrumb items={breadcrumbItems} />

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
          <Button variant="outline" size="sm">
            <Upload className="h-4 w-4 mr-2" />
            Upload
          </Button>
        </div>
      </div>

      {/* Subfolders */}
      {children.length > 0 && (
        <div>
          <h2 className="text-sm font-medium text-muted-foreground mb-3">Folders</h2>
          <div className="grid gap-3 md:grid-cols-2 lg:grid-cols-3">
            {children.map((childId) => {
              const child = allFolders[childId];
              if (!child) return null;
              const childDocs = folderDocuments[childId] || [];
              return (
                <Link
                  key={childId}
                  href={`/${owner}/${repo}/docs/folders/${childId}`}
                  className="flex items-center gap-3 p-3 border rounded-lg hover:bg-muted/50 transition-colors"
                >
                  <Folder className="h-5 w-5 text-blue-500 flex-shrink-0" />
                  <div className="min-w-0">
                    <p className="font-medium truncate">{child.name}</p>
                    <p className="text-xs text-muted-foreground">{childDocs.length} documents</p>
                  </div>
                  <ChevronRight className="h-4 w-4 text-muted-foreground ml-auto flex-shrink-0" />
                </Link>
              );
            })}
          </div>
        </div>
      )}

      {/* Documents */}
      {documents.length > 0 && (
        <div>
          <h2 className="text-sm font-medium text-muted-foreground mb-3">Documents</h2>
          <div className="border rounded-lg divide-y">
            {documents.map((doc) => (
              <Link
                key={doc.id}
                href={`/${owner}/${repo}/docs/${doc.id}`}
                className="flex items-center justify-between px-4 py-3 hover:bg-muted/30 transition-colors"
              >
                <div className="flex items-center gap-3 min-w-0">
                  <FileText className="h-5 w-5 text-muted-foreground flex-shrink-0" />
                  <div className="min-w-0">
                    <p className="font-medium truncate">{doc.title}</p>
                    <p className="text-xs text-muted-foreground">
                      {doc.summary} · by {doc.author} · {relativeTime(doc.updatedAt)}
                    </p>
                  </div>
                </div>
                <Badge variant="secondary" className="flex-shrink-0">
                  Rev {doc.revisionCount}
                </Badge>
              </Link>
            ))}
          </div>
        </div>
      )}

      {/* Files */}
      {files.length > 0 && (
        <div>
          <h2 className="text-sm font-medium text-muted-foreground mb-3">Files</h2>
          <div className="border rounded-lg divide-y">
            {files.map((file) => (
              <div
                key={file.id}
                className="flex items-center justify-between px-4 py-3 hover:bg-muted/30 transition-colors"
              >
                <div className="flex items-center gap-3">
                  {file.type.startsWith('image/') ? (
                    <Image className="h-5 w-5 text-green-500" />
                  ) : (
                    <File className="h-5 w-5 text-muted-foreground" />
                  )}
                  <div>
                    <p className="font-medium">{file.name}</p>
                    <p className="text-xs text-muted-foreground">
                      {file.size} · uploaded {relativeTime(file.uploadedAt)}
                    </p>
                  </div>
                </div>
                <Button variant="ghost" size="sm">Download</Button>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* Empty state */}
      {children.length === 0 && documents.length === 0 && files.length === 0 && (
        <div className="py-12 text-center border rounded-lg">
          <FolderOpen className="h-10 w-10 text-muted-foreground mx-auto mb-3" />
          <h3 className="font-semibold mb-1">This folder is empty</h3>
          <p className="text-sm text-muted-foreground mb-4">Add documents or files to get started.</p>
          <div className="flex justify-center gap-2">
            <Button size="sm" onClick={() => setShowNewDoc(true)}>
              <FilePlus className="h-4 w-4 mr-2" />
              New Document
            </Button>
            <Button variant="outline" size="sm">
              <Upload className="h-4 w-4 mr-2" />
              Upload File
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
              className="mt-1"
            />
          </div>
          <DialogFooter>
            <Button variant="outline" onClick={() => setShowNewFolder(false)}>Cancel</Button>
            <Button disabled={!newFolderName.trim()} onClick={() => setShowNewFolder(false)}>
              Create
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
              className="mt-1"
            />
          </div>
          <DialogFooter>
            <Button variant="outline" onClick={() => setShowNewDoc(false)}>Cancel</Button>
            <Button
              disabled={!newDocTitle.trim()}
              onClick={() => {
                setShowNewDoc(false);
                router.push(`/${owner}/${repo}/docs/new-doc?title=${encodeURIComponent(newDocTitle)}&folder=${folderId}`);
              }}
            >
              Create & Open Editor
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}