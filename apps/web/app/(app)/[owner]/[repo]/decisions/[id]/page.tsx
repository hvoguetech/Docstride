import { DecisionDetail } from './decision-detail';

// A single decision as a shared, URL-addressable org object: /{owner}/{repo}/decisions/{id}.
export default function DecisionPage() {
  return (
    <div className="p-4">
      <DecisionDetail />
    </div>
  );
}
