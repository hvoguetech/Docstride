/**
 * Project addresses (shared by the middleware and the browser, so no 'use client').
 *
 * A project page is addressed by the project's name alone: /demo-project/issues, /demo-project/board, and an issue
 * as /demo-project/issue/DP-9. Internally the pages still live at /{owner}/{repo}/…; the middleware maps one to
 * the other. Names are unique per owner only, so a name two projects share (for this user) keeps the long
 * /{owner}/{repo}/… form.
 */
import { APP_SECTIONS } from '../components/shell/app-sections';

/** The pages inside a project: the second part of /demo-project/<section>. */
export const PROJECT_SECTIONS = new Set([
  'issues', 'issue', 'board', 'notes', 'docs', 'releases', 'milestones', 'labels', 'groups', 'automations',
  'specs', 'directions', 'proposals', 'migrate', 'preview', 'prompts', 'governance', 'builder',
]);

/** Top-level paths that are never a project name (app pages, sign-in, onboarding, files). */
export const RESERVED_TOP = new Set([
  ...APP_SECTIONS, 'issue', 'choose-project', 'login', 'register', 'callback', 'logout', 'onboarding', 'welcome',
  'api', '_next', 'favicon.ico',
]);

/** Can this project be addressed by its name alone? (Not when the name is an app page or a project page.) */
export function nameIsAddressable(name: string): boolean {
  return !!name && !RESERVED_TOP.has(name) && !PROJECT_SECTIONS.has(name) && !name.includes('.');
}

/**
 * The readable end of an issue's address: "Feature testing!" → "feature-testing" (lower-case letters and digits,
 * words joined by "-", at most ~60 characters, cut at a word). Only for people reading the link — the issue is
 * found by its ID, so an old or missing title part still opens it. Keep in step with title_slug() in the API.
 */
export function titleSlug(title: string | null | undefined): string {
  const words = (title || '').toLowerCase().normalize('NFKD').replace(/[\u0300-\u036f]/g, '')
    .replace(/[^a-z0-9]+/g, ' ').trim().split(' ').filter(Boolean);
  let slug = '';
  for (const w of words) {
    const next = slug ? `${slug}-${w}` : w;
    if (next.length > 60) break;
    slug = next;
  }
  return slug || (words[0] ?? '').slice(0, 60);
}
