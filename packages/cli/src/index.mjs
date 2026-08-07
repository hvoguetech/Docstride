// `ros` — install a repo's centrally-managed Claude Code skills (+ optional telemetry hooks)
// into a local .claude/, pulled live from the platform's skills API.

import { homedir } from 'node:os';
import { join, resolve } from 'node:path';
import { readJson, confirm, log, info, ok, warn, err, c } from './util.mjs';
import { installSkills, installSkillsFromBundle } from './skills.mjs';
import { installHooks } from './hooks.mjs';
import { bundleSkills } from './bundle.mjs';
import { ApiError } from './api.mjs';

const DEFAULT_API = process.env.ROS_API_URL || 'https://api-production-55536.up.railway.app';

const HELP = `${c.bold('ros')} — install a repo's Claude Code skills + hooks into a local .claude/

${c.bold('Usage')}
  npx ros-cli init   [owner/repo] [options]   install skills + hooks into .claude/
  npx ros-cli bundle [owner/repo] [options]   snapshot skills into the package
  ${c.dim('# from a downloaded + unzipped copy (not published to npm), run it as: npx . init --offline')}

${c.bold('Options')}
  --api <url>       API base URL (default $ROS_API_URL or the platform default)
  --key <gpc_…>     Agent API key (default $ROS_API_KEY, $CLAUDE_TRACE_TOKEN, or .mcp.json)
  --owner <name>    Repo owner (alternative to the owner/repo positional)
  --repo <name>     Repo name
  --from <dir>      (bundle) Snapshot skills from a local <slug>/SKILL.md dir — no key/network
  --offline         (init) Install skills from the bundled snapshot, not the API
  --global          Install into ~/.claude instead of ./.claude
  --dir <path>      Install into <path>/.claude
  --skills-only     Install skills only (skip hooks)
  --hooks-only      Install hooks only (skip skills)
  --yes, -y         Assume "yes" to the hooks consent prompt (needed when non-interactive)
  --dry-run         Show what would happen; write nothing
  -h, --help        This help

${c.bold('Examples')}
  npx ros-cli init marut/atlas --key gpc_…
  npx ros-cli init --skills-only        ${c.dim('# owner/repo read from ./.mcp.json')}
  npx ros-cli init --offline            ${c.dim('# skills from the bundle; hooks are always offline')}
  npx . init --offline --global         ${c.dim('# from an unzipped download → ~/.claude, no network/key')}
  npx ros-cli bundle marut/atlas --key gpc_…   ${c.dim('# bake live skills into the package')}
  npx ros-cli bundle --from ./.claude/skills   ${c.dim('# bake local skills — no key/network')}
`;

function parseArgs(argv) {
  const opts = { _: [] };
  for (let i = 0; i < argv.length; i += 1) {
    const a = argv[i];
    const takesValue = ['--api', '--key', '--owner', '--repo', '--dir', '--from'];
    if (takesValue.includes(a)) { opts[a.slice(2)] = argv[++i]; continue; }
    if (a === '-y' || a === '--yes') { opts.yes = true; continue; }
    if (a === '--global') { opts.global = true; continue; }
    if (a === '--offline') { opts.offline = true; continue; }
    if (a === '--skills-only') { opts.skillsOnly = true; continue; }
    if (a === '--hooks-only') { opts.hooksOnly = true; continue; }
    if (a === '--dry-run') { opts.dryRun = true; continue; }
    if (a === '-h' || a === '--help') { opts.help = true; continue; }
    if (a.startsWith('-')) { throw new Error(`Unknown option: ${a}`); }
    opts._.push(a);
  }
  return opts;
}

/** owner/repo from the positional, explicit flags, or a nearby .mcp.json (ros MCP headers). */
async function resolveRepo(opts, cwd) {
  if (opts._[1] && opts._[1].includes('/')) {
    const [owner, repo] = opts._[1].split('/');
    if (owner && repo) return { owner, repo, source: 'argument' };
  }
  if (opts.owner && opts.repo) return { owner: opts.owner, repo: opts.repo, source: 'flags' };
  const mcp = await readJson(join(cwd, '.mcp.json'), null);
  const headers = mcp?.mcpServers?.ros?.headers;
  if (headers?.['X-GPM-Owner'] && headers?.['X-GPM-Repo']) {
    return { owner: headers['X-GPM-Owner'], repo: headers['X-GPM-Repo'], source: '.mcp.json' };
  }
  return null;
}

async function resolveKey(opts, cwd) {
  if (opts.key) return opts.key;
  if (process.env.ROS_API_KEY) return process.env.ROS_API_KEY;
  if (process.env.CLAUDE_TRACE_TOKEN) return process.env.CLAUDE_TRACE_TOKEN;
  const mcp = await readJson(join(cwd, '.mcp.json'), null);
  return mcp?.mcpServers?.ros?.headers?.['X-API-Key'] || null;
}

export async function main(argv) {
  let opts;
  try { opts = parseArgs(argv); } catch (e) { err(e.message); log(); log(HELP); return 2; }

  const cmd = opts._[0];
  const cwd = process.cwd();

  if (opts.help || !cmd) { log(HELP); return opts.help ? 0 : 2; }
  if (cmd !== 'init' && cmd !== 'bundle') { err(`Unknown command: ${cmd}`); log(); log(HELP); return 2; }

  // ── bundle: snapshot skills into the package (live API, or a local dir via --from) ──
  if (cmd === 'bundle') {
    try {
      let count;
      if (opts.from) {
        ({ count } = await bundleSkills({ from: opts.from, dryRun: opts.dryRun }));
      } else {
        const repo = await resolveRepo(opts, cwd);
        if (!repo) {
          err('Could not determine owner/repo. Pass "owner/repo", or --owner/--repo, run where a .mcp.json declares the ros server, or bundle from a local dir with --from <dir>.');
          return 2;
        }
        const key = await resolveKey(opts, cwd);
        ({ count } = await bundleSkills({ apiBase: opts.api || DEFAULT_API, owner: repo.owner, repo: repo.repo, key, dryRun: opts.dryRun }));
      }
      log();
      ok(opts.dryRun ? `Dry run — would bundle ${count} skill(s).` : `Bundled ${count} skill(s) into the package.`);
      return 0;
    } catch (e) {
      if (e instanceof ApiError) { err(e.message); return 1; }
      throw e;
    }
  }

  const baseDir = opts.global ? homedir() : (opts.dir ? resolve(opts.dir) : cwd);
  const claudeDir = join(baseDir, '.claude');
  const apiBase = opts.api || DEFAULT_API;
  const doSkills = !opts.hooksOnly;
  const doHooks = !opts.skillsOnly;

  log(`${c.bold('ros init')} → ${c.bold(claudeDir)}${opts.dryRun ? c.dim(' (dry-run)') : ''}`);
  log();

  let skillsResult = null;
  let hooksResult = null;

  // ── skills ──────────────────────────────────────────────────────────────────
  if (doSkills) {
    if (opts.offline) {
      skillsResult = await installSkillsFromBundle({ claudeDir, dryRun: opts.dryRun });
    } else {
      const repo = await resolveRepo(opts, cwd);
      if (!repo) {
        err('Could not determine owner/repo. Pass "owner/repo", or --owner/--repo, or run where a .mcp.json declares the ros server (or use --offline).');
        return 2;
      }
      const key = await resolveKey(opts, cwd);
      try {
        skillsResult = await installSkills({ apiBase, owner: repo.owner, repo: repo.repo, key, claudeDir, dryRun: opts.dryRun });
      } catch (e) {
        if (e instanceof ApiError) { err(e.message); return 1; }
        throw e;
      }
    }
    log();
  }

  // ── hooks (consent-gated) ─────────────────────────────────────────────────────
  if (doHooks) {
    log(`${c.bold('Telemetry hooks')} ${c.dim('— run a command on every session/tool event')}`);
    info('The hook script is INERT until you set CLAUDE_TRACE_URL; nothing is captured until you opt in.');
    const consented = opts.dryRun
      ? true
      : await confirm('Install telemetry hooks into settings.json?', opts.yes);
    if (!consented) {
      warn(process.stdin.isTTY ? 'Skipped hooks.' : 'Skipped hooks (non-interactive; pass --yes to install).');
    } else {
      hooksResult = await installHooks({ claudeDir, dryRun: opts.dryRun });
    }
    log();
  }

  // ── summary ───────────────────────────────────────────────────────────────────
  const parts = [];
  if (skillsResult) parts.push(`${skillsResult.created} created, ${skillsResult.updated} updated of ${skillsResult.total} skill(s)`);
  if (hooksResult) parts.push(`hooks in ${hooksResult.added} event(s)`);
  ok(opts.dryRun ? `Dry run complete — ${parts.join('; ') || 'nothing to do'}.`
                 : `Done — ${parts.join('; ') || 'nothing installed'}.`);
  return 0;
}
