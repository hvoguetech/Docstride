'use client';

import { useState } from 'react';
import { toast } from 'sonner';
import { Button } from '@/components/ui/button';
import { Badge } from '@/components/ui/badge';
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger
} from '@/components/ui/dropdown-menu';
import {
  ChevronRight,
  ChevronDown,
  Folder,
  FolderOpen,
  FileText,
  File,
  Image,
  FileCode,
  FolderPlus,
  FilePlus,
  Upload,
  MoreHorizontal,
  Edit,
  Trash2,
} from 'lucide-react';
import Link from 'next/link';

// --- Types ---

interface FileItem {
  id: string;
  name: string;
  mimeType: string;
  folderId: string | null;
}

interface DocumentItem {
  id: string;
  title: string;
  folderId: string | null;
}

interface FolderNode {
  id: string;
  name: string;
  path: string;
  parentId: string | null;
  documentCount: number;
  children: FolderNode[];
}

interface DocumentsTreeViewProps {
  folders: FolderNode[];
  documents: DocumentItem[];
  files: FileItem[];
  owner: string;
  repo: string;
  activeFolderId?: string | null;
  activeDocId?: string | null;
}

// --- Helpers ---

function getFileIcon(mimeType: string) {
  if (mimeType.startsWith('image/')) return <Image className="h-4 w-4 text-purple-500" />;
  if (mimeType === 'application/pdf') return <FileCode className="h-4 w-4 text-red-500" />;
  if (mimeType.startsWith('text/')) return <FileText className="h-4 w-4 text-gray-500" />;
  return <File className="h-4 w-4 text-gray-400" />;
}

// --- Folder Node ---

interface FolderNodeComponentProps {
  folder: FolderNode;
  documents: DocumentItem[];
  files: FileItem[];
  owner: string;
  repo: string;
  level: number;
  expandedFolders: Set<string>;
  onToggle: (folderId: string) => void;
  activeFolderId?: string | null;
  activeDocId?: string | null;
}

function FolderNodeComponent({
  folder,
  documents,
  files,
  owner,
  repo,
  level,
  expandedFolders,
  onToggle,
  activeFolderId,
  activeDocId,
}: FolderNodeComponentProps) {
  const isExpanded = expandedFolders.has(folder.id);
  const hasChildren = folder.children.length > 0;
  const folderDocs = documents.filter((d) => d.folderId === folder.id);
  const folderFiles = files.filter((f) => f.folderId === folder.id);
  const hasContent = hasChildren || folderDocs.length > 0 || folderFiles.length > 0;
  const isActive = activeFolderId === folder.id;

  return (
    <div>
      {/* Folder row */}
      <div
        className={`flex items-center space-x-1 py-1 px-1 rounded-md group cursor-pointer transition-colors ${
          isActive ? 'bg-accent text-accent-foreground' : 'hover:bg-muted/50'
        }`}
        style={{ paddingLeft: `${level * 16 + 4}px` }}
      >
        {/* Expand/collapse toggle */}
        <button
          className="flex items-center justify-center h-5 w-5 rounded hover:bg-muted shrink-0"
          onClick={(e) => {
            e.stopPropagation();
            onToggle(folder.id);
          }}
        >
          {hasContent ? (
            isExpanded ? (
              <ChevronDown className="h-3.5 w-3.5 text-muted-foreground" />
            ) : (
              <ChevronRight className="h-3.5 w-3.5 text-muted-foreground" />
            )
          ) : (
            <span className="w-3.5" />
          )}
        </button>

        {/* Folder icon */}
        {isExpanded ? (
          <FolderOpen className="h-4 w-4 text-blue-500 shrink-0" />
        ) : (
          <Folder className="h-4 w-4 text-blue-500 shrink-0" />
        )}

        {/* Folder name link */}
        <Link
          href={`/${owner}/${repo}/docs?folder=${folder.id}`}
          className="flex-1 text-sm font-medium truncate hover:underline"
          onClick={() => {
            if (!isExpanded) onToggle(folder.id);
          }}
        >
          {folder.name}
        </Link>

        {/* Count badge */}
        {folder.documentCount > 0 && (
          <Badge variant="secondary" className="h-5 px-1.5 text-[10px] font-normal shrink-0">
            {folder.documentCount}
          </Badge>
        )}

        {/* Context menu */}
        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <Button
              variant="ghost"
              size="sm"
              className="h-5 w-5 p-0 opacity-0 group-hover:opacity-100 shrink-0"
            >
              <MoreHorizontal className="h-3.5 w-3.5" />
            </Button>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="end">
            <DropdownMenuItem>
              <FolderOpen className="h-4 w-4 mr-2" />
              Open Folder
            </DropdownMenuItem>
            <DropdownMenuItem>
              <FilePlus className="h-4 w-4 mr-2" />
              New Document
            </DropdownMenuItem>
            <DropdownMenuItem>
              <Upload className="h-4 w-4 mr-2" />
              Upload File
            </DropdownMenuItem>
            <DropdownMenuItem>
              <FolderPlus className="h-4 w-4 mr-2" />
              New Subfolder
            </DropdownMenuItem>
            <DropdownMenuSeparator />
            <DropdownMenuItem>
              <Edit className="h-4 w-4 mr-2" />
              Rename
            </DropdownMenuItem>
            <DropdownMenuItem className="text-red-600">
              <Trash2 className="h-4 w-4 mr-2" />
              Delete
            </DropdownMenuItem>
          </DropdownMenuContent>
        </DropdownMenu>
      </div>

      {/* Expanded content: subfolders, documents, files */}
      {isExpanded && (
        <div>
          {/* Subfolders */}
          {folder.children.map((child) => (
            <FolderNodeComponent
              key={child.id}
              folder={child}
              documents={documents}
              files={files}
              owner={owner}
              repo={repo}
              level={level + 1}
              expandedFolders={expandedFolders}
              onToggle={onToggle}
              activeFolderId={activeFolderId}
              activeDocId={activeDocId}
            />
          ))}

          {/* Documents in this folder */}
          {folderDocs.map((doc) => (
            <div
              key={doc.id}
              className={`flex items-center space-x-1 py-1 px-1 rounded-md group transition-colors ${
                activeDocId === doc.id
                  ? 'bg-accent text-accent-foreground'
                  : 'hover:bg-muted/50'
              }`}
              style={{ paddingLeft: `${(level + 1) * 16 + 4}px` }}
            >
              <span className="w-5 shrink-0" />
              <FileText className="h-4 w-4 text-blue-400 shrink-0" />
              <Link
                href={`/${owner}/${repo}/docs/${doc.id}`}
                className="flex-1 text-sm truncate hover:underline"
              >
                {doc.title}
              </Link>
              <DropdownMenu>
                <DropdownMenuTrigger asChild>
                  <Button
                    variant="ghost"
                    size="sm"
                    className="h-5 w-5 p-0 opacity-0 group-hover:opacity-100 shrink-0"
                  >
                    <MoreHorizontal className="h-3.5 w-3.5" />
                  </Button>
                </DropdownMenuTrigger>
                <DropdownMenuContent align="end">
                  <DropdownMenuItem>
                    <Edit className="h-4 w-4 mr-2" />
                    Rename
                  </DropdownMenuItem>
                  <DropdownMenuItem>
                    <Folder className="h-4 w-4 mr-2" />
                    Move
                  </DropdownMenuItem>
                  <DropdownMenuSeparator />
                  <DropdownMenuItem className="text-red-600">
                    <Trash2 className="h-4 w-4 mr-2" />
                    Delete
                  </DropdownMenuItem>
                </DropdownMenuContent>
              </DropdownMenu>
            </div>
          ))}

          {/* Files in this folder */}
          {folderFiles.map((file) => (
            <div
              key={file.id}
              className="flex items-center space-x-1 py-1 px-1 rounded-md group hover:bg-muted/50 transition-colors"
              style={{ paddingLeft: `${(level + 1) * 16 + 4}px` }}
            >
              <span className="w-5 shrink-0" />
              {getFileIcon(file.mimeType)}
              <span className="flex-1 text-sm truncate text-muted-foreground">
                {file.name}
              </span>
              <DropdownMenu>
                <DropdownMenuTrigger asChild>
                  <Button
                    variant="ghost"
                    size="sm"
                    className="h-5 w-5 p-0 opacity-0 group-hover:opacity-100 shrink-0"
                  >
                    <MoreHorizontal className="h-3.5 w-3.5" />
                  </Button>
                </DropdownMenuTrigger>
                <DropdownMenuContent align="end">
                  <DropdownMenuItem>
                    <Edit className="h-4 w-4 mr-2" />
                    Rename
                  </DropdownMenuItem>
                  <DropdownMenuItem>
                    <Folder className="h-4 w-4 mr-2" />
                    Move
                  </DropdownMenuItem>
                  <DropdownMenuSeparator />
                  <DropdownMenuItem className="text-red-600">
                    <Trash2 className="h-4 w-4 mr-2" />
                    Delete
                  </DropdownMenuItem>
                </DropdownMenuContent>
              </DropdownMenu>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

// --- Main Tree View ---

export function DocumentsTreeView({
  folders,
  documents,
  files,
  owner,
  repo,
  activeFolderId,
  activeDocId,
}: DocumentsTreeViewProps) {
  const [expandedFolders, setExpandedFolders] = useState<Set<string>>(
    new Set(['folder-1', 'folder-4'])
  );

  const handleToggle = (folderId: string) => {
    setExpandedFolders((prev) => {
      const next = new Set(prev);
      if (next.has(folderId)) {
        next.delete(folderId);
      } else {
        next.add(folderId);
      }
      return next;
    });
  };

  const collectAllIds = (items: FolderNode[]): string[] => {
    const ids: string[] = [];
    items.forEach((item) => {
      ids.push(item.id);
      ids.push(...collectAllIds(item.children));
    });
    return ids;
  };

  const expandAll = () => setExpandedFolders(new Set(collectAllIds(folders)));
  const collapseAll = () => setExpandedFolders(new Set());

  // Root-level documents and files
  const rootDocs = documents.filter((d) => d.folderId === null);
  const rootFiles = files.filter((f) => f.folderId === null);

  return (
    <div className="space-y-2">
      {/* Controls */}
      <div className="flex items-center justify-between px-1">
        <span className="text-xs font-semibold uppercase tracking-wider text-muted-foreground">
          Explorer
        </span>
        <div className="flex items-center space-x-0.5">
          <Button variant="ghost" size="sm" className="h-6 px-1.5 text-xs" onClick={expandAll}>
            Expand
          </Button>
          <Button variant="ghost" size="sm" className="h-6 px-1.5 text-xs" onClick={collapseAll}>
            Collapse
          </Button>
        </div>
      </div>

      {/* Tree */}
      <div className="space-y-0.5">
        {/* Root link */}
        <Link
          href={`/${owner}/${repo}/docs`}
          className={`flex items-center space-x-1 py-1 px-1 rounded-md text-sm font-medium transition-colors ${
            !activeFolderId && !activeDocId ? 'bg-accent text-accent-foreground' : 'hover:bg-muted/50'
          }`}
        >
          <Folder className="h-4 w-4 text-blue-500" />
          <span>Root</span>
        </Link>

        {/* Folders */}
        {folders.map((folder) => (
          <FolderNodeComponent
            key={folder.id}
            folder={folder}
            documents={documents}
            files={files}
            owner={owner}
            repo={repo}
            level={0}
            expandedFolders={expandedFolders}
            onToggle={handleToggle}
            activeFolderId={activeFolderId}
            activeDocId={activeDocId}
          />
        ))}

        {/* Root-level documents */}
        {rootDocs.map((doc) => (
          <div
            key={doc.id}
            className={`flex items-center space-x-1 py-1 px-1 rounded-md group transition-colors ${
              activeDocId === doc.id
                ? 'bg-accent text-accent-foreground'
                : 'hover:bg-muted/50'
            }`}
            style={{ paddingLeft: '4px' }}
          >
            <span className="w-5 shrink-0" />
            <FileText className="h-4 w-4 text-blue-400 shrink-0" />
            <Link
              href={`/${owner}/${repo}/docs/${doc.id}`}
              className="flex-1 text-sm truncate hover:underline"
            >
              {doc.title}
            </Link>
            <DropdownMenu>
              <DropdownMenuTrigger asChild>
                <Button
                  variant="ghost"
                  size="sm"
                  className="h-5 w-5 p-0 opacity-0 group-hover:opacity-100 shrink-0"
                >
                  <MoreHorizontal className="h-3.5 w-3.5" />
                </Button>
              </DropdownMenuTrigger>
              <DropdownMenuContent align="end">
                <DropdownMenuItem>
                  <Edit className="h-4 w-4 mr-2" />
                  Rename
                </DropdownMenuItem>
                <DropdownMenuItem>
                  <Folder className="h-4 w-4 mr-2" />
                  Move
                </DropdownMenuItem>
                <DropdownMenuSeparator />
                <DropdownMenuItem className="text-red-600">
                  <Trash2 className="h-4 w-4 mr-2" />
                  Delete
                </DropdownMenuItem>
              </DropdownMenuContent>
            </DropdownMenu>
          </div>
        ))}

        {/* Root-level files */}
        {rootFiles.map((file) => (
          <div
            key={file.id}
            className="flex items-center space-x-1 py-1 px-1 rounded-md group hover:bg-muted/50 transition-colors"
            style={{ paddingLeft: '4px' }}
          >
            <span className="w-5 shrink-0" />
            {getFileIcon(file.mimeType)}
            <span className="flex-1 text-sm truncate text-muted-foreground">
              {file.name}
            </span>
            <DropdownMenu>
              <DropdownMenuTrigger asChild>
                <Button
                  variant="ghost"
                  size="sm"
                  className="h-5 w-5 p-0 opacity-0 group-hover:opacity-100 shrink-0"
                >
                  <MoreHorizontal className="h-3.5 w-3.5" />
                </Button>
              </DropdownMenuTrigger>
              <DropdownMenuContent align="end">
                <DropdownMenuItem>
                  <Edit className="h-4 w-4 mr-2" />
                  Rename
                </DropdownMenuItem>
                <DropdownMenuItem>
                  <Folder className="h-4 w-4 mr-2" />
                  Move
                </DropdownMenuItem>
                <DropdownMenuSeparator />
                <DropdownMenuItem className="text-red-600">
                  <Trash2 className="h-4 w-4 mr-2" />
                  Delete
                </DropdownMenuItem>
              </DropdownMenuContent>
            </DropdownMenu>
          </div>
        ))}
      </div>

      {/* Quick actions */}
      <div className="space-y-1 pt-3 border-t">
        <Button variant="ghost" size="sm" className="w-full justify-start h-7 text-xs text-muted-foreground" onClick={() => toast.info('Use the "New Document" button in the header to create a document.')}>
          <FilePlus className="h-3.5 w-3.5 mr-2" />
          New Document
        </Button>
        <Button variant="ghost" size="sm" className="w-full justify-start h-7 text-xs text-muted-foreground" onClick={() => toast.info('Use the "New Folder" button in the header to create a folder.')}>
          <FolderPlus className="h-3.5 w-3.5 mr-2" />
          New Folder
        </Button>
        <Button variant="ghost" size="sm" className="w-full justify-start h-7 text-xs text-muted-foreground">
          <Upload className="h-3.5 w-3.5 mr-2" />
          Upload File
        </Button>
      </div>
    </div>
  );
}
