'use client';

import { useState } from 'react';
import { useSearchParams } from 'next/navigation';
import { ShieldCheck, Inbox, GitBranch, Compass } from 'lucide-react';
import { Tabs, TabsList, TabsTrigger, TabsContent } from '@/components/ui/tabs';
import { ProposalsSection } from '@/components/governance/proposals-section';
import { DecisionsSection } from '@/components/governance/decisions-section';
import { DirectionsSection } from '@/components/governance/directions-section';

/** Unified Governance surface — one place for "agents propose / surface options, humans decide,"
 *  and for turning what humans keep steering into standing guidance. Merges the former Directions
 *  and Proposals tabs and adds the captured-decisions history. */
const TABS = new Set(['decide', 'decisions', 'directions']);

export default function GovernancePage() {
  const initial = useSearchParams().get('tab');
  const [tab, setTab] = useState(initial && TABS.has(initial) ? initial : 'decide');

  return (
    <div className="space-y-6">
      <div>
        <h1 className="flex items-center gap-2 text-2xl font-bold">
          <ShieldCheck className="h-6 w-6" />
          Governance
        </h1>
        <p className="mt-1 text-sm text-muted-foreground">
          Agents propose and surface options; humans decide. Decide pending proposals, review the
          decisions made across sessions, and promote recurring directions to standing guidance.
        </p>
      </div>

      <Tabs value={tab} onValueChange={setTab}>
        <TabsList>
          <TabsTrigger value="decide" className="gap-1.5">
            <Inbox className="h-4 w-4" /> Decide
          </TabsTrigger>
          <TabsTrigger value="decisions" className="gap-1.5">
            <GitBranch className="h-4 w-4" /> Decisions
          </TabsTrigger>
          <TabsTrigger value="directions" className="gap-1.5">
            <Compass className="h-4 w-4" /> Directions
          </TabsTrigger>
        </TabsList>

        <TabsContent value="decide" className="mt-4">
          <ProposalsSection />
        </TabsContent>
        <TabsContent value="decisions" className="mt-4">
          <DecisionsSection />
        </TabsContent>
        <TabsContent value="directions" className="mt-4">
          <DirectionsSection />
        </TabsContent>
      </Tabs>
    </div>
  );
}
