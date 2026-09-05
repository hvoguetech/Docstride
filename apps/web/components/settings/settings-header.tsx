import { ReactNode } from 'react';

// One header for every settings section, so titles/descriptions line up identically across
// Preferences · General · Team · Roles · Document Types · Agents · Connections · AI Models ·
// Governance. Title uses the t-h1 design token; the section icon already lives in the sidebar,
// so headers stay icon-free. `action` renders an optional control (e.g. a "New" button) on the
// right, kept vertically aligned with the title.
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
    <div className="flex items-start justify-between gap-3">
      <div>
        <h1 className="t-h1">{title}</h1>
        {description ? (
          <p className="mt-1 text-sm text-muted-foreground">{description}</p>
        ) : null}
      </div>
      {action ? <div className="shrink-0">{action}</div> : null}
    </div>
  );
}
