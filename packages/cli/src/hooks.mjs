// Install the telemetry hook: copy the (inert-by-default) wrapper script + its env template,
// then idempotently merge the hook entries into <claude>/settings.json.
//
// TRUST BOUNDARY: hooks run commands in every Claude Code session. This one is INERT until
// CLAUDE_TRACE_URL is set (see telemetry.sh), so installing it captures nothing until the user
// fills in <claude>/telemetry.env and sources it. We still require explicit consent.

import { mkdir, copyFile, readFile, writeFile, chmod, access } from 'node:fs/promises';
import { join, dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { readJson, info, ok, warn, c } from './util.mjs';

const ASSETS = resolve(dirname(fileURLToPath(import.meta.url)), '..', 'assets');

// The events we wire telemetry into, with per-event timeouts (mirrors the repo's settings.json).
const EVENTS = [
  { event: 'SessionStart', timeout: 5 },
  { event: 'UserPromptSubmit', timeout: 5 },
  { event: 'PostToolUse', timeout: 5 },
  { event: 'Stop', timeout: 5 },
  { event: 'SubagentStop', timeout: 5 },
  { event: 'SessionEnd', timeout: 10 },
];

const exists = (p) => access(p).then(() => true, () => false);

/** Merge our telemetry hook into settings.hooks, keyed on the exact command string (idempotent). */
export function mergeHooks(settings, command) {
  const s = settings && typeof settings === 'object' ? settings : {};
  s.hooks = s.hooks && typeof s.hooks === 'object' ? s.hooks : {};
  let added = 0;
  let skipped = 0;
  for (const { event, timeout } of EVENTS) {
    const groups = Array.isArray(s.hooks[event]) ? s.hooks[event] : (s.hooks[event] = []);
    const present = groups.some((g) => Array.isArray(g?.hooks) && g.hooks.some((h) => h?.command === command));
    if (present) { skipped += 1; continue; }
    groups.push({ matcher: '', hooks: [{ type: 'command', command, timeout }] });
    added += 1;
  }
  return { settings: s, added, skipped };
}

export async function installHooks({ claudeDir, dryRun }) {
  const hooksDir = join(claudeDir, 'hooks');
  const scriptPath = join(hooksDir, 'telemetry.sh');
  const settingsPath = join(claudeDir, 'settings.json');
  const envExamplePath = join(claudeDir, 'telemetry.env.example');
  const envPath = join(claudeDir, 'telemetry.env');

  // The settings command uses the resolved absolute path so it works for both project- and
  // user-level (~/.claude) installs — ${CLAUDE_PROJECT_DIR} wouldn't resolve for a global one.
  const command = scriptPath;

  const current = await readJson(settingsPath, {});
  const preview = mergeHooks(structuredClone(current), command);

  info(`Hooks target: ${c.bold(settingsPath)}`);
  info(`Would add telemetry to ${c.bold(String(preview.added))} event(s)` +
       (preview.skipped ? `, ${preview.skipped} already present` : '') + '.');
  info(`Script: ${c.dim(scriptPath)} ${c.dim('(inert until CLAUDE_TRACE_URL is set)')}`);

  if (dryRun) {
    ok(`${c.dim('would copy')} hooks/telemetry.sh + telemetry.env.example`);
    ok(`${c.dim('would write')} settings.json (+${preview.added} hook entries)`);
    return { added: preview.added, skipped: preview.skipped, enabled: false };
  }

  // 1) copy the inert wrapper script (executable)
  await mkdir(hooksDir, { recursive: true });
  await copyFile(join(ASSETS, 'hooks', 'telemetry.sh'), scriptPath);
  await chmod(scriptPath, 0o755);
  ok('installed hooks/telemetry.sh');

  // 2) copy the env template — never clobber a real telemetry.env (it carries a token)
  await copyFile(join(ASSETS, 'telemetry.env.example'), envExamplePath);
  ok('installed telemetry.env.example');
  const hasEnv = await exists(envPath);

  // 3) merge settings.json
  const { settings, added, skipped } = mergeHooks(current, command);
  await writeFile(settingsPath, `${JSON.stringify(settings, null, 2)}\n`, 'utf8');
  ok(`updated settings.json (+${added} hook entr${added === 1 ? 'y' : 'ies'}` +
     (skipped ? `, ${skipped} already present` : '') + ')');

  if (!hasEnv) {
    warn('Capture is OFF. To enable, configure the token and source it:');
    warn(`    cp ${envExamplePath} ${envPath}   ${c.dim('# then set CLAUDE_TRACE_URL + CLAUDE_TRACE_TOKEN')}`);
    warn(`    source ${envPath}`);
  }
  return { added, skipped, enabled: hasEnv };
}
