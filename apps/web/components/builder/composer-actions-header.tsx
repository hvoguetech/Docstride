'use client';

/**
 * ComposerActionsHeader — the spec/app actions injected at the top of the composer "+" menu
 * (`ComposerPlusMenu`'s `header` slot): New spec ▸, Specs switcher, Attach repos to scan, Generate app.
 *
 * Single source of truth so the "+" menu is IDENTICAL whether the Builder is showing the spec
 * composer (SpecStudioChat) or a chat (SessionChat) — each host just passes context-appropriate
 * callbacks. Renders DropdownMenu sub-items, so it must live inside a DropdownMenuContent (which the
 * `header` slot is). Every item is gated on its handler, so a host can still opt out of one.
 */

import { useEffect, useState } from 'react';
import { apiFetch } from '@/lib/use-api';
import {
  DropdownMenuSub, DropdownMenuSubTrigger, DropdownMenuSubContent,
  DropdownMenuItem, DropdownMenuSeparator, DropdownMenuLabel,
} from '@/components/ui/dropdown-menu';
import { Plus, FileText, Sparkles, GitBranch, Rocket, Check } from 'lucide-react';

type Spec = { id: string; title: string; readiness?: string; category?: { name: string } | null };

export function ComposerActionsHeader({
  workspaceSlug, onNewSpec, onNewBlankSpec, specs, onSelectSpec, activeSpecId,
  onOpenScanPicker, onGenerateApp,
}: {
  workspaceSlug?: string;
  onNewSpec?: (cat: { slug: string; name: string }) => void;   // start a new spec of this type
  onNewBlankSpec?: () => void;                                  // pre-wrapped by the host (clears state)
  specs?: Spec[];
  onSelectSpec?: (id: string) => void;
  activeSpecId?: string | null;
  onOpenScanPicker?: () => void;
  onGenerateApp?: () => void;                                   // pre-bound to the host's draft/prompt
}) {
  // Fetch the workspace's spec types so "New spec ▸" is identical across composers (no host passes them).
  const [types, setTypes] = useState<{ slug: string; name: string }[]>([]);
  useEffect(() => {
    if (!workspaceSlug) { setTypes([]); return; }
    let cancelled = false;
    apiFetch<{ slug: string; name: string }[]>(`/workspaces/${workspaceSlug}/document-categories`)
      .then((r) => { if (!cancelled) setTypes(Array.isArray(r) ? r : []); }).catch(() => {});
    return () => { cancelled = true; };
  }, [workspaceSlug]);
  const newSpecTypes = types.length ? types : [{ slug: 'product-spec', name: 'Product Spec' }];

  const groups: { name: string; items: Spec[] }[] = [];
  for (const s of specs ?? []) {
    const name = s.category?.name || 'Specs';
    let g = groups.find((x) => x.name === name);
    if (!g) { g = { name, items: [] }; groups.push(g); }
    g.items.push(s);
  }

  return (
    <>
      {onNewSpec && (
        <DropdownMenuSub>
          <DropdownMenuSubTrigger className="gap-2"><Plus className="h-4 w-4" /> New spec</DropdownMenuSubTrigger>
          <DropdownMenuSubContent className="max-h-72 overflow-y-auto">
            {newSpecTypes.map((t) => (
              <DropdownMenuItem key={t.slug} className="gap-2" onClick={() => onNewSpec(t)}>
                <FileText className="h-4 w-4" /> {t.name}
              </DropdownMenuItem>
            ))}
            {onNewBlankSpec && (
              <>
                <DropdownMenuSeparator />
                <DropdownMenuItem className="gap-2" onClick={onNewBlankSpec}>
                  <Sparkles className="h-4 w-4" /> Blank — no project
                </DropdownMenuItem>
              </>
            )}
          </DropdownMenuSubContent>
        </DropdownMenuSub>
      )}
      {onSelectSpec && (specs?.length ?? 0) > 0 && (
        <>
          <DropdownMenuSeparator />
          <DropdownMenuSub>
            <DropdownMenuSubTrigger className="gap-2"><FileText className="h-4 w-4" /> Specs</DropdownMenuSubTrigger>
            <DropdownMenuSubContent className="max-h-72 w-64 overflow-y-auto">
              {groups.map((g) => (
                <div key={g.name}>
                  <DropdownMenuLabel className="text-[10px] uppercase tracking-wide text-muted-foreground">{g.name}</DropdownMenuLabel>
                  {g.items.map((s) => (
                    <DropdownMenuItem key={s.id} className="gap-2" onClick={() => onSelectSpec(s.id)}>
                      <span className="truncate">{s.title || 'Untitled'}</span>
                      {activeSpecId === s.id && <Check className="ml-auto h-3.5 w-3.5 shrink-0 text-emerald-600" />}
                    </DropdownMenuItem>
                  ))}
                </div>
              ))}
            </DropdownMenuSubContent>
          </DropdownMenuSub>
        </>
      )}
      {onOpenScanPicker && (
        <>
          <DropdownMenuSeparator />
          <DropdownMenuItem className="gap-2" onClick={onOpenScanPicker}>
            <GitBranch className="h-4 w-4" /> Attach repos to scan
          </DropdownMenuItem>
        </>
      )}
      {onGenerateApp && workspaceSlug && (
        <>
          <DropdownMenuSeparator />
          <DropdownMenuItem className="gap-2" onClick={onGenerateApp}>
            <Rocket className="h-4 w-4" /> Generate app
          </DropdownMenuItem>
        </>
      )}
    </>
  );
}
