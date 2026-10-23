'use client';

import { useState, useEffect, useRef } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { Bell, UserPlus, FilePlus, FileText, Lock, Rocket, X } from 'lucide-react';
import { apiFetch } from '@/lib/use-api';
import { Button } from '@/components/ui/button';
import { IconTooltip } from '@/components/ui/icon-tooltip';

interface Notification {
  type: string;
  data: Record<string, any>;
  message?: string;
  read: boolean;
}

const EVENT_ICONS: Record<string, React.ReactNode> = {
  issue_assigned: <UserPlus className="h-4 w-4 text-blue-500 flex-shrink-0" />,
  issue_created: <FilePlus className="h-4 w-4 text-green-500 flex-shrink-0" />,
  review_requested: <FileText className="h-4 w-4 text-purple-500 flex-shrink-0" />,
  document_locked: <Lock className="h-4 w-4 text-orange-500 flex-shrink-0" />,
  release_shipped: <Rocket className="h-4 w-4 text-indigo-500 flex-shrink-0" />,
};

const NOTIFICATIONS_KEY = ['notifications'] as const;

export function NotificationBell() {
  const queryClient = useQueryClient();
  const [open, setOpen] = useState(false);
  const dropdownRef = useRef<HTMLDivElement>(null);

  // Shared, deduped poll every 30s (notifications are optional — errors are swallowed).
  const { data: notifications = [] } = useQuery<Notification[]>({
    queryKey: NOTIFICATIONS_KEY,
    queryFn: async () => {
      const data = await apiFetch<Notification[]>('/notifications');
      return Array.isArray(data) ? data : [];
    },
    refetchInterval: 30000,
    retry: false,
  });

  const unreadCount = notifications.filter((n) => !n.read).length;

  // Close dropdown on outside click
  useEffect(() => {
    const handleClick = (e: MouseEvent) => {
      if (dropdownRef.current && !dropdownRef.current.contains(e.target as Node)) {
        setOpen(false);
      }
    };
    if (open) {
      document.addEventListener('mousedown', handleClick);
    }
    return () => document.removeEventListener('mousedown', handleClick);
  }, [open]);

  const handleMarkRead = async (index: number) => {
    try {
      await apiFetch(`/notifications/${index}/read`, { method: 'POST' });
      queryClient.setQueryData<Notification[]>(NOTIFICATIONS_KEY, (prev = []) =>
        prev.map((n, i) => (i === index ? { ...n, read: true } : n))
      );
    } catch {
      // ignore
    }
  };

  const formatMessage = (n: Notification): string => {
    if (n.message) return n.message;
    const actor = n.data?.actor?.username || 'Someone';
    switch (n.type) {
      case 'issue_assigned': {
        const assignee = n.data?.assignee?.username || 'unknown';
        const issue = n.data?.issue || {};
        return `${actor} assigned ${assignee} to issue #${issue.number || '?'}: ${issue.title || 'Untitled'}`;
      }
      case 'issue_created': {
        const issue = n.data?.issue || {};
        return `${actor} created issue #${issue.number || '?'}: ${issue.title || 'Untitled'}`;
      }
      case 'review_requested': {
        const reviewer = n.data?.reviewer?.username || 'unknown';
        const doc = n.data?.document || {};
        return `${actor} requested review from ${reviewer} on: ${doc.title || 'Untitled'}`;
      }
      case 'document_locked': {
        const doc = n.data?.document || {};
        return `${actor} locked document: ${doc.title || 'Untitled'}`;
      }
      case 'release_shipped': {
        const release = n.data?.release || {};
        return `${actor} shipped release: ${release.name || 'Untitled'}`;
      }
      default:
        return `Notification: ${n.type}`;
    }
  };

  return (
    <div className="relative" ref={dropdownRef}>
      <IconTooltip label="Notifications" side="bottom">
      <Button
        variant="ghost"
        size="sm"
        className="relative h-8 w-8 p-0"
        aria-label="Notifications"
        onClick={() => setOpen((prev) => !prev)}
      >
        <Bell className="h-4 w-4" />
        {unreadCount > 0 && (
          <span className="absolute -top-0.5 -right-0.5 flex h-4 w-4 items-center justify-center rounded-full bg-red-500 text-[10px] font-bold text-white">
            {unreadCount > 9 ? '9+' : unreadCount}
          </span>
        )}
      </Button>
      </IconTooltip>

      {open && (
        <div className="absolute right-0 top-full mt-2 w-80 max-h-96 overflow-y-auto rounded-md border bg-popover text-popover-foreground shadow-lg z-50">
          <div className="flex items-center justify-between px-4 py-3 border-b">
            <span className="text-sm font-semibold">Notifications</span>
            <button onClick={() => setOpen(false)} className="text-muted-foreground hover:text-foreground">
              <X className="h-4 w-4" />
            </button>
          </div>

          {notifications.length === 0 ? (
            <div className="px-4 py-8 text-center text-sm text-muted-foreground">
              <Bell className="h-6 w-6 mx-auto mb-2 opacity-40" />
              No notifications yet
            </div>
          ) : (
            <div>
              {notifications.map((n, idx) => (
                <div
                  key={idx}
                  className={`flex items-start gap-3 px-4 py-3 border-b last:border-b-0 cursor-pointer hover:bg-muted/50 transition-colors ${
                    !n.read ? 'bg-primary/10 dark:bg-primary/15' : ''
                  }`}
                  onClick={() => handleMarkRead(idx)}
                >
                  <div className="mt-0.5">
                    {EVENT_ICONS[n.type] || <Bell className="h-4 w-4 text-muted-foreground flex-shrink-0" />}
                  </div>
                  <div className="flex-1 min-w-0">
                    <p className={`text-sm leading-snug ${!n.read ? 'font-medium' : 'text-muted-foreground'}`}>
                      {formatMessage(n)}
                    </p>
                    <p className="text-xs text-muted-foreground mt-1 capitalize">
                      {n.type.replace(/_/g, ' ')}
                    </p>
                  </div>
                  {!n.read && (
                    <span className="mt-1.5 h-2 w-2 rounded-full bg-primary flex-shrink-0" />
                  )}
                </div>
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
