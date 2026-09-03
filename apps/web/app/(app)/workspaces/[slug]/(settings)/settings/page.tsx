'use client';

// Preferences (Personal) — the Settings landing at /workspaces/<slug>/settings. Personal, per-user
// appearance & defaults; the workspace-level cards now live on the General section (./general).
import { PreferencesSection } from '@/components/settings/preferences-section';

export default function SettingsPreferencesPage() {
  return <PreferencesSection />;
}
