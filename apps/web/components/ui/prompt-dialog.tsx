'use client';

/**
 * useDialogs — a promise-based replacement for the browser's `window.prompt` / `window.confirm`,
 * built on the app's own Dialog design system (a good product never surfaces a raw browser popup).
 *
 *   const { prompt, confirm, node } = useDialogs();
 *   const name = await prompt({ title: 'New folder', label: 'Folder name', confirmText: 'Create' });
 *   if (!name) return;                        // cancelled or empty
 *   const ok = await confirm({ title: 'Delete document', description: '…', destructive: true });
 *
 * Render `{node}` once anywhere in the component. Only one dialog is live at a time (these were
 * synchronous prompts, so callers never stacked them); a second call before the first resolves
 * cancels the first. `prompt` resolves the trimmed value, or `null` on cancel / empty input.
 */

import { useCallback, useRef, useState } from 'react';
import {
  Dialog, DialogContent, DialogHeader, DialogTitle, DialogDescription, DialogFooter,
} from '@/components/ui/dialog';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';

export interface PromptOptions {
  title: string;
  description?: string;
  label?: string;
  defaultValue?: string;
  placeholder?: string;
  confirmText?: string;   // default "Save"
}
export interface ConfirmOptions {
  title: string;
  description?: string;
  confirmText?: string;   // default "Confirm"
  cancelText?: string;    // default "Cancel"
  destructive?: boolean;
}

type Active =
  | { kind: 'prompt'; opts: PromptOptions }
  | { kind: 'confirm'; opts: ConfirmOptions }
  | null;

export function useDialogs() {
  const [active, setActive] = useState<Active>(null);
  const [value, setValue] = useState('');
  // The pending promise resolver — kept in a ref so `close` never reads a stale closure.
  const resolveRef = useRef<((v: unknown) => void) | null>(null);

  const settle = useCallback((result: string | null | boolean) => {
    const r = resolveRef.current;
    resolveRef.current = null;
    setActive(null);
    r?.(result);
  }, []);

  const prompt = useCallback((opts: PromptOptions) => {
    // A new request supersedes any still-open one (cancel the previous cleanly).
    resolveRef.current?.(null);
    setValue(opts.defaultValue ?? '');
    return new Promise<string | null>((resolve) => {
      resolveRef.current = resolve as (v: unknown) => void;
      setActive({ kind: 'prompt', opts });
    });
  }, []);

  const confirm = useCallback((opts: ConfirmOptions) => {
    resolveRef.current?.(false);
    return new Promise<boolean>((resolve) => {
      resolveRef.current = resolve as (v: unknown) => void;
      setActive({ kind: 'confirm', opts });
    });
  }, []);

  const node = (
    <Dialog
      open={!!active}
      onOpenChange={(open) => { if (!open) settle(active?.kind === 'confirm' ? false : null); }}
    >
      <DialogContent className="max-w-md">
        {active?.kind === 'prompt' ? (
          <form
            onSubmit={(e) => { e.preventDefault(); const v = value.trim(); settle(v || null); }}
          >
            <DialogHeader>
              <DialogTitle>{active.opts.title}</DialogTitle>
              {active.opts.description && <DialogDescription>{active.opts.description}</DialogDescription>}
            </DialogHeader>
            <div className="py-4">
              {active.opts.label && (
                <label className="mb-1.5 block text-[12.5px] font-medium text-foreground">{active.opts.label}</label>
              )}
              <Input
                autoFocus
                aria-label={active.opts.label ?? active.opts.title}
                value={value}
                placeholder={active.opts.placeholder}
                onChange={(e) => setValue(e.target.value)}
                onFocus={(e) => e.currentTarget.select()}
              />
            </div>
            <DialogFooter>
              <Button type="button" variant="ghost" onClick={() => settle(null)}>Cancel</Button>
              <Button type="submit" disabled={!value.trim()}>{active.opts.confirmText ?? 'Save'}</Button>
            </DialogFooter>
          </form>
        ) : active?.kind === 'confirm' ? (
          <>
            <DialogHeader>
              <DialogTitle>{active.opts.title}</DialogTitle>
              {active.opts.description && <DialogDescription>{active.opts.description}</DialogDescription>}
            </DialogHeader>
            <DialogFooter className="mt-2">
              <Button variant="ghost" onClick={() => settle(false)}>{active.opts.cancelText ?? 'Cancel'}</Button>
              <Button
                variant={active.opts.destructive ? 'destructive' : 'default'}
                onClick={() => settle(true)}
              >
                {active.opts.confirmText ?? 'Confirm'}
              </Button>
            </DialogFooter>
          </>
        ) : null}
      </DialogContent>
    </Dialog>
  );

  return { prompt, confirm, node };
}
