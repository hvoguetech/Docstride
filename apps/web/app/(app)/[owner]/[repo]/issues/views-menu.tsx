'use client';

/**
 * Views — saved filters of this project's issues. Pick one to apply it, save the filters you have now,
 * or (for your own) update, rename, share and delete. The star puts a view in the sidebar's Favourites.
 */
import { useState } from 'react';
import { toast } from 'sonner';
import { Bookmark, Check, Link2, Pencil, Plus, Save, Star, Trash2, Users } from 'lucide-react';
import { apiFetch } from '@/lib/use-api';
import { cn } from '@/lib/utils';
import { findView, toggleViewFavorite, useFavorites } from '@/lib/favorites';
import { projectPath } from '@/lib/issue-key';
import type { SavedView, ViewFilters } from '@/lib/saved-views';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Dialog, DialogContent, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import {
  DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuLabel, DropdownMenuSeparator, DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu';

export function ViewsMenu({ owner, repo, views, active, modified, current, onApply, onChanged }: {
  owner: string;
  repo: string;
  views: SavedView[];
  active: SavedView | null;
  modified: boolean;           // the list no longer matches the active view
  current: ViewFilters;        // the filters on screen now
  onApply: (v: SavedView) => void;
  onChanged: (v: SavedView | null) => void;   // after create / update / delete: the view now active
}) {
  const favorites = useFavorites();
  const [form, setForm] = useState<{ id: string | null; name: string; shared: boolean } | null>(null);
  const [busy, setBusy] = useState(false);
  const base = `/repos/${owner}/${repo}/views`;
  const fail = (e: any, what: string) => toast.error(e?.message || what);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!form?.name.trim() || busy) return;
    setBusy(true);
    try {
      const body = { name: form.name.trim(), shared: form.shared, ...(form.id ? {} : { filters: current }) };
      const saved = await apiFetch<SavedView>(form.id ? `${base}/${form.id}` : base, {
        method: form.id ? 'PATCH' : 'POST', body: JSON.stringify(body),
      });
      setForm(null);
      onChanged(saved);
      toast.success(form.id ? 'View saved' : `Saved “${saved.name}”`);
    } catch (err) { fail(err, 'Could not save the view'); } finally { setBusy(false); }
  };
  const update = async () => {
    if (!active) return;
    try {
      onChanged(await apiFetch<SavedView>(`${base}/${active.id}`, { method: 'PATCH', body: JSON.stringify({ filters: current }) }));
      toast.success(`Updated “${active.name}”`);
    } catch (err) { fail(err, 'Could not update the view'); }
  };
  const remove = async () => {
    if (!active || !window.confirm(`Delete the view “${active.name}”?${active.shared ? ' Others will lose it too.' : ''}`)) return;
    try {
      await apiFetch(`${base}/${active.id}`, { method: 'DELETE' });
      onChanged(null);
      toast.success('View deleted');
    } catch (err) { fail(err, 'Could not delete the view'); }
  };
  const copyLink = () => {
    if (!active) return;
    const url = `${window.location.origin}${projectPath(owner, repo, '/issues')}?view=${active.id}`;
    navigator.clipboard?.writeText(url).then(() => toast.success('Link copied'), () => toast.error('Could not copy the link'));
  };
  const starred = !!active && !!favorites && !!findView(active.id);

  return (
    <>
      <DropdownMenu>
        <DropdownMenuTrigger
          aria-label={active ? `View: ${active.name}${modified ? ' (changed)' : ''}` : 'Saved views'}
          className={cn('inline-flex h-8 max-w-[240px] items-center gap-1.5 rounded-[9px] border border-border bg-card px-2.5 text-[12.5px] font-medium outline-none transition-colors hover:bg-muted focus-visible:ring-2 focus-visible:ring-ring data-[state=open]:bg-muted',
            active ? 'border-primary/40 text-primary' : 'text-foreground/70')}
        >
          <Bookmark aria-hidden className="h-3.5 w-3.5 shrink-0" />
          <span className="truncate">{active ? active.name : 'Views'}</span>
          {modified && <span aria-hidden className="h-1.5 w-1.5 shrink-0 rounded-full bg-amber-500" />}
        </DropdownMenuTrigger>
        <DropdownMenuContent align="end" className="w-[260px]">
          <DropdownMenuLabel className="text-[11px] font-medium text-muted-foreground">Saved views</DropdownMenuLabel>
          {views.length === 0 && <DropdownMenuItem disabled>None yet. Filter the list, then save it.</DropdownMenuItem>}
          {views.map((v) => (
            <DropdownMenuItem key={v.id} className="cursor-pointer gap-2" onSelect={() => onApply(v)}>
              <span className="min-w-0 flex-1 truncate">{v.name}</span>
              {v.shared && <Users aria-label={v.mine ? 'Shared' : `Shared by ${v.owner}`} className="h-3.5 w-3.5 text-muted-foreground" />}
              <Check aria-hidden className={cn('h-3.5 w-3.5 text-primary', active?.id !== v.id && 'invisible')} />
            </DropdownMenuItem>
          ))}
          <DropdownMenuSeparator />
          <DropdownMenuItem className="cursor-pointer gap-2" onSelect={() => setForm({ id: null, name: '', shared: false })}>
            <Plus aria-hidden className="h-3.5 w-3.5" /> Save current filters as a view…
          </DropdownMenuItem>
          {active && (
            <>
              <DropdownMenuItem className="cursor-pointer gap-2" onSelect={() => void toggleViewFavorite(owner, repo, active).catch((e) => fail(e, 'Could not change favourites'))}>
                <Star aria-hidden className={cn('h-3.5 w-3.5', starred && 'fill-amber-400 text-amber-500')} />
                {starred ? 'Remove from Favourites' : 'Add to Favourites'}
              </DropdownMenuItem>
              <DropdownMenuItem className="cursor-pointer gap-2" onSelect={copyLink}>
                <Link2 aria-hidden className="h-3.5 w-3.5" /> Copy link
              </DropdownMenuItem>
              {active.mine && modified && (
                <DropdownMenuItem className="cursor-pointer gap-2" onSelect={() => void update()}>
                  <Save aria-hidden className="h-3.5 w-3.5" /> Update “{active.name}”
                </DropdownMenuItem>
              )}
              {active.mine && (
                <>
                  <DropdownMenuItem className="cursor-pointer gap-2" onSelect={() => setForm({ id: active.id, name: active.name, shared: active.shared })}>
                    <Pencil aria-hidden className="h-3.5 w-3.5" /> Rename or share…
                  </DropdownMenuItem>
                  <DropdownMenuItem className="cursor-pointer gap-2 text-red-600 dark:text-red-400" onSelect={() => void remove()}>
                    <Trash2 aria-hidden className="h-3.5 w-3.5" /> Delete view
                  </DropdownMenuItem>
                </>
              )}
            </>
          )}
        </DropdownMenuContent>
      </DropdownMenu>

      <Dialog open={!!form} onOpenChange={(o) => { if (!o) setForm(null); }}>
        <DialogContent className="max-w-[420px]">
          <DialogHeader><DialogTitle>{form?.id ? 'Rename or share view' : 'Save view'}</DialogTitle></DialogHeader>
          <form onSubmit={submit} className="space-y-3">
            <Input autoFocus aria-label="View name" placeholder="e.g. My open bugs" maxLength={80}
              value={form?.name ?? ''} onChange={(e) => setForm((f) => (f ? { ...f, name: e.target.value } : f))} />
            <label className="flex items-center gap-2 text-[13px]">
              <input type="checkbox" checked={form?.shared ?? false}
                onChange={(e) => setForm((f) => (f ? { ...f, shared: e.target.checked } : f))} />
              Share with everyone in this project
            </label>
            <DialogFooter>
              <Button type="button" variant="outline" size="sm" onClick={() => setForm(null)}>Cancel</Button>
              <Button type="submit" size="sm" disabled={busy || !form?.name.trim()}>Save view</Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>
    </>
  );
}
