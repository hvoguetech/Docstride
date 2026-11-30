import type { ReactNode } from 'react';
import { Settings } from 'lucide-react';
import { SettingsSidebar } from './settings-sidebar';

/**
 * The frame every Settings section shares, in the same style as the rest of the app: a title bar
 * like the Dashboard's (icon, "Settings", one line under it), the section menu on the left like the
 * Inbox's, and the section on one white surface (no grey canvas). Used by the workspace (settings)
 * layout and by the slug-less /settings page, so both look identical.
 *
 * Pages render their own <SettingsHeader/> first and must not add outer padding / max-width.
 */
export function SettingsShell({ slug, description, children }: { slug?: string; description: string; children: ReactNode }) {
  return (
    <div className="flex h-full flex-col bg-card">
      <header className="flex h-[72px] shrink-0 items-center gap-3 border-b border-border px-4">
        <span className="grid h-9 w-9 shrink-0 place-items-center rounded-[10px] bg-primary/10 text-primary">
          <Settings aria-hidden className="h-[18px] w-[18px]" />
        </span>
        <div className="min-w-0">
          <h1 className="truncate text-[18px] font-bold leading-6 tracking-tight">Settings</h1>
          <p className="truncate text-[12.5px] leading-5 text-muted-foreground">{description}</p>
        </div>
      </header>
      <div className="flex min-h-0 flex-1">
        <SettingsSidebar slug={slug} />
        <main className="settings-content min-w-0 flex-1 overflow-y-auto bg-card">
          <div className="max-w-[960px] px-6 pb-10 pt-5">{children}</div>
        </main>
      </div>
    </div>
  );
}
