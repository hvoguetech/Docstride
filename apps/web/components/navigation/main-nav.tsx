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
    href: '/',
    icon: Home,
    description: 'Overview'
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
    title: 'Workspace',
    href: '/workspaces',
    icon: Building2,
    description: 'Cross-project workspace'
  },
  {
    title: 'Settings',
    href: '/settings',
    icon: Settings,
    description: 'Settings and integrations'
  },
  {
    title: 'Docs',
    href: '/docs',
    icon: BookOpen,
    description: 'Product documentation',
    external: true
  }
];

// Project-specific navigation (shown when inside a project)
export function getRepoNavigation(owner: string, repo: string): NavItem[] {
  return [
    {
      title: 'Issues',
      href: `/${owner}/${repo}/issues`,
      icon: CircleDot
    },
    {
      title: 'Board',
      href: `/${owner}/${repo}/board`,
      icon: Kanban
    },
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
      title: 'Settings',
      href: `/${owner}/${repo}/settings`,
      icon: Settings
    },
  ];
}

export function MainNav() {
  const pathname = usePathname();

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

        // The docs site is a separate app behind a rewrite — use a full
        // navigation so we don't attempt a client-side RSC transition into it.
        if (item.external) {
          return (
            <a key={item.href} href={item.href} className={className}>
              <Icon className="h-4 w-4" />
              <span>{item.title}</span>
            </a>
          );
        }

        return (
          <Link
            key={item.href}
            href={item.href}
            className={className}
          >
            <Icon className="h-4 w-4" />
            <span>{item.title}</span>
          </Link>
        );
      })}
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
      title: 'Support',
      href: `/workspaces/${slug}/support`,
      icon: LifeBuoy,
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

export function RepoNav({ owner, repo }: { owner: string; repo: string }) {
  const pathname = usePathname();
  const repoNav = getRepoNavigation(owner, repo);

  return (
    <nav className="flex items-center space-x-6 lg:space-x-8 border-b">
      <div className="flex items-center space-x-2 py-4">
        <FolderOpen className="h-5 w-5 text-muted-foreground" />
        <span className="font-semibold">{repo}</span>
      </div>
      <div className="flex items-center space-x-4 ml-8">
        {repoNav.map((item) => {
          const Icon = item.icon;
          const isActive = pathname === item.href ||
            (item.href !== `/${owner}/${repo}` && pathname.startsWith(item.href));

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