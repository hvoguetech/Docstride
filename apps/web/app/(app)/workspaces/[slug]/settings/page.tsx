// Workspace-scoped Settings route. Settings are workspace-level (storage, Onyx, Slack,
// GitHub, LLM, API keys all resolve per-workspace), so the entry now lives under the
// Workspace nav instead of the top-level nav. Renders the existing settings screen inside
// the workspace layout (keeps the WorkspaceNav in context).
// TODO: scope the rendered settings to this route's [slug] instead of the screen's own
// internal workspace selection.
export { default } from '../../../settings/page';
