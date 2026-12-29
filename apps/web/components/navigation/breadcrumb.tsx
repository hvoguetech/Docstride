'use client';

import Link from '@/components/app-link';
import { ChevronRight, Home } from 'lucide-react';
import { cn } from '@/lib/utils';

export interface BreadcrumbItem {
  title: string;
  href?: string;
  isCurrentPage?: boolean;
}

interface BreadcrumbProps {
  items: BreadcrumbItem[];
  className?: string;
}

export function Breadcrumb({ items, className }: BreadcrumbProps) {
  return (
    <nav className={cn("flex min-w-0 items-center space-x-1 text-sm text-muted-foreground", className)}>
      <Link
        href="/dashboard"
        className="flex items-center hover:text-foreground transition-colors"
      >
        <Home className="h-4 w-4 shrink-0" />
      </Link>

      {items.map((item, index) => (
        <div key={index} className="flex min-w-0 items-center space-x-1">
          <ChevronRight className="h-4 w-4 shrink-0" />
          {item.href && !item.isCurrentPage ? (
            <Link
              href={item.href}
              title={item.title}
              className="inline-block max-w-[16rem] truncate align-bottom hover:text-foreground transition-colors"
            >
              {item.title}
            </Link>
          ) : (
            <span
              title={item.title}
              className={cn(
                "inline-block max-w-[16rem] truncate align-bottom",
                item.isCurrentPage ? "text-foreground font-medium" : "text-muted-foreground"
              )}
            >
              {item.title}
            </span>
          )}
        </div>
      ))}
    </nav>
  );
}

// Helper function to generate breadcrumbs from pathname
export function generateBreadcrumbs(pathname: string, params?: Record<string, string>): BreadcrumbItem[] {
  const segments = pathname.split('/').filter(Boolean);
  const breadcrumbs: BreadcrumbItem[] = [];

  let currentPath = '';

  segments.forEach((segment, index) => {
    currentPath += `/${segment}`;
    const isLast = index === segments.length - 1;

    // Replace dynamic segments with actual values
    let displayName = segment;
    if (params) {
      // Handle common dynamic routes
      if (segment.startsWith('[') && segment.endsWith(']')) {
        const paramKey = segment.slice(1, -1);
        displayName = params[paramKey] || segment;
      }
    }

    // Customize display names for common routes
    const routeDisplayNames: Record<string, string> = {
      'repos': 'Projects',
      'repositories': 'Projects',
      'issues': 'Issues',
      'projects': 'Projects',
      'groups': 'Groups',
      'releases': 'Releases',
      'docs': 'Documents',
      'labels': 'Labels',
      'milestones': 'Milestones',
      'settings': 'Settings'
    };

    if (routeDisplayNames[segment]) {
      displayName = routeDisplayNames[segment];
    }

    breadcrumbs.push({
      title: displayName,
      href: isLast ? undefined : currentPath,
      isCurrentPage: isLast
    });
  });

  return breadcrumbs;
}