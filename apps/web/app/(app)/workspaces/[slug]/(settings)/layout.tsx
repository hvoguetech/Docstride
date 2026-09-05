import { ReactNode } from 'react';
import { SettingsSidebar } from '@/components/settings/settings-sidebar';

// Shared shell for the workspace Settings area (Preferences · General · Team · Roles · … ). This
// (settings) route group gives every section ONE persistent layout — the header and the sub-nav
// stay mounted while you move between sections, so the menu no longer disappears when you leave the
// General page. The group adds no URL segment: /workspaces/<slug>/team etc. are unchanged.
export default async function SettingsLayout({
  children,
  params,
}: {
  children: ReactNode;
  params: Promise<{ slug: string }>;
}) {
  const { slug } = await params;
  return (
    <div className="flex h-full flex-col bg-card">
      <div className="shrink-0 border-b border-border px-7 pb-5 pt-7">
        <div className="text-[20px] font-semibold tracking-tight">Settings</div>
        <p className="mt-1 text-[13px] text-muted-foreground">
          Your preferences and everything about this workspace.
        </p>
      </div>
      <div className="flex min-h-0 flex-1">
        <SettingsSidebar slug={slug} />
        {/* Single source of padding + content width for every settings section, so all pages line
            up identically. Individual pages must NOT add their own outer padding / max-width. */}
        <main className="min-w-0 flex-1 overflow-y-auto bg-background">
          <div className="mx-auto max-w-4xl px-8 py-8">{children}</div>
        </main>
      </div>
    </div>
  );
}
