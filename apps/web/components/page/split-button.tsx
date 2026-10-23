'use client';

import { Fragment } from 'react';
import type { LucideIcon } from 'lucide-react';
import { ChevronDown } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { IconTooltip } from '@/components/ui/icon-tooltip';
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu';

export interface SplitButtonItem {
  key: string;
  label: string;
  icon?: LucideIcon;
  onClick: () => void;
  disabled?: boolean;
  /** Draw a divider above this item. */
  separatorBefore?: boolean;
}

/**
 * The orange primary action with a ▾ for related actions ("New spec ▾", "New document ▾").
 * The menu is non-modal so its items can open dialogs or a file picker.
 */
export function SplitButton({
  label,
  icon: Icon,
  onClick,
  disabled,
  items,
  menuLabel = 'More ways to add',
}: {
  label: string;
  icon?: LucideIcon;
  onClick: () => void;
  disabled?: boolean;
  items: SplitButtonItem[];
  /** Tooltip / accessible name of the ▾ button. */
  menuLabel?: string;
}) {
  return (
    <div className="flex">
      <Button size="sm" className="h-8 rounded-r-none" onClick={onClick} disabled={disabled}>
        {Icon && <Icon className="mr-1.5 h-4 w-4" />}
        {label}
      </Button>
      <DropdownMenu modal={false}>
        <IconTooltip label={menuLabel}>
          <DropdownMenuTrigger asChild>
            <Button
              size="sm"
              className="h-8 rounded-l-none border-l border-primary-foreground/25 px-2"
              aria-label={menuLabel}
              disabled={disabled}
            >
              <ChevronDown className="h-4 w-4" />
            </Button>
          </DropdownMenuTrigger>
        </IconTooltip>
        <DropdownMenuContent align="end" className="w-48" onCloseAutoFocus={(e) => e.preventDefault()}>
          {items.map((item) => {
            const ItemIcon = item.icon;
            return (
              <Fragment key={item.key}>
                {item.separatorBefore && <DropdownMenuSeparator />}
                <DropdownMenuItem onClick={item.onClick} disabled={item.disabled}>
                  {ItemIcon && <ItemIcon className="mr-2 h-4 w-4" />}
                  {item.label}
                </DropdownMenuItem>
              </Fragment>
            );
          })}
        </DropdownMenuContent>
      </DropdownMenu>
    </div>
  );
}
