import { getCurrentUser } from '@/lib/auth';
import { CreateProjectForm } from './create-project-form';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Breadcrumb } from '@/components/navigation/breadcrumb';

export default async function NewProjectPage() {
  const authUser = await getCurrentUser();
  const user = authUser || { id: 'demo-user-id', username: 'alice', email: 'alice@example.com', createdAt: '2024-01-01T00:00:00Z', updatedAt: '2024-01-20T00:00:00Z' };

  const breadcrumbs = [
    { title: 'Projects', href: '/projects' },
    { title: 'New Project', isCurrentPage: true }
  ];

  return (
    <div className="container mx-auto px-4 py-8 space-y-6">
      {/* Breadcrumb */}
      <Breadcrumb items={breadcrumbs} />

      {/* Header */}
      <div>
        <h1 className="text-3xl font-bold tracking-tight">Create a New Project</h1>
        <p className="text-muted-foreground">
          Projects help you organize your work with customizable Kanban boards.
        </p>
      </div>

      {/* Form */}
      <div className="max-w-2xl">
        <Card>
          <CardHeader>
            <CardTitle>Project Details</CardTitle>
            <CardDescription>
              Set up your new project with a name and description.
            </CardDescription>
          </CardHeader>
          <CardContent>
            <CreateProjectForm user={user} />
          </CardContent>
        </Card>
      </div>
    </div>
  );
}