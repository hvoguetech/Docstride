import { getCurrentUser } from '@/lib/auth';
import { CreateRepositoryForm } from './create-repository-form';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Breadcrumb } from '@/components/navigation/breadcrumb';

export default async function NewRepositoryPage() {
  const authUser = await getCurrentUser();
  const user = authUser || { id: 'demo-user-id', username: 'alice', email: 'alice@example.com', createdAt: '2024-01-01T00:00:00Z', updatedAt: '2024-01-20T00:00:00Z' };

  const breadcrumbs = [
    { title: 'Repositories', href: '/repositories' },
    { title: 'New Repository', isCurrentPage: true }
  ];

  return (
    <div className="container mx-auto px-4 py-8 space-y-6">
      {/* Breadcrumb */}
      <Breadcrumb items={breadcrumbs} />

      {/* Header */}
      <div>
        <h1 className="text-3xl font-bold tracking-tight">Create a New Repository</h1>
        <p className="text-muted-foreground">
          A repository contains all project files, including the revision history.
        </p>
      </div>

      {/* Form */}
      <div className="max-w-2xl">
        <Card>
          <CardHeader>
            <CardTitle>Repository Details</CardTitle>
            <CardDescription>
              Set up your new repository with a name, description, and visibility settings.
            </CardDescription>
          </CardHeader>
          <CardContent>
            <CreateRepositoryForm user={user} />
          </CardContent>
        </Card>
      </div>
    </div>
  );
}