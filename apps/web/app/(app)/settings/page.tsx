'use client';

// Slug-less /settings — the global "Settings" entry from the app rail, ⌘K palette and deep links.
// Personal Preferences are workspace-independent, so this shows them directly; the sidebar resolves
// the active workspace and links its Workspace sections (General, Team, …) into /workspaces/<slug>/…
// where the shared (settings) shell takes over. This route sits outside that route group (no slug
// in the URL), so it renders the same header + sidebar itself.
import { SettingsSidebar } from '@/components/settings/settings-sidebar';
import { PreferencesSection } from '@/components/settings/preferences-section';

export default function SettingsPage() {
  return (
    <div className="flex h-full flex-col bg-card">
      <div className="shrink-0 border-b border-border px-7 pb-5 pt-7">
        <div className="text-[20px] font-semibold tracking-tight">Settings</div>
        <p className="mt-1 text-[13px] text-muted-foreground">
          Your preferences and everything about your workspace.
        </p>
      </div>
      <div className="flex min-h-0 flex-1">
        <SettingsSidebar />
        <main className="min-w-0 flex-1 overflow-y-auto bg-background">
          <div className="mx-auto max-w-4xl px-8 py-8">
            <PreferencesSection />
          </div>
        </main>
      </div>
    </div>
  );
}
