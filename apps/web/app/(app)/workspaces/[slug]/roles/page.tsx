'use client';

import { useParams } from 'next/navigation';
import { RolePermissionsMatrix } from '@/components/workspace/role-permissions-matrix';

// Workspace "Roles" tab — dedicated home for role permissions, moved off the Team tab. Roles are
// assigned to members (humans and agent keys) on the Team tab; here you see and (as owner) tailor
// what each role can actually do per resource.
export default function WorkspaceRolesPage() {
  const params = useParams();
  const slug = params.slug as string;

  return (
    <div className="container mx-auto px-4 py-6 space-y-4">
      <div>
        <h1 className="text-2xl font-bold">Roles &amp; permissions</h1>
        <p className="text-muted-foreground text-sm">
          What each role can do in this workspace. Assign a role to a member or agent key on the{' '}
          <span className="font-medium">Team</span> tab; tune what those roles are allowed to do here.
        </p>
      </div>
      <RolePermissionsMatrix slug={slug} />
    </div>
  );
}
