'use client';

/**
 * PublishRationaleDialog (atlas — prompt-for-rationale-on-publish) — when a human publishes a
 * chat-staged spec draft, ask WHY this version exists (deferred scope, cut features, …) and store it
 * as the published revision's summary, so Version history records the author's intent instead of the
 * AI-worded diff summary. Prefilled with the draft's current (AI) summary so the default is sensible;
 * leaving it as-is keeps that summary, editing it makes the "why" the author's own words.
 *
 * The actual publish is delegated to onConfirm — the parent owns the optimistic "resolved" state and
 * the Spec-tab refresh, so this component is purely the rationale prompt.
 */

import { useEffect, useState } from 'react';
import { apiFetch } from '@/lib/use-api';
import {
  Dialog, DialogContent, DialogHeader, DialogTitle, DialogDescription, DialogFooter,
} from '@/components/ui/dialog';
import { Button } from '@/components/ui/button';
import { Textarea } from '@/components/ui/textarea';
import { Loader2, Send } from 'lucide-react';

export function PublishRationaleDialog({
  slug, docId, draftRevId, busy, onConfirm, onClose,
}: {
  slug: string;
  docId: string;
  draftRevId: string;
  busy?: boolean;
  onConfirm: (summary: string) => void; // parent runs the publish call + optimistic state
  onClose: () => void;
}) {
  const [rationale, setRationale] = useState('');
  const [loading, setLoading] = useState(true);

  // Prefill with the draft's current (usually AI-worded) summary, so publishing as-is preserves
  // today's behaviour and the author can instead edit it into a real "why".
  useEffect(() => {
    let cancelled = false;
    apiFetch<{ summary?: string | null }>(`/workspaces/${slug}/documents/${docId}/revisions/${draftRevId}`)
      .then((r) => { if (!cancelled) setRationale((r.summary || '').trim()); })
      .catch(() => { /* prefill is best-effort — an empty box still publishes fine */ })
      .finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; };
  }, [slug, docId, draftRevId]);

  return (
    <Dialog open onOpenChange={(o) => { if (!o && !busy) onClose(); }}>
      <DialogContent className="sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>Publish this version</DialogTitle>
          <DialogDescription>
            Note what changed and why — e.g. &ldquo;Deferred billing to Q4, cut scope for the
            pilot.&rdquo; It&apos;s saved as this version&apos;s summary in Version history, so later you
            (or a teammate) can see the intent behind the cut. Optional — leave it to keep the
            auto-summary.
          </DialogDescription>
        </DialogHeader>
        {loading ? (
          <div className="flex justify-center py-8"><Loader2 className="h-5 w-5 animate-spin text-muted-foreground" /></div>
        ) : (
          <Textarea
            value={rationale}
            onChange={(e) => setRationale(e.target.value)}
            maxLength={500}
            rows={4}
            autoFocus
            placeholder="What changed in this version, and why?"
            className="resize-none"
          />
        )}
        <DialogFooter className="items-center gap-2 sm:justify-between">
          <span className="text-[11px] text-muted-foreground">{rationale.length}/500</span>
          <div className="flex items-center gap-2">
            <Button variant="ghost" onClick={onClose} disabled={busy}>Cancel</Button>
            <Button onClick={() => onConfirm(rationale.trim())} disabled={busy || loading} className="gap-1.5">
              {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : <Send className="h-4 w-4" />} Publish
            </Button>
          </div>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
