'use client';

/**
 * ContextPanel — the 272px side panel that sits between the rail and the main content and
 * changes with the active section (the design's "sidePanel" with panAsk / panProducts /
 * panDocs / panInbox). Presentational + lightly wired: products come from the workspace API;
 * chat history and inbox filters render their structure and deep-link to the real screens,
 * which own the data in their own phases.
 */

import Link from 'next/link';
import { usePathname } from 'next/navigation';
import { useApi } from '@/lib/use-api';
import { cn } from '@/lib/utils';
import {
  Search, Plus, MessageSquare, Clock, Users, Star, MessageCircle,
  BookOpen, Compass, Inbox as InboxIcon, CircleDot, AtSign, Activity,
} from 'lucide-react';
import type { RailSection } from './app-rail';

interface Product { id: string; name: string; slug: string; description?: string | null; project_count: number; spec_count: number }

export function ContextPanel({ section, slug, onOpenSearch }: {
  section: RailSection;
  slug: string;
  onOpenSearch: () => void;
}) {
  return (
    <aside className="ctx-panel w-[272px] shrink-0">
      <div className="shrink-0 p-3.5 pb-2.5">
        <button
          onClick={onOpenSearch}
          className="flex h-[34px] w-full items-center gap-2 rounded-[10px] border border-border bg-muted/50 px-2.5 text-left"
        >
          <Search className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />
          <span className="flex-1 text-[13px] text-muted-foreground">Search everything</span>
          <span className="kbd">⌘K</span>
        </button>
      </div>
      {section === 'ask' && <AskPanel />}
      {section === 'products' && <ProductsPanel slug={slug} />}
      {section === 'documents' && <DocsPanel slug={slug} />}
      {section === 'inbox' && <InboxPanel />}
    </aside>
  );
}

function Label({ children }: { children: React.ReactNode }) {
  return <div className="ctx-label px-2.5 pb-1.5 pt-3.5">{children}</div>;
}

function AskPanel() {
  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <div className="shrink-0 px-3.5 pb-2.5">
        <Link
          href="/builder"
          className="flex h-9 w-full items-center justify-center gap-1.5 rounded-[10px] bg-primary text-[13.5px] font-semibold text-primary-foreground"
        >
          <Plus className="h-[15px] w-[15px]" /> New chat
        </Link>
      </div>
      <div className="min-h-0 flex-1 overflow-y-auto px-2 pb-3.5">
        <Label>Recent</Label>
        <Link href="/builder" className="ctx-item">
          <MessageSquare className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />
          <span className="flex-1 truncate">Open Ask</span>
        </Link>
        <p className="px-2.5 pt-2 text-[11.5px] leading-4 text-muted-foreground">
          Your recent chats appear here.
        </p>
      </div>
    </div>
  );
}

function ProductsPanel({ slug }: { slug: string }) {
  const { data } = useApi<Product[]>(slug ? `/workspaces/${slug}/products` : null);
  const products = data ?? [];
  const pathname = usePathname();
  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <div className="flex shrink-0 items-center justify-between px-4 pb-2 pt-0.5">
        <span className="ctx-label">Products</span>
        {slug && (
          <Link href={`/workspaces/${slug}/products/new`} title="New product"
            className="flex h-6 w-6 items-center justify-center rounded-[7px] border border-border bg-card">
            <Plus className="h-[13px] w-[13px] text-muted-foreground" />
          </Link>
        )}
      </div>
      <div className="min-h-0 flex-1 overflow-y-auto px-2 pb-3.5">
        {products.map((p) => {
          const href = `/workspaces/${slug}/products/${p.id}`;
          const active = pathname.startsWith(href);
          return (
            <Link key={p.id} href={href} className={cn('ctx-item', active && 'active')}>
              <span className="flex h-[22px] w-[22px] shrink-0 items-center justify-center rounded-md bg-muted text-[10px] font-bold text-muted-foreground">
                {p.name.slice(0, 2).toUpperCase()}
              </span>
              <span className="flex-1 truncate">{p.name}</span>
              <span className="text-[11px] text-muted-foreground">{p.spec_count}</span>
            </Link>
          );
        })}
        <div className="mx-2 my-2.5 h-px bg-border" />
        <Label>Workspace</Label>
        <Link href="/documents" className="ctx-item">
          <BookOpen className="h-3.5 w-3.5 shrink-0 text-muted-foreground" /><span className="flex-1">Knowledge base</span>
        </Link>
        {slug && (
          <Link href={`/workspaces/${slug}/governance`} className="ctx-item">
            <Compass className="h-3.5 w-3.5 shrink-0 text-muted-foreground" /><span className="flex-1">Governance</span>
          </Link>
        )}
      </div>
    </div>
  );
}

function DocsPanel({ slug }: { slug: string }) {
  const { data } = useApi<Product[]>(slug ? `/workspaces/${slug}/products` : null);
  const products = data ?? [];
  const docsHref = slug ? `/workspaces/${slug}/docs` : '/documents';
  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <div className="flex shrink-0 items-center justify-between px-4 pb-2 pt-0.5">
        <span className="ctx-label">Library</span>
      </div>
      <div className="min-h-0 flex-1 overflow-y-auto px-2 pb-3.5">
        <Link href={docsHref} className="ctx-item"><Clock className="h-3.5 w-3.5 shrink-0 text-muted-foreground" /><span className="flex-1">Recent</span></Link>
        <Link href={docsHref} className="ctx-item"><Users className="h-3.5 w-3.5 shrink-0 text-muted-foreground" /><span className="flex-1">Shared with me</span></Link>
        <Link href={docsHref} className="ctx-item"><Star className="h-3.5 w-3.5 shrink-0 text-muted-foreground" /><span className="flex-1">Starred</span></Link>
        <Link href="/inbox" className="ctx-item"><MessageCircle className="h-3.5 w-3.5 shrink-0 text-muted-foreground" /><span className="flex-1">Needs my review</span></Link>
        <div className="mx-2 my-2.5 h-px bg-border" />
        <Label>Scope</Label>
        <Link href={docsHref} className="ctx-item"><span className="h-[7px] w-[7px] shrink-0 rounded-full bg-border" /><span className="flex-1">All products</span></Link>
        {products.map((p) => (
          <Link key={p.id} href={docsHref} className="ctx-item">
            <span className="h-[7px] w-[7px] shrink-0 rounded-full bg-muted-foreground/50" />
            <span className="flex-1 truncate">{p.name}</span>
            <span className="text-[11px] text-muted-foreground">{p.spec_count}</span>
          </Link>
        ))}
      </div>
    </div>
  );
}

function InboxPanel() {
  const items = [
    { label: 'All', Icon: InboxIcon, href: '/inbox' },
    { label: 'Unread', Icon: CircleDot, href: '/inbox' },
    { label: 'Mentions', Icon: AtSign, href: '/inbox' },
    { label: 'Review requests', Icon: MessageCircle, href: '/reviews' },
    { label: 'Agent runs', Icon: Activity, href: '/fleet' },
  ];
  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <div className="flex shrink-0 items-center justify-between px-4 pb-2 pt-0.5">
        <span className="ctx-label">Inbox</span>
      </div>
      <div className="min-h-0 flex-1 overflow-y-auto px-2 pb-3.5">
        {items.map(({ label, Icon, href }, i) => (
          <Link key={label} href={href} className={cn('ctx-item', i === 0 && 'active')}>
            <Icon className="h-3.5 w-3.5 shrink-0 text-muted-foreground" /><span className="flex-1">{label}</span>
          </Link>
        ))}
      </div>
    </div>
  );
}
