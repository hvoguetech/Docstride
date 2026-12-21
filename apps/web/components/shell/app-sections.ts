// Known top-level (app) sections. Anything else with a two-segment path is a per-repo route
// (/[owner]/[repo]/*) — the repo's project management (issues, board, releases…), which owns its
// own chrome. Shared by the shell (suppress its top bar there) and the rail (Repositories active).
export const APP_SECTIONS = new Set([
  'workspaces', 'documents', 'inbox', 'reviews', 'builder', 'dashboard', 'admin', 'fleet',
  'projects', 'repositories', 'settings', 'migrate', 'invite', 'issue', 'choose-project',
]);

export function isRepoRoute(pathname: string): boolean {
  const seg0 = pathname.split('/')[1] || '';
  return /^\/[^/]+\/[^/]+/.test(pathname) && !APP_SECTIONS.has(seg0);
}
