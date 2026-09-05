'use client';

// General (Workspace) — /workspaces/<slug>/settings/general. Workspace identity, agent API key,
// object storage, KnowledgeHub, GitHub App, and Slack. The section content lives in the shared
// WorkspaceGeneral component; this route just mounts it inside the (settings) shell.
import { WorkspaceGeneral } from '@/components/settings/workspace-general';

export default function SettingsGeneralPage() {
  return <WorkspaceGeneral />;
}
