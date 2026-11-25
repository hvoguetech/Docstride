import { redirect } from 'next/navigation';

// Agent runs (the Fleet) now live inside the Inbox (Inbox › Agent runs). Old links to /fleet land there;
// /fleet/analytics, /fleet/tools and /fleet/activity are still their own pages.
export default function FleetPage() {
  redirect('/inbox?view=agents');
}
