/**
 * Central query-key factory for TanStack Query.
 *
 * One place defines every key so reads and the mutations that invalidate them can't
 * drift. Keys are hierarchical: invalidating a broader key (e.g. docs.all) also
 * invalidates everything nested under it. Add a section here as each surface is
 * migrated onto TanStack Query.
 */
export const queryKeys = {
  auth: {
    me: () => ['auth', 'me'] as const,
  },
  folders: {
    list: (owner: string, repo: string) => ['folders', owner, repo] as const,
    files: (owner: string, repo: string) => ['folders', owner, repo, 'files'] as const,
    detail: (owner: string, repo: string, folderId: string) =>
      ['folders', owner, repo, 'meta', folderId] as const,
    contents: (owner: string, repo: string, folderId: string) =>
      ['folders', owner, repo, folderId] as const,
    filesIn: (owner: string, repo: string, folderId: string) =>
      ['folders', owner, repo, folderId, 'files'] as const,
  },
  notes: {
    all: (owner: string, repo: string) => ['notes', owner, repo] as const,
    list: (owner: string, repo: string, filters?: Record<string, unknown>) =>
      ['notes', owner, repo, 'list', filters ?? {}] as const,
    detail: (owner: string, repo: string, noteId: string) =>
      ['notes', owner, repo, 'note', noteId] as const,
  },
  docs: {
    all: (owner: string, repo: string) => ['docs', owner, repo] as const,
    list: (owner: string, repo: string) => ['docs', owner, repo, 'list'] as const,
    folder: (owner: string, repo: string, folderId: string) =>
      ['docs', owner, repo, 'folder', folderId] as const,
    detail: (owner: string, repo: string, docId: string) =>
      ['docs', owner, repo, 'doc', docId] as const,
    sections: (owner: string, repo: string, docId: string) =>
      ['docs', owner, repo, 'doc', docId, 'sections'] as const,
    reviews: (owner: string, repo: string, docId: string) =>
      ['docs', owner, repo, 'doc', docId, 'reviews'] as const,
    comments: (owner: string, repo: string, docId: string) =>
      ['docs', owner, repo, 'doc', docId, 'comments'] as const,
    suggestions: (owner: string, repo: string, docId: string) =>
      ['docs', owner, repo, 'doc', docId, 'suggestions'] as const,
    lock: (owner: string, repo: string, docId: string) =>
      ['docs', owner, repo, 'doc', docId, 'lock'] as const,
  },
  migrations: {
    all: (owner: string, repo: string) => ['migrations', owner, repo] as const,
    list: (owner: string, repo: string) => ['migrations', owner, repo, 'list'] as const,
    detail: (owner: string, repo: string, migrationId: string) =>
      ['migrations', owner, repo, 'detail', migrationId] as const,
  },
} as const;
