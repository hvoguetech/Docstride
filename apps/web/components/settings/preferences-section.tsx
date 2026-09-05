'use client';

// Personal preferences — Appearance (theme + accent + density) and Defaults. These are per-user
// and follow you across workspaces, so they live on the Preferences (Personal) settings page.

import { useState, useEffect } from 'react';
import { useTheme } from 'next-themes';
import { usePalette, PALETTES } from '@/components/theme/palette-provider';
import { cn } from '@/lib/utils';
import { Sun, Moon, Monitor, Check } from 'lucide-react';
import { SettingsHeader } from './settings-header';

export function PreferencesSection() {
  const { theme, setTheme } = useTheme();
  const { palette, setPalette } = usePalette();
  const [mounted, setMounted] = useState(false);
  const [density, setDensity] = useState('comfortable');
  const [home, setHome] = useState('/builder');
  const [canvasMode, setCanvasMode] = useState('split');
  useEffect(() => {
    setMounted(true);
    try {
      setDensity(localStorage.getItem('settings.density') || 'comfortable');
      setHome(localStorage.getItem('settings.home') || '/builder');
      setCanvasMode(localStorage.getItem('settings.canvasMode') || 'split');
    } catch { /* ignore */ }
  }, []);
  const remember = (k: string, v: string, set: (v: string) => void) => { set(v); try { localStorage.setItem(k, v); } catch { /* ignore */ } };

  const themes = [
    { v: 'light', label: 'Light', Icon: Sun },
    { v: 'dark', label: 'Dark', Icon: Moon },
    { v: 'system', label: 'System', Icon: Monitor },
  ] as const;

  return (
    <div className="space-y-5">
      <SettingsHeader title="Preferences" description="Only you see these. They follow you across workspaces." />

      {/* Appearance */}
      <div className="overflow-hidden rounded-[14px] border border-border bg-card">
        <div className="border-b border-border px-[18px] py-[15px] text-[14px] font-semibold">Appearance</div>
        <div className="border-b border-border px-[18px] py-4">
          <div className="mb-2.5 text-[13px] font-medium">Theme</div>
          <div className="flex gap-2.5">
            {themes.map((t) => {
              const active = mounted && theme === t.v;
              return (
                <button key={t.v} onClick={() => setTheme(t.v)}
                  className={cn('flex-1 rounded-[11px] border p-2.5 text-left transition-colors', active ? 'border-primary bg-accent' : 'border-border hover:bg-muted/50')}>
                  <div className="flex h-[44px] items-center justify-center rounded-[7px] border border-border bg-muted/40 text-muted-foreground"><t.Icon className="h-4 w-4" /></div>
                  <div className={cn('mt-2 flex items-center gap-1.5 text-[12.5px] font-medium', active && 'text-primary')}>
                    {active && <Check className="h-3.5 w-3.5" />}{t.label}
                  </div>
                </button>
              );
            })}
          </div>
        </div>
        <div className="flex items-center gap-3.5 border-b border-border px-[18px] py-[15px]">
          <div className="flex-1"><div className="text-[13px] font-medium">Accent</div><div className="mt-px text-[12px] text-muted-foreground">Used for primary actions and active state.</div></div>
          <div className="flex gap-1.5">
            {PALETTES.map((p) => {
              const active = mounted && palette === p.id;
              return (
                <button key={p.id} title={p.label} onClick={() => setPalette(p.id)}
                  className={cn('h-6 w-6 rounded-full border border-border/40 ring-offset-2 ring-offset-card transition-shadow', active && 'ring-2 ring-ring')}
                  style={{ backgroundColor: p.color }} />
              );
            })}
          </div>
        </div>
        <div className="flex items-center gap-3.5 px-[18px] py-[15px]">
          <div className="flex-1"><div className="text-[13px] font-medium">Density</div><div className="mt-px text-[12px] text-muted-foreground">Row height across lists and tables.</div></div>
          <Segmented value={density} onChange={(v) => remember('settings.density', v, setDensity)}
            options={[{ v: 'comfortable', label: 'Comfortable' }, { v: 'compact', label: 'Compact' }]} />
        </div>
      </div>

      {/* Defaults */}
      <div className="overflow-hidden rounded-[14px] border border-border bg-card">
        <div className="border-b border-border px-[18px] py-[15px] text-[14px] font-semibold">Defaults</div>
        <div className="flex items-center gap-3.5 border-b border-border px-[18px] py-[15px]">
          <div className="flex-1"><div className="text-[13px] font-medium">Home screen</div><div className="mt-px text-[12px] text-muted-foreground">Where the logo takes you.</div></div>
          <select value={home} onChange={(e) => remember('settings.home', e.target.value, setHome)}
            className="h-[34px] min-w-[170px] rounded-[9px] border border-border bg-card px-2.5 text-[13px]">
            <option value="/builder">Ask</option>
            <option value="/products">Products</option>
            <option value="/documents">Documents</option>
            <option value="/inbox">Inbox</option>
          </select>
        </div>
        <div className="flex items-center gap-3.5 px-[18px] py-[15px]">
          <div className="flex-1"><div className="text-[13px] font-medium">Open artifacts in</div><div className="mt-px text-[12px] text-muted-foreground">Split canvas keeps the chat visible; overlay is full width.</div></div>
          <Segmented value={canvasMode} onChange={(v) => remember('settings.canvasMode', v, setCanvasMode)}
            options={[{ v: 'split', label: 'Split' }, { v: 'overlay', label: 'Overlay' }]} />
        </div>
      </div>
    </div>
  );
}

function Segmented({ value, onChange, options }: {
  value: string; onChange: (v: string) => void; options: { v: string; label: string }[];
}) {
  return (
    <div className="flex gap-0.5 rounded-[9px] border border-border bg-muted/50 p-[3px]">
      {options.map((o) => (
        <button key={o.v} onClick={() => onChange(o.v)}
          className={cn('h-[26px] rounded-[6px] px-3 text-[12px] font-medium transition-colors', value === o.v ? 'bg-card text-foreground shadow-sm' : 'text-muted-foreground')}>
          {o.label}
        </button>
      ))}
    </div>
  );
}
