'use client';

import {
  Dialog, DialogContent, DialogHeader, DialogTitle, DialogDescription,
} from '@/components/ui/dialog';
import { Sparkles } from 'lucide-react';
import { PlanPanel, type PlanCreateResult } from './plan-panel';

// Modal shell for the Spec Planner. The planner itself lives in the chrome-less <PlanPanel> so the
// Builder Plan tab can embed it inline (atlas #458); this wrapper is the doc-page modal, unchanged.

export function PlanDialog({
  owner, repo, docId, open, onOpenChange, onLocked, onCreated,
}: {
  owner: string; repo: string; docId: string; open: boolean; onOpenChange: (o: boolean) => void;
  // Fired when the planner run locks the spec, so the parent can refetch + reflect the locked state.
  onLocked?: () => void;
  // Fired after issues are created. When provided, the panel does NOT navigate to the new epic (the
  // default doc-page behavior) — the embedder stays in place and refreshes its own view instead.
  onCreated?: (result: PlanCreateResult) => void;
}) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-2xl max-h-[85vh] overflow-y-auto">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2">
            <Sparkles className="h-4 w-4 text-primary" /> Plan issues from this spec
          </DialogTitle>
          <DialogDescription>
            Watch the planner decompose the spec, then review the proposed epic + user stories
            (INVEST, BDD acceptance criteria) and create them. Nothing is created until you click Create.
          </DialogDescription>
        </DialogHeader>
        <PlanPanel
          owner={owner}
          repo={repo}
          docId={docId}
          active={open}
          onLocked={onLocked}
          onCreated={onCreated}
          onExit={() => onOpenChange(false)}
        />
      </DialogContent>
    </Dialog>
  );
}
