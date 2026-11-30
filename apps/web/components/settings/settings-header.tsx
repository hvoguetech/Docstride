import { ReactNode } from 'react';

// One heading for every settings section, so titles line up identically across Preferences ·
// General · Team · Roles · Agents · Connections · AI models · Governance · Document lifecycle ·
// Tracks & phases · Feedback types · Progress tracking: the section's name, one line under it, and
// a divider before the content — like the other pages' title rows. `action` renders an optional
// control (e.g. a "New" button) on the right.
export function SettingsHeader({
  title,
  description,
  action,
}: {
  title: string;
  description?: ReactNode;
  action?: ReactNode;
}) {
  return (
    <div className="mb-5 flex items-start justify-between gap-4 border-b border-border pb-4">
      <div className="min-w-0">
        <h2 className="text-[18px] font-bold leading-6 tracking-tight">{title}</h2>
        {description ? (
          <p className="mt-1 max-w-[720px] text-[12.5px] leading-5 text-muted-foreground">{description}</p>
        ) : null}
      </div>
      {action ? <div className="flex shrink-0 items-center gap-2">{action}</div> : null}
    </div>
  );
}
