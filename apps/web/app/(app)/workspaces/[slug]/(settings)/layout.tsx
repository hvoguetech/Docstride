import { ReactNode } from 'react';
import { SettingsShell } from '@/components/settings/settings-shell';

// Shared shell for the workspace Settings area (Preferences · General · Team · Roles · … ). This
// (settings) route group gives every section ONE persistent layout — the header and the sub-nav
// stay mounted while you move between sections. The group adds no URL segment:
// /workspaces/<slug>/team etc. are unchanged. The frame itself is <SettingsShell/>.
export default async function SettingsLayout({
  children,
  params,
}: {
  children: ReactNode;
  params: Promise<{ slug: string }>;
}) {
  const { slug } = await params;
  return (
    <SettingsShell slug={slug} description="Your preferences and everything about this workspace.">
      {children}
    </SettingsShell>
  );
}
