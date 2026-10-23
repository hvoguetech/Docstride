'use client';

import { Search } from 'lucide-react';
import { Input } from '@/components/ui/input';
import { cn } from '@/lib/utils';

/**
 * Search box with a leading magnifier.
 *   size "sm" — 32px, for a tab bar (Specs, Documents)
 *   size "md" — 40px, for a filter row (Notes)
 * `className` sizes the wrapper (e.g. "w-64 lg:w-72", "flex-1 min-w-[220px] max-w-md").
 */
export function SearchInput({
  value,
  onChange,
  placeholder,
  size = 'sm',
  className,
}: {
  value: string;
  onChange: (value: string) => void;
  placeholder: string;
  size?: 'sm' | 'md';
  className?: string;
}) {
  const sm = size === 'sm';
  return (
    <div className={cn('relative', className)}>
      <Search
        className={cn(
          'pointer-events-none absolute top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground',
          sm ? 'left-2.5' : 'left-3',
        )}
      />
      <Input
        type={sm ? 'search' : 'text'}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        placeholder={placeholder}
        aria-label={placeholder}
        className={sm ? 'h-8 pl-8' : 'pl-9'}
      />
    </div>
  );
}
