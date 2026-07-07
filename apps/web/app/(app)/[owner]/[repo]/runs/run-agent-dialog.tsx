'use client';

import { useState } from 'react';
import { useRouter } from 'next/navigation';
import { apiFetch } from '@/lib/use-api';
import { Button } from '@/components/ui/button';
import { Textarea } from '@/components/ui/textarea';
import { Label } from '@/components/ui/label';
import { Checkbox } from '@/components/ui/checkbox';
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogDescription,
  DialogFooter,
  DialogTrigger,
  DialogClose,
} from '@/components/ui/dialog';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select';
import { Bot, Loader2 } from 'lucide-react';

// Selectable models. Ids are the API model ids the backend forwards to Anthropic; the
// backend falls back to CODING_AGENT_MODEL if none is sent. Keep in sync with the model set.
const MODELS = [
  { id: 'claude-opus-4-8', label: 'Opus 4.8 — most capable' },
  { id: 'claude-sonnet-5', label: 'Sonnet 5 — faster / cheaper' },
  { id: 'claude-haiku-4-5-20251001', label: 'Haiku 4.5 — cheapest' },
];

interface LaunchResponse {
  run_id: string;
  stream_url: string;
}

/**
 * "Run agent" launcher for a repo. POSTs to /runs/agent (which resolves the repo to its
 * server-side checkout), then navigates to the new run's page — where the agent's tool
 * calls and prose stream in live over SSE.
 */
export function RunAgentDialog({ owner, repo }: { owner: string; repo: string }) {
  const router = useRouter();
  const [open, setOpen] = useState(false);
  const [prompt, setPrompt] = useState('');
  const [model, setModel] = useState(MODELS[0].id);
  const [allowWrite, setAllowWrite] = useState(false);
  const [allowBash, setAllowBash] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const submit = async () => {
    if (!prompt.trim() || submitting) return;
    setSubmitting(true);
    setError(null);
    try {
      const res = await apiFetch<LaunchResponse>('/runs/agent', {
        method: 'POST',
        body: JSON.stringify({
          owner,
          repo,
          prompt: prompt.trim(),
          model,
          allow_write: allowWrite,
          allow_bash: allowBash,
        }),
      });
      setOpen(false);
      router.push(`/${owner}/${repo}/runs/${res.run_id}`);
    } catch (e: any) {
      setError(e?.message || 'Failed to launch agent');
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild>
        <Button size="sm" className="gap-1.5">
          <Bot className="h-4 w-4" />
          Run agent
        </Button>
      </DialogTrigger>
      <DialogContent className="sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>Run coding agent</DialogTitle>
          <DialogDescription>
            Launch a Claude Code-style agent on {owner}/{repo}. It streams live into a run.
          </DialogDescription>
        </DialogHeader>

        <div className="space-y-4">
          <div className="space-y-1.5">
            <Label htmlFor="agent-prompt">Task</Label>
            <Textarea
              id="agent-prompt"
              placeholder="e.g. Add input validation to the login handler and run the tests."
              rows={4}
              value={prompt}
              onChange={(e) => setPrompt(e.target.value)}
            />
          </div>

          <div className="space-y-1.5">
            <Label>Model</Label>
            <Select value={model} onValueChange={setModel}>
              <SelectTrigger>
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                {MODELS.map((m) => (
                  <SelectItem key={m.id} value={m.id}>
                    {m.label}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>

          <div className="space-y-2 rounded-md border p-3">
            <div className="flex items-center gap-2">
              <Checkbox
                id="allow-write"
                checked={allowWrite}
                onCheckedChange={(v) => setAllowWrite(v === true)}
              />
              <Label htmlFor="allow-write" className="font-normal">
                Allow file edits
              </Label>
            </div>
            <div className="flex items-center gap-2">
              <Checkbox
                id="allow-bash"
                checked={allowBash}
                onCheckedChange={(v) => setAllowBash(v === true)}
              />
              <Label htmlFor="allow-bash" className="font-normal">
                Allow shell commands
              </Label>
            </div>
            <p className="text-xs text-muted-foreground">
              Off = read-only (inspect &amp; propose). Edits/shell require the server to enable
              exec on an isolated worker, otherwise the launch is rejected.
            </p>
          </div>

          {error && <p className="text-sm text-destructive">{error}</p>}
        </div>

        <DialogFooter>
          <DialogClose asChild>
            <Button variant="outline" disabled={submitting}>
              Cancel
            </Button>
          </DialogClose>
          <Button
            onClick={submit}
            disabled={!prompt.trim() || submitting}
            className="gap-1.5"
          >
            {submitting && <Loader2 className="h-4 w-4 animate-spin" />}
            {submitting ? 'Launching…' : 'Launch'}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
