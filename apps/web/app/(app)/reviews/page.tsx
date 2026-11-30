import { redirect } from 'next/navigation';

// Review requests now live inside the Inbox (Inbox › Review requests). Old links to /reviews land there.
export default function ReviewsPage() {
  redirect('/inbox?view=reviews');
}
