'use client';

// Slug-less /settings — the global "Settings" entry from the app rail, ⌘K palette and deep links.
// Personal Preferences are workspace-independent, so this shows them directly; the sidebar resolves
// the active workspace and links its Workspace sections (General, Team, …) into /workspaces/<slug>/…
// where the (settings) layout takes over. Both use the same <SettingsShell/>.
import { SettingsShell } from '@/components/settings/settings-shell';
import { PreferencesSection } from '@/components/settings/preferences-section';

export default function SettingsPage() {
  return (
    <SettingsShell description="Your preferences and everything about your workspace.">
      <PreferencesSection />
    </SettingsShell>
  );
}
