'use client';

import Link from 'next/link';
import { useApiQuery } from '@/lib/api-query';
import { Button } from '@/components/ui/button';
import {
  DropdownMenu,
  DropdownMenuTrigger,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
} from '@/components/ui/dropdown-menu';
import { Link2, FileText } from 'lucide-react';

interface RefDoc {
  id: string;
  title: string;
}

// Referenced-specs navigation: lists the documents this spec references and jumps to any of
// them in-place. Renders nothing when there are no references, so the header stays clean.
export function SpecReferences({
  owner,
  repo,
  docId,
}: {
  owner: string;
  repo: string;
  docId: string;
}) {
  const { data } = useApiQuery<RefDoc[]>(
    ['docs', 'references', owner, repo, docId],
    `/repos/${owner}/${repo}/documents/${docId}/references`,
  );
  const refs = data ?? [];
  if (refs.length === 0) return null;

  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button
          variant="ghost"
          size="sm"
          className="h-8 shrink-0"
          title="Open a spec this document references"
        >
          <Link2 className="h-4 w-4 mr-1.5" /> References ({refs.length})
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" className="w-72">
        <DropdownMenuLabel>Referenced specs</DropdownMenuLabel>
        {refs.map((r) => (
          <DropdownMenuItem key={r.id} asChild>
            <Link href={`/${owner}/${repo}/docs/${r.id}`} className="flex items-center gap-2">
              <FileText className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />
              <span className="truncate">{r.title}</span>
            </Link>
          </DropdownMenuItem>
        ))}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
