import { DecisionDetail } from '@/components/decisions/decision-detail';

// A single decision at the workspace level: /workspaces/{slug}/decisions/{id}.
export default function WorkspaceDecisionPage() {
  return (
    <div className="p-4">
      <DecisionDetail />
    </div>
  );
}
