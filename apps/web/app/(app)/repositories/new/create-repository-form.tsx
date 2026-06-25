'use client';

import { useState, useTransition } from 'react';
import { useRouter } from 'next/navigation';
import { apiFetch } from '@/lib/use-api';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { RadioGroup, RadioGroupItem } from '@/components/ui/radio-group';
import { Textarea } from '@/components/ui/textarea';
import { Globe, Lock } from 'lucide-react';

interface User {
  id: string;
  username: string;
  email: string;
}

interface CreateRepositoryFormProps {
  user: User;
}

export function CreateRepositoryForm({ user }: CreateRepositoryFormProps) {
  const [name, setName] = useState('');
  const [description, setDescription] = useState('');
  const [visibility, setVisibility] = useState('private');
  const [error, setError] = useState<string>('');
  const [isPending, startTransition] = useTransition();
  const router = useRouter();

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setError('');

    if (!name.trim()) {
      setError('Repository name is required');
      return;
    }

    // Validate repository name
    const nameRegex = /^[a-zA-Z0-9_-]+$/;
    if (!nameRegex.test(name)) {
      setError('Repository name can only contain letters, numbers, underscores, and hyphens');
      return;
    }

    startTransition(async () => {
      try {
        const result = await apiFetch<any>('/repos', {
          method: 'POST',
          body: JSON.stringify({ name, description, visibility }),
        });
        router.push(`/${user.username}/${result.name}`);
      } catch (err) {
        setError('Failed to create repository. Please try again.');
      }
    });
  }

  return (
    <form onSubmit={handleSubmit} className="space-y-6">
      {/* Owner and Name */}
      <div className="space-y-2">
        <Label htmlFor="repository-name">Repository Name</Label>
        <div className="flex items-center space-x-2">
          <span className="text-muted-foreground">{user.username} /</span>
          <Input
            id="repository-name"
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder="my-awesome-project"
            pattern={"^[a-zA-Z0-9_\\-]+$"}
            required
            className="flex-1"
          />
        </div>
        <p className="text-sm text-muted-foreground">
          Great repository names are short and memorable.
        </p>
      </div>

      {/* Description */}
      <div className="space-y-2">
        <Label htmlFor="description">Description (optional)</Label>
        <Textarea
          id="description"
          value={description}
          onChange={(e) => setDescription(e.target.value)}
          placeholder="A short description of your repository"
          rows={3}
        />
      </div>

      {/* Visibility */}
      <div className="space-y-3">
        <Label>Visibility</Label>
        <RadioGroup value={visibility} onValueChange={setVisibility} className="space-y-3">
          <div className="flex items-center space-x-3 border rounded-lg p-3">
            <RadioGroupItem value="public" id="public" />
            <Globe className="h-4 w-4 text-muted-foreground" />
            <div className="flex-1">
              <Label htmlFor="public" className="font-medium">Public</Label>
              <p className="text-sm text-muted-foreground">
                Anyone on the internet can see this repository
              </p>
            </div>
          </div>
          <div className="flex items-center space-x-3 border rounded-lg p-3">
            <RadioGroupItem value="private" id="private" />
            <Lock className="h-4 w-4 text-muted-foreground" />
            <div className="flex-1">
              <Label htmlFor="private" className="font-medium">Private</Label>
              <p className="text-sm text-muted-foreground">
                You choose who can see and commit to this repository
              </p>
            </div>
          </div>
        </RadioGroup>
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
          {isPending ? 'Creating...' : 'Create Repository'}
        </Button>
      </div>
    </form>
  );
}