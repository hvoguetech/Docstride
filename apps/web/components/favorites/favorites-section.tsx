'use client';

/**
 * The sidebar's Favourites: your starred projects, issues and saved views, in your order. Drag a row to reorder it;
 * the ✕ on hover removes it. Hidden when you have none.
 */
import { useEffect, useState } from 'react';
import Link from '@/components/app-link';
import { usePathname } from 'next/navigation';
import { issuePath, projectPath, useIssueLinkUpdates } from '@/lib/issue-key';
import { Bookmark, X } from 'lucide-react';
import { cn } from '@/lib/utils';
import { StatusGlyph } from '@/components/issues/status-glyph';
import { loadFavorites, removeFavorite, reorderFavorites, useFavorites, type Favorite } from '@/lib/favorites';

export function FavoritesSection() {
  const favs = useFavorites();
  const pathname = usePathname();
  useIssueLinkUpdates();
  const [drag, setDrag] = useState<string | null>(null);
  const [over, setOver] = useState<string | null>(null);
  // Refresh on navigation so a starred issue's status and title stay current.
  useEffect(() => { void loadFavorites(true); }, [pathname]);
  if (!favs || favs.length === 0) return null;

  const hrefOf = (f: Favorite) => {
    if (f.kind === 'issue' && f.issue) {
      const id = f.issue.identifier && !f.issue.identifier.startsWith('#') ? f.issue.identifier.replace(/-\d+$/, '') : null;
      return issuePath(id, f.repository.owner ?? '', f.repository.name ?? '', f.issue.number, f.issue.title);
    }
    const list = projectPath(f.repository.owner ?? '', f.repository.name ?? '', '/issues');
    return f.kind === 'view' && f.view ? `${list}?view=${f.view.id}` : list;
  };
  const drop = (targetId: string) => {
    if (!drag || drag === targetId) return;
    const ids = favs.map((f) => f.id).filter((id) => id !== drag);
    ids.splice(ids.indexOf(targetId), 0, drag);
    void reorderFavorites(ids);
  };

  return (
    <div className="mb-4 flex flex-col gap-px" aria-label="Favourites">
      <div className="flex items-center gap-1 px-1">
        <span className="flex-1 truncate px-1 py-1 text-[11.5px] font-medium text-muted-foreground">Favourites <span className="ml-0.5 text-[8px]">▾</span></span>
      </div>
      {favs.map((f) => {
        const href = hrefOf(f);
        const active = pathname === href;
        const label = f.kind === 'view' && f.view ? `${f.view.name} (${f.repository.name})` : f.kind === 'issue' && f.issue ? `${f.issue.identifier || '#' + f.issue.number} ${f.issue.title}` : `${f.repository.owner}/${f.repository.name}`;
        return (
          <div
            key={f.id}
            draggable={!f.id.startsWith('tmp-')}
            onDragStart={(e) => { setDrag(f.id); e.dataTransfer.effectAllowed = 'move'; }}
            onDragOver={(e) => { if (drag) { e.preventDefault(); setOver(f.id); } }}
            onDragLeave={() => setOver((o) => (o === f.id ? null : o))}
            onDrop={(e) => { e.preventDefault(); drop(f.id); setDrag(null); setOver(null); }}
            onDragEnd={() => { setDrag(null); setOver(null); }}
            className={cn('group relative rounded-[9px]', over === f.id && drag !== f.id && 'shadow-[inset_0_2px_0_hsl(var(--primary))]', drag === f.id && 'opacity-50')}
          >
            <Link href={href} title={label}
              className={cn('flex h-[28px] items-center gap-2.5 rounded-[7px] px-2 pr-7 text-[12.5px] transition-colors',
                active ? 'bg-foreground/[0.07] text-foreground' : 'text-foreground/70 hover:bg-foreground/[0.05] hover:text-foreground')}>
              {f.kind === 'issue' && f.issue ? (
                <>
                  <StatusGlyph statusKey={f.issue.status} color={f.issue.status_color} predefined={f.issue.status_predefined} className="h-[13px] w-[13px]" />
                  <span className="min-w-0 flex-1 truncate">{f.issue.title}</span>
                  <span className="shrink-0 text-[11px] tabular-nums text-muted-foreground group-hover:hidden">{f.issue.identifier || `#${f.issue.number}`}</span>
                </>
              ) : f.kind === 'view' && f.view ? (
                <>
                  <Bookmark aria-hidden className="h-[13px] w-[13px] shrink-0 text-muted-foreground" />
                  <span className="min-w-0 flex-1 truncate">{f.view.name}</span>
                </>
              ) : (
                <>
                  <span aria-hidden className="mx-[3px] h-2 w-2 shrink-0 rounded-[2.5px] bg-foreground/25" />
                  <span className="min-w-0 flex-1 truncate">{f.repository.name}</span>
                </>
              )}
            </Link>
            <button type="button" aria-label={`Remove ${label} from favourites`} title="Remove from favourites"
              onClick={() => void removeFavorite(f.id)}
              className="absolute right-1 top-1/2 hidden h-5 w-5 -translate-y-1/2 place-items-center rounded text-muted-foreground hover:bg-background hover:text-foreground focus-visible:grid group-hover:grid">
              <X className="h-3.5 w-3.5" />
            </button>
          </div>
        );
      })}
    </div>
  );
}
