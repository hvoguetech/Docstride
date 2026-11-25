'use client';

/**
 * Appearance controls for the account menu (the user chip at the bottom of the nav rail): the theme
 * — Light / Dark / System — as a pressed-in segmented control, and the accent palette as swatches
 * (no visible label; screen readers hear "Accent colour"). The same settings as Settings →
 * Preferences → Appearance, one click away.
 *
 * Both are menu radio groups (role="menuitemradio" + aria-checked), so ↑/↓ reach every option and
 * screen readers hear which one is on. Choosing keeps the menu open, so you can try a few.
 */

import * as DropdownMenuPrimitive from '@radix-ui/react-dropdown-menu';
import { useTheme } from 'next-themes';
import { Check, Monitor, Moon, Sun } from 'lucide-react';
import { PALETTES, usePalette, type PaletteId } from '@/components/theme/palette-provider';

const MODES = [
  { v: 'light', label: 'Light', Icon: Sun },
  { v: 'dark', label: 'Dark', Icon: Moon },
  { v: 'system', label: 'System', Icon: Monitor },
] as const;

// Sized by their labels (flex-auto), not equal thirds, so "System" fits the 198px menu.
const keepOpen = (e: Event) => e.preventDefault();

export function AppearanceMenuSection() {
  const { theme, setTheme } = useTheme();
  const { palette, setPalette } = usePalette();

  return (
    <div className="px-2 pb-2 pt-1">
      <DropdownMenuPrimitive.Label className="pb-1.5 text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">
        Appearance
      </DropdownMenuPrimitive.Label>
      <DropdownMenuPrimitive.RadioGroup
        value={theme ?? 'system'}
        onValueChange={setTheme}
        aria-label="Theme"
        className="inset-well flex min-w-0 gap-0.5 overflow-hidden rounded-[10px] p-0.5"
      >
        {MODES.map(({ v, label, Icon }) => (
          <DropdownMenuPrimitive.RadioItem
            key={v}
            value={v}
            onSelect={keepOpen}
            className="flex h-[26px] flex-auto cursor-default select-none items-center justify-center gap-[3px] whitespace-nowrap rounded-[7px] px-1 text-[11px] font-medium text-foreground/70 outline-none transition-colors focus-visible:ring-2 focus-visible:ring-ring data-[highlighted]:bg-card/60 data-[highlighted]:text-foreground data-[state=checked]:bg-card data-[state=checked]:text-foreground data-[state=checked]:shadow-[var(--thumb-shadow),0_0_0_1px_var(--well-edge)]"
          >
            <Icon aria-hidden className="h-3 w-3 shrink-0" />
            {label}
          </DropdownMenuPrimitive.RadioItem>
        ))}
      </DropdownMenuPrimitive.RadioGroup>

      <DropdownMenuPrimitive.RadioGroup
        value={palette}
        onValueChange={(v) => setPalette(v as PaletteId)}
        aria-label="Accent colour"
        className="mt-2.5 flex items-center justify-between px-0.5"
      >
        {PALETTES.map((p) => (
          <DropdownMenuPrimitive.RadioItem
            key={p.id}
            value={p.id}
            onSelect={keepOpen}
            title={p.label}
            className="grid h-[22px] w-[22px] cursor-default place-items-center rounded-full outline-none ring-offset-1 ring-offset-popover transition-shadow data-[highlighted]:ring-2 data-[highlighted]:ring-ring/40 data-[state=checked]:ring-2 data-[state=checked]:ring-ring"
          >
            <span aria-hidden className="grid h-4 w-4 place-items-center rounded-full" style={{ backgroundColor: p.color }}>
              <DropdownMenuPrimitive.ItemIndicator>
                <Check className="h-2.5 w-2.5 text-white drop-shadow" strokeWidth={3} />
              </DropdownMenuPrimitive.ItemIndicator>
            </span>
            <span className="sr-only">{p.label}</span>
          </DropdownMenuPrimitive.RadioItem>
        ))}
      </DropdownMenuPrimitive.RadioGroup>
    </div>
  );
}
