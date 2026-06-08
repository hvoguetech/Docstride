'use client';

import Link from 'next/link';
import { usePathname } from 'next/navigation';
import { cn } from '@/lib/utils';
import {
  Home,
  FolderOpen,
  GitBranch,
  Kanban,
  Target,
  FileText,
  Tags,
  Calendar,
  Settings,
  Zap,
  Building2,
  BarChart3,
  Bot
} from 'lucide-react';

interface NavItem {
  title: string;
  href: string;
  icon: React.ComponentType<{ className?: string }>;
  description?: string;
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
    title: 'Workspace',
    href: '/workspaces/acme-engineering',
    icon: Building2,
    description: 'Cross-project workspace'
  },
  {
    title: 'Settings',
    href: '/settings',
    icon: Settings,
    description: 'Settings and integrations'
  }
];

// Project-specific navigation (shown when inside a project)
export function getRepoNavigation(owner: string, repo: string): NavItem[] {
  return [
    {
      title: 'Issues',
      href: `/${owner}/${repo}/issues`,
      icon: GitBranch
    },
    {
      title: 'Board',
      href: `/${owner}/${repo}/board`,
      icon: Kanban
    },
    {
      title: 'Groups',
      href: `/${owner}/${repo}/groups`,
      icon: Target
    },
    {
      title: 'Releases',
      href: `/${owner}/${repo}/releases`,
      icon: Calendar
    },
    {
      title: 'Documents',
      href: `/${owner}/${repo}/docs`,
      icon: FileText
    },
    {
      title: 'Labels',
      href: `/${owner}/${repo}/labels`,
      icon: Tags
    },
    {
      title: 'Milestones',
      href: `/${owner}/${repo}/milestones`,
      icon: Calendar
    },
    {
      title: 'Automations',
      href: `/${owner}/${repo}/automations`,
      icon: Zap
    },
    {
      title: 'Agent',
      href: `/${owner}/${repo}/agent`,
      icon: Bot
    }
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

        return (
          <Link
            key={item.href}
            href={item.href}
            className={cn(
              "flex items-center space-x-2 text-sm font-medium transition-colors hover:text-primary",
              isActive ? "text-primary" : "text-muted-foreground"
            )}
          >
            <Icon className="h-4 w-4" />
            <span>{item.title}</span>
          </Link>
        );
      })}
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