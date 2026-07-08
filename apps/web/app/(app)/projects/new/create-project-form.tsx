'use client';

import { useState, useTransition } from 'react';
import { useRouter } from 'next/navigation';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Textarea } from '@/components/ui/textarea';

interface User {
  id: string;
  username: string;
  email: string;
}

interface CreateProjectFormProps {
  user: User;
}

export function CreateProjectForm({ user }: CreateProjectFormProps) {
  const [title, setTitle] = useState('');
  const [description, setDescription] = useState('');
  const [error, setError] = useState<string>('');
  const [isPending, startTransition] = useTransition();
  const router = useRouter();

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setError('');

    if (!title.trim()) {
      setError('Project title is required');
      return;
    }

    // This standalone form has no owner/repo context, but projects are created under a
    // repository (POST /repos/{owner}/{repo}/projects) - the wired-up creation flow lives
    // in app/(app)/projects/new/page.tsx. Surface a clear message instead of fabricating a
    // fake project id and redirecting to a non-existent board.
    // TODO: add a repository selector to this form and POST to /repos/{owner}/{repo}/projects.
    setError(
      'Project creation is not available from this form yet. Use the New Board page to create a project inside a repository.'
    );
  }

  return (
    <form onSubmit={handleSubmit} className="space-y-6">
      {/* Project Title */}
      <div className="space-y-2">
        <Label htmlFor="title">Project Title *</Label>
        <Input
          id="title"
          value={title}
          onChange={(e) => setTitle(e.target.value)}
          placeholder="My Awesome Project"
          required
        />
        <p className="text-sm text-muted-foreground">
          Choose a descriptive name for your project.
        </p>
      </div>

      {/* Description */}
      <div className="space-y-2">
        <Label htmlFor="description">Description (optional)</Label>
        <Textarea
          id="description"
          value={description}
          onChange={(e) => setDescription(e.target.value)}
          placeholder="What is this project about?"
          rows={4}
        />
        <p className="text-sm text-muted-foreground">
          Help others understand what this project is for.
        </p>
      </div>

      {/* Default Columns Info */}
      <div className="rounded-lg bg-muted/50 p-4">
        <h4 className="font-medium mb-2">Default Columns</h4>
        <p className="text-sm text-muted-foreground mb-3">
          Your new project will be created with these default columns:
        </p>
        <div className="grid grid-cols-3 gap-2 text-sm">
          <div className="bg-background rounded p-2 text-center border">
            📋 Todo
          </div>
          <div className="bg-background rounded p-2 text-center border">
            🚧 In Progress
          </div>
          <div className="bg-background rounded p-2 text-center border">
            ✅ Done
          </div>
        </div>
        <p className="text-xs text-muted-foreground mt-2">
          You can add, remove, or rename columns after creating the project.
        </p>
      </div>

      {/* Error Message */}
      {error && (
        <div className="rounded-md bg-red-50 p-4">
          <div className="text-sm text-red-700">{error}</div>
        </div>
      )}

      {/* Actions */}
      <div className="flex items-center justify-end space-x-3 pt-6 border-t">
        <Button variant="outline" onClick={() => router.back()} type="button">
          Cancel
        </Button>
        <Button type="submit" disabled={isPending}>
          {isPending ? 'Creating...' : 'Create Project'}
        </Button>
      </div>
    </form>
  );
}