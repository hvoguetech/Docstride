import { DecisionDetail } from '@/components/decisions/decision-detail';

// A single decision as a shared, URL-addressable org object (product-level view).
export default function DecisionPage() {
  return (
    <div className="p-4">
      <DecisionDetail />
    </div>
  );
}
