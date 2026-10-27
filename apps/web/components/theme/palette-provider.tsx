'use client';

/**
 * Accent-palette manager. Sits alongside next-themes (which owns light/dark via the `.dark`
 * class): this owns the *accent* palette, set as `data-theme="<id>"` on <html>. The palette
 * definitions live in globals.css as `[data-theme='<id>']` token blocks; here we just persist
 * the choice (localStorage) and toggle the attribute. Default (Slate) sets no attribute.
 *
 * FOUC: a tiny inline script in the root layout applies the stored palette before paint, so
 * this provider only needs to sync React state on mount.
 */

import { createContext, useCallback, useContext, useEffect, useState } from 'react';

export const PALETTE_STORAGE_KEY = 'ui-palette';

// `color` is a representative swatch (roughly the palette's primary) for the picker dots.
// 'default' is Teal — the Docstride "Ink & Teal" base in globals.css; the rest are opt-in palettes.
export const PALETTES = [
  { id: 'default', label: 'Teal', color: '#0e7c86' },
  { id: 'copper', label: 'Copper', color: '#b1542f' },
  { id: 'slate', label: 'Slate', color: '#334155' },
  { id: 'ocean', label: 'Ocean', color: '#1a75d1' },
  { id: 'forest', label: 'Forest', color: '#268052' },
  { id: 'rose', label: 'Rose', color: '#d6295e' },
  { id: 'chartreuse', label: 'Chartreuse', color: '#84b512' },
] as const;

export type PaletteId = (typeof PALETTES)[number]['id'];

const PALETTE_IDS = PALETTES.map((p) => p.id) as readonly string[];

/** Inline snippet run before paint in the root layout — keep in sync with apply()/keys above. */
export const PALETTE_INIT_SCRIPT =
  `(function(){try{var p=localStorage.getItem('${PALETTE_STORAGE_KEY}');` +
  `if(p&&p!=='default'){document.documentElement.setAttribute('data-theme',p);}}catch(e){}})();`;

function applyPalette(p: string) {
  const el = document.documentElement;
  if (p && p !== 'default') el.setAttribute('data-theme', p);
  else el.removeAttribute('data-theme');
}

interface PaletteCtx {
  palette: PaletteId;
  setPalette: (p: PaletteId) => void;
}

const PaletteContext = createContext<PaletteCtx | null>(null);

export function PaletteProvider({ children }: { children: React.ReactNode }) {
  const [palette, setPaletteState] = useState<PaletteId>('default');

  // Sync React state from what the pre-paint script already applied (localStorage).
  useEffect(() => {
    try {
      const stored = window.localStorage.getItem(PALETTE_STORAGE_KEY);
      if (stored && PALETTE_IDS.includes(stored)) {
        setPaletteState(stored as PaletteId);
      } else if (stored) {
        // Stale id (e.g. a palette that was renamed/removed) — normalize to default so
        // the pre-paint script's leftover data-theme doesn't linger with no matching rule.
        window.localStorage.removeItem(PALETTE_STORAGE_KEY);
        document.documentElement.removeAttribute('data-theme');
      }
    } catch {
      /* private mode / storage disabled — stay on default */
    }
  }, []);

  const setPalette = useCallback((p: PaletteId) => {
    setPaletteState(p);
    applyPalette(p);
    try {
      window.localStorage.setItem(PALETTE_STORAGE_KEY, p);
    } catch {
      /* best-effort persistence */
    }
  }, []);

  return <PaletteContext.Provider value={{ palette, setPalette }}>{children}</PaletteContext.Provider>;
}

export function usePalette(): PaletteCtx {
  const ctx = useContext(PaletteContext);
  if (!ctx) throw new Error('usePalette must be used within a PaletteProvider');
  return ctx;
}
