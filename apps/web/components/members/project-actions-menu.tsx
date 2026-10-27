'use client';

// A compact three-dot (kebab) menu of per-project quick actions, reused by the Projects list
// and the Builder's project rail. Its headline action is "Invite member" — it opens the shared
// AddToProjectDialog (project-fixed) so you can grant a workspace member access to THIS project
// without leaving the page. Invite/manage items only appear when the project is in a workspace
// (owner-only projects have no team to invite from); "Manage members" deep-links to the team tab
// (where invite-by-email lives). Clicks are isolated so this can live inside a click-to-open card.

import { useState } from 'react';
import Link from 'next/link';
import { MoreVertical, UserPlus, Users, CircleDot, Settings, LayoutDashboard } from 'lucide-react';
import { cn } from '@/lib/utils';
import {
  DropdownMenu,
  DropdownMenuTrigger,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
} from '@/components/ui/dropdown-menu';
import { AddToProjectDialog } from '@/components/members/add-to-project-dialog';

export function ProjectActionsMenu({
  owner,
  repo,
  repoId,
  workspaceSlug,
  className,
}: {
  owner: string;
  repo: string;
  repoId?: string;
  workspaceSlug?: string | null;
  className?: string;
}) {
  const [inviteOpen, setInviteOpen] = useState(false);
  const canInvite = Boolean(workspaceSlug && repoId);

  return (
    <>
      <DropdownMenu>
        <DropdownMenuTrigger
          aria-label={`Actions for ${owner}/${repo}`}
          // Isolate from any click-to-navigate parent (e.g. the Projects card).
          onClick={(e) => e.stopPropagation()}
          className={cn(
            'rounded-md p-1.5 text-muted-foreground transition-colors hover:bg-muted hover:text-foreground focus:outline-none focus-visible:ring-2 focus-visible:ring-ring',
            className,
          )}
        >
          <MoreVertical className="h-4 w-4" />
        </DropdownMenuTrigger>
        <DropdownMenuContent align="end" onClick={(e) => e.stopPropagation()}>
          {canInvite && (
            <DropdownMenuItem
              className="cursor-pointer"
              onClick={(e) => {
                e.stopPropagation();
                setInviteOpen(true);
              }}
            >
              <UserPlus className="h-4 w-4 mr-2" /> Invite member
            </DropdownMenuItem>
          )}
          {workspaceSlug && (
            <DropdownMenuItem asChild className="cursor-pointer">
              <Link href={`/workspaces/${workspaceSlug}/team`}>
                <Users className="h-4 w-4 mr-2" /> Manage members
              </Link>
            </DropdownMenuItem>
          )}
          {(canInvite || workspaceSlug) && <DropdownMenuSeparator />}
          <DropdownMenuItem asChild className="cursor-pointer">
            <Link href={`/${owner}/${repo}`}>
              <LayoutDashboard className="h-4 w-4 mr-2" /> Project dashboard
            </Link>
          </DropdownMenuItem>
          <DropdownMenuItem asChild className="cursor-pointer">
            <Link href={`/${owner}/${repo}/issues`}>
              <CircleDot className="h-4 w-4 mr-2" /> Open issues
            </Link>
          </DropdownMenuItem>
          <DropdownMenuItem asChild className="cursor-pointer">
            <Link href={`/${owner}/${repo}/settings`}>
              <Settings className="h-4 w-4 mr-2" /> Project settings
            </Link>
          </DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>

      {/* The dialog is portaled, but React bubbles portal events through the JSX tree — this
          wrapper stops a member-row click from reaching a click-to-navigate ancestor. */}
      {canInvite && (
        <div onClick={(e) => e.stopPropagation()}>
          <AddToProjectDialog
            slug={workspaceSlug!}
            open={inviteOpen}
            onClose={() => setInviteOpen(false)}
            fixedProject={{ repository_id: repoId!, name: repo }}
          />
        </div>
      )}
    </>
  );
}
