'use client';

// TypePreview — "What the author sees": a live mock of the document a New-Document author opens for
// this type. Required sections render in full (heading + guidance + check tags); optional sections
// collapse to one muted line. This is the design's core move — the preview IS the document, so
// "what will my team actually open?" is answered by looking, not by reading a pill list.

import { Section, ruleLabel, contextTypeSentence } from './type-structure';

function CheckTags({ rules }: { rules: string[] }) {
  if (!rules?.length) return null;
  return (
    <div className="flex flex-wrap gap-1.5">
      {rules.map((r) => (
        <span key={r} className="rounded bg-accent px-1.5 py-0.5 text-[11px] font-medium text-accent-foreground">
          {ruleLabel(r).short}
        </span>
      ))}
    </div>
  );
}

function PreviewSection({ s, depth = 0 }: { s: Section; depth?: number }) {
  if (s.required === false) {
    // Optional → a single muted line, so the eye skips what the author isn't compelled to fill.
    return (
      <div style={{ marginLeft: depth * 14 }} className="text-[13px] text-muted-foreground">
        {s.title} <span className="text-[12px]">optional</span>
      </div>
    );
  }
  return (
    <div style={{ marginLeft: depth * 14 }} className="flex flex-col gap-1">
      <div className="text-[15px] font-bold text-foreground">{s.title}</div>
      {s.hint ? <p className="text-[13px] leading-snug text-muted-foreground">{s.hint}</p> : null}
      <CheckTags rules={s.rules || []} />
      {s.children?.filter((c) => c.required !== false).map((c) => (
        <PreviewSection key={c.key || c.title} s={c} depth={depth + 1} />
      ))}
    </div>
  );
}

export function TypePreview({
  name, subtitle, sections, contextType, onChangeBucket,
}: {
  name: string;
  subtitle: string;
  sections: Section[];
  contextType?: string;
  onChangeBucket?: () => void;
}) {
  return (
    <div className="flex h-full flex-col gap-3 rounded-xl border bg-card p-5 shadow-sm">
      <div className="flex flex-col gap-1">
        <div className="text-[22px] font-extrabold leading-tight text-foreground">{name}</div>
        <div className="text-[12px] text-muted-foreground">{subtitle}</div>
      </div>
      <div className="h-px bg-border" />
      <div className="flex flex-1 flex-col gap-3.5">
        {sections.length === 0 ? (
          <p className="text-[13px] text-muted-foreground">
            No sections yet — add sections on the left and they appear here.
          </p>
        ) : (
          sections.map((s) => <PreviewSection key={s.key || s.title} s={s} />)
        )}
      </div>
      <div className="flex items-center gap-2 border-t pt-3 text-[12.5px] text-muted-foreground">
        <span>{contextTypeSentence(contextType)}</span>
        {onChangeBucket && (
          <button type="button" onClick={onChangeBucket}
                  className="font-semibold text-foreground underline-offset-2 hover:underline">
            Change
          </button>
        )}
      </div>
    </div>
  );
}
