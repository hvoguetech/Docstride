// Small zero-dependency helpers: coloured logging, TTY-aware consent, and a JSON reader
// that tolerates a missing/empty file (so merges into a not-yet-existing settings.json work).

import { readFile } from 'node:fs/promises';
import { createInterface } from 'node:readline';

const useColor = process.stdout.isTTY && !process.env.NO_COLOR;
const paint = (code, s) => (useColor ? `\x1b[${code}m${s}\x1b[0m` : s);

export const c = {
  bold: (s) => paint('1', s),
  dim: (s) => paint('2', s),
  green: (s) => paint('32', s),
  yellow: (s) => paint('33', s),
  red: (s) => paint('31', s),
  cyan: (s) => paint('36', s),
};

export const log = (msg = '') => process.stdout.write(`${msg}\n`);
export const info = (msg) => log(`${c.cyan('•')} ${msg}`);
export const ok = (msg) => log(`${c.green('✓')} ${msg}`);
export const warn = (msg) => log(`${c.yellow('!')} ${msg}`);
export const err = (msg) => process.stderr.write(`${c.red('✗')} ${msg}\n`);

/** Read + parse a JSON file; returns `fallback` if it doesn't exist or is empty. */
export async function readJson(path, fallback = {}) {
  let raw;
  try {
    raw = await readFile(path, 'utf8');
  } catch (e) {
    if (e && e.code === 'ENOENT') return fallback;
    throw e;
  }
  if (!raw.trim()) return fallback;
  return JSON.parse(raw);
}

/** Yes/no prompt. Returns `assumeYes` immediately when non-interactive or when --yes was passed. */
export async function confirm(question, assumeYes) {
  if (assumeYes) return true;
  if (!process.stdin.isTTY) return false; // non-interactive without --yes → treat as "no"
  const rl = createInterface({ input: process.stdin, output: process.stdout });
  try {
    const answer = await new Promise((resolve) => rl.question(`${question} ${c.dim('[y/N]')} `, resolve));
    return /^y(es)?$/i.test(answer.trim());
  } finally {
    rl.close();
  }
}
