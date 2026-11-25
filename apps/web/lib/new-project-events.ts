/**
 * Open the "New project" dialog (mounted once in the app shell) from anywhere — the Projects page,
 * the sidebar's +, the project switcher, the Dashboard. The old /repositories/new page still works
 * for direct links.
 */
export const OPEN_NEW_PROJECT_EVENT = 'docstride:open-new-project';

export function openNewProject() {
  if (typeof window === 'undefined') return;
  window.dispatchEvent(new CustomEvent(OPEN_NEW_PROJECT_EVENT));
}
