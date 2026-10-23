'use client';

/**
 * Menu helpers (the wiom-hub `constants/menuUtils.ts` pattern): which items the current user may
 * see, and which item matches the current URL.
 */

import { useMemo } from 'react';
import { useCurrentUser } from '@/lib/use-current-user';
import { isPathActive } from '@/lib/routes';
import type { MenuItem, MenuRequirement, MenuSection } from '@/config/menus';

/** Returns the menu with items the current user can't see removed (and sections left empty dropped). */
export function useVisibleMenu(sections: MenuSection[]): MenuSection[] {
  const { user } = useCurrentUser();
  const isSuperadmin = !!user?.isSuperadmin;
  return useMemo(() => {
    const allowed = (req?: MenuRequirement) => !req || (req === 'superadmin' && isSuperadmin);
    return sections
      .map((s) => ({ ...s, items: s.items.filter((i) => allowed(i.requires)) }))
      .filter((s) => s.items.length > 0);
  }, [sections, isSuperadmin]);
}

/** True when the URL is the item's page (or a page below it), or one of its `activeAlso` paths. */
export function isMenuItemActive(pathname: string, item: MenuItem): boolean {
  return [item.href, ...(item.activeAlso ?? [])].some((href) => isPathActive(pathname, href));
}
