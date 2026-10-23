/** localStorage: the project last opened in Documents (`owner/repo`) — /documents reopens it. */
export const DOCUMENTS_LAST_PROJECT_KEY = 'documents-last-project';

/** localStorage: a project's open tabs and folders in Documents — `{ open: { id, kind }[], active, expanded }`. */
export const documentsTabsKey = (owner: string, repo: string) => `documents-tabs:${owner}/${repo}`;
