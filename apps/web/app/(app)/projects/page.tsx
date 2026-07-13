import { redirect } from 'next/navigation';

// "Projects" is the product's name for repositories (see the global nav). The old
// standalone cross-repo board aggregator that used to live here is retired (atlas #193)
// — it duplicated /repositories and showed a confusing "No projects yet" empty state.
// Anyone hitting /projects is sent to the repositories list. Individual boards still live
// at /projects/{id} (+ /gantt); the kanban feature is now called "Board".
export default function ProjectsIndexRedirect() {
  redirect('/repositories');
}
