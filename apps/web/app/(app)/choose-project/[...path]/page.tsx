'use client';

/**
 * /demo-project/… when more than one project you can open is called "demo-project" (names are unique per owner,
 * not everywhere). The middleware shows this page in place of the short address; pick the project you meant and
 * it opens with its owner in the address (/alice/demo-project/…), which always names exactly one project.
 */
import { useEffect, useState } from 'react';
import { useParams } from 'next/navigation';
import { FolderGit2, Loader2 } from 'lucide-react';
import { apiFetch } from '@/lib/use-api';

type Project = { owner: string; repo: string; identifier: string | null };

export default function ChooseProjectPage() {
  // /choose-project/<name>/<the page they asked for…>
  const { path } = useParams<{ path: string[] }>();
  const [name = '', ...rest] = (path ?? []).map((x) => decodeURIComponent(x));
  const next = rest.map(encodeURIComponent).join('/');
  const [projects, setProjects] = useState<Project[] | null>(null);

  useEffect(() => {
    apiFetch<{ projects: Project[] }>(`/project-names/${encodeURIComponent(name)}`)
      .then((r) => setProjects(r?.projects ?? []))
      .catch(() => setProjects([]));
  }, [name]);

  return (
    <div className="flex h-full flex-col items-center justify-center gap-3 p-8 text-center">
      <FolderGit2 aria-hidden className="h-8 w-8 text-muted-foreground" />
      {projects === null ? (
        <p className="flex items-center gap-2 text-sm text-muted-foreground"><Loader2 className="h-4 w-4 animate-spin" />Finding {name}…</p>
      ) : projects.length === 0 ? (
        <>
          <h1 className="text-[17px] font-semibold">No project called {name}</h1>
          <a href="/repositories" className="text-sm font-medium text-primary hover:underline">Go to your projects</a>
        </>
      ) : (
        <>
          <h1 className="text-[17px] font-semibold">More than one project is called {name}</h1>
          <p className="text-sm text-muted-foreground">Which one did you mean?</p>
          <ul className="mt-1 w-full max-w-sm divide-y divide-border rounded-lg border border-border text-left">
            {projects.map((p) => (
              <li key={`${p.owner}/${p.repo}`}>
                {/* A plain link with the owner in it: that address names exactly one project. */}
                <a href={`/${encodeURIComponent(p.owner)}/${encodeURIComponent(p.repo)}${next ? `/${next}` : ''}`}
                  className="flex items-center gap-3 px-4 py-2.5 text-sm hover:bg-muted">
                  <span className="font-medium">{p.repo}</span>
                  <span className="text-muted-foreground">by {p.owner}</span>
                  {p.identifier && <span className="ml-auto text-[12px] text-muted-foreground">{p.identifier}</span>}
                </a>
              </li>
            ))}
          </ul>
        </>
      )}
    </div>
  );
}
