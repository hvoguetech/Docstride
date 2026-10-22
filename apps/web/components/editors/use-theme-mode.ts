'use client';

import { useTheme } from 'next-themes';
import type { Theme } from '@/lib/editors/types';

/** Resolved light/dark theme for editors (next-themes; defaults to dark like the app). */
export function useThemeMode(): Theme {
  const { resolvedTheme } = useTheme();
  return resolvedTheme === 'light' ? 'light' : 'dark';
}
