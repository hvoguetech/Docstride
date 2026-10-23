'use client';

import { useEffect, useState, useTransition } from 'react';
import { Check, LogOut, Monitor, Moon, Palette, Sun } from 'lucide-react';
import { useTheme } from 'next-themes';

import { cn } from '@/lib/utils';
import { logoutAction } from '@/lib/server-actions/auth';
import { Avatar, AvatarFallback } from '@/components/ui/avatar';
import { IconTooltip } from '@/components/ui/icon-tooltip';
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuPortal,
  DropdownMenuSeparator,
  DropdownMenuSub,
  DropdownMenuSubContent,
  DropdownMenuSubTrigger,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu';
import { PALETTES, usePalette } from '@/components/theme/palette-provider';

const MODES = [
  { v: 'light', label: 'Light', icon: Sun },
  { v: 'dark', label: 'Dark', icon: Moon },
  { v: 'system', label: 'System', icon: Monitor },
] as const;

/**
 * Top-bar account menu: avatar button → name/email, Appearance (mode + accent)
 * and Sign out. Replaces the separate theme toggle, inline name/email and Sign out button.
 */
export function UserMenu({ username, email }: { username: string; email?: string | null }) {
  const { theme, setTheme } = useTheme();
  const { palette, setPalette } = usePalette();
  const [isPending, startTransition] = useTransition();
  // Current-state checks only after mount — SSR can't know the stored mode/palette.
  const [mounted, setMounted] = useState(false);
  useEffect(() => setMounted(true), []);
  // Tracked here (not via data-state) because the tooltip wrapper overrides the trigger's data-state.
  const [open, setOpen] = useState(false);

  const initial = (username || '?').charAt(0).toUpperCase();

  function signOut() {
    startTransition(async () => {
      // Clear the client-side Bearer token first — logoutAction redirects, so nothing after it runs.
      localStorage.removeItem('authToken');
      localStorage.removeItem('refreshToken');
      await logoutAction();
    });
  }

  return (
    <DropdownMenu open={open} onOpenChange={setOpen}>
      <IconTooltip label="Account" side="bottom">
        <DropdownMenuTrigger asChild>
          <button
            type="button"
            aria-label="Account menu"
            className={cn(
              'rounded-full border outline-none transition-colors focus-visible:ring-2 focus-visible:ring-ring',
              open ? 'border-primary/70 ring-2 ring-primary/25' : 'border-border hover:border-primary/50',
            )}
          >
            <Avatar className="h-7 w-7">
              <AvatarFallback className="text-xs font-medium">{initial}</AvatarFallback>
            </Avatar>
          </button>
        </DropdownMenuTrigger>
      </IconTooltip>
      <DropdownMenuContent align="end" sideOffset={8} className="w-64 p-1" onCloseAutoFocus={(e) => e.preventDefault()}>
        <div className="flex items-center gap-3 px-2 py-2.5">
          <Avatar className="h-9 w-9">
            <AvatarFallback className="text-sm font-medium">{initial}</AvatarFallback>
          </Avatar>
          <div className="min-w-0">
            <p className="truncate text-sm font-medium">{username}</p>
            {email && <p className="truncate text-xs text-muted-foreground">{email}</p>}
          </div>
        </div>

        <DropdownMenuSeparator />

        <DropdownMenuSub>
          <DropdownMenuSubTrigger className="gap-2">
            <Palette className="h-4 w-4 text-muted-foreground" />
            Appearance
          </DropdownMenuSubTrigger>
          <DropdownMenuPortal>
            <DropdownMenuSubContent sideOffset={6} className="w-56 p-1">
              <DropdownMenuLabel className="text-[11px] font-medium uppercase tracking-wide text-muted-foreground">
                Mode
              </DropdownMenuLabel>
              {MODES.map((m) => (
                <DropdownMenuItem key={m.v} onSelect={(e) => { e.preventDefault(); setTheme(m.v); }} className="gap-2">
                  <m.icon className="h-4 w-4 text-muted-foreground" />
                  {m.label}
                  {mounted && theme === m.v && <Check className="ml-auto h-4 w-4" />}
                </DropdownMenuItem>
              ))}

              <DropdownMenuSeparator />

              <DropdownMenuLabel className="text-[11px] font-medium uppercase tracking-wide text-muted-foreground">
                Accent
              </DropdownMenuLabel>
              <div className="grid grid-cols-3 gap-1 p-1">
                {PALETTES.map((p) => {
                  const active = mounted && palette === p.id;
                  return (
                    <button
                      key={p.id}
                      type="button"
                      onClick={() => setPalette(p.id)}
                      aria-pressed={active}
                      className={cn(
                        'flex flex-col items-center gap-1 rounded-md border px-1 py-1.5 text-[11px] transition-colors hover:bg-accent hover:text-accent-foreground',
                        active ? 'border-primary font-medium text-foreground' : 'border-transparent text-muted-foreground',
                      )}
                    >
                      <span className="relative h-5 w-5 rounded-full border border-black/20" style={{ backgroundColor: p.color }}>
                        {active && <Check className="absolute inset-0 m-auto h-3 w-3 text-white drop-shadow" strokeWidth={3} />}
                      </span>
                      {p.label}
                    </button>
                  );
                })}
              </div>
            </DropdownMenuSubContent>
          </DropdownMenuPortal>
        </DropdownMenuSub>

        <DropdownMenuSeparator />

        <DropdownMenuItem onSelect={(e) => { e.preventDefault(); signOut(); }} disabled={isPending} className="gap-2">
          <LogOut className="h-4 w-4 text-muted-foreground" />
          {isPending ? 'Signing out…' : 'Sign out'}
        </DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
