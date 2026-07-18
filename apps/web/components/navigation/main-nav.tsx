'use client';

import Link from 'next/link';
import { usePathname } from 'next/navigation';
import { useQuery } from '@tanstack/react-query';
import { apiFetch } from '@/lib/use-api';
import { cn } from '@/lib/utils';
import {
  Home,
  FolderOpen,
  GitBranch,
  Kanban,
  LayoutGrid,
  Target,
  FileText,
  Tags,
  Calendar,
  Settings,
  Zap,
  Building2,
  BarChart3,
  Bot,
  MessageSquare,
  Activity,
  ShieldCheck,
  Repeat,
  BookOpen,
  CircleDot,
  Users,
  LifeBuoy,
  Boxes,
  Sparkles,
  Inbox,
  StickyNote,
  Compass,
  ChevronDown,
} from 'lucide-react';

interface NavItem {
  title: string;
  href: string;
  icon: React.ComponentType<{ className?: string }>;
  description?: string;
  // Rendered as a plain <a> (full navigation) — used for routes served by a
  // different app behind a rewrite, e.g. the docs site at /docs.
  external?: boolean;
}

const navigation: NavItem[] = [
  {
    title: 'Dashboard',
    href: '/dashboard',
    icon: Home,
    description: 'Overview'
  },
  {
    title: 'Builder',
    href: '/builder',
    icon: Sparkles,
    description: 'Chat → spec, plan, and preview in one workspace'
  },
  {
    title: 'Projects',
    href: '/repositories',
    icon: FolderOpen,
    description: 'Your projects'
  },
  {
    title: 'Reviews',
    href: '/reviews',
    icon: MessageSquare,
    description: 'Pending reviews'
  },
  {
    title: 'Fleet',
    href: '/fleet',
    icon: Activity,
    description: 'Live agent fleet'
  },
  {
    title: 'Inbox',
    href: '/inbox',
    icon: Inbox,
    description: 'Your @mentions'
  },
  {
    title: 'Workspace',
    href: '/workspaces',
    icon: Building2,
    description: 'Cross-project workspace'
  },
  {
    title: 'Docs',
    href: '/user-guide.html',
    icon: BookOpen,
    description: 'Product documentation (user guide)',
    external: true
  }
];

// Project-specific navigation (shown when inside a project)
export function getRepoNavigation(owner: string, repo: string): NavItem[] {
  return [
    {
      title: 'Specs',
      href: `/${owner}/${repo}/docs`,
      icon: FileText
    },
    {
      title: 'Spec Board',
      href: `/${owner}/${repo}/specs`,
      icon: LayoutGrid
    },
    {
      title: 'Issues',
      href: `/${owner}/${repo}/issues`,
      icon: CircleDot
    },
    {
      title: 'Notes',
      href: `/${owner}/${repo}/notes`,
      icon: StickyNote
    },
    {
      title: 'Board',
      href: `/${owner}/${repo}/board`,
      icon: Kanban
    },
    {
      title: 'Groups',
      href: `/${owner}/${repo}/groups`,
      icon: Boxes
    },
    {
      title: 'Releases',
      href: `/${owner}/${repo}/releases`,
      icon: Calendar
    },
    {
      title: 'Agent',
      href: `/${owner}/${repo}/agent`,
      icon: Bot
    },
    {
      title: 'Runs',
      href: `/${owner}/${repo}/runs`,
      icon: Activity
    },
    {
      title: 'Directions',
      href: `/${owner}/${repo}/directions`,
      icon: Compass
    },
    {
      title: 'CI',
      href: `/${owner}/${repo}/ci`,
      icon: ShieldCheck
    },
    {
      title: 'Rework',
      href: `/${owner}/${repo}/rework`,
      icon: Repeat
    },
    {
      title: 'Automations',
      href: `/${owner}/${repo}/automations`,
      icon: Zap
    },
    {
      title: 'Prompts',
      href: `/${owner}/${repo}/prompts`,
      icon: Sparkles
    },
    {
      title: 'Settings',
      href: `/${owner}/${repo}/settings`,
      icon: Settings
    },
  ];
}

interface MeSupportCustomer {
  id: string;
  name: string;
  workspace_slug: string;
  workspace_name: string;
}

// Global-nav Support entry: a hover flyout listing every customer the signed-in
// user can reach (across all workspaces they have support access to). Clicking a
// customer routes straight to that customer's tickets. Renders nothing when the
// user has no reachable customers, so non-support users see no clutter.
function SupportNavMenu() {
  const pathname = usePathname();
  const { data } = useQuery<MeSupportCustomer[]>({
    queryKey: ['me-support-customers'],
    queryFn: () => apiFetch('/me/support/customers'),
    retry: false,
  });
  const customers = data ?? [];
  if (customers.length === 0) return null;

  const isActive = pathname.includes('/support');
  // Whether customers span more than one workspace — show the workspace label
  // as a disambiguator only when it's needed.
  const multiWorkspace = new Set(customers.map((c) => c.workspace_slug)).size > 1;
  // Click target for the label itself: the first customer's workspace console.
  const consoleHref = `/workspaces/${customers[0].workspace_slug}/support`;

  return (
    <div className="group relative">
      <Link
        href={consoleHref}
        className={cn(
          'flex items-center space-x-2 text-sm font-medium transition-colors hover:text-primary',
          isActive ? 'text-primary' : 'text-muted-foreground'
        )}
      >
        <LifeBuoy className="h-4 w-4" />
        <span>Support</span>
        <ChevronDown className="h-3 w-3" />
      </Link>
      {/* pt-2 (not margin) keeps a hover bridge so the menu stays open while the
          cursor travels from the label into the panel. */}
      <div className="absolute left-0 top-full z-50 hidden pt-2 group-hover:block">
        <div className="max-h-[70vh] w-64 overflow-y-auto rounded-md border bg-popover p-1 shadow-lg">
          {customers.map((c) => (
            <Link
              key={c.id}
              href={`/workspaces/${c.workspace_slug}/support/${c.id}/tickets`}
              className="flex flex-col gap-0.5 rounded-sm px-3 py-2 hover:bg-muted"
            >
              <span className="truncate text-sm font-medium text-foreground">{c.name}</span>
              {multiWorkspace && (
                <span className="truncate text-xs text-muted-foreground">{c.workspace_name}</span>
              )}
            </Link>
          ))}
        </div>
      </div>
    </div>
  );
}

export function MainNav() {
  const pathname = usePathname();

  // Live unread @mention count for the Inbox badge (polls; fails silently).
  const { data: mentionUnread } = useQuery<{ count: number }>({
    queryKey: ['mentions-unread'],
    queryFn: () => apiFetch('/me/mentions/unread-count'),
    retry: false,
    refetchInterval: 60000,
  });
  const unread = mentionUnread?.count ?? 0;

  return (
    <nav className="flex items-center space-x-6 lg:space-x-8">
      {navigation.map((item) => {
        const Icon = item.icon;
        const isActive = pathname === item.href ||
          (item.href !== '/' && pathname.startsWith(item.href));

        const className = cn(
          "flex items-center space-x-2 text-sm font-medium transition-colors hover:text-primary",
          isActive ? "text-primary" : "text-muted-foreground"
        );

        const showBadge = item.title === 'Inbox' && unread > 0;
        const label = (
          <>
            <span className="relative inline-flex">
              <Icon className="h-4 w-4" />
              {showBadge && (
                <span className="absolute -right-2 -top-2 flex h-4 min-w-4 items-center justify-center rounded-full bg-primary px-1 text-[10px] font-semibold leading-none text-primary-foreground">
                  {unread > 9 ? '9+' : unread}
                </span>
              )}
            </span>
            <span>{item.title}</span>
          </>
        );

        // The docs site is a separate app behind a rewrite — use a full
        // navigation so we don't attempt a client-side RSC transition into it.
        if (item.external) {
          return (
            <a key={item.href} href={item.href} className={className}>
              {label}
            </a>
          );
        }

        return (
          <Link
            key={item.href}
            href={item.href}
            className={className}
          >
            {label}
          </Link>
        );
      })}
      <SupportNavMenu />
    </nav>
  );
}

// Workspace-scoped navigation (shown when inside a workspace)
export function getWorkspaceNavigation(slug: string): NavItem[] {
  return [
    {
      title: 'Overview',
      href: `/workspaces/${slug}`,
      icon: Building2,
    },
    {
      title: 'Team',
      href: `/workspaces/${slug}/team`,
      icon: Users,
    },
    {
      title: 'Doc Categories',
      href: `/workspaces/${slug}/document-categories`,
      icon: Tags,
    },
    {
      title: 'Tech Stack',
      href: `/workspaces/${slug}/tech-stack`,
      icon: Boxes,
    },
    {
      title: 'Skills',
      href: `/workspaces/${slug}/skills`,
      icon: Sparkles,
    },
    {
      title: 'Support',
      href: `/workspaces/${slug}/support`,
      icon: LifeBuoy,
    },
    {
      title: 'Settings',
      href: `/workspaces/${slug}/settings`,
      icon: Settings,
    },
  ];
}

export function WorkspaceNav({ slug }: { slug: string }) {
  const pathname = usePathname();
  // Role-aware: a user who is ONLY a support client of this workspace (not a member)
  // sees just the portal — not the PM/console tabs. Defaults to the full nav on any
  // error so members are never under-served.
  const { data: access } = useQuery<{ is_staff: boolean; is_client: boolean }>({
    queryKey: ['support-access', slug],
    queryFn: () => apiFetch(`/workspaces/${slug}/support/access`),
    retry: false,
  });
  const clientOnly = !!access && access.is_client && !access.is_staff;
  const items = clientOnly
    ? [{ title: 'Support', href: `/workspaces/${slug}/support/portal`, icon: LifeBuoy }]
    : getWorkspaceNavigation(slug);

  return (
    <nav className="flex items-center space-x-6 lg:space-x-8 border-b">
      <div className="flex items-center space-x-2 py-4">
        <Building2 className="h-5 w-5 text-muted-foreground" />
        <span className="font-semibold">{slug}</span>
      </div>
      <div className="flex items-center space-x-4 ml-8">
        {items.map((item) => {
          const Icon = item.icon;
          // Overview is active only on the exact workspace root; other tabs match by prefix.
          const isOverview = item.href === `/workspaces/${slug}`;
          const isActive = isOverview
            ? pathname === item.href
            : pathname.startsWith(item.href);

          return (
            <Link
              key={item.href}
              href={item.href}
              className={cn(
                "flex items-center space-x-2 text-sm font-medium transition-colors hover:text-primary py-4 border-b-2 border-transparent",
                isActive ? "text-primary border-primary" : "text-muted-foreground"
              )}
            >
              <Icon className="h-4 w-4" />
              <span>{item.title}</span>
            </Link>
          );
        })}
      </div>
    </nav>
  );
}

// Vertical, collapsible left rail. Collapsed it shows only icons (w-14); on
// hover the rail expands into a drawer (w-56) revealing labels. The expanded
// panel is absolutely positioned so it overlays the page content instead of
// reflowing it — the w-14 slot below stays reserved. Sits under the global
// h-16 top header (sticky top-16).
export function RepoNav({ owner, repo }: { owner: string; repo: string }) {
  const pathname = usePathname();
  const repoNav = getRepoNavigation(owner, repo);

  return (
    <div className="sticky top-16 h-[calc(100vh-4rem)] w-14 shrink-0 z-40">
      <nav
        className="group absolute inset-y-0 left-0 flex w-14 flex-col overflow-hidden border-r bg-background transition-[width] duration-200 ease-out hover:w-56 hover:shadow-lg"
      >
        {/* Repo header */}
        <div className="flex h-14 shrink-0 items-center gap-2 px-[1.125rem] border-b">
          <FolderOpen className="h-5 w-5 shrink-0 text-muted-foreground" />
          <span className="whitespace-nowrap font-semibold opacity-0 transition-opacity duration-200 group-hover:opacity-100">
            {repo}
          </span>
        </div>

        {/* Items */}
        <div className="flex flex-1 flex-col gap-1 overflow-y-auto py-2">
          {repoNav.map((item) => {
            const Icon = item.icon;
            const isActive = pathname === item.href ||
              (item.href !== `/${owner}/${repo}` && pathname.startsWith(item.href));

            return (
              <Link
                key={item.href}
                href={item.href}
                title={item.title}
                className={cn(
                  "mx-2 flex items-center gap-3 rounded-md px-[0.625rem] py-2 text-sm font-medium transition-colors hover:bg-muted",
                  isActive ? "bg-muted text-primary" : "text-muted-foreground hover:text-foreground"
                )}
              >
                <Icon className="h-5 w-5 shrink-0" />
                <span className="whitespace-nowrap opacity-0 transition-opacity duration-200 group-hover:opacity-100">
                  {item.title}
                </span>
              </Link>
            );
          })}
        </div>
      </nav>
    </div>
  );
}