import { ProjectDocumentsPage } from '@/features/documents/project-documents-page';

// Route: /documents/{owner}/{repo} — the project's specs, diagrams and files as an explorer +
// tabs. Opening a project lands here, and /documents reopens the last one used.
export default function Page() {
  return <ProjectDocumentsPage />;
}
