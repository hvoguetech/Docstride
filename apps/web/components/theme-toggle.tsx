'use client';

import { useEffect, useState } from 'react';
import { Check, Moon, Sun } from 'lucide-react';
import { useTheme } from 'next-themes';

import { cn } from '@/lib/utils';
import { Button } from '@/components/ui/button';
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu';
import { PALETTES, usePalette } from '@/components/theme/palette-provider';

const MODES = [
  { v: 'light', label: 'Light' },
  { v: 'dark', label: 'Dark' },
  { v: 'system', label: 'System' },
] as const;

/** Appearance menu: light/dark/system MODE (next-themes) + accent PALETTE (data-theme). */
export function ThemeToggle() {
  const { theme, setTheme } = useTheme();
  const { palette, setPalette } = usePalette();
  // Gate current-state indicators until mounted so SSR (which can't know the stored
  // mode/palette) doesn't mismatch the client on hydration.
  const [mounted, setMounted] = useState(false);
  useEffect(() => setMounted(true), []);

  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button variant="ghost" size="sm" className="relative h-8 w-8 p-0">
          <Sun className="h-4 w-4 rotate-0 scale-100 transition-all dark:-rotate-90 dark:scale-0" />
          <Moon className="absolute h-4 w-4 rotate-90 scale-0 transition-all dark:rotate-0 dark:scale-100" />
          <span className="sr-only">Appearance</span>
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" className="w-56">
        <DropdownMenuLabel className="text-[11px] font-medium uppercase tracking-wide text-muted-foreground">
          Mode
        </DropdownMenuLabel>
        {MODES.map((m) => (
          <DropdownMenuItem key={m.v} onClick={() => setTheme(m.v)} className="justify-between">
            {m.label}
            {mounted && theme === m.v && <Check className="h-4 w-4" />}
          </DropdownMenuItem>
        ))}

        <DropdownMenuSeparator />

        <DropdownMenuLabel className="text-[11px] font-medium uppercase tracking-wide text-muted-foreground">
          Theme
        </DropdownMenuLabel>
        <div className="grid grid-cols-3 gap-1 p-1">
          {PALETTES.map((p) => {
            const active = mounted && palette === p.id;
            return (
              <button
                key={p.id}
                type="button"
                onClick={() => setPalette(p.id)}
                title={p.label}
                className={cn(
                  'flex flex-col items-center gap-1 rounded-md p-1.5 text-[10px] font-medium transition-colors hover:bg-accent hover:text-accent-foreground',
                  active ? 'ring-2 ring-ring' : 'text-muted-foreground',
                )}
              >
                <span className="relative h-5 w-5 rounded-full border" style={{ backgroundColor: p.color }}>
                  {active && (
                    <Check className="absolute inset-0 m-auto h-3 w-3 text-white drop-shadow" strokeWidth={3} />
                  )}
                </span>
                {p.label}
              </button>
            );
          })}
        </div>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
