'use client';

/**
 * ContextPanel — the 272px side panel that sits between the rail and the main content and
 * changes with the active section (the design's "sidePanel" with panAsk / panDocs / panInbox).
 * Presentational + lightly wired: chat history and inbox filters render their structure and deep-link to the real screens,
 * which own the data in their own phases.
 */

import Link from '@/components/app-link';
import { usePathname, useSearchParams } from 'next/navigation';
import { cn } from '@/lib/utils';
import {
  Plus, MessageSquare, Clock, Users, Star, MessageCircle,
  Inbox as InboxIcon, CircleDot, AtSign, Activity,
} from 'lucide-react';
import type { RailSection } from './app-rail';

export function ContextPanel({ section, slug }: {
  section: RailSection;
  slug: string;
  /** Kept for callers; the panel no longer has its own search box (the top bar has it). */
  onOpenSearch?: () => void;
}) {
  return (
    <aside className="ctx-panel w-[272px] shrink-0">
      {/* No search box here: the top bar's Search (⌘K) sits right above this panel and opens the same
          palette, so a second one only doubled it. */}
      <div className="h-3.5 shrink-0" />
      {section === 'ask' && <AskPanel />}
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

function DocsPanel({ slug }: { slug: string }) {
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
      </div>
    </div>
  );
}

function InboxPanel() {
  // All / Unread are the Inbox page's own tabs (?view=unread), so the panel and the tabs always agree.
  const pathname = usePathname();
  const unreadView = useSearchParams()?.get('view') === 'unread';
  const onInbox = pathname === '/inbox';
  const items = [
    { label: 'All', Icon: InboxIcon, href: '/inbox', active: onInbox && !unreadView },
    { label: 'Unread', Icon: CircleDot, href: '/inbox?view=unread', active: onInbox && unreadView },
    { label: 'Mentions', Icon: AtSign, href: '/inbox', active: false },
    { label: 'Review requests', Icon: MessageCircle, href: '/reviews', active: pathname.startsWith('/reviews') },
    { label: 'Agent runs', Icon: Activity, href: '/fleet', active: pathname.startsWith('/fleet') },
  ];
  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <div className="flex shrink-0 items-center justify-between px-4 pb-2 pt-0.5">
        <span className="ctx-label">Inbox</span>
      </div>
      <div className="min-h-0 flex-1 overflow-y-auto px-2 pb-3.5">
        {items.map(({ label, Icon, href, active }) => (
          <Link key={label} href={href} className={cn('ctx-item', active && 'active')}>
            <Icon className="h-3.5 w-3.5 shrink-0 text-muted-foreground" /><span className="flex-1">{label}</span>
          </Link>
        ))}
      </div>
    </div>
  );
}
