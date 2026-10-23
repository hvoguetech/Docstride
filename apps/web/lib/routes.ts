/**
 * Every app path in one place (the wiom-hub `constants/routes.ts` pattern, adapted to Next.js).
 *
 * Next.js still decides which page renders for a URL (each folder under app/ is a route); this file
 * is the single source for the URLs themselves, so menus, links and redirects never hand-write
 * `/${owner}/${repo}/…` strings that can drift from the folder structure.
 *
 *   ROUTES.builder                         → '/builder'
 *   ROUTES.workspace.docs('acme')          → '/workspaces/acme/docs'
 *   ROUTES.project.specs('alice', 'demo')  → '/alice/demo/docs'
 *
 * Static paths are strings; paths with parameters are builder functions. Add a route here when you
 * add a page folder, then link to it through ROUTES.
 */

const workspaceRoot = (slug: string) => `/workspaces/${slug}`;
const projectRoot = (owner: string, repo: string) => `/${owner}/${repo}`;

export const ROUTES = {
  home: '/',
  login: '/login',
  dashboard: '/dashboard',

  // Workspace-level pages (main sidebar, top group)
  builder: '/builder',
  projects: '/projects',
  documents: '/documents',
  /** A project's Specs page inside the Documents section — where opening a project lands. */
  documentsProject: (owner: string, repo: string) => `/documents/${owner}/${repo}`,
  migrate: '/migrate',

  // Account pages (main sidebar, "Account" group)
  reviews: '/reviews',
  fleet: '/fleet',
  inbox: '/inbox',
  workspaces: '/workspaces',
  userGuide: '/user-guide.html',
  platformAi: '/admin/ai-config',

  workspace: {
    root: workspaceRoot,
    docs: (slug: string) => `${workspaceRoot(slug)}/docs`,
    doc: (slug: string, docId: string) => `${workspaceRoot(slug)}/docs/${docId}`,
    team: (slug: string) => `${workspaceRoot(slug)}/team`,
    roles: (slug: string) => `${workspaceRoot(slug)}/roles`,
    documentTypes: (slug: string) => `${workspaceRoot(slug)}/document-templates`,
    skills: (slug: string) => `${workspaceRoot(slug)}/skills`,
    agents: (slug: string) => `${workspaceRoot(slug)}/agents`,
    pipelines: (slug: string) => `${workspaceRoot(slug)}/pipelines`,
    connections: (slug: string) => `${workspaceRoot(slug)}/connections`,
    aiModels: (slug: string) => `${workspaceRoot(slug)}/ai-settings`,
    support: (slug: string) => `${workspaceRoot(slug)}/support`,
    supportPortal: (slug: string) => `${workspaceRoot(slug)}/support/portal`,
    settings: (slug: string) => `${workspaceRoot(slug)}/settings`,
  },

  project: {
    root: projectRoot,
    // "Specs" lives at /docs (the folder name predates the rename); "Specs Board" at /specs.
    specs: (owner: string, repo: string) => `${projectRoot(owner, repo)}/docs`,
    spec: (owner: string, repo: string, docId: string) => `${projectRoot(owner, repo)}/docs/${docId}`,
    specFolder: (owner: string, repo: string, folderId: string) =>
      `${projectRoot(owner, repo)}/docs/folders/${folderId}`,
    specsBoard: (owner: string, repo: string) => `${projectRoot(owner, repo)}/specs`,
    notes: (owner: string, repo: string) => `${projectRoot(owner, repo)}/notes`,
    note: (owner: string, repo: string, noteId: string) => `${projectRoot(owner, repo)}/notes/${noteId}`,
    issues: (owner: string, repo: string) => `${projectRoot(owner, repo)}/issues`,
    board: (owner: string, repo: string) => `${projectRoot(owner, repo)}/board`,
    groups: (owner: string, repo: string) => `${projectRoot(owner, repo)}/groups`,
    releases: (owner: string, repo: string) => `${projectRoot(owner, repo)}/releases`,
    release: (owner: string, repo: string, releaseId: string) =>
      `${projectRoot(owner, repo)}/releases/${releaseId}`,
    agent: (owner: string, repo: string) => `${projectRoot(owner, repo)}/agent`,
    runs: (owner: string, repo: string) => `${projectRoot(owner, repo)}/runs`,
    directions: (owner: string, repo: string) => `${projectRoot(owner, repo)}/directions`,
    proposals: (owner: string, repo: string) => `${projectRoot(owner, repo)}/proposals`,
    ci: (owner: string, repo: string) => `${projectRoot(owner, repo)}/ci`,
    rework: (owner: string, repo: string) => `${projectRoot(owner, repo)}/rework`,
    automations: (owner: string, repo: string) => `${projectRoot(owner, repo)}/automations`,
    prompts: (owner: string, repo: string) => `${projectRoot(owner, repo)}/prompts`,
    settings: (owner: string, repo: string) => `${projectRoot(owner, repo)}/settings`,
  },
} as const;

/** True when `pathname` is `href` or a page below it (`/a/b` matches `/a/b` and `/a/b/c`, not `/a/bc`). */
export function isPathActive(pathname: string, href: string, exact = false): boolean {
  if (pathname === href) return true;
  if (exact || href === '/') return false;
  return pathname.startsWith(href.endsWith('/') ? href : `${href}/`);
}
