'use client';

// SettingsSidebar — the persistent sub-nav shared by every settings section (Preferences, General,
// Team, Roles, …). It lives in the (settings) route-group layout so it stays mounted while you move
// between sections, and on the slug-less /settings page it resolves the active workspace itself so
// its Workspace links point at /workspaces/<slug>/…. Active state is derived from the pathname.

import { useEffect, useState } from 'react';
import Link from 'next/link';
import { usePathname } from 'next/navigation';
import { apiFetch } from '@/lib/use-api';
import { cn } from '@/lib/utils';
import {
  User, Building2, Users, ShieldCheck, Bot, Plug, Cpu, Compass, Tags, Activity, Route, MessageSquare } from 'lucide-react';

type Item = { label: string; href?: string; Icon: React.ComponentType<{ className?: string }>; exact?: boolean; matchBare?: boolean };

export function SettingsSidebar({ slug: slugProp }: { slug?: string }) {
  const pathname = usePathname();
  const [resolvedSlug, setResolvedSlug] = useState<string | undefined>(slugProp);

  // Slug-less /settings: resolve the active workspace (remembered → first) so Workspace links work.
  useEffect(() => {
    if (slugProp) { setResolvedSlug(slugProp); return; }
    apiFetch<{ workspaces: { slug: string }[] }>('/workspaces')
      .then((d) => {
        const list = d.workspaces ?? [];
        let saved: string | null = null;
        try { saved = localStorage.getItem('settings.workspaceSlug'); } catch { /* ignore */ }
        setResolvedSlug((list.find((w) => w.slug === saved) ?? list[0])?.slug);
      })
      .catch(() => { /* leave undefined — Workspace links disabled */ });
  }, [slugProp]);

  const slug = resolvedSlug;
  const ws = (p: string) => (slug ? `/workspaces/${slug}/${p}` : undefined);
  const settingsHref = slug ? `/workspaces/${slug}/settings` : '/settings';

  const personal: Item[] = [
    { label: 'Preferences', href: settingsHref, Icon: User, exact: true, matchBare: true },
  ];
  const workspace: Item[] = [
    { label: 'General', href: `${settingsHref}/general`, Icon: Building2 },
    { label: 'Team', href: ws('team'), Icon: Users },
    { label: 'Roles', href: ws('roles'), Icon: ShieldCheck },
    { label: 'Agents & skills', href: ws('agents'), Icon: Bot },
    { label: 'Connections', href: ws('connections'), Icon: Plug },
    { label: 'AI models', href: ws('ai-settings'), Icon: Cpu },
    { label: 'Governance', href: ws('governance'), Icon: Compass },
    { label: 'Document lifecycle', href: ws('lifecycle'), Icon: Tags },
    { label: 'Tracks & phases', href: ws('tracks'), Icon: Route },
    { label: 'Feedback types', href: ws('feedback-types'), Icon: MessageSquare },
    { label: 'Progress tracking', href: ws('progress-tracking'), Icon: Activity },
  ];

  const isActive = (item: Item) => {
    if (item.matchBare && pathname === '/settings') return true;
    if (!item.href) return false;
    return item.exact ? pathname === item.href : pathname === item.href || pathname.startsWith(`${item.href}/`);
  };

  const renderItem = (item: Item) => {
    const active = isActive(item);
    // Same rows as the Inbox's left-hand menu.
    const cls = cn(
      'flex h-8 items-center gap-2.5 rounded-[8px] px-2.5 text-[13px] font-medium outline-none transition-colors focus-visible:ring-2 focus-visible:ring-ring',
      active ? 'bg-primary/10 text-primary' : 'text-foreground/75 hover:bg-muted hover:text-foreground',
    );
    const inner = (
      <>
        <item.Icon aria-hidden className="h-4 w-4 shrink-0" />
        <span className="flex-1 truncate">{item.label}</span>
      </>
    );
    // Workspace links have no href until a slug resolves (slug-less /settings before fetch) — show
    // them disabled until then; Preferences always has an href (/settings when no slug).
    return item.href
      ? <Link key={item.label} href={item.href} aria-current={active ? 'page' : undefined} className={cls}>{inner}</Link>
      : <div key={item.label} className={cn(cls, 'cursor-default opacity-50')}>{inner}</div>;
  };

  return (
    <nav aria-label="Settings" className="flex w-[212px] shrink-0 flex-col gap-0.5 overflow-y-auto border-r border-border px-2 py-3">
      <div className="px-2.5 pb-1 text-[10.5px] font-semibold uppercase tracking-wide text-muted-foreground">Personal</div>
      {personal.map(renderItem)}
      <div className="px-2.5 pb-1 pt-4 text-[10.5px] font-semibold uppercase tracking-wide text-muted-foreground">Workspace</div>
      {workspace.map(renderItem)}
    </nav>
  );
}
