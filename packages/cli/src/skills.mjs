// Fetch the repo's skills from the platform and write each as <claude>/skills/<slug>/SKILL.md.
// Skills are inert markdown, so this needs no consent. Central management means the platform is
// the source of truth: we overwrite on re-run (reporting created vs updated) to keep them in sync.

import { mkdir, writeFile, readFile, readdir } from 'node:fs/promises';
import { join } from 'node:path';
import { listSkills, getSkill } from './api.mjs';
import { renderSkillMd } from './render.mjs';
import { BUNDLED_SKILLS } from './paths.mjs';
import { info, ok, warn, c } from './util.mjs';

// Write one rendered SKILL.md into <claude>/skills/<slug>/, reporting created/updated/unchanged.
// Returns 'created' | 'updated' | 'unchanged'.
async function writeSkill(skillsRoot, slug, md, dryRun) {
  const dir = join(skillsRoot, slug);
  const file = join(dir, 'SKILL.md');
  let existing = null;
  try { existing = await readFile(file, 'utf8'); } catch { /* new file */ }
  if (existing === md) { ok(`${c.dim('unchanged')} ${slug}`); return 'unchanged'; }
  const verb = existing == null ? 'create' : 'update';
  if (dryRun) {
    ok(`${c.dim(`would ${verb}`)} skills/${slug}/SKILL.md`);
  } else {
    await mkdir(dir, { recursive: true });
    await writeFile(file, md, 'utf8');
    ok(`${verb === 'create' ? c.green('created') : c.yellow('updated')} skills/${slug}/SKILL.md`);
  }
  return existing == null ? 'created' : 'updated';
}

export async function installSkills({ apiBase, owner, repo, key, claudeDir, dryRun }) {
  info(`Fetching skills for ${c.bold(`${owner}/${repo}`)} from ${c.dim(apiBase)}…`);
  const summaries = await listSkills(apiBase, owner, repo, key);
  if (!summaries.length) {
    warn('No active skills are published for this repo yet.');
    return { created: 0, updated: 0, total: 0 };
  }

  const skillsRoot = join(claudeDir, 'skills');
  let created = 0;
  let updated = 0;

  for (const s of summaries) {
    const full = await getSkill(apiBase, owner, repo, s.slug, key);
    const md = renderSkillMd(full.name, full.description, full.body);
    const r = await writeSkill(skillsRoot, s.slug, md, dryRun);
    if (r === 'created') created += 1; else if (r === 'updated') updated += 1;
  }

  return { created, updated, total: summaries.length };
}

// Offline install: copy skills previously snapshotted by `ros bundle` into assets/skills/.
export async function installSkillsFromBundle({ claudeDir, dryRun }) {
  let entries = [];
  try { entries = await readdir(BUNDLED_SKILLS, { withFileTypes: true }); } catch { /* none */ }
  const slugs = entries.filter((e) => e.isDirectory()).map((e) => e.name);
  if (!slugs.length) {
    warn('No bundled skills found. Run `ros bundle` first, or drop --offline to fetch from the API.');
    return { created: 0, updated: 0, total: 0 };
  }
  info(`Installing ${c.bold(String(slugs.length))} bundled skill(s) ${c.dim('(offline)')}…`);

  const skillsRoot = join(claudeDir, 'skills');
  let created = 0;
  let updated = 0;
  for (const slug of slugs) {
    let md;
    try { md = await readFile(join(BUNDLED_SKILLS, slug, 'SKILL.md'), 'utf8'); } catch { continue; }
    const r = await writeSkill(skillsRoot, slug, md, dryRun);
    if (r === 'created') created += 1; else if (r === 'updated') updated += 1;
  }
  return { created, updated, total: slugs.length };
}
