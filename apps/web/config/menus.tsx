/**
 * Sidebar menus as data (the wiom-hub `constants/Menus.tsx` pattern).
 *
 * Each menu is a list of sections; each section is a list of items with a label, an icon and a
 * path from ROUTES. The generic <SideMenu> renders any of these, and useVisibleMenu() drops items
 * the current user can't see — so adding, renaming, regrouping or hiding a page is a change here,
 * not in the sidebar components.
 *
 *   getAppMenu({ workspaceSlug })  — the main (app) sidebar: workspace pages, then "Account"
 *   getProjectMenu(owner, repo)    — the project sidebar: Plan / Track / Automate / More + footer
 */

import type { LucideIcon } from 'lucide-react';
import {
  Activity,
  BookOpen,
  Bot,
  Boxes,
  Calendar,
  CircleDot,
  Compass,
  Cpu,
  FileText,
  FolderOpen,
  GitBranch,
  Inbox,
  Kanban,
  LayoutGrid,
  LifeBuoy,
  MessageSquare,
  Plug,
  Repeat,
  Rocket,
  Settings,
  ShieldCheck,
  SlidersHorizontal,
  Sparkles,
  StickyNote,
  Users,
  Zap,
} from 'lucide-react';
import { ROUTES } from '@/lib/routes';

/** Who may see an item. Omitted = every signed-in user (like wiom-hub's requiredAnyPermissions). */
export type MenuRequirement = 'superadmin';

export interface MenuItem {
  /** Stable id — also the key for live counts / badges passed to <SideMenu>. */
  key: string;
  label: string;
  icon: LucideIcon;
  href: string;
  description?: string;
  /** Full page load instead of a client transition (a separate app behind a rewrite, e.g. the user guide). */
  external?: boolean;
  /** Other paths that also highlight this item (e.g. Documents is served under /workspaces/{slug}/docs). */
  activeAlso?: string[];
  requires?: MenuRequirement;
}

export interface MenuSection {
  key: string;
  /** Small uppercase heading, shown when the sidebar is expanded. */
  label?: string;
  items: MenuItem[];
  /** Rendered as one "More (n)" row that opens the items inline. */
  collapsible?: boolean;
  /** 'footer' sections sit at the bottom of the sidebar, above Collapse. */
  placement?: 'body' | 'footer';
}

// ── Main (app) sidebar ────────────────────────────────────────────────────────────────────────

export function getWorkspaceMenuItems(slug: string): MenuItem[] {
  return [
    { key: 'team', label: 'Team', icon: Users, href: ROUTES.workspace.team(slug) },
    { key: 'roles', label: 'Roles', icon: ShieldCheck, href: ROUTES.workspace.roles(slug) },
    { key: 'document-types', label: 'Document Types', icon: FileText, href: ROUTES.workspace.documentTypes(slug) },
    { key: 'skills', label: 'Skills', icon: Sparkles, href: ROUTES.workspace.skills(slug) },
    { key: 'agents', label: 'Agents', icon: Bot, href: ROUTES.workspace.agents(slug) },
    { key: 'pipelines', label: 'Pipelines', icon: GitBranch, href: ROUTES.workspace.pipelines(slug) },
    { key: 'connections', label: 'Connections', icon: Plug, href: ROUTES.workspace.connections(slug) },
    { key: 'ai-models', label: 'AI Models', icon: Cpu, href: ROUTES.workspace.aiModels(slug) },
    { key: 'support', label: 'Support', icon: LifeBuoy, href: ROUTES.workspace.support(slug) },
    { key: 'settings', label: 'Settings', icon: Settings, href: ROUTES.workspace.settings(slug) },
  ];
}

export function getAppMenu({ workspaceSlug }: { workspaceSlug?: string }): MenuSection[] {
  return [
    {
      key: 'workspace',
      items: [
        {
          key: 'builder', label: 'Builder', icon: Sparkles, href: ROUTES.builder,
          description: 'Chat → spec, plan, and preview in one workspace',
        },
        {
          key: 'projects', label: 'Projects', icon: FolderOpen, href: ROUTES.projects,
          description: 'Browse, create, and manage every project and its team',
        },
        {
          key: 'documents', label: 'Documentssss', icon: FileText, href: ROUTES.documents,
          description: 'Workspace knowledge — docs & folders, independent of projects',
          // /documents redirects to the active workspace's Documents page.
          activeAlso: workspaceSlug ? [ROUTES.workspace.docs(workspaceSlug)] : [],
        },
        {
          key: 'migrate', label: 'Migrate', icon: Rocket, href: ROUTES.migrate,
          description: 'Import an external repo (e.g. a Lovable app) into a project',
        },
        ...(workspaceSlug ? getWorkspaceMenuItems(workspaceSlug) : []),
      ],
    },
    {
      key: 'account',
      label: 'Account',
      items: [
        { key: 'reviews', label: 'Reviews', icon: MessageSquare, href: ROUTES.reviews, description: 'Pending reviews' },
        { key: 'fleet', label: 'Fleet', icon: Activity, href: ROUTES.fleet, description: 'Live agent fleet' },
        { key: 'inbox', label: 'Inbox', icon: Inbox, href: ROUTES.inbox, description: 'Your @mentions' },
        {
          key: 'user-guide', label: 'Docs', icon: BookOpen, href: ROUTES.userGuide,
          description: 'Product documentation (user guide)', external: true,
        },
        {
          key: 'platform-ai', label: 'Platform AI', icon: SlidersHorizontal, href: ROUTES.platformAi,
          description: 'Platform-admin AI config across all workspaces (superadmin)', requires: 'superadmin',
        },
      ],
    },
  ];
}

// ── Project sidebar ───────────────────────────────────────────────────────────────────────────

export function getProjectMenu(owner: string, repo: string): MenuSection[] {
  const p = ROUTES.project;
  return [
    {
      key: 'plan',
      label: 'Plan',
      items: [
        { key: 'specs', label: 'Specs', icon: FileText, href: p.specs(owner, repo) },
        { key: 'specs-board', label: 'Specs Board', icon: LayoutGrid, href: p.specsBoard(owner, repo) },
        { key: 'notes', label: 'Notes', icon: StickyNote, href: p.notes(owner, repo) },
      ],
    },
    {
      key: 'track',
      label: 'Track',
      items: [
        { key: 'issues', label: 'Issues', icon: CircleDot, href: p.issues(owner, repo) },
        { key: 'board', label: 'Board', icon: Kanban, href: p.board(owner, repo) },
        { key: 'groups', label: 'Groups', icon: Boxes, href: p.groups(owner, repo) },
        { key: 'releases', label: 'Releases', icon: Calendar, href: p.releases(owner, repo) },
      ],
    },
    {
      key: 'automate',
      label: 'Automate',
      items: [
        { key: 'agent', label: 'Agent', icon: Bot, href: p.agent(owner, repo) },
        { key: 'runs', label: 'Runs', icon: Activity, href: p.runs(owner, repo) },
      ],
    },
    {
      // The less-used project pages, opened inline from one "More" row.
      key: 'more',
      label: 'More',
      collapsible: true,
      items: [
        { key: 'directions', label: 'Directions', icon: Compass, href: p.directions(owner, repo) },
        { key: 'proposals', label: 'Proposals', icon: Inbox, href: p.proposals(owner, repo) },
        { key: 'ci', label: 'CI', icon: ShieldCheck, href: p.ci(owner, repo) },
        { key: 'rework', label: 'Rework', icon: Repeat, href: p.rework(owner, repo) },
        { key: 'automations', label: 'Automations', icon: Zap, href: p.automations(owner, repo) },
        { key: 'prompts', label: 'Prompts', icon: Sparkles, href: p.prompts(owner, repo) },
      ],
    },
    {
      key: 'footer',
      placement: 'footer',
      // Project-scoped; workspace settings live in the main sidebar.
      items: [{ key: 'settings', label: 'Project settings', icon: Settings, href: p.settings(owner, repo) }],
    },
  ];
}
